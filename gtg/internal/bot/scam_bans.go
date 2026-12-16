package bot

import (
	"context"
	"fmt"
	"strings"
	"time"

	"github.com/i-execute/GTG/tl"
	"syndicate/gtg/internal/domain"
	"syndicate/gtg/internal/middleware"
)

func (g *protection) scamBansEnabled(chat int64) bool {
	g.mu.Lock()
	defer g.mu.Unlock()
	return !g.NoScamBans[chat]
}

func (g *protection) setScamBans(chat int64, enabled bool) error {
	g.mu.Lock()
	defer g.mu.Unlock()
	if !g.NoScamBans[chat] == enabled {
		return nil
	}
	if g.NoScamBans == nil {
		g.NoScamBans = make(map[int64]bool)
	}
	set := func(on bool) {
		if on {
			delete(g.NoScamBans, chat)
		} else {
			g.NoScamBans[chat] = true
		}
	}
	set(enabled)
	if err := g.save(); err != nil {
		set(!enabled)
		return err
	}
	return nil
}

func excludedFromScamBans(chat int64, info chatSummary) bool {
	return chat == configuredID("REPORT_CHAT_ID") || strings.EqualFold(info.Username, "syndibase")
}

// Run before command throttling. Telegram's from_id identifies the sender,
// including when the message contains media or was forwarded from elsewhere.
func (e *Engine) scamBanMiddleware(next middleware.HandlerFunc) middleware.HandlerFunc {
	return func(ctx context.Context, ev *middleware.Event) error {
		if e.probe != 0 || ev.Kind != middleware.KindMessage || ev.UserID <= 0 || ev.Raw.Fields["edit_date"] != nil || ev.Raw.Fields["post"] == true {
			return next(ctx, ev)
		}
		chat := telegramChat(ev)
		if ev.Raw.Name == "messageService" {
			// Preserve opt-outs when Telegram upgrades a basic group.
			action, _ := ev.Raw.Fields["action"].(tl.Dynamic)
			if action.Name == "messageActionChatMigrateTo" && chat < 0 {
				if id, ok := asInt64(action.Fields["channel_id"]); ok && id > 0 {
					newChat := -1000000000000 - id
					if e.db != nil {
						if err := e.migrateWeekly(ctx, chat, newChat); err != nil {
							e.log.Warn("weekly migration failed", "err", err)
						}
					}
					if e.guard.scamBansEnabled(chat) {
						return next(ctx, ev)
					}
					if err := e.guard.setScamBans(newChat, false); err != nil {
						return err
					}
				}
			}
			return next(ctx, ev)
		}
		if chat >= 0 || ev.UserID == e.SelfID() || ev.UserID == e.accountID {
			return next(ctx, ev)
		}
		e.mu.RLock()
		info := e.chatMeta[ev.ChatID]
		sender := e.names[ev.UserID]
		e.mu.RUnlock()
		if sender.Bot || info.Kind == domain.ChatChannel {
			return next(ctx, ev)
		}
		sender.ID = ev.UserID
		if excludedFromScamBans(chat, info) || !e.guard.scamBansEnabled(chat) {
			return next(ctx, ev)
		}
		var found bool
		if err := e.db.QueryRowContext(ctx, "SELECT EXISTS(SELECT 1 FROM Scam WHERE id=?)", sender.ID).Scan(&found); err != nil {
			e.log.Warn("scam lookup failed", "error", err)
			return next(ctx, ev)
		}
		if !found {
			return next(ctx, ev)
		}
		// A burst or album produces several updates for the same member.
		key := fmt.Sprintf("scam-ban:%d:%d", chat, sender.ID)
		if _, busy := e.banning.LoadOrStore(key, struct{}{}); busy {
			return nil
		}
		defer e.banning.Delete(key)
		if _, done, _ := e.store.Get(ctx, key); done {
			return nil
		}
		if chat < -1000000000000 && info.Kind == "" {
			var meta struct {
				Type            domain.ChatKind
				Title, Username string
			}
			if err := e.api(ctx, "getChat", map[string]any{"chat_id": chat}, &meta); err != nil {
				return err
			}
			info.Title, info.Username = meta.Title, meta.Username
			if meta.Type != domain.ChatSupergroup || excludedFromScamBans(chat, info) {
				return next(ctx, ev)
			}
		}
		if !e.guard.scamBansEnabled(chat) {
			return next(ctx, ev)
		}
		var banned bool
		if err := e.api(ctx, "banChatMember", map[string]any{"chat_id": chat, "user_id": sender.ID}, &banned); err != nil || !banned {
			e.log.Warn("automatic scam ban failed", "chat", chat, "error", err)
			return nil
		}
		_ = e.store.Set(ctx, key, []byte("1"), 15*time.Second)
		if info.Title == "" {
			_ = e.api(ctx, "getChat", map[string]any{"chat_id": chat}, &info)
		}
		return e.sendChatHTML(ctx, chat, thread(ev), themedIcon(icons.Shield).HTML()+" <b>Автобан</b>\nПользователь "+sender.mention()+" заблокирован в чате «"+info.mention(chat)+"».\n<blockquote>Причина — запись в скам-базе SYNDICATE.</blockquote>")
	}
}

func (e *Engine) toggleScamBans(ctx context.Context, ev *middleware.Event, chat int64, enable bool) error {
	e.mu.RLock()
	info := e.chatMeta[ev.ChatID]
	e.mu.RUnlock()
	if info.Kind == domain.ChatChannel {
		return nil
	}
	say := func(text string) error { return e.sendChatHTML(ctx, chat, thread(ev), text) }
	var member struct {
		Status   string
		Restrict bool `json:"can_restrict_members"`
	}
	if err := e.api(ctx, "getChatMember", map[string]any{"chat_id": chat, "user_id": ev.UserID}, &member); err != nil {
		return say("Не удалось проверить права администратора чата.")
	}
	if member.Status != "administrator" && member.Status != "creator" {
		return say("Управлять автобаном могут только администраторы этого чата.")
	}
	if info.Title == "" {
		if err := e.api(ctx, "getChat", map[string]any{"chat_id": chat}, &info); err != nil {
			return err
		}
	}
	label := "В чате «" + info.mention(chat) + "» "
	if excludedFromScamBans(chat, info) {
		return say(themedIcon(icons.Info).HTML() + " " + label + "автобан всегда отключён.")
	}
	state := "выключен"
	if enable {
		member.Restrict = false
		if err := e.api(ctx, "getChatMember", map[string]any{"chat_id": chat, "user_id": e.SelfID()}, &member); err != nil || !member.Restrict {
			return say(themedIcon(icons.Warning).HTML() + " " + label + "мне нужны права на блокировку участников. Выдайте их и повторите команду.")
		}
		state = "включён"
	}
	if err := e.guard.setScamBans(chat, enable); err != nil {
		e.log.Error("save scam ban setting", "error", err)
		return say("Не удалось сохранить настройку. Попробуйте позже.")
	}
	return say(themedIcon(icons.Shield).HTML() + " <b>Защита от скамеров</b>\n" + label + "автобан по скам-базе <b>" + state + "</b>.")
}

func (info chatSummary) mention(chat int64) string {
	id := chat
	if chat < -1000000000000 {
		id = -chat - 1000000000000
	}
	return (groupInfo{ID: id, Title: info.Title, Username: info.Username}).mention()
}
