package bot

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"html"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/go-sql-driver/mysql"
	"github.com/i-execute/GTG/tl"
	"syndicate/gtg/internal/middleware"
)

var changePattern = regexp.MustCompile(`(?i)^([+-])(админ|синди партнер|стафф текст|стафф аватар|(?:скам|скм)(?: (?:искл|список|сотрудник|сотруд|подозрительный|подозрительная|подозр))?)(?:[ \t]+(@[a-zA-Z0-9_]{4,32}|[0-9]{4,19}|tg://openmessage\?user_id=[0-9]{4,19}|https?://t\.me/[a-zA-Z0-9_]{4,32}))?[ \t]*$`)

type change struct {
	kind, token, reason, proof     string
	reserve                        string
	add, batch, updated, automatic bool
}

func parseChange(text string) (change, bool) {
	line, reason, _ := strings.Cut(strings.TrimSpace(text), "\n")
	m := changePattern.FindStringSubmatch(strings.TrimSpace(line))
	if m == nil {
		return change{}, false
	}
	k := strings.Replace(strings.ToLower(m[2]), "скм", "скам", 1)
	if (k == "скам список" && m[3] != "") || (m[1] == "-" && strings.TrimSpace(reason) != "") {
		return change{}, false
	}
	switch k {
	case "скам сотруд":
		k = "скам сотрудник"
	case "скам подозрительный", "скам подозрительная":
		k = "скам подозр"
	}
	return change{kind: k, token: m[3], reason: strings.TrimSpace(reason), proof: "Нету", reserve: "Нету", add: m[1] == "+"}, true
}
func (c change) ownerOnly() bool {
	return c.kind == "админ" || strings.HasPrefix(c.kind, "стафф ")
}
func replyID(ev *middleware.Event) int32 {
	r, _ := ev.Raw.Fields["reply_to"].(tl.Dynamic)
	if topic, _ := r.Fields["forum_topic"].(bool); topic && r.Fields["reply_to_top_id"] == nil {
		return 0
	}
	id, _ := asInt32(r.Fields["reply_to_msg_id"])
	return id
}
func telegramChat(ev *middleware.Event) int64 {
	peer, _ := ev.Raw.Fields["peer_id"].(tl.Dynamic)
	if peer.Name == "" {
		peer, _ = ev.Raw.Fields["peer"].(tl.Dynamic)
	}
	if peer.Name == "peerChannel" {
		return -1000000000000 - ev.ChatID
	}
	if peer.Name == "peerChat" || ev.Raw.Name == "updateShortChatMessage" {
		return -ev.ChatID
	}
	return ev.ChatID
}
func (e *Engine) reply(ctx context.Context, ev *middleware.Event) (tl.Dynamic, error) {
	id := replyID(ev)
	if id == 0 {
		return tl.Dynamic{}, sql.ErrNoRows
	}
	if m, ok := e.media.get(telegramChat(ev), id); ok {
		return m, nil
	}
	method := "messages.getMessages"
	args := map[string]any{"id": []any{tl.Dynamic{Name: "inputMessageID", Fields: map[string]any{"id": id}}}}
	if telegramChat(ev) < -1000000000000 {
		method = "channels.getMessages"
		peer, ok := e.entities.PeerByID(ev.ChatID)
		if !ok {
			return tl.Dynamic{}, sql.ErrNoRows
		}
		args["channel"] = tl.Dynamic{Name: "inputChannel", Fields: map[string]any{"channel_id": ev.ChatID, "access_hash": peer.Fields["access_hash"]}}
	}
	value, err := e.managed.Call(ctx, tl.Dynamic{Name: method, Fields: args})
	if err != nil {
		return tl.Dynamic{}, err
	}
	items, _ := value.Fields["messages"].([]any)
	if len(items) == 0 {
		return tl.Dynamic{}, sql.ErrNoRows
	}
	msg, _ := items[0].(tl.Dynamic)
	if peerID(msg.Fields["peer_id"]) != ev.ChatID {
		return tl.Dynamic{}, sql.ErrNoRows
	}
	return msg, nil
}
func (e *Engine) replyUser(ctx context.Context, ev *middleware.Event) (int64, error) {
	msg, err := e.reply(ctx, ev)
	if err != nil {
		return 0, err
	}
	peer, _ := msg.Fields["from_id"].(tl.Dynamic)
	id, _ := asInt64(peer.Fields["user_id"])
	if id == 0 && telegramChat(ev) == ev.UserID && msg.Fields["out"] != true {
		id = ev.UserID
	}
	if id <= 0 {
		return 0, sql.ErrNoRows
	}
	return id, nil
}

