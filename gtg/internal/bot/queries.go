package bot

import (
	"cmp"
	"context"
	"database/sql"
	"errors"
	"fmt"
	"html"
	"os"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"
	"unicode"
	"unicode/utf16"

	"github.com/i-execute/GTG/tl"
	"golang.org/x/text/unicode/norm"
	"syndicate/gtg/internal/middleware"
	"syndicate/gtg/internal/rich"
)

type person struct {
	ID             int64
	Name, Username string
	Bot            bool
	partial        bool
}

// Strip pictographs before compatibility normalization turns symbols such as ™ into letters.
var nameSymbols = regexp.MustCompile(`[0-9]\x{FE0F}?\x{20E3}|\p{S}`)

func (p person) displayName() string {
	return mentionName(p.Name, p.Username, p.ID)
}

func mentionName(original, username string, id int64) string {
	raw := nameSymbols.ReplaceAllString(html.UnescapeString(original), " ")
	var name strings.Builder
	space := false
	firstLetter := true
	for _, r := range norm.NFKC.String(raw) {
		switch {
		case unicode.Is(unicode.Other_Default_Ignorable_Code_Point, r), unicode.IsMark(r), unicode.Is(unicode.Cf, r):
			continue
		case unicode.IsLetter(r) || unicode.IsDigit(r):
			if space {
				name.WriteByte(' ')
				space = false
			}
			if firstLetter && unicode.IsLetter(r) {
				r = unicode.ToUpper(r)
				firstLetter = false
			}
			name.WriteRune(r)
		default:
			space = name.Len() > 0
		}
	}
	if name.Len() > 0 {
		return name.String()
	}
	if usernameRE.MatchString(username) {
		return "@" + username
	}
	return strconv.FormatInt(id, 10)
}

func (p person) profileURL() string {
	if usernameRE.MatchString(p.Username) {
		return "https://t.me/" + p.Username
	}
	return fmt.Sprintf("tg://openmessage?user_id=%d", p.ID)
}
func (p person) mention() string {
	return fmt.Sprintf(`<a href="%s">%s</a>`, p.profileURL(), html.EscapeString(p.displayName()))
}

var usernameRE = regexp.MustCompile("^[a-zA-Z][a-zA-Z0-9_]{3,31}$")

func identifier(t string) string {
	for _, prefix := range []string{"https://t.me/", "http://t.me/", "tg://openmessage?user_id=", "@"} {
		if rest, ok := strings.CutPrefix(t, prefix); ok {
			return rest
		}
	}
	return t
}
func (e *Engine) resolve(ctx context.Context, token string) (person, error) {
	return e.lookup(ctx, token, true)
}

// A recycled username must not redirect moderation actions or private copies.
func (e *Engine) resolveRecipient(ctx context.Context, token string) (person, error) {
	return e.lookup(ctx, token, false)
}

func (e *Engine) lookup(ctx context.Context, token string, useStored bool) (person, error) {
	token = identifier(strings.TrimSpace(token))
	id, err := strconv.ParseInt(token, 10, 64)
	var p person
	if err == nil && id != 0 {
		err = e.db.QueryRowContext(ctx, "SELECT id,full_name,COALESCE(username,'') FROM Users WHERE id=?", id).Scan(&p.ID, &p.Name, &p.Username)
		if errors.Is(err, sql.ErrNoRows) {
			return person{ID: id}, nil
		}
		return p, err
	}
	if !usernameRE.MatchString(token) {
		return p, sql.ErrNoRows
	}
	if useStored {
		// Users.username uses a case-insensitive MySQL collation. A duplicate
		// is ambiguous, so let Telegram identify the current owner.
		err = e.db.QueryRowContext(ctx, "SELECT MIN(id),MIN(full_name) FROM Users WHERE username=? HAVING COUNT(*)=1", token).Scan(&p.ID, &p.Name)
		if err == nil {
			p.Username = token
			return p, nil
		}
		if !errors.Is(err, sql.ErrNoRows) {
			return person{}, err
		}
	}
	client := e.account
	if client == nil {
		client = e.managed
	}
	if client == nil {
		return person{}, errors.New("username lookup unavailable")
	}
	val, err := client.Call(ctx, dyn("contacts.resolveUsername", map[string]any{"username": token, "flags": int32(0)}))
	if err != nil {
		if strings.Contains(err.Error(), "USERNAME_NOT_OCCUPIED") || strings.Contains(err.Error(), "USERNAME_INVALID") {
			return person{}, sql.ErrNoRows
		}
		return person{}, err
	}
	p, err = resolvedPerson(val, token)
	if err != nil || !useStored {
		return p, err
	}
	_, err = e.db.ExecContext(ctx, "INSERT INTO Users(id,full_name,username) VALUES(?,?,?) ON DUPLICATE KEY UPDATE username=COALESCE(NULLIF(username,''),?)", p.ID, p.Name, p.Username, p.Username)
	return p, err
}

