package bot

import (
	"context"
	"errors"
	"fmt"
	"strconv"
	"strings"
	"time"
	"unicode/utf16"

	"github.com/i-execute/GTG/tl"
	"syndicate/gtg/internal/middleware"
	"syndicate/gtg/internal/rich"
)

const parserUsage = "<code>скампарс чат https://t.me/example_chat\nскампарс чат 5000 https://t.me/+invite_hash\nЛимит: 1–1000000, указывается перед ссылкой.</code>"
const waitingApproval = "⏳ Заявка на вступление отправлена.\n\n<blockquote>Аккаунт-помощник ожидает одобрения администратора чата. После одобрения повторите команду.</blockquote>"

func parseTarget(text string) (string, int) {
	f := strings.Fields(text)
	if len(f) < 3 || len(f) > 4 || !strings.EqualFold(f[1], "чат") || !groupLink.MatchString(f[len(f)-1]) {
		return "", 0
	}
	limit := 5000
	if len(f) == 4 {
		limit, _ = strconv.Atoi(f[2])
		if limit < 1 || limit > 1000000 || strconv.Itoa(limit) != f[2] {
			return "", 0
		}
	}
	return f[len(f)-1], limit
}

func denied(err error) bool {
	return err != nil && (strings.Contains(err.Error(), "CHAT_ADMIN_REQUIRED") || strings.Contains(err.Error(), "CHANNEL_PRIVATE"))
}
func parserError(err error) string {
	switch {
	case denied(err):
		return "Нет доступа к чату или его истории. Проверьте права аккаунта и ссылку."
	case errors.Is(err, context.DeadlineExceeded):
		return "Telegram не ответил вовремя. Повторите команду позже."
	case parseFloodWait(err) > 0:
		return fmt.Sprintf("Лимит Telegram повторился несколько раз. Повторите команду через %d сек.", int(parseFloodWait(err).Seconds()))
	}
	for _, reason := range []string{invalidGroup.Error(), "INVITE_HASH_EXPIRED", "INVITE_HASH_INVALID", "USERNAME_INVALID", "USERNAME_NOT_OCCUPIED", "PEER_ID_INVALID"} {
		if strings.Contains(err.Error(), reason) {
			return "Telegram не распознал чат: ссылка неверна, приглашение отозвано или истекло. Проверьте ссылку и повторите команду.\n\n" + parserUsage
		}
	}
	return "Не удалось завершить парсинг. Повторите команду позже."
}

func fitsMessage(body string) bool {
	plain, _, err := rich.ParseHTML(body)
	return err == nil && len(utf16.Encode([]rune(plain))) <= 4096
}

func (e *Engine) parseGroup(ctx context.Context, ev *middleware.Event, rpc groupCall) error {
	link, limit := parseTarget(ev.Text)
	if link == "" {
		return e.sendEventHTML(ctx, ev, "⚠️ Неверный формат команды. Используйте:\n\n<blockquote>"+parserUsage+"</blockquote>", nil)
	}
	search := themedIcon(icons.Search).HTML()
	status := search + " Подключаюсь к чату…"
	chat := telegramChat(ev)
	fields := map[string]any{"chat_id": chat, "text": status, "parse_mode": "HTML"}
	if topic := thread(ev); topic != 0 {
		fields["message_thread_id"] = topic
	}
	var msg sentMessage
	if err := e.api(ctx, "sendMessage", fields, &msg); err != nil {
		return err
	}
	delete(fields, "message_thread_id")
	fields["message_id"] = msg.ID
	edit := func(text string) error {
		fields["text"] = text
		for attempt := 0; ; attempt++ {
			err := e.api(ctx, "editMessageText", fields, nil)
			wait := parseFloodWait(err)
			if wait == 0 || attempt >= 3 {
				return err
			}
			select {
			case <-ctx.Done():
				return ctx.Err()
			case <-time.After(wait):
			}
		}
	}
	progress := func(text string) {
		status = text
		if edit(text) != nil {
			e.log.Warn("parser progress edit failed")
		}
	}
	call := func(ctx context.Context, q tl.Dynamic) (tl.Dynamic, error) {
		for attempt := 0; ; attempt++ {
			r, err := rpc(ctx, q)
			wait := parseFloodWait(err)
			if wait == 0 || attempt >= 3 {
				return r, err
			}
			_ = edit(fmt.Sprintf("%s\n\n<blockquote>⏳ <b>FloodWait</b> — ожидание %s.\nПарсинг продолжится автоматически.</blockquote>", status, wait))
			select {
			case <-ctx.Done():
				return r, ctx.Err()
			case <-time.After(wait):
			}
			_ = edit(status + "\n\n<blockquote>▶️ Ожидание завершено. Продолжаю парсинг…</blockquote>")
		}
	}
	stop := func(err error) error {
		e.log.Warn("parser stopped", "type", fmt.Sprintf("%T", err))
		return edit(status + "\n\n<blockquote>" + themed("❌ <b>Парсинг остановлен</b>\n") + parserError(err) + "</blockquote>")
	}
	g, err := e.openGroup(ctx, call, link, true)
	if err != nil {
		if strings.Contains(err.Error(), "INVITE_REQUEST_SENT") {
			e.trackJoin(ctx, link, ev.Text)
			return edit(waitingApproval)
		}
		return stop(err)
	}
	if _, busy := e.parsing.LoadOrStore(g.ID, struct{}{}); busy {
		return edit("Парсинг чата «" + g.mention() + "» уже выполняется.")
	}
	defer e.parsing.Delete(g.ID)
	g.Command = ev.Text
	e.notifyJoin(ctx, g)
	title := g.mention()
	key := fmt.Sprintf("parser:temporary:%d", g.ID)
	_, temporary, _ := e.store.Get(ctx, key)
	if g.Joined || temporary {
		defer func() {
			ch, ok := e.accountPeers.ChannelByID(g.ID)
			if !ok {
				return
			}
			if _, err := rpc(ctx, dyn("channels.leaveChannel", map[string]any{"channel": ch})); err != nil {
				e.log.Warn("parser chat cleanup failed")
			} else {
				_ = e.store.Delete(ctx, key)
			}
		}()
	}
	progress(search + " Парсю участников чата «" + title + "»…")
	ids, source, err := e.scanGroup(ctx, call, g, limit, progress)
	if err != nil {
		return stop(err)
	}
	caption := "Список скамеров чата «" + title + "» (" + source + ")"
	list := strings.Join(ids, "\n")
	total := fmt.Sprintf("Всего: %d", len(ids))
	if len(list) <= 4096 {
		text := themed("📃 ") + caption + "\n\n<blockquote expandable>" + list + "</blockquote>\n" + total
		if fitsMessage(text) {
			return edit(text)
		}
	}
	if err = e.document(ctx, ev, fmt.Sprintf("-%d.txt", 1000000000000+g.ID), caption, list+"\n"+total); err != nil {
		return stop(err)
	}
	return edit(fmt.Sprintf(themed("✅ Парсинг чата «%s» завершён.\nНайдено: %d. Список отправлен файлом."), title, len(ids)))
}

