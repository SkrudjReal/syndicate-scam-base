package bot

import (
	"context"
	"fmt"
	"html"
	"os"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/i-execute/GTG/tl"
	"syndicate/gtg/internal/middleware"
	"syndicate/gtg/internal/rich"
)

func configuredID(key string) int64 { v, _ := strconv.ParseInt(os.Getenv(key), 10, 64); return v }
func tracked(id int64) bool {
	for _, v := range strings.Split(os.Getenv("TRACKED_CHATS"), ",") {
		if strings.TrimSpace(v) == strconv.FormatInt(id, 10) {
			return true
		}
	}
	return false
}
func thread(ev *middleware.Event) int32 {
	r, _ := ev.Raw.Fields["reply_to"].(tl.Dynamic)
	if r.Fields["forum_topic"] != true {
		return 0
	}
	top, _ := asInt32(r.Fields["reply_to_top_id"])
	if top == 0 {
		top, _ = asInt32(r.Fields["reply_to_msg_id"])
	}
	return top
}

var reportID = regexp.MustCompile(`\b[0-9]{6,14}\b`)
var reportName = regexp.MustCompile(`@[a-zA-Z][a-zA-Z_0-9]{3,31}\b`)

func (e *Engine) observe(ctx context.Context, ev *middleware.Event) error {
	if e.probe != 0 || ev.UserID <= 0 {
		return nil
	}
	chat := telegramChat(ev)
	if !tracked(chat) && chat != configuredID("REPORT_CHAT_ID") && chat != ev.UserID {
		return nil
	}
	p := e.sender(ev.UserID)
	if p.Name != "" {
		_, err := e.db.ExecContext(ctx, "INSERT INTO Users(id,full_name,username) VALUES(?,?,NULLIF(?,'')) ON DUPLICATE KEY UPDATE full_name=?,username=IF(?,username,NULLIF(?,''))", ev.UserID, p.Name, p.Username, p.Name, p.partial && p.Username == "", p.Username)
		if err != nil {
			return err
		}
	}
	if !tracked(chat) {
		return nil
	}
	active, err := e.member(ctx, ev.UserID)
	if err != nil || !active {
		return err
	}
	if action, fields := moderationCommand(ev.Text, e.BotUsername()); action != "" {
		if err := e.recordModeration(ctx, ev, chat, ev.UserID, e.commandTarget(ctx, ev, fields), action, 0); err != nil {
			return err
		}
	}
	if chat == configuredID("GARANT_CHAT_ID") {
		return nil
	}
	day := time.Now().In(moscow).Format(time.DateOnly)
	tx, err := e.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	_, err = tx.ExecContext(ctx, `INSERT INTO AdminStatsHistory(stat_date,user_id,msg_count) VALUES(?,?,1)
 ON DUPLICATE KEY UPDATE msg_count=msg_count+1`, day, ev.UserID)
	if err != nil {
		return err
	}
	_, err = tx.ExecContext(ctx, `INSERT INTO AdminChatMessages(stat_date,chat_id,user_id,msg_count) VALUES(?,?,?,1)
 ON DUPLICATE KEY UPDATE msg_count=msg_count+1`, day, chat, ev.UserID)
	if err != nil {
		return err
	}
	return tx.Commit()
}
func (e *Engine) sender(id int64) person { e.mu.RLock(); defer e.mu.RUnlock(); return e.names[id] }
func (e *Engine) inline(ctx context.Context, ev *middleware.Event) error {
	target := strings.TrimSpace(ev.Text)
	if f := strings.Fields(target); len(f) == 2 && (strings.EqualFold(f[0], "чек") || strings.EqualFold(f[0], "скам")) {
		target = f[1]
	}
	title := "Проверить пользователя в скам-базе"
	description := "Введите @username или ID после username бота"
	text := themed(`<tg-emoji emoji-id="6136304347996229631">💙</tg-emoji> <b>Проверка SYNDICATE SCAM BASE</b>

Чтобы проверить пользователя через inline-режим, начните вводить в любом чате:

<code>@bot_username @username</code>
или
<code>@bot_username 123456789</code>

Когда появится результат проверки, нажмите на него — бот отправит проверку в чат.`)
	if target != "" {
		p, err := e.resolve(ctx, target)
		if err == nil {
			description = p.Name
			text, _, title, err = e.checkResult(ctx, p)
			if err != nil {
				return err
			}
		} else {
			title, description = "Юзернейм не найден", "Используйте айди пользователя"
			text = message("addions.username_not_found", "link", html.EscapeString(identifier(target)))
		}
	}
	plain, entities, err := rich.ParseHTML(text)
	if err != nil {
		return err
	}
	body := map[string]any{"message": plain, "no_webpage": true, "flags": int32(1)}
	if len(entities) > 0 {
		body["entities"] = entities
		body["flags"] = int32(3)
	}
	result := tl.Dynamic{Name: "inputBotInlineResult", Fields: map[string]any{"flags": int32(6), "id": "check", "type": "article", "title": title, "description": description, "send_message": tl.Dynamic{Name: "inputBotInlineMessageText", Fields: body}}}
	_, err = e.managed.Call(ctx, tl.Dynamic{Name: "messages.setInlineBotResults", Fields: map[string]any{"flags": int32(2), "private": true, "query_id": ev.QueryID, "results": []any{result}, "cache_time": int32(0)}})
	return err
}
func nextReport(now time.Time) time.Time {
	now = now.In(moscow)
	next := time.Date(now.Year(), now.Month(), now.Day(), 21, 0, 0, 0, moscow)
	if !next.After(now) {
		next = next.AddDate(0, 0, 1)
	}
	return next
}
func (e *Engine) daily(ctx context.Context) {
	for {
		timer := time.NewTimer(time.Until(nextReport(time.Now())))
		select {
		case <-ctx.Done():
			timer.Stop()
			return
		case day := <-timer.C:
			err := e.dailyTo(ctx, adminChat(), 0, day)
			if err != nil {
				e.log.Error("daily report failed", "error", err)
			}
		}
	}
}
func (e *Engine) logs(ctx context.Context, token string) (string, error) {
	p, err := e.resolve(ctx, token)
	if err != nil {
		return "", err
	}
	rows, err := e.db.QueryContext(ctx, `SELECT DATE_FORMAT(created_at,'%Y-%m-%d %H:%i:%s'),action,COALESCE(target_id,0),COALESCE(target_name,''),COALESCE(details,''),COALESCE(command_text,'') FROM ScamAdminActionLogs WHERE admin_id=? ORDER BY created_at,id`, p.ID)
	if err != nil {
		return "", err
	}
	defer rows.Close()
	var body strings.Builder
	count := 0
	for rows.Next() {
		var date, action, name, details, command string
		var id int64
		if err = rows.Scan(&date, &action, &id, &name, &details, &command); err != nil {
			return "", err
		}
		count++
		fmt.Fprintf(&body, "\n%d. [%s] %s\nЦель — %s [%d]\n%s\n%s\n", count, date, action, name, id, details, command)
	}
	return fmt.Sprintf("Журнал действий • %s [%d] • %d записей\n", p.Name, p.ID, count) + body.String(), rows.Err()
}
func (e *Engine) dailyTo(ctx context.Context, chat int64, topic int32, day time.Time) error {
	text, data, err := e.stats(ctx, day, 0)
	if err != nil {
		return err
	}
	return e.sendReport(ctx, chat, topic, day.In(moscow).Format("02-01-2006"), text, data)
}