// Telegram can resolve a secondary username. Match the returned peer, not the primary alias.
func resolvedPerson(val tl.Dynamic, token string) (person, error) {
	peer, _ := val.Fields["peer"].(tl.Dynamic)
	id := peerID(peer)
	key := "users"
	if peer.Name == "peerChannel" {
		key = "chats"
	} else if peer.Name != "peerUser" {
		return person{}, sql.ErrNoRows
	}
	items, _ := val.Fields[key].([]any)
	for _, v := range items {
		obj, _ := v.(tl.Dynamic)
		other, _ := asInt64(obj.Fields["id"])
		if id <= 0 || id != other {
			continue
		}
		first, _ := obj.Fields["first_name"].(string)
		last, _ := obj.Fields["last_name"].(string)
		if key == "chats" {
			id = -1000000000000 - id
			first, _ = obj.Fields["title"].(string)
		}
		return person{ID: id, Name: strings.TrimSpace(first + " " + last), Username: token, Bot: obj.Fields["bot"] == true}, nil
	}
	return person{}, sql.ErrNoRows
}
func (e *Engine) admin(ctx context.Context, id int64) bool {
	if e.cfg.IsAdmin(id) {
		return true
	}
	var ok bool
	return e.db.QueryRowContext(ctx, "SELECT EXISTS(SELECT 1 FROM ScamAdmins WHERE user_id=?)", id).Scan(&ok) == nil && ok
}
func (e *Engine) check(ctx context.Context, p person) (string, string, error) {
	text, image, _, err := e.checkResult(ctx, p)
	return text, image, err
}
func (e *Engine) checkResult(ctx context.Context, p person) (string, string, string, error) {
	var reason, proof, reserve, custom, kind string
	var author person
	var partner, excluded, removed, captionAllowed bool
	err := e.db.QueryRowContext(ctx, `SELECT
 CASE WHEN s.id IS NOT NULL THEN 'scam' WHEN c.user_id IS NOT NULL THEN 'scam_partnership' WHEN u.user_id IS NOT NULL THEN 'suspicious' ELSE '' END,
 COALESCE(CASE WHEN s.id IS NOT NULL THEN s.reason WHEN c.user_id IS NOT NULL THEN c.reason ELSE u.reason END,''),
 COALESCE(CASE WHEN s.id IS NOT NULL THEN s.proofs WHEN c.user_id IS NOT NULL THEN c.proofs ELSE u.proofs END,''),
 COALESCE(s.profs_reserve,''),COALESCE(s.admin,c.admin,u.admin,0),COALESCE(author.full_name,''),
 a.user_id IS NOT NULL,x.user_id IS NOT NULL,COALESCE(f.custom_text,''),
 h.removed > h.added, GREATEST(h.added,h.removed)=0 OR h.assigned > GREATEST(h.added,h.removed)
 FROM (SELECT ? AS id) t CROSS JOIN (
 SELECT COALESCE(MAX(IF(action='add_scamdb_admin',id,0)),0) AS added,
 COALESCE(MAX(IF(action='remove_scamdb_admin',id,0)),0) AS removed,
 COALESCE(MAX(IF(action='add_staff_text',id,0)),0) AS assigned
 FROM ScamAdminActionLogs WHERE target_id=? AND action IN ('add_staff_text','add_scamdb_admin','remove_scamdb_admin')
 ) h LEFT JOIN Scam s ON s.id=t.id LEFT JOIN scam_partnership_table c ON c.user_id=t.id
 LEFT JOIN suspicious_users_table u ON u.user_id=t.id
 LEFT JOIN Users author ON author.id=COALESCE(s.admin,c.admin,u.admin)
 LEFT JOIN partnerships_table a ON a.user_id=t.id
 LEFT JOIN exclusion_table x ON x.user_id=t.id LEFT JOIN admin_staffs f ON f.user_id=t.id`, p.ID, p.ID).Scan(&kind, &reason, &proof, &reserve, &author.ID, &author.Name, &partner, &excluded, &custom, &removed, &captionAllowed)
	if err != nil {
		return "", "", "", err
	}
	name := p.mention()
	member, memberErr := e.member(ctx, p.ID)
	if memberErr != nil {
		e.log.Warn("membership unavailable", "err", memberErr)
	}
	image := "user_not_in_scam_db"
	switch {
	case kind == "" && !removed && member:
		kind = "admin"
		image = "user_is_scam_admin"
		if custom != "" {
			return strings.ReplaceAll(custom, "{mention}", name), image, "💎 Админ SYNDICATE", nil
		}
		for _, key := range []string{"SYNDICATE_ZAM", "SYNDICATE_OWNER", "SCAM_BASE_OWNER"} {
			if p.ID > 0 && configuredID(key) == p.ID {
				return message("settings."+strings.ToLower(key)+"_nick", "mention", name), image, "💎 Админ SYNDICATE", nil
			}
		}
	case kind == "scam":
		image = "user_in_scam_db"
		lower := strings.ToLower(reason)
		if strings.Contains(lower, "тима") || strings.Contains(lower, "тимы") {
			kind = "scam_2"
		}
	case kind != "":
		image = "user_in_partnership_scam_db"
	case partner:
		kind = "partner"
	case excluded:
		kind = "exclusion_user"
	default:
		kind = "not_scam"
	}
	if reserve == "" {
		reserve = messages["addions.proofs_empty"]
	}
	title := map[string]string{"admin": "💎 Админ SYNDICATE", "scam": "⚠️ Пользователь в скам базе", "scam_2": "⚠️ Пользователь в скам базе", "scam_partnership": "⚠️ Сотрудничает со скамером", "suspicious": "⚠️ Подозрительный пользователь", "partner": "🤝 Партнёр SYNDICATE", "exclusion_user": "✏️ Пользователь в исключениях", "not_scam": "💙 Пользователь не в скам базе"}[kind]
	// A custom caption alone must never confer staff status or revive a former admin's signature.
	if kind == "not_scam" && captionAllowed && custom != "" {
		return strings.ReplaceAll(custom, "{mention}", name), image, title, nil
	}
	var text string
	if kind == "not_scam" {
		text = e.personalCheck(ctx, p.ID, name)
	} else {
		text = message("addions.scam_check_is_"+kind, "mention", name, "reason", html.EscapeString(reason), "proofs", proofLink(proof), "proofs_reserve", strings.Replace(proofLink(reserve), ">ссылка<", ">рез<", 1), "admin_mention", author.mention())

	}
	if p.ID < 0 {
		text = themed("📢 <b>Канал:</b> ") + name + "\n\n" + text
		title = strings.NewReplacer("Пользователь", "Канал", "пользователь", "канал").Replace(title)
	}
	return text, image, title, nil
}