var errReserve = errors.New("reserve failed")
var errProtected = errors.New("protected target")
var errUnchanged = errors.New("no changes")

func (e *Engine) apply(ctx context.Context, ev *middleware.Event, c *change, p person) error {
	c.updated = false
	if c.add && (c.kind == "скам" || c.kind == "скам сотрудник" || c.kind == "скам подозр") {
		member, err := e.member(ctx, p.ID)
		if err != nil {
			return err
		}
		if member {
			return errProtected
		}
	}
	tx, err := e.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	if !e.cfg.IsAdmin(ev.UserID) {
		if c.ownerOnly() {
			return errProtected
		}
		var actor int64
		if err = tx.QueryRowContext(ctx, "SELECT user_id FROM ScamAdmins WHERE user_id=? FOR SHARE", ev.UserID).Scan(&actor); err != nil {
			return err
		}
	}
	name := p.Name
	if name == "" {
		name = strconv.FormatInt(p.ID, 10)
	}
	if _, err = tx.ExecContext(ctx, "INSERT INTO Users(id,full_name,username) VALUES(?,?,NULLIF(?,'')) ON DUPLICATE KEY UPDATE id=id", p.ID, name, p.Username); err != nil {
		return err
	}
	if c.add && (c.kind == "скам" || c.kind == "скам сотрудник" || c.kind == "скам подозр") {
		var protected bool
		err = tx.QueryRowContext(ctx, `SELECT EXISTS(SELECT 1 FROM partnerships_table WHERE user_id=?) OR (? AND (EXISTS(SELECT 1 FROM exclusion_table WHERE user_id=?) OR EXISTS(SELECT 1 FROM scam_partnership_table WHERE user_id=?)))`, p.ID, c.kind == "скам", p.ID, p.ID).Scan(&protected)
		if err != nil {
			return err
		}
		if protected {
			return errProtected
		}
	}
	tables := map[string]string{"скам": "Scam", "админ": "ScamAdmins", "скам искл": "exclusion_table", "синди партнер": "partnerships_table", "скам сотрудник": "scam_partnership_table", "скам подозр": "suspicious_users_table"}
	table, known := tables[c.kind]
	key := "user_id"
	if c.kind == "скам" {
		key = "id"
	}
	var result sql.Result
	switch {
	case c.kind == "стафф текст" || c.kind == "стафф аватар":
		field := "custom_text"
		if c.kind == "стафф аватар" {
			field = "photo_file_id"
		}
		if c.add {
			result, err = tx.ExecContext(ctx, "INSERT INTO admin_staffs(user_id,"+field+") VALUES(?,?) ON DUPLICATE KEY UPDATE "+field+"=?", p.ID, c.reason, c.reason)
		} else {
			result, err = tx.ExecContext(ctx, "UPDATE admin_staffs SET "+field+"=NULL WHERE user_id=?", p.ID)
		}
	case !known:
		return errors.New("unknown action")
	case !c.add:
		result, err = tx.ExecContext(ctx, "DELETE FROM "+table+" WHERE "+key+"=?", p.ID)
	case c.kind == "скам":
		result, err = tx.ExecContext(ctx, "INSERT INTO Scam(id,reason,admin,proofs,profs_reserve) VALUES(?,?,?,?,?)", p.ID, c.reason, ev.UserID, c.proof, c.reserve)
	case c.kind == "скам подозр" || c.kind == "скам сотрудник":
		result, err = tx.ExecContext(ctx, "INSERT INTO "+table+"(user_id,reason,admin,proofs) VALUES(?,?,?,?) ON DUPLICATE KEY UPDATE reason=?,admin=?,proofs=?", p.ID, c.reason, ev.UserID, c.proof, c.reason, ev.UserID, c.proof)
	default:
		result, err = tx.ExecContext(ctx, "INSERT INTO "+table+"(user_id) VALUES(?)", p.ID)
	}
	var dup *mysql.MySQLError
	if errors.As(err, &dup) && dup.Number == 1062 {
		return errUnchanged
	}
	if err != nil {
		return err
	}
	n, err := result.RowsAffected()
	if err != nil {
		return err
	}
	// Reapplying the same text after a demotion must record the new assignment.
	if n == 0 && c.kind != "админ" && !(c.kind == "стафф текст" && c.add) {
		return errUnchanged
	}
	action := "remove_"
	delta := -1
	if c.add {
		action = "add_"
		delta = 1
	}
	action += map[string]string{"скам": "scam", "админ": "scamdb_admin", "скам искл": "exclusion_user", "синди партнер": "syndi_partner", "скам сотрудник": "scam_partnership", "скам подозр": "suspicious_user", "стафф текст": "staff_text", "стафф аватар": "staff_avatar"}[c.kind]
	if c.automatic {
		action = "auto_scam"
	} else if c.batch {
		action += "_list"
	}
	if (c.kind == "скам подозр" || c.kind == "скам сотрудник") && n == 2 {
		c.updated = true
		action = "update_" + strings.TrimPrefix(action, "add_")
	}
	if c.kind == "скам" {
		if _, err = tx.ExecContext(ctx, "UPDATE ScamAdmins SET score=GREATEST(0, score+?) WHERE user_id=?", delta, ev.UserID); err != nil {
			return err
		}
		if c.add {
			if !c.batch && e.probe == 0 && (replyID(ev) != 0 || ev.Raw.Fields["media"] != nil) {
				c.reserve, err = e.reserve(ctx, ev, p.ID)
				if err != nil {
					return errReserve
				}
				if _, err = tx.ExecContext(ctx, "UPDATE Scam SET profs_reserve=? WHERE id=?", c.reserve, p.ID); err != nil {
					return err
				}
			}
			if _, err = tx.ExecContext(ctx, "INSERT INTO AdminStats(user_id,add_scammers_count) VALUES(?,1) ON DUPLICATE KEY UPDATE add_scammers_count=add_scammers_count+1", ev.UserID); err != nil {
				return err
			}
			if _, err = tx.ExecContext(ctx, "INSERT INTO AdminStatsHistory(stat_date,user_id,add_scammers_count) VALUES(?,?,1) ON DUPLICATE KEY UPDATE add_scammers_count=add_scammers_count+1", time.Now().In(moscow).Format(time.DateOnly), ev.UserID); err != nil {
				return err
			}
		}
	}
	if c.add && (c.kind == "скам" || c.kind == "скам подозр" || c.kind == "скам сотрудник") {
		if _, err = tx.ExecContext(ctx, "UPDATE scam_reports_queue SET status='checked' WHERE status='unchecked' AND (reported_id=? OR identifier=? OR identifier=?)", p.ID, strconv.FormatInt(p.ID, 10), "@"+p.Username); err != nil {
			return err
		}
	}
	_, err = tx.ExecContext(ctx, "INSERT INTO ScamAdminActionLogs(admin_id,action,target_id,target_name,details,command_text) VALUES(?,?,?,?,?,?)", ev.UserID, action, p.ID, name, c.reason, ev.Text)
	if err != nil {
		return err
	}
	if e.probe != 0 {
		return tx.Rollback()
	}
	if err = tx.Commit(); err == nil && c.kind == "админ" {
		e.invalidateMembers()
		_, _ = e.member(ctx, p.ID)
	}
	return err
}

