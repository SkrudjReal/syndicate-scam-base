package bot

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strconv"
	"syndicate/gtg/internal/rich"
)

// The preview is never read by public checks. Each button identifies one draft.
const emojiDrafts = `CREATE TABLE IF NOT EXISTS EmojiDrafts (
 user_id BIGINT PRIMARY KEY, version BIGINT NOT NULL, items JSON NOT NULL
)`

var styles = []struct {
	name  string
	items []rich.CustomEmoji
}{
	{"Сакура", []rich.CustomEmoji{{ID: 5303310030940952439, Fallback: "💖"}, {ID: 5328258508120937318, Fallback: "🌸"}, {ID: 5231101979903675433, Fallback: "✨"}}},
	{"Лунный сад", []rich.CustomEmoji{{ID: 5769143090103193926, Fallback: "🌙"}, {ID: 5269576696373203000, Fallback: "🦋"}, star}},
	{"Первый снег", []rich.CustomEmoji{snow, snowman, bow}},
}

func styleButtons() [][]map[string]string {
	row := []map[string]string{}
	for i, s := range styles {
		row = append(row, map[string]string{"text": s.name, "callback_data": "emoji:style:" + strconv.Itoa(i), "icon_custom_emoji_id": strconv.FormatInt(s.items[0].ID, 10)})
	}
	return [][]map[string]string{row, {{"text": "Примерить свои эмодзи", "callback_data": "emoji:try"}}}
}

func applyButton(version int64) []map[string]string {
	return []map[string]string{{"text": "Применить примерку", "callback_data": fmt.Sprintf("emoji:apply:%d", version), "style": "success"}}
}

func (e *Engine) previewEmoji(ctx context.Context, id int64, msg int32, name string, items []rich.CustomEmoji) error {
	paid, err := e.hasEmojiPass(ctx, id)
	if err != nil {
		return err
	}
	raw, err := json.Marshal(items)
	if err != nil {
		return err
	}
	version := randomInt64()
	_, err = e.db.ExecContext(ctx, `INSERT INTO EmojiDrafts(user_id,version,items) VALUES(?,?,?)
 ON DUPLICATE KEY UPDATE version=?,items=?`, id, version, string(raw), version, string(raw))
	if err != nil {
		return err
	}
	if _, err = e.db.ExecContext(ctx, "UPDATE EmojiProfiles SET editing_until=NULL WHERE user_id=?", id); err != nil {
		return err
	}
	p := e.sender(id)
	p.ID = id
	slots := checkSlots(items)
	caption := fmt.Sprintf("★★★★★  <b>%s · Примерка</b>\n\n%s <b>Мику Хатсуне</b> — вот как будет выглядеть оформление для %s.%s\n\n<blockquote>%s Здесь появится совет о гарантах.</blockquote>", name, slots[0], p.mention(), slots[1], slots[2])
	rows := styleButtons()
	if paid {
		rows = append(rows, applyButton(version))
	} else {
		caption += "\n\nПокупка откроет все три стиля и свои эмодзи навсегда. После оплаты можно применить последнюю примерку."
		_, prices := emojiOffer(false, cryptoPrice())
		rows = append(rows, prices...)
	}
	return e.fitMessage(ctx, id, msg, caption, rows)
}

func (e *Engine) fitMessage(ctx context.Context, id int64, msg int32, text string, rows [][]map[string]string) error {
	fields := map[string]any{"chat_id": id, "parse_mode": "HTML", "reply_markup": map[string]any{"inline_keyboard": rows}}
	if msg == 0 {
		fields["text"] = text
		return e.api(ctx, "sendMessage", fields, nil)
	}
	fields["message_id"] = msg
	fields["caption"] = text
	err := e.api(ctx, "editMessageCaption", fields, nil)
	if !errors.Is(err, badRequest) {
		return err
	}
	// Older previews and the animation fallback are plain text.
	delete(fields, "caption")
	fields["text"] = text
	return e.api(ctx, "editMessageText", fields, nil)
}

func (e *Engine) applyDraft(ctx context.Context, id, version int64) error {
	res, err := e.db.ExecContext(ctx, `INSERT INTO EmojiProfiles(user_id,selection)
 SELECT user_id,items FROM EmojiDrafts WHERE user_id=? AND version=?
 AND EXISTS(SELECT 1 FROM EmojiPayments WHERE user_id=? AND refunded=0 AND product='emoji')
 ON DUPLICATE KEY UPDATE selection=items,editing_until=NULL`, id, version, id)
	if err != nil {
		return err
	}
	n, err := res.RowsAffected()
	if err != nil {
		return err
	}
	text := "💗 <b>Стиль применён</b> · сменить его можно в /donate."
	if n == 0 {
		text = "Без изменений. Открой /donate, чтобы выбрать доступный стиль."
	}
	return e.api(ctx, "sendMessage", map[string]any{"chat_id": id, "text": text, "parse_mode": "HTML"}, nil)
}
