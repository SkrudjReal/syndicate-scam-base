package bot

import (
	"context"
	"fmt"
	"os"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/i-execute/GTG/tl"
	"syndicate/gtg/internal/rich"
)

func (e *Engine) startChatCoverage(ctx context.Context, now time.Time) error {
	for _, raw := range strings.Split(os.Getenv("TRACKED_CHATS"), ",") {
		id, err := strconv.ParseInt(strings.TrimSpace(raw), 10, 64)
		if err != nil || id >= 0 || id == configuredID("GARANT_CHAT_ID") {
			continue
		}
		_, err = e.db.ExecContext(ctx, "INSERT INTO AdminChatCoverage(chat_id,started_on) VALUES(?,?) ON DUPLICATE KEY UPDATE chat_id=chat_id", id, now.In(moscow).Format(time.DateOnly))
		if err != nil {
			return err
		}
	}
	return nil
}

func (e *Engine) averageMessage(ctx context.Context, now time.Time, days int, admins []adminStat, fallback string) (*rich.Message, error) {
	end := now.In(moscow)
	start := end.AddDate(0, 0, 1-days)
	counts := map[[2]int64]int{}
	periods := map[int64]int{}
	rows, err := e.db.QueryContext(ctx, `SELECT c.chat_id,LEAST(?,DATEDIFF(?,c.started_on)+1),COALESCE(m.user_id,0),COALESCE(SUM(m.msg_count),0)
 FROM AdminChatCoverage c LEFT JOIN AdminChatMessages m ON m.chat_id=c.chat_id
 AND m.stat_date BETWEEN GREATEST(?,c.started_on) AND ?
 GROUP BY c.chat_id,c.started_on,m.user_id`, days, end.Format(time.DateOnly), start.Format(time.DateOnly), end.Format(time.DateOnly))
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var user, chat int64
		var n, period int
		if err := rows.Scan(&chat, &period, &user, &n); err != nil {
			return nil, err
		}
		periods[chat] = period
		counts[[2]int64{user, chat}] = n
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	icon := rich.Plain("📊")
	if newYearActive(time.Now()) {
		icon = rich.Emoji(fireworks)
	}
	msg := rich.NewMessage().FallbackHTML(fallback).Header(icon, rich.Plain(fmt.Sprintf(" В среднем за сутки · %d дн.", days)))
	var summary []tl.Dynamic
	head := []rich.TableCell{{Text: rich.Plain("Админ"), Header: true}}
	chats := slices.DeleteFunc(e.reportChats(ctx), func(c reportChat) bool { return periods[c.id] <= 0 || c.id == configuredID("GARANT_CHAT_ID") })
	shortest, longest := days, 0
	for _, chat := range chats {
		shortest = min(shortest, periods[chat.id])
		longest = max(longest, periods[chat.id])
		head = append(head, rich.TableCell{Text: rich.Link(rich.Plain(chat.title), chat.link), Header: true})
	}
	table := [][]rich.TableCell{head}
	rank := 0
	for _, a := range admins {
		label := rich.Link(rich.Plain(a.displayName()), a.profileURL())
		if metrics := a.metrics(days); metrics != "" {
			if rank > 0 {
				summary = append(summary, rich.Plain("\n"))
			}
			rank++
			summary = append(summary, rich.Plain(fmt.Sprintf("%d. ", rank)), label, rich.Plain(" "+metrics))
		}
		cells := []rich.TableCell{{Text: label}}
		active := false
		for _, chat := range chats {
			value := "—"
			if mean := dailyMean(counts[[2]int64{a.ID, chat.id}], days); mean > 0 {
				value = strconv.Itoa(mean)
				active = true
			}
			cells = append(cells, rich.TableCell{Text: rich.Plain(value), Center: true})
		}
		if active {
			table = append(table, cells)
		}
	}
	if len(summary) > 0 {
		msg.Blockquote(false, rich.Plain(""), summary...)
	} else {
		msg.Paragraph(rich.Plain("Нет активности после округления."))
	}
	if len(chats) > 0 {
		if len(table) == 1 {
			empty := []rich.TableCell{{Text: rich.Plain("Нет данных")}}
			for range chats {
				empty = append(empty, rich.TableCell{Text: rich.Plain("—")})
			}
			table = append(table, empty)
		}
		msg.Table(fmt.Sprintf("Сообщений в сутки по чатам · %d дн.", days), true, true, true, table)
		if shortest < days {
			note := "История по чатам неполная. Средние могут быть занижены."
			if shortest == longest {
				note = "Учёт по чатам с " + end.AddDate(0, 0, 1-shortest).Format("02.01.2006") + ". Средние могут быть занижены."
			}
			msg.Paragraph(rich.Plain(note))
		}
	}
	msg.Paragraph(rich.Plain("Очки: " + scoreLegend))
	return msg, nil
}