var listItem = regexp.MustCompile(`(?i)^(?:@[0-9]{4,19}|[0-9]{5,19}|tg://openmessage\?user_id=[0-9]{6,14}|https?://t\.me/[0-9]{4,19})$`)

func listIDs(body string) []string {
	seen := map[string]bool{}
	var ids []string
	for _, word := range strings.Fields(body) {
		word = strings.ToLower(strings.Trim(word, ",;()[]"))
		if !listItem.MatchString(word) {
			continue
		}
		id, err := strconv.ParseInt(identifier(word), 10, 64)
		if err != nil || id <= 0 {
			continue
		}
		token := strconv.FormatInt(id, 10)
		if !seen[token] {
			seen[token] = true
			ids = append(ids, token)
		}
	}
	return ids
}

func (c change) resultKey(unchanged bool) string {
	keys := map[string][4]string{
		"скам":           {"addions.add_scam_added", "addions.add_scam_exists", "addions.user_removed", "addions.user_not_in_scam"},
		"админ":          {"addions.admin_added", "addions.admin_added", "addions.admin_removed", "addions.admin_removed"},
		"скам искл":      {"addions.exclusion_user_added", "addions.exclusion_user_exists", "addions.exclusion_user_deleted", "addions.exclusion_user_not_exists"},
		"синди партнер":  {"partnerships.syndi_partner_added", "partnerships.syndi_partner_exists", "partnerships.syndi_partner_removed", "partnerships.syndi_partner_not_found"},
		"скам сотрудник": {"partnerships.scam_partnership_added", "partnerships.scam_partnership_updated", "partnerships.scam_partnership_removed", "partnerships.scam_partnership_not_found"},
		"скам подозр":    {"partnerships.suspicious_user_added", "partnerships.suspicious_user_updated", "partnerships.suspicious_user_removed", "partnerships.suspicious_user_not_found"},
		"стафф текст":    {"admin_staffs.text_saved", "admin_staffs.text_saved", "admin_staffs.text_removed", "admin_staffs.text_not_set"},
		"стафф аватар":   {"admin_staffs.avatar_saved", "admin_staffs.avatar_saved", "admin_staffs.avatar_removed", "admin_staffs.avatar_not_set"},
	}
	i := 0
	if !c.add {
		i = 2
	}
	if unchanged || c.updated {
		i++
	}
	return keys[c.kind][i]
}

