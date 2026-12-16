package bot

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"html"
	"os"
	"strconv"
	"strings"
	"time"
	"unicode/utf16"

	"syndicate/gtg/internal/middleware"
	"syndicate/gtg/internal/rich"
)

func (e *Engine) donateEvent(ctx context.Context, ev *middleware.Event) (bool, error) {
	id := ev.UserID
	private := telegramChat(ev) == id
	cmd := command(ev.Text, e.BotUsername())
	if private && e.probe == 0 && (cmd == "start" || strings.HasPrefix(cmd, "start ")) {
		if err := e.stopEditing(ctx, id); err != nil {
			return true, err
		}
	}
	if cmd == "donate" || cmd == "start donate" {
		if !private {
			p := e.sender(id)
			p.ID = id
			kb := rich.NewKeyboard().Row(rich.RecommendedURL("Посмотреть набор Мику", "https://t.me/"+e.BotUsername()+"?start=donate", icons.Gift.ID))
			return true, e.sendEventHTML(ctx, ev, icons.Gift.HTML()+" "+p.mention()+", как будет выглядеть твой <b>«чек»</b> со своим фото, подписью и эмодзи? Мику покажет в личке ♡", kb)
		}
		if e.probe != 0 {
			return true, e.SendHTML(ctx, id, "В тестовом режиме оплата отключена.", nil)
		}
		return true, e.donateMenu(ctx, id, false)
	}
	if !private || e.probe != 0 {
		return false, nil
	}
	if cmd == "paysupport" {
		return true, e.SendHTML(ctx, id, fmt.Sprintf("💌 <b>Помощь с оплатой</b>\nПришлите номер операции из квитанции Stars в <a href=\"tg://user?id=%d\">поддержку</a>. Не отправляйте коды входа.", configuredSupport()), nil)
	}
	if strings.HasPrefix(ev.Text, "/") && cmd != "cancel" {
		return false, nil
	}
	return e.emojiInput(ctx, ev)
}

func configuredSupport() int64 {
	first, _, _ := strings.Cut(os.Getenv("BOT_ADMIN_IDS"), ",")
	id, _ := strconv.ParseInt(strings.TrimSpace(first), 10, 64)
	return id
}

func emojiOffer(paid bool, amount string) (string, [][]map[string]string) {
	const details = "\n\n<blockquote>Эмодзи видны всем в стандартной карточке без отметок. Статус и предупреждения не меняются.</blockquote>"
	if paid {
		return "★★★★★  <b>Набор Мику открыт</b>\n\nСобери новую комбинацию из 1–3 премиум-эмодзи. Менять их можно бесплатно в любое время." + details, nil
	}
	caption := "★★★★★  <b>Набор Мику · Оформление «чек»</b>\n\n<i>«Я выбрала 💗 🌸 ✨. А ты?»</i>\n\nБесплатно примерь три стиля или собери свой из 1–3 премиум-эмодзи. Покупка эмодзи открывает все три стиля навсегда." + details
	stars := fmt.Sprintf("%d ⭐", emojiStars)
	rows := [][]map[string]string{{{"text": "Эмодзи · " + stars, "callback_data": "emoji:buy", "style": "primary"}}}
	if amount != "" {
		label := "Эмодзи · Crypto Bot · $" + amount
		// Reference rate in thousandths of a dollar. Round once, after the discount.
		const millsPerStar = 15
		mills := emojiStars * millsPerStar
		cents := (mills*75 + 500) / 1000
		if amount == fmt.Sprintf("%d.%02d", cents/100, cents%100) {
			caption += fmt.Sprintf("\n\n<b>✦ На 25%% дешевле в Crypto Bot</b>\n%s ≈ $%d.%02d  →  <b>$%s</b>\n<i>Для сравнения берём $0,015 за звезду.</i>", stars, (mills+5)/1000, ((mills+5)/10)%100, amount)
			label += " · −25%"
		}
		rows = append(rows, []map[string]string{{"text": label, "callback_data": "emoji:crypto", "style": "success"}})
	}
	return caption, rows
}