const scoreLegend = "смс — 1 · внос — 4 · бан — 2 · мут — 2 · удаление — 1"

var moscow = time.FixedZone("MSK", 3*3600)

type adminStat struct {
	person
	messages, added, bans, mutes, deleted int
}

func (a adminStat) score() int { return a.messages + 4*a.added + 2*(a.bans+a.mutes) + a.deleted }

func (a adminStat) metrics(divisor int) string {
	parts := make([]string, 0, 5)
	for _, field := range []struct {
		count        int
		label, daily string
	}{
		{a.messages, "смс", "смс"}, {a.added, "внес(ла)", "вносы"}, {a.bans, "банов", "баны"}, {a.mutes, "мутов", "муты"}, {a.deleted, "удалено", "удаления"},
	} {
		if divisor > 0 {
			field.count = dailyMean(field.count, divisor)
		}
		if field.count == 0 {
			continue
		}
		value := strconv.Itoa(field.count)
		if divisor > 0 {
			parts = append(parts, field.daily+" "+value)
		} else {
			parts = append(parts, value+" "+field.label)
		}
	}
	return strings.Join(parts, " / ")
}
func dailyMean(count, days int) int { return (count + days/2) / days }

type reportChat struct {
	id          int64
	title, link string
}

func (e *Engine) reportChats(ctx context.Context) []reportChat {
	var chats []reportChat
	for _, raw := range strings.Split(os.Getenv("TRACKED_CHATS"), ",") {
		id, err := strconv.ParseInt(strings.TrimSpace(raw), 10, 64)
		if err != nil || id >= 0 {
			continue
		}
		peer := -id
		link := fmt.Sprintf("tg://openmessage?chat_id=%d", id)
		if peer > 1000000000000 {
			peer -= 1000000000000
			link = fmt.Sprintf("https://t.me/c/%d", peer)
		}
		e.mu.RLock()
		chat := e.chatMeta[peer]
		e.mu.RUnlock()
		if chat.Title == "" && e.cfg.BotToken != "" {
			var info struct{ Title, Username string }
			if e.api(ctx, "getChat", map[string]any{"chat_id": id}, &info) == nil {
				chat.Title, chat.Username = info.Title, info.Username
			}
		}
		if usernameRE.MatchString(chat.Username) {
			link = "https://t.me/" + chat.Username
		}
		title := []rune(mentionName(chat.Title, chat.Username, id))
		if len(title) > 15 {
			title = []rune(strings.TrimSpace(string(title[:15])) + "...")
		}
		chats = append(chats, reportChat{id, string(title), link})
	}
	return chats
}
func (e *Engine) trackedChats(ctx context.Context) string {
	var list strings.Builder
	remaining := 1024
	for _, chat := range e.reportChats(ctx) {
		id, title, link := chat.id, []rune(chat.title), chat.link
		note := ""
		if id == configuredID("GARANT_CHAT_ID") {
			note = " (без смс)"
		}
		size := len(utf16.Encode(title)) + 3 + len([]rune(note))
		if size > remaining {
			list.WriteString("…\n")
			break
		}
		remaining -= size
		fmt.Fprintf(&list, "• <a href=\"%s\">%s</a>%s\n", link, html.EscapeString(string(title)), note)
	}
	if list.Len() == 0 {
		return ""
	}
	return themed("\n\n<b>📡 Отслеживаемые чаты:</b>\n<blockquote expandable>\n") + list.String() + "</blockquote>"
}