func (e *Engine) enqueueReport(ctx context.Context, ev *middleware.Event) error {
	if e.probe != 0 || ev.UserID <= 0 {
		return nil
	}
	chat := telegramChat(ev)
	p := e.sender(ev.UserID)
	if chat == configuredID("REPORT_CHAT_ID") && thread(ev) > 0 && int64(thread(ev)) == configuredID("REPORT_TOPIC_ID") {
		target := reportID.FindString(ev.Text)
		var id, user any
		if target != "" {
			if target == fmt.Sprint(ev.UserID) {
				return nil
			}
			id = target
		} else {
			target = reportName.FindString(ev.Text)
			if target == "" || strings.EqualFold(target, "@"+p.Username) {
				return nil
			}
			user = target[1:]
		}
		link := fmt.Sprintf("https://t.me/c/%d/%d/%d", ev.ChatID, thread(ev), ev.MessageID)
		_, err := e.db.ExecContext(ctx, `INSERT INTO scam_reports_queue(identifier,reported_id,reported_username,reporter_id,reporter_name,reporter_username,chat_id,message_id,message_link) VALUES(?,?,?,?,?,?,?,?,?) ON DUPLICATE KEY UPDATE id=id`, target, id, user, ev.UserID, p.Name, p.Username, chat, ev.MessageID, link)
		if err != nil {
			return err
		}
	}
	return nil
}
