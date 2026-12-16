package bot

import (
	"context"
	"database/sql"
	"encoding/json"
	"fmt"
	"hash/fnv"
	"os"
	"strconv"
	"time"

	"syndicate/gtg/internal/middleware"
)

const weeklyTable = `CREATE TABLE IF NOT EXISTS MikuReminders (
 chat_id BIGINT PRIMARY KEY,
 next_at BIGINT NOT NULL,
 enabled BOOLEAN NOT NULL DEFAULT TRUE,
 INDEX due(enabled,next_at)
)`

// Give each group a stable weekday and minute in the Moscow daytime window.
func firstReminder(id int64, now time.Time) time.Time {
	h := fnv.New32a()
	h.Write([]byte(strconv.FormatInt(id, 10)))
	const window = 11 * 60
	slot := int(h.Sum32() % (7 * window))
	local := now.In(moscow)
	at := time.Date(local.Year(), local.Month(), local.Day()+slot/window-int(local.Weekday()), 10, slot%window, 0, 0, moscow)
	if !at.After(now) {
		at = at.AddDate(0, 0, 7)
	}
	return at
}

func (e *Engine) weekly(ctx context.Context) {
	ticker := time.NewTicker(time.Minute)
	defer ticker.Stop()
	seen := 0
	for ctx.Err() == nil {
		e.guard.mu.Lock()
		chats := append([]int64(nil), e.guard.Known[seen:]...)
		e.guard.mu.Unlock()
		for _, id := range chats {
			if id < 0 {
				if _, err := e.db.ExecContext(ctx, "INSERT INTO MikuReminders(chat_id,next_at) VALUES(?,?) ON DUPLICATE KEY UPDATE chat_id=chat_id", id, firstReminder(id, time.Now()).Unix()); err != nil {
					e.log.Warn("weekly group sync failed", "err", err)
					break
				}
			}
			seen++
		}
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			if err := e.sendWeekly(ctx, time.Now()); err != nil {
				e.log.Warn("weekly reminder failed", "err", err)
			}
		}
	}
}

func (e *Engine) sendWeekly(ctx context.Context, now time.Time) error {
	if hour := now.In(moscow).Hour(); hour < 10 || hour >= 21 {
		return nil
	}
	var chat int64
	err := e.db.QueryRowContext(ctx, "SELECT chat_id FROM MikuReminders WHERE enabled=1 AND next_at<=? ORDER BY next_at,chat_id LIMIT 1", now.Unix()).Scan(&chat)
	if err == sql.ErrNoRows {
		return nil
	}
	if err != nil {
		return err
	}
	f, err := os.Open(rootFile("media/miku-weekly.png"))
	if err != nil {
		return err
	}
	defer f.Close()
	// Reserve before contacting Telegram. An ambiguous timeout must not replay a broadcast.
	res, err := e.db.ExecContext(ctx, "UPDATE MikuReminders SET next_at=? WHERE chat_id=? AND enabled=1 AND next_at<=?", now.Add(7*24*time.Hour).Unix(), chat, now.Unix())
	if err != nil {
		return err
	}
	if n, err := res.RowsAffected(); err != nil || n == 0 {
		return err
	}
	var info struct{ Type string }
	if err = e.api(ctx, "getChat", map[string]any{"chat_id": chat}, &info); err != nil {
		_, retryErr := e.db.ExecContext(ctx, "UPDATE MikuReminders SET next_at=? WHERE chat_id=? AND next_at=?", now.Add(time.Hour).Unix(), chat, now.Add(7*24*time.Hour).Unix())
		if retryErr != nil {
			return retryErr
		}
		return err
	}
	if info.Type != "group" && info.Type != "supergroup" {
		return nil
	}
	markup, _ := json.Marshal(map[string]any{"inline_keyboard": [][]map[string]string{{{"text": "Примерить бесплатно", "url": "https://t.me/" + e.BotUsername() + "?start=donate", "style": "primary"}}}})
	fields := map[string]string{
		"chat_id": strconv.FormatInt(chat, 10), "parse_mode": "HTML", "disable_notification": "true", "reply_markup": string(markup),
		"caption": styles[0].items[0].HTML() + " <b>Какой «чек» тебе идёт?</b>\n\n<i>«У меня сегодня Сакура. А у тебя?» — Мику</i>\n\nВыбери «Лунный сад», «Первый снег» или собери свой стиль из 1–3 премиум-эмодзи. Посмотри, как они выглядят рядом с твоим именем.\n\n<blockquote>Примерка бесплатна. Одна покупка открывает все стили навсегда. Статус проверки не меняется.</blockquote>\n\n/donate · Отключить для чата — /miku_off",
	}
	return e.upload(ctx, "sendPhoto", "photo", "miku-weekly.png", fields, f, nil)
}

func (e *Engine) toggleWeekly(ctx context.Context, ev *middleware.Event, enabled bool) error {
	chat := telegramChat(ev)
	member, err := e.GetChatMember(ctx, chat, ev.UserID)
	if err != nil || member.Status != "creator" && member.Status != "administrator" {
		return e.sendEventHTML(ctx, ev, "Настраивать напоминания могут администраторы чата.", nil)
	}
	_, err = e.db.ExecContext(ctx, "INSERT INTO MikuReminders(chat_id,next_at,enabled) VALUES(?,?,?) ON DUPLICATE KEY UPDATE enabled=?", chat, firstReminder(chat, time.Now()).Unix(), enabled, enabled)
	if err != nil {
		return err
	}
	e.mu.RLock()
	info := e.chatMeta[ev.ChatID]
	e.mu.RUnlock()
	state := "отключены. Вернуть — /miku_on"
	if enabled {
		state = "включены. Отключить — /miku_off"
	}
	return e.sendEventHTML(ctx, ev, fmt.Sprintf("Напоминания Мику в чате %s %s", info.mention(chat), state), nil)
}

func (e *Engine) migrateWeekly(ctx context.Context, oldID, newID int64) error {
	var next int64
	var enabled bool
	err := e.db.QueryRowContext(ctx, "SELECT next_at,enabled FROM MikuReminders WHERE chat_id=?", oldID).Scan(&next, &enabled)
	if err == sql.ErrNoRows {
		return nil
	}
	if err != nil {
		return err
	}
	_, err = e.db.ExecContext(ctx, `INSERT INTO MikuReminders(chat_id,next_at,enabled) VALUES(?,?,?)
 ON DUPLICATE KEY UPDATE next_at=GREATEST(next_at,?),enabled=enabled AND ?`, newID, next, enabled, next, enabled)
	return err
}