func (e *Engine) stats(ctx context.Context, day time.Time, days int) (string, []adminStat, error) {
	return e.statsReport(ctx, day, days, false)
}

func (e *Engine) statsReport(ctx context.Context, day time.Time, days int, average bool) (string, []adminStat, error) {
	var data []adminStat
	day = day.In(moscow)
	title := fmt.Sprintf("%d дн.", days)
	if days == 0 {
		title = "день " + day.Format("02-01-2006")
		days = 1
	}
	closing := "</blockquote>"
	if !average {
		closing += e.trackedChats(ctx)
	}
	closing += "\n\n<b>Очки:</b> " + scoreLegend
	start, end := day.AddDate(0, 0, 1-days).Format(time.DateOnly), day.Format(time.DateOnly)
	history := `SELECT user_id,msg_count m,add_scammers_count a,ban_count b,mute_count t,0 d
 FROM AdminStatsHistory WHERE stat_date BETWEEN ? AND ?`
	args := []any{start, end}
	if !e.legacyStats {
		history += ` UNION ALL SELECT actor_id,0,0,SUM(action='ban'),SUM(action='mute'),SUM(action='delete')
 FROM AdminModeration WHERE stat_date BETWEEN ? AND ? GROUP BY actor_id`
		args = append(args, start, end)
	}
	rows, err := e.db.QueryContext(ctx, `SELECT h.user_id,u.full_name,SUM(m),SUM(a),SUM(b),SUM(t),SUM(d)
 FROM (`+history+`) h JOIN Users u ON u.id=h.user_id
 GROUP BY h.user_id,u.full_name HAVING SUM(m+a+b+t+d)>0`, args...)
	if err != nil {
		return "", nil, err
	}
	defer rows.Close()
	divisor := 0
	heading := "Статистика админов за "
	if average {
		divisor = days
		heading = "Средняя активность админов в сутки за "
	}
	text := themed("<b>📊 ") + heading + title + "</b>\n\n<blockquote>"
	plain, _, err := rich.ParseHTML(text + closing)
	if err != nil {
		return "", nil, err
	}
	remaining := 4096 - len(utf16.Encode([]rune(plain)))
	for rows.Next() {
		var r adminStat
		if err = rows.Scan(&r.ID, &r.Name, &r.messages, &r.added, &r.bans, &r.mutes, &r.deleted); err != nil {
			return "", nil, err
		}
		if r.ID == e.SelfID() || e.sender(r.ID).Bot {
			continue
		}
		member, err := e.rosterMember(ctx, r.ID)
		if err != nil {
			return "", nil, err
		}
		if member.active && !member.bot {
			data = append(data, r)
		}
	}
	slices.SortFunc(data, func(a, b adminStat) int {
		if diff := cmp.Compare(b.score(), a.score()); diff != 0 {
			return diff
		}
		return cmp.Compare(a.ID, b.ID)
	})
	visible := data
	if average {
		visible = nil
		for _, row := range data {
			if row.metrics(days) != "" {
				visible = append(visible, row)
			}
		}
	}
	for i, row := range visible {
		line := fmt.Sprintf("%d. %s %s\n", i+1, row.mention(), row.metrics(divisor))
		plain, _, err := rich.ParseHTML(line)
		if err != nil {
			return "", nil, err
		}
		remaining -= len(utf16.Encode([]rune(plain)))
		if remaining < 0 || (i+1 < len(visible) && remaining < 48) {
			text += fmt.Sprintf("Показано %d из %d.", i, len(visible))
			break
		}
		text += line
	}
	if len(visible) == 0 {
		text += "Здесь пусто..."
	}
	return text + closing, data, rows.Err()
}

