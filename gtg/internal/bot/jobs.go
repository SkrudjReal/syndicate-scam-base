package bot

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"html"
	"math/rand/v2"
	"os"
	"os/exec"
	"strconv"
	"strings"
	"time"

	"syndicate/gtg/internal/middleware"
	"syndicate/gtg/internal/rich"
)

func (e *Engine) document(ctx context.Context, ev *middleware.Event, name, title, body string) error {
	if body == "" {
		return e.sendEventHTML(ctx, ev, "Нет записей.", nil)
	}
	fields := map[string]string{"chat_id": fmt.Sprint(telegramChat(ev)), "caption": themedIcon(icons.Folder).HTML() + " " + title, "parse_mode": "HTML"}
	if topic := thread(ev); topic != 0 {
		fields["message_thread_id"] = fmt.Sprint(topic)
	}
	return e.upload(ctx, "sendDocument", "document", name, fields, strings.NewReader(body), nil)
}
func (e *Engine) job(ctx context.Context, op string, ev *middleware.Event) error {
	switch op {
	case "quote":
		return e.sendEventHTML(ctx, ev, strings.ReplaceAll(quotes[rand.IntN(len(quotes))], "{mention}", e.sender(ev.UserID).mention()), nil)
	case "parser":
		return e.parseGroup(ctx, ev, e.account.Call)
	case "guarantors":
		return e.guarantors(ctx, ev)
	case "logs":
		fields := strings.Fields(ev.Text)
		token := fmt.Sprint(ev.UserID)
		if len(fields) > 2 {
			token = fields[2]
		} else if replyID(ev) != 0 {
			id, err := e.replyUser(ctx, ev)
			if err != nil {
				return err
			}
			token = fmt.Sprint(id)
		}
		logs, err := e.logs(ctx, token)
		if err != nil {
			return err
		}
		return e.document(ctx, ev, "actions.txt", "Журнал действий", logs)
	case "ai_check":
		return e.metadata(ctx, ev)
	case "ai_img", "ai_add", "ai":
		return e.ai(ctx, ev, op)
	}
	return fmt.Errorf("unknown operation %q", op)
}
func (e *Engine) spam(ctx context.Context, ev *middleware.Event) error {
	if strings.TrimSpace(ev.Text) != "чат по нфт\n👇👇👇👇👇\n@nfttonbuys" {
		return nil
	}
	chat := telegramChat(ev)
	if err := e.api(ctx, "deleteMessage", map[string]any{"chat_id": chat, "message_id": ev.MessageID}, nil); err != nil {
		return err
	}
	if err := e.accountSend(ctx, chat, fmt.Sprintf("Бан @%d\nРеклама чата/канала", ev.UserID)); err != nil {
		e.log.Warn("spam ban failed")
	}
	link := fmt.Sprintf("https://t.me/c/%d/%d", ev.ChatID, ev.MessageID)
	var info struct{ Title, Username string }
	_ = e.api(ctx, "getChat", map[string]any{"chat_id": chat}, &info)
	p := e.sender(ev.UserID)
	p.ID = ev.UserID
	text := fmt.Sprintf("%s <b>ФЛУД/СПАМ ЗАБЛОКИРОВАН!</b>\n%s [<code>%d</code>] в чате <b>%s</b>\n\n%s <a href=\"%s\">Посмотреть сообщение</a>\n<blockquote expandable>Текст сообщения: %s</blockquote>", themedIcon(icons.Shield).HTML(), p.mention(), p.ID, html.EscapeString(mentionName(info.Title, info.Username, chat)), themedIcon(icons.Link).HTML(), link, html.EscapeString(ev.Text))
	kb := map[string]any{"inline_keyboard": [][]map[string]any{{{"text": "Посмотреть сообщение", "url": link, "icon_custom_emoji_id": fmt.Sprint(themedIcon(icons.Link).ID)}, {"text": "Подтвердить", "callback_data": "report:report_confirm", "icon_custom_emoji_id": fmt.Sprint(themedIcon(icons.Check).ID)}}}}
	var sent sentMessage
	if err := e.api(ctx, "sendMessage", map[string]any{"chat_id": adminChat(), "text": text, "parse_mode": "HTML", "reply_markup": kb}, &sent); err != nil {
		return err
	}
	return e.store.Set(ctx, fmt.Sprintf("spam:%d:%d", adminChat(), sent.ID), []byte(text), 48*time.Hour)
}
func (e *Engine) guarantors(ctx context.Context, ev *middleware.Event) error {
	var names []string
	for _, s := range strings.Split(os.Getenv("GARANT_IDS"), ",") {
		id, err := strconv.ParseInt(strings.TrimSpace(s), 10, 64)
		if err != nil || id <= 0 {
			continue
		}
		p, err := e.resolve(ctx, fmt.Sprint(id))
		if err != nil {
			return err
		}
		names = append(names, strings.Replace(p.mention(), "tg://openmessage?user_id=", "tg://user?id=", 1))
	}
	if len(names) == 0 {
		return e.sendEventHTML(ctx, ev, "Нет доступных гарантов.", nil)
	}
	key := fmt.Sprintf("dl_tag:%x", randomInt64())
	chat := telegramChat(ev)
	_, comment, _ := strings.Cut(ev.Text, " ")
	var ids []int32
	for len(names) > 0 {
		n := min(len(names), 5)
		text := ""
		if len(ids) == 0 {
			text = "Созыв гарантов SYNDICATE"
		}
		if comment != "" {
			text += "\n<blockquote>" + html.EscapeString(comment) + "</blockquote>\n"
		}
		text = strings.TrimSpace(text + "\n" + strings.Join(names[:n], ", "))
		names = names[n:]
		fields := map[string]any{"chat_id": chat, "text": text, "parse_mode": "HTML"}
		if topic := thread(ev); topic != 0 {
			fields["message_thread_id"] = topic
		}
		if len(names) == 0 {
			fields["reply_markup"] = map[string]any{"inline_keyboard": [][]any{{map[string]any{"text": "➖ Удалить упоминания", "callback_data": key}}}}
		}
		var sent sentMessage
		if err := e.api(ctx, "sendMessage", fields, &sent); err != nil {
			return err
		}
		ids = append(ids, sent.ID)
	}
	data, _ := json.Marshal(ids)
	return e.store.Set(ctx, fmt.Sprintf("%d:%s:%d", chat, key, ids[len(ids)-1]), data, 48*time.Hour)
}
func (e *Engine) callback(ctx context.Context, ev *middleware.Event) error {
	if ev.Data == "report:report_confirm" {
		if telegramChat(ev) != adminChat() {
			return nil
		}
		key := fmt.Sprintf("spam:%d:%d", adminChat(), ev.MessageID)
		body, ok, err := e.store.Get(ctx, key)
		if err != nil {
			return err
		}
		if !ok {
			return e.AnswerCallback(ctx, ev.QueryID, "Уведомление устарело", true)
		}
		p := e.sender(ev.UserID)
		p.ID = ev.UserID
		text := fmt.Sprintf("%s\n\n~ %s %s [<code>%d</code>]", body, themedIcon(icons.Check).HTML(), p.mention(), p.ID)
		if err = e.EditHTML(ctx, ev.ChatID, ev.MessageID, text, nil); err != nil {
			return err
		}
		_ = e.store.Delete(ctx, key)
		return e.AnswerCallback(ctx, ev.QueryID, "", false)
	}
	if strings.HasPrefix(ev.Data, "dl_tag:") {
		ok, err := e.member(ctx, ev.UserID)
		if err != nil || !ok {
			return e.AnswerCallback(ctx, ev.QueryID, "Нет доступа", true)
		}
		chat := telegramChat(ev)
		key := fmt.Sprintf("%d:%s:%d", chat, ev.Data, ev.MessageID)
		b, ok, _ := e.store.Get(ctx, key)
		var ids []int32
		if !ok || json.Unmarshal(b, &ids) != nil {
			return e.AnswerCallback(ctx, ev.QueryID, "Вызов устарел", true)
		}
		if err = e.api(ctx, "deleteMessages", map[string]any{"chat_id": chat, "message_ids": ids}, nil); err != nil {
			return err
		}
		_ = e.store.Delete(ctx, key)
		return e.AnswerCallback(ctx, ev.QueryID, "Удалено", false)
	}
	var key string
	var page int
	parts := strings.Split(ev.Data, ":")
	if len(parts) != 3 {
		return nil
	}
	key = parts[1]
	page, err := strconv.Atoi(parts[2])
	if parts[2] == "close" {
		k := fmt.Sprintf("meta:%d:%d:%s", telegramChat(ev), ev.UserID, key)
		if _, ok, _ := e.store.Get(ctx, k); !ok {
			return e.AnswerCallback(ctx, ev.QueryID, "Нет доступа", true)
		}
		if err = e.api(ctx, "deleteMessage", map[string]any{"chat_id": telegramChat(ev), "message_id": ev.MessageID}, nil); err != nil {
			return err
		}
		_ = e.store.Delete(ctx, k)
		return e.AnswerCallback(ctx, ev.QueryID, "", false)
	}
	if err != nil || page < 0 {
		return nil
	}
	return e.showMetadata(ctx, ev, key, page)
}
func (e *Engine) metadata(ctx context.Context, ev *middleware.Event) error {
	msg, err := e.source(ctx, ev)
	if err != nil {
		return err
	}
	b, mime, err := e.download(ctx, msg)
	if err != nil || len(b) > 40<<20 {
		if err != nil {
			e.log.Warn("metadata download failed", "err", err)
		}
		return e.sendEventHTML(ctx, ev, "Не удалось получить файл. Ответьте на исходный документ.", nil)
	}
	c, cancel := context.WithTimeout(ctx, 20*time.Second)
	defer cancel()
	cmd := exec.CommandContext(c, "exiftool", "-s", "-G", "-a", "-x", "ThumbnailImage", "-x", "PreviewImage", "-")
	cmd.Stdin = bytes.NewReader(b)
	result, err := cmd.Output()
	if err != nil {
		return e.sendEventHTML(ctx, ev, "Не удалось прочитать метаданные.", nil)
	}
	if e.probe == 0 {
		result = append([]byte(provenance(ctx, mime, b)+"\n\n"), result...)
	}
	key := fmt.Sprintf("%x", randomInt64())
	if err = e.store.Set(ctx, fmt.Sprintf("meta:%d:%d:%s", telegramChat(ev), ev.UserID, key), result, 20*time.Minute); err != nil {
		return err
	}
	return e.showMetadata(ctx, ev, key, 0)
}
func (e *Engine) showMetadata(ctx context.Context, ev *middleware.Event, key string, page int) error {
	b, ok, _ := e.store.Get(ctx, fmt.Sprintf("meta:%d:%d:%s", telegramChat(ev), ev.UserID, key))
	r := []rune(string(b))
	const width = 1500
	if !ok || page >= (len(r)+width-1)/width {
		return e.AnswerCallback(ctx, ev.QueryID, "Отчёт устарел или принадлежит другому пользователю", true)
	}
	text := themedIcon(icons.Search).HTML() + " <b>Метаданные файла</b>\n<pre>" + html.EscapeString(string(r[page*width:min(len(r), (page+1)*width)])) + "</pre>"
	lower := strings.ToLower(string(b))
	if strings.Contains(lower, "trainedalgorithmicmedia") || strings.Contains(lower, "stable diffusion") || strings.Contains(lower, "midjourney") {
		text += "\n" + themedIcon(icons.Warning).HTML() + " Найдены признаки генерации ИИ."
	} else {
		text += "\nСами по себе метаданные не подтверждают подлинность."
	}
	kb := rich.NewKeyboard()
	if len(r) > width {
		n := (len(r) + width - 1) / width
		button := func(t string, i int, id int64) rich.InlineButton {
			return rich.NeutralCallback(t, fmt.Sprintf("mdd:%s:%d", key, (i+n)%n), id)
		}
		kb = rich.NewKeyboard().Row(button("Назад", page-1, themedIcon(icons.Back).ID), button("Далее", page+1, themedIcon(icons.List).ID)).EnforceRestraint(1)
	}
	kb.Row(rich.NeutralCallback("Закрыть", "mdd:"+key+":close", themedIcon(icons.Close).ID)).EnforceRestraint(1)
	if ev.QueryID != 0 {
		_ = e.AnswerCallback(ctx, ev.QueryID, "", false)
		return e.EditHTML(ctx, ev.ChatID, ev.MessageID, text, kb)
	}
	return e.sendEventHTML(ctx, ev, text, kb)
}
