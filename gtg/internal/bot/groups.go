package bot

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/i-execute/GTG/tl"
	"syndicate/gtg/internal/middleware"
)

type protection struct {
	mu         sync.Mutex
	Chats      []int64        `json:"chats"`
	Blacklist  []int64        `json:"blacklist"`
	NoScamBans map[int64]bool `json:"no_scam_bans,omitempty"`
	Known      []int64        `json:"known_chats"`
}

func (g *protection) load() error {
	b, err := os.ReadFile(rootFile("anti_crash.json"))
	if err == nil {
		if err = json.Unmarshal(b, g); err != nil {
			return err
		}
	} else if !errors.Is(err, os.ErrNotExist) {
		return err
	}
	for _, raw := range strings.Split(os.Getenv("TRACKED_CHATS"), ",") {
		id, _ := strconv.ParseInt(strings.TrimSpace(raw), 10, 64)
		g.remember(id)
	}
	return nil
}
func (g *protection) remember(chat int64) {
	g.mu.Lock()
	defer g.mu.Unlock()
	if chat < 0 && !slices.Contains(g.Known, chat) {
		g.Known = append(g.Known, chat)
	}
}
func (g *protection) save() error {
	b, err := json.Marshal(g)
	if err != nil {
		return err
	}
	p := rootFile("anti_crash.json")
	if err = os.WriteFile(p+".tmp", b, 0600); err != nil {
		return err
	}
	return os.Rename(p+".tmp", p)
}
func (g *protection) state(chat, id int64) (bool, bool) {
	g.mu.Lock()
	defer g.mu.Unlock()
	return slices.Contains(g.Chats, chat), slices.Contains(g.Blacklist, id)
}
func (e *Engine) forbidden(ctx context.Context, ids []string) bool {
	var pending []string
	for _, id := range ids {
		if id == "5260615186980578434" || id == "5255847811936725393" {
			return true
		}
		if v, ok, _ := e.store.Get(ctx, "emoji:"+id); ok {
			if string(v) == "bad" {
				return true
			}
			continue
		}
		pending = append(pending, id)
	}
	for len(pending) > 0 {
		n := min(len(pending), 100)
		var result []struct {
			Set string `json:"set_name"`
			ID  string `json:"custom_emoji_id"`
		}
		if e.api(ctx, "getCustomEmojiStickers", map[string]any{"custom_emoji_ids": pending[:n]}, &result) != nil {
			return false
		}
		for _, s := range result {
			bad := strings.EqualFold(s.Set, "tg_emoji_crash_fixture") || strings.EqualFold(s.Set, "iiilllllliiii")
			status := "ok"
			if bad {
				status = "bad"
			}
			_ = e.store.Set(ctx, "emoji:"+s.ID, []byte(status), time.Hour)
			if bad {
				return true
			}
		}
		pending = pending[n:]
	}
	return false
}
func (e *Engine) removeUnsafe(ctx context.Context, chat, id int64) error {
	if id <= 0 || id == e.SelfID() || id == e.accountID {
		return nil
	}
	g := &e.guard
	g.mu.Lock()
	chats := []int64{chat}
	if !slices.Contains(g.Blacklist, id) {
		g.Blacklist = append(g.Blacklist, id)
		if err := g.save(); err != nil {
			g.mu.Unlock()
			return err
		}
		chats = append(chats, g.Chats...)
		chats = append(chats, g.Known...)
	}
	g.mu.Unlock()
	slices.Sort(chats)
	for _, dest := range slices.Compact(chats) {
		if dest >= 0 {
			continue
		}
		args := map[string]any{"chat_id": dest, "user_id": id, "until_date": time.Now().Add(time.Minute).Unix()}
		if err := e.api(ctx, "banChatMember", args, nil); err == nil {
			if err = e.api(ctx, "unbanChatMember", map[string]any{"chat_id": dest, "user_id": id, "only_if_banned": true}, nil); err != nil {
				e.log.Warn("temporary removal pending expiry")
			}
		}
	}
	return nil
}
func (e *Engine) inspect(ctx context.Context, ev *middleware.Event) (bool, error) {
	chat := telegramChat(ev)
	e.guard.remember(chat)
	if ev.Raw.Fields["fwd_from"] == nil && ev.Raw.Fields["edit_date"] == nil {
		cmd := strings.TrimSpace(ev.Text)
		if c := command(cmd, e.BotUsername()); c == "miku_off" || c == "miku_on" {
			return false, e.toggleWeekly(ctx, ev, c == "miku_on")
		}
		if strings.EqualFold(cmd, "+скам баны") || strings.EqualFold(cmd, "-скам баны") {
			return false, e.toggleScamBans(ctx, ev, chat, cmd[0] == '+')
		}
	}
	if strings.EqualFold(strings.Split(strings.Split(ev.Text, " ")[0], "@")[0], "/anti_crash") {
		m, err := e.GetChatMember(ctx, chat, ev.UserID)
		if err != nil || m.Status != "creator" && m.Status != "administrator" {
			return false, e.sendEventHTML(ctx, ev, "Нет прав администратора.", nil)
		}
		var bot struct {
			Restrict bool `json:"can_restrict_members"`
			Delete   bool `json:"can_delete_messages"`
		}
		if err = e.api(ctx, "getChatMember", map[string]any{"chat_id": chat, "user_id": e.SelfID()}, &bot); err != nil || !bot.Restrict || !bot.Delete {
			return false, e.sendEventHTML(ctx, ev, "Требуется право удалять сообщения и ограничивать участников.", nil)
		}
		if _, ok := e.accountPeers.ChannelByID(chat); !ok {
			var invite struct {
				Link string `json:"invite_link"`
			}
			if err = e.api(ctx, "createChatInviteLink", map[string]any{"chat_id": chat, "member_limit": 1, "expire_date": time.Now().Add(2 * time.Minute).Unix()}, &invite); err != nil {
				return false, e.sendEventHTML(ctx, ev, "Добавьте помощника в чат и повторите команду.", nil)
			}
			_, err = e.openGroup(ctx, e.account.Call, invite.Link, true)
			_ = e.api(ctx, "revokeChatInviteLink", map[string]any{"chat_id": chat, "invite_link": invite.Link}, nil)
			if err != nil {
				return false, err
			}
		}
		g := &e.guard
		g.mu.Lock()
		if !slices.Contains(g.Chats, chat) {
			g.Chats = append(g.Chats, chat)
		}
		err = g.save()
		g.mu.Unlock()
		if err != nil {
			return false, err
		}
		return false, e.sendEventHTML(ctx, ev, themedIcon(icons.Shield).HTML()+" Защита чата включена.", nil)
	}
	enabled, blocked := e.guard.state(chat, ev.UserID)
	if !enabled {
		return true, nil
	}
	var ids []string
	for _, ent := range objects(ev.Raw.Fields["entities"]) {
		if ent.Name == "messageEntityCustomEmoji" {
			ids = append(ids, fmt.Sprint(ent.Fields["document_id"]))
		}
	}
	media, _ := ev.Raw.Fields["media"].(tl.Dynamic)
	doc, _ := media.Fields["document"].(tl.Dynamic)
	for _, attr := range objects(doc.Fields["attributes"]) {
		if attr.Name == "documentAttributeSticker" || attr.Name == "documentAttributeCustomEmoji" {
			ids = append(ids, fmt.Sprint(doc.Fields["id"]))
			break
		}
	}
	if !blocked && !e.forbidden(ctx, ids) {
		return true, nil
	}
	_ = e.api(ctx, "deleteMessage", map[string]any{"chat_id": chat, "message_id": ev.MessageID}, nil)
	return false, e.removeUnsafe(ctx, chat, ev.UserID)
}
func (e *Engine) participant(ctx context.Context, ev *middleware.Event) error {
	chat := -ev.ChatID
	if ev.Raw.Name == "updateChannelParticipant" {
		chat -= 1000000000000
	}
	if chat == adminChat() {
		e.invalidateMembers()
	}
	if err := e.nativeModeration(ctx, ev, chat); err != nil {
		return err
	}
	p, _ := ev.Raw.Fields["new_participant"].(tl.Dynamic)
	if p.Name == "" || p.Name == "channelParticipantLeft" || p.Name == "channelParticipantBanned" {
		return nil
	}
	enabled, bad := e.guard.state(chat, ev.UserID)
	if !enabled {
		return nil
	}
	if bad {
		return e.removeUnsafe(ctx, chat, ev.UserID)
	}
	var info struct {
		Emoji string `json:"emoji_status_custom_emoji_id"`
	}
	if e.api(ctx, "getChat", map[string]any{"chat_id": ev.UserID}, &info) == nil && info.Emoji != "" && e.forbidden(ctx, []string{info.Emoji}) {
		return e.removeUnsafe(ctx, chat, ev.UserID)
	}
	return nil
}
func (e *Engine) watchGroups(ctx context.Context) {
	ticker := time.NewTicker(5 * time.Minute)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
		e.guard.mu.Lock()
		chats := slices.Clone(e.guard.Chats)
		e.guard.mu.Unlock()
		for _, chat := range chats {
			err := e.eachMember(ctx, e.account.Call, chat, func(user tl.Dynamic) error {
				id, _ := asInt64(user.Fields["id"])
				_, blocked := e.guard.state(chat, id)
				status, _ := user.Fields["emoji_status"].(tl.Dynamic)
				until, _ := asInt64(status.Fields["until"])
				if !blocked && (until == 0 || until > time.Now().Unix()) {
					for _, field := range []string{"document_id", "pattern_document_id"} {
						if v, ok := status.Fields[field]; ok && e.forbidden(ctx, []string{fmt.Sprint(v)}) {
							blocked = true
							break
						}
					}
				}
				if blocked {
					return e.removeUnsafe(ctx, chat, id)
				}
				return nil
			})
			if err != nil {
				e.log.Warn("group scan unavailable")
			}
		}
	}
}
func (e *Engine) eachMember(ctx context.Context, call groupCall, chat int64, visit func(tl.Dynamic) error) error {
	channel, ok := e.accountPeers.ChannelByID(chat)
	if !ok {
		return errors.New("unknown group")
	}
	for off := 0; ; {
		r, err := call(ctx, dyn("channels.getParticipants", map[string]any{"channel": channel, "filter": dyn("channelParticipantsRecent", nil), "offset": int32(off), "limit": int32(200), "hash": int64(0)}))
		if err != nil {
			return err
		}
		_ = e.accountPeers.Ingest(r)
		users := objects(r.Fields["users"])
		for _, u := range users {
			if err = visit(u); err != nil {
				return err
			}
		}
		n := len(objects(r.Fields["participants"]))
		if n < 200 {
			return nil
		}
		off += n
	}
}