func (e *Engine) donateMenu(ctx context.Context, id int64, unlock bool) error {
	if err := e.stopEditing(ctx, id); err != nil {
		return err
	}
	var paid bool
	var version sql.NullInt64
	var draft []byte
	err := e.db.QueryRowContext(ctx, `SELECT EXISTS(SELECT 1 FROM EmojiPayments WHERE user_id=? AND refunded=0 AND product='emoji'),d.version,d.items
 FROM (SELECT ? AS user_id) u LEFT JOIN EmojiDrafts d ON d.user_id=u.user_id`, id, id).Scan(&paid, &version, &draft)
	if err != nil {
		return err
	}
	caption, rows := emojiOffer(paid, cryptoPrice())
	buttons := styleButtons()
	var items []rich.CustomEmoji
	if paid && version.Valid && json.Unmarshal(draft, &items) == nil && len(items) > 0 {
		slots := checkSlots(items)
		caption += "\n\n<b>Последняя примерка</b>  " + strings.Join(slots[:], " ")
		buttons = append(buttons, applyButton(version.Int64))
	}
	caption = "💚 <b>Твой «чек» · Ателье Мику</b>\nФото в рамке и подпись вместо слова «пользователь» продаются отдельно по 299 ⭐.\n\n" + caption
	rows = append(append([][]map[string]string{cardTabs}, buttons...), rows...)
	file := "donate.mp4"
	if unlock && paid {
		file = "miku-unlock.mp4"
	}
	markup := map[string][][]map[string]string{"inline_keyboard": rows}
	raw, _ := json.Marshal(markup)
	const hearts = "5159385139981059251"
	f, err := os.Open(rootFile("media/" + file))
	if err == nil {
		defer f.Close()
		err = e.upload(ctx, "sendAnimation", "animation", file, map[string]string{"chat_id": strconv.FormatInt(id, 10), "caption": caption, "parse_mode": "HTML", "reply_markup": string(raw), "message_effect_id": hearts}, f, nil)
		if !errors.Is(err, badRequest) {
			return err
		}
	}
	fields := map[string]any{"chat_id": id, "text": caption, "parse_mode": "HTML", "reply_markup": markup, "message_effect_id": hearts}
	err = e.api(ctx, "sendMessage", fields, nil)
	if errors.Is(err, badRequest) {
		delete(fields, "message_effect_id")
		return e.api(ctx, "sendMessage", fields, nil)
	}
	return err
}

func (e *Engine) emojiCallback(ctx context.Context, ev *middleware.Event) error {
	id := ev.UserID
	if telegramChat(ev) != id || e.probe != 0 {
		return e.AnswerCallback(ctx, ev.QueryID, "Откройте /donate в личке", true)
	}
	if key, ok := strings.CutPrefix(ev.Data, "emoji:verify:"); ok {
		p := emoji
		if kind, rest, found := strings.Cut(key, ":"); found {
			p = product(kind)
			key = rest
			if titles[p] == "" {
				return nil
			}
		}
		invoiceID, err := strconv.ParseInt(key, 10, 64)
		if err != nil || invoiceID <= 0 {
			return e.AnswerCallback(ctx, ev.QueryID, "Некорректный счёт", false)
		}
		check, cancel := context.WithTimeout(ctx, 6*time.Second)
		defer cancel()
		notice, unlock := e.verifyCrypto(check, id, invoiceID, p)
		err = e.AnswerCallback(ctx, ev.QueryID, notice, false)
		if unlock {
			return e.unlocked(ctx, id, p)
		}
		return err
	}
	if err := e.AnswerCallback(ctx, ev.QueryID, "", false); err != nil {
		return err
	}
	if key, ok := strings.CutPrefix(ev.Data, "emoji:style:"); ok {
		i, err := strconv.Atoi(key)
		if err != nil || i < 0 || i >= len(styles) {
			return nil
		}
		return e.previewEmoji(ctx, id, ev.MessageID, styles[i].name, styles[i].items)
	}
	if key, ok := strings.CutPrefix(ev.Data, "emoji:apply:"); ok {
		version, err := strconv.ParseInt(key, 10, 64)
		if err != nil {
			return nil
		}
		return e.applyDraft(ctx, id, version)
	}
	if key, ok := strings.CutPrefix(ev.Data, "emoji:card:"); ok {
		return e.cardAction(ctx, id, ev.MessageID, key)
	}
	switch ev.Data {

	case "emoji:crypto":
		return e.cryptoInvoice(ctx, id, emoji)
	case "emoji:buy":
		return e.sendStarsInvoice(ctx, id, emoji)
	case "emoji:edit", "emoji:try":
		return e.beginFitting(ctx, id, ev.MessageID)
	case "emoji:cancel":
		return e.cancelEmoji(ctx, id)
	}
	return nil
}

func (e *Engine) startEmojiSetup(ctx context.Context, id int64) error {
	return e.beginFitting(ctx, id, 0)
}

func (e *Engine) beginFitting(ctx context.Context, id int64, msg int32) error {
	heading := "🌸 <b>Примерка</b> · карточка пока не изменится"
	_, err := e.db.ExecContext(ctx, `INSERT INTO EmojiProfiles(user_id,editing_until) VALUES(?,NOW()+INTERVAL 15 MINUTE)
 ON DUPLICATE KEY UPDATE product='emoji',editing_until=NOW()+INTERVAL 15 MINUTE`, id)
	if err != nil {
		return err
	}
	if e.store != nil {
		if err = e.store.Set(ctx, fmt.Sprintf("emoji:input:%d", id), []byte(strconv.Itoa(int(msg))), 15*time.Minute); err != nil {
			return err
		}
	}
	return e.fitMessage(ctx, id, msg, heading+"\nОтправь 1–3 премиум-эмодзи одним сообщением без текста в течение 15 минут.\n\n① Перед именем Мику\n② В конце сообщения о проверке\n③ Перед советом о гарантах\n\nОстальные позиции останутся стандартными.", [][]map[string]string{{{"text": "Отмена", "callback_data": "emoji:cancel"}}})
}