func (e *Engine) scanGroup(ctx context.Context, call groupCall, g groupInfo, limit int, progress func(string)) ([]string, string, error) {
	channel, ok := e.accountPeers.ChannelByID(g.ID)
	if !ok {
		return nil, "", errors.New("CHANNEL_PRIVATE")
	}
	peer, _ := e.accountPeers.PeerByID(g.ID)
	full, err := call(ctx, dyn("channels.getFullChannel", map[string]any{"channel": channel}))
	if err != nil && !denied(err) {
		return nil, "", err
	}
	info, _ := full.Fields["full_chat"].(tl.Dynamic)
	history := denied(err)
	if info.Fields["participants_hidden"] == true {
		me, err := call(ctx, dyn("channels.getParticipant", map[string]any{"channel": channel, "participant": dyn("inputPeerSelf", nil)}))
		if err != nil && !denied(err) {
			return nil, "", err
		}
		p, _ := me.Fields["participant"].(tl.Dynamic)
		history = p.Name != "channelParticipantAdmin" && p.Name != "channelParticipantCreator"
	}
	var members []int64
	seen := map[int64]bool{}
	if !history {
		err = e.eachMember(ctx, call, g.ID, func(u tl.Dynamic) error {
			id, _ := asInt64(u.Fields["id"])
			if id > 0 && !seen[id] {
				seen[id] = true
				members = append(members, id)
			}
			return nil
		})
		if err != nil && !denied(err) {
			return nil, "", err
		}
		history = denied(err)
	}
	var ids []string
	next := 25
	title := "чата «" + g.mention() + "»…"
	search := themedIcon(icons.Search).HTML()
	report := func(label string, n, total int) {
		if next <= 75 && n*100 >= next*total {
			progress(fmt.Sprintf("%s %s: %d / %d (%d%%)", search, label, n, total, next))
			next += 25
		}
	}
	if !history {
		skipped := 0
		for i, id := range members {
			person, ok := e.accountPeers.PeerByID(id)
			if id == e.accountID {
				person = dyn("inputPeerSelf", nil)
			} else if !ok {
				skipped++
				continue
			}
			r, err := call(ctx, dyn("messages.search", map[string]any{"flags": int32(1), "peer": peer, "q": "", "from_id": person, "filter": dyn("inputMessagesFilterEmpty", nil), "min_date": int32(0), "max_date": int32(0), "offset_id": int32(0), "add_offset": int32(0), "limit": int32(2), "max_id": int32(0), "min_id": int32(0), "hash": int64(0)}))
			if err != nil {
				return nil, "", err
			}
			n, _ := asInt32(r.Fields["count"])
			if n > 1 || len(objects(r.Fields["messages"])) > 1 {
				ids = append(ids, fmt.Sprint(id))
			}
			report("Проверяю активность участников "+title+"\nПроверено", i+1, len(members))
		}
		if skipped > 0 {
			return ids, fmt.Sprintf("участники группы, недоступно профилей: %d", skipped), nil
		}
		return ids, "участники группы", nil
	}
	clear(seen)
	var offset int32
	for n := 0; n < limit; {
		r, err := call(ctx, dyn("messages.getHistory", map[string]any{"peer": peer, "offset_id": offset, "offset_date": int32(0), "add_offset": int32(0), "limit": int32(min(limit-n, 100)), "max_id": int32(0), "min_id": int32(0), "hash": int64(0)}))
		if err != nil {
			return nil, "", err
		}
		msgs := objects(r.Fields["messages"])
		if len(msgs) == 0 {
			break
		}
		for _, m := range msgs {
			offset, _ = asInt32(m.Fields["id"])
			from, _ := m.Fields["from_id"].(tl.Dynamic)
			if id := peerID(from); m.Name == "message" && from.Name == "peerUser" && id > 0 && !seen[id] {
				seen[id] = true
				ids = append(ids, fmt.Sprint(id))
			}
			n++
			report("Парсю сообщения "+title+"\nПрочитано", n, limit)
		}
	}
	return ids, fmt.Sprintf("авторы сообщений, лимит %d сообщений", limit), nil
}