// Different revisions keep Telegram from treating a return to a previous
// page as an identical edit in supergroups. The owner is checked separately.
func reportButtonData(owner int64, page int, revision int64) string {
	return fmt.Sprintf("reports:%d:%d:%x", owner, page, uint64(revision))
}

func (e *Engine) reports(ctx context.Context, ev *middleware.Event, page int) error {
	if !e.admin(ctx, ev.UserID) {
		if ev.QueryID != 0 {
			return e.AnswerCallback(ctx, ev.QueryID, "Нет доступа", true)
		}
		return nil
	}
	var total int
	if err := e.db.QueryRowContext(ctx, "SELECT COUNT(DISTINCT LOWER(identifier)) FROM scam_reports_queue WHERE status='unchecked'").Scan(&total); err != nil {
		return err
	}
	pages := max(1, (total+9)/10)
	page = min(max(0, page), pages-1)
	rows, err := e.db.QueryContext(ctx, `SELECT q.identifier,q.reporter_name,COALESCE(q.reporter_username,''),q.message_link,g.n FROM scam_reports_queue q JOIN
 (SELECT MAX(id) latest,COUNT(*) n FROM scam_reports_queue WHERE status='unchecked' GROUP BY LOWER(identifier) ORDER BY latest DESC LIMIT 10 OFFSET ?) g ON q.id=g.latest ORDER BY q.id DESC`, page*10)
	if err != nil {
		return err
	}
	defer rows.Close()
	kb := rich.NewKeyboard()
	for rows.Next() {
		var target, name, user, link string
		var n int
		if err = rows.Scan(&target, &name, &user, &link, &n); err != nil {
			return err
		}
		if user != "" {
			name = "@" + user
		}
		if n > 1 {
			target += fmt.Sprintf(" ×%d", n)
		}
		if strings.HasPrefix(link, "https://t.me/") {
			kb.Row(rich.NeutralURL(target+" · "+name, link, themedIcon(icons.Search).ID))
		}
	}
	if err = rows.Err(); err != nil {
		return err
	}
	if pages > 1 {
		button := func(t string, i int) rich.InlineButton {
			return rich.NeutralCallback(t, reportButtonData(ev.UserID, (i+pages)%pages, ev.QueryID), themedIcon(icons.List).ID)
		}
		kb.Row(button("‹ Назад", page-1), button(fmt.Sprintf("%d / %d", page+1, pages), page), button("Далее ›", page+1))
	}
	kb.EnforceRestraint(1)
	title := themedIcon(icons.List).HTML() + fmt.Sprintf(" Непроверенные заявки · %d", total)
	if pages > 1 {
		title += fmt.Sprintf(" · %d / %d", page+1, pages)
	}
	if total == 0 {
		title = themedIcon(icons.List).HTML() + " Нет непроверенных заявок"
		kb = nil
	}
	if ev.QueryID != 0 {
		if err = e.AnswerCallback(ctx, ev.QueryID, "", false); err != nil {
			return err
		}
		err = e.EditHTML(ctx, ev.ChatID, ev.MessageID, title, kb)
		// A second tap or the current page can legitimately leave the menu unchanged.
		if err != nil && strings.HasSuffix(err.Error(), "MESSAGE_NOT_MODIFIED") {
			return nil
		}
		return err
	}
	return e.sendEventHTML(ctx, ev, title, kb)
}