func (e *Engine) cancelEmoji(ctx context.Context, id int64) error {
	err := e.stopEditing(ctx, id)
	if err != nil {
		return err
	}
	return e.SendHTML(ctx, id, "Настройка отменена. Карточка осталась прежней.", nil)
}

func readEmojis(ev *middleware.Event) []rich.CustomEmoji {
	units := utf16.Encode([]rune(ev.Text))
	var out []rich.CustomEmoji
	last := 0
	for _, ent := range objects(ev.Raw.Fields["entities"]) {
		if ent.Name != "messageEntityCustomEmoji" {
			continue
		}
		id, _ := asInt64(ent.Fields["document_id"])
		off, ok := asInt32(ent.Fields["offset"])
		size, _ := asInt32(ent.Fields["length"])
		a, b := int(off), int(off)+int(size)
		if !ok || id <= 0 || len(out) == 3 || a < last || size <= 0 || b > len(units) || strings.TrimSpace(string(utf16.Decode(units[last:a]))) != "" {
			return nil
		}
		fallback := string(utf16.Decode(units[a:b]))
		if strings.ContainsRune(fallback, '�') || strings.TrimSpace(fallback) == "" {
			return nil
		}
		out = append(out, rich.CustomEmoji{ID: id, Fallback: fallback})
		last = b
	}
	if strings.TrimSpace(string(utf16.Decode(units[last:]))) != "" {
		return nil
	}
	return out
}

func (e *Engine) emojiInput(ctx context.Context, ev *middleware.Event) (bool, error) {
	id := ev.UserID
	var mode product
	err := e.db.QueryRowContext(ctx, "SELECT product FROM EmojiProfiles WHERE user_id=? AND editing_until>NOW()", id).Scan(&mode)
	if err == sql.ErrNoRows {
		return false, nil
	}
	if err != nil {
		return true, err
	}
	if command(ev.Text, e.BotUsername()) == "cancel" {
		return true, e.cancelEmoji(ctx, id)
	}
	if mode != emoji {
		return true, e.cardInput(ctx, ev, mode)
	}
	items := readEmojis(ev)
	if len(items) == 0 {
		return true, e.SendHTML(ctx, id, "Пришли 1–3 премиум-эмодзи одним сообщением без текста. Обычные эмодзи не подходят. Отмена — /cancel", nil)
	}
	var msg int64
	if e.store != nil {
		raw, _, _ := e.store.Get(ctx, fmt.Sprintf("emoji:input:%d", id))
		msg, _ = strconv.ParseInt(string(raw), 10, 32)
	}
	return true, e.previewEmoji(ctx, id, int32(msg), "Свой стиль", items)
}

func (e *Engine) personalCheck(ctx context.Context, id int64, name string) string {
	if id <= 0 || e.probe != 0 {
		return cleanCheck(name, nil, "")
	}
	var raw []byte
	var nickname string
	err := e.db.QueryRowContext(ctx, `SELECT IF(a.emotes,selection,NULL),IF(a.words,COALESCE(nickname,''),'')
 FROM EmojiProfiles JOIN (SELECT MAX(product='emoji') emotes,MAX(product='label') words FROM EmojiPayments WHERE user_id=? AND refunded=0) a ON TRUE WHERE user_id=?`, id, id).Scan(&raw, &nickname)
	if err != nil {
		if err != sql.ErrNoRows && e.log != nil {
			e.log.Warn("emoji profile unavailable", "error", err)
		}
		return cleanCheck(name, nil, "")
	}
	var items []rich.CustomEmoji
	if json.Unmarshal(raw, &items) != nil {
		items = nil
	}
	return cleanCheck(name, items, nickname)
}
func checkSlots(items []rich.CustomEmoji) [3]string {
	slots := [3]string{themed(`<tg-emoji emoji-id="6136304347996229631">💙</tg-emoji>`), "", themed(`<tg-emoji emoji-id="5348558911563655592">🩵</tg-emoji>`)}
	for i, item := range items {
		if i >= len(slots) || item.ID <= 0 {
			break
		}
		item.Fallback = html.EscapeString(item.Fallback)
		slots[i] = item.HTML()
	}
	if slots[1] != "" {
		slots[1] = " " + slots[1]
	}
	return slots
}
func cleanCheck(name string, items []rich.CustomEmoji, nickname string) string {
	who, note := "пользователь", ""
	if nickname != "" {
		who = "<i>(" + html.EscapeString(nickname) + ")</i>"
		note = "\n<i>Подпись выбрана пользователем</i>"
	}
	slots := checkSlots(items)
	return message("addions.scam_check_is_not_scam", "label", who, "note", note, "mention", name, "intro", slots[0], "outro", slots[1], "advice", slots[2])
}