func (e *Engine) change(ctx context.Context, ev *middleware.Event, c change) error {
	if c.ownerOnly() && !e.cfg.IsAdmin(ev.UserID) || !e.admin(ctx, ev.UserID) {
		return nil
	}
	say := func(text string) error { return e.sendEventHTML(ctx, ev, text, nil) }
	if e.probe != 0 {
		return say("Тестовый режим. Изменения отключены.")
	}
	if c.add && c.reason == "" && c.kind == "скам подозр" {
		c.reason = "Подозрительная активность"
	}
	if c.add && c.reason == "" && c.kind == "стафф текст" {
		return say(message("admin_staffs.text_need_body"))
	}
	if c.add && c.reason == "" && (c.kind == "скам" || c.kind == "скам сотрудник" || c.kind == "скам список") {
		return say("Укажите текст с новой строки.")
	}
	tokens := []string{c.token}
	if replyID(ev) != 0 && telegramChat(ev) < -1000000000000 {
		c.proof = fmt.Sprintf("https://t.me/c/%d/%d", ev.ChatID, replyID(ev))
	}
	if c.kind == "скам" || c.kind == "скам подозр" || c.kind == "скам сотрудник" {
		if link := proofURL.FindString(c.reason); link != "" {
			c.proof = link
			c.reason = strings.TrimSpace(strings.Replace(c.reason, link, "", 1))
		}
	}
	if c.kind == "скам список" {
		reply, err := e.reply(ctx, ev)
		if err != nil {
			return say(message("addions.need_reply_list"))
		}
		body, _ := reply.Fields["message"].(string)
		tokens = listIDs(body)
		if len(tokens) == 0 {
			return say(message("addions.ids_not_found"))
		}
		c.batch = true
		c.kind = "скам"
	} else if c.token == "" {
		id, err := e.replyUser(ctx, ev)
		if err != nil {
			if !strings.HasPrefix(c.kind, "стафф ") {
				return say("Укажите юзернейм, ID или ответьте на сообщение.")
			}
			id = ev.UserID
		}
		tokens[0] = strconv.FormatInt(id, 10)
	}
	if c.add && c.kind == "стафф аватар" {
		file, err := e.avatar(ctx, ev)
		if err != nil {
			return err
		}
		c.reason = file
		if c.reason == "" {
			return say(message("admin_staffs.avatar_need_photo"))
		}
	}
	if c.add && c.kind == "стафф текст" {
		c.reason = staffText(ev)
	}
	admin := e.sender(ev.UserID)
	admin.ID = ev.UserID
	changed := 0
	var mentions strings.Builder
	suffix := ""
	for _, token := range tokens {
		p, err := e.resolveRecipient(ctx, token)
		if errors.Is(err, sql.ErrNoRows) {
			if c.batch {
				continue
			}
			return say(message("addions.username_not_found", "link", html.EscapeString(identifier(token))))
		}
		if err != nil {
			return err
		}
		err = e.apply(ctx, ev, &c, p)
		if errors.Is(err, errReserve) {
			return say("Не удалось сохранить доказательства. Запись не добавлена.")
		}
		if errors.Is(err, errProtected) {
			if c.batch {
				continue
			}
			member, checkErr := e.member(ctx, p.ID)
			if checkErr != nil {
				return checkErr
			}
			if member {
				return say(message("addions.protected_chat_member", "mention", p.mention()))
			}
			text, _, checkErr := e.check(ctx, p)
			if checkErr != nil {
				return checkErr
			}
			return say(text)
		}
		unchanged := errors.Is(err, errUnchanged)
		if err != nil && !unchanged {
			return err
		}
		if !unchanged {
			changed++
			if err = e.notify(ctx, ev, c, p); err != nil {
				e.log.Warn("notification failed after commit")
			}
		}
		if !c.batch {
			if unchanged && c.add && c.kind == "скам" {
				if err = e.db.QueryRowContext(ctx, "SELECT COALESCE(reason,''),COALESCE(proofs,'') FROM Scam WHERE id=?", p.ID).Scan(&c.reason, &c.proof); err != nil {
					return err
				}
			}
			return say(message(c.resultKey(unchanged), "mention", p.mention(), "target_mention", p.mention(), "target_id", strconv.FormatInt(p.ID, 10), "reason", html.EscapeString(c.reason), "proofs", proofLink(c.proof), "admin_mention", admin.mention()))
		}
		if unchanged && !c.add {
			continue
		}
		if mentions.Len() < 3000 {
			mentions.WriteString(p.mention() + "\n")
		} else {
			suffix = messages["addions.list_too_long_suffix"]
			if !c.add {
				suffix = "Показаны не все удалённые пользователи."
			}
		}
	}
	key := "addions.remove_scam_list_removed"
	if c.add {
		key = "addions.add_scam_list_added"
	}
	return say(message(key, "mentions", mentions.String(), "suffix", suffix, "approved", strconv.Itoa(changed), "denied", strconv.Itoa(len(tokens)-changed), "reason", html.EscapeString(c.reason), "proofs", proofLink(c.proof), "admin_mention", admin.mention()))
}