var proofURL = regexp.MustCompile("https://t[.]me/(?:c/)?[a-zA-Z0-9_]+/[0-9]+(?:/[0-9]+)?")

func proofLink(s string) string {
	if u := proofURL.FindString(s); u != "" {
		return `<a href="` + u + `">ссылка</a>`
	}
	return html.EscapeString(s)
}
func (e *Engine) scamList(ctx context.Context, ev *middleware.Event) error {
	rows, err := e.db.QueryContext(ctx, "SELECT s.id,COALESCE(u.full_name,''),s.reason,s.admin,COALESCE(a.full_name,'') FROM Scam s LEFT JOIN Users u ON u.id=s.id LEFT JOIN Users a ON a.id=s.admin ORDER BY s.id")
	if err != nil {
		return err
	}
	defer rows.Close()
	var body, short strings.Builder
	visible := 0
	count := 0
	for rows.Next() {
		var p, a person
		var reason string
		if err = rows.Scan(&p.ID, &p.Name, &reason, &a.ID, &a.Name); err != nil {
			return err
		}
		count++
		if visible <= 4096 {
			visible += len([]rune(reason)) + len([]rune(p.displayName())) + len([]rune(a.displayName())) + len([]rune("1.  -  | внес(ла) "))
			fmt.Fprintf(&short, "%d. %s - %s | внес(ла) %s\n", count, p.mention(), html.EscapeString(reason), a.mention())
		}
		fmt.Fprintf(&body, "%s (@%d) — %s | внёс %s (@%d)\n", p.Name, p.ID, reason, a.Name, a.ID)
	}
	if err = rows.Err(); err != nil {
		return err
	}
	if count == 0 {
		short.WriteString("Здесь пусто...")
	}
	text := message("addions.scam_list_title", "scamlist", strings.TrimSpace(short.String()))
	if visible <= 4096 && fitsMessage(text) {
		return e.sendEventHTML(ctx, ev, text, nil)
	}
	return e.document(ctx, ev, "scamlist.txt", "Скам-база", body.String())
}
func (e *Engine) adminList(ctx context.Context) (string, error) {
	query := "SELECT a.user_id,u.full_name,a.score FROM ScamAdmins a JOIN Users u ON u.id=a.user_id ORDER BY a.score DESC,a.user_id"
	n := 0
	rows, err := e.db.QueryContext(ctx, query)
	if err != nil {
		return "", err
	}
	defer rows.Close()
	text := ""
	for rows.Next() {
		var p person
		var value string
		if err = rows.Scan(&p.ID, &p.Name, &value); err != nil {
			return "", err
		}
		n++
		line := fmt.Sprintf("%d. %s - внес(ла) %s\n", n, p.mention(), html.EscapeString(value))
		if len([]rune(text+line)) > 3900 {
			continue
		}
		text += line
	}
	if n == 0 {
		text = "Здесь пусто..."
	}
	return message("addions.admin_list_title", "adminlist", strings.TrimSpace(text)), rows.Err()
}
