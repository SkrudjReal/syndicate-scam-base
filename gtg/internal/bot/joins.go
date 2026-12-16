package bot

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"html"
	"regexp"
	"strings"
	"time"

	"github.com/i-execute/GTG/tl"
)

type groupCall func(context.Context, tl.Dynamic) (tl.Dynamic, error)
type groupInfo struct {
	ID                             int64
	Title, Username, Link, Command string
	Joined                         bool
}

var groupLink = regexp.MustCompile(`^https://t\.me/(?:(?:\+|joinchat/)[A-Za-z0-9_-]+|[A-Za-z][A-Za-z0-9_]{3,31})$`)
var invalidGroup = errors.New("invalid group link")

func (g groupInfo) mention() string {
	link := g.Link
	if !groupLink.MatchString(link) {
		link = fmt.Sprintf("https://t.me/c/%d", g.ID)
		if g.ID < 0 {
			link = fmt.Sprintf("tg://openmessage?chat_id=%d", g.ID)
		}
		if usernameRE.MatchString(g.Username) {
			link = "https://t.me/" + g.Username
		}
	}
	title := mentionName(g.Title, g.Username, g.ID)
	if title == fmt.Sprint(g.ID) {
		title = "Чат"
	}
	return fmt.Sprintf(`<b><a href="%s">%s</a></b>`, html.EscapeString(link), html.EscapeString(title))
}

func (g groupInfo) notification() string {
	text := themed("✅ Заявка на вступление в скам-тиму «") + g.mention() + "» одобрена!"
	if g.Command != "" {
		text += "\n\n<blockquote><code>" + html.EscapeString(g.Command) + "</code></blockquote>"
	}
	return text
}

// A private invite may not disclose the channel ID until approval.
func (e *Engine) openGroup(ctx context.Context, call groupCall, link string, join bool) (groupInfo, error) {
	g := groupInfo{Link: link}
	if !groupLink.MatchString(link) {
		return g, invalidGroup
	}
	target := strings.TrimPrefix(link, "https://t.me/")
	private := strings.HasPrefix(target, "+") || strings.HasPrefix(target, "joinchat/")
	var r tl.Dynamic
	var err error
	if private {
		args := map[string]any{"hash": strings.TrimPrefix(strings.TrimPrefix(target, "+"), "joinchat/")}
		r, err = call(ctx, dyn("messages.checkChatInvite", args))
		if err != nil {
			return g, err
		}
		if r.Name == "chatInviteAlready" {
			r = dyn("chats", map[string]any{"chats": []any{r.Fields["chat"]}})
		} else if join {
			r, err = call(ctx, dyn("messages.importChatInvite", args))
			if err != nil && strings.Contains(err.Error(), "USER_ALREADY_PARTICIPANT") {
				return e.openGroup(ctx, call, link, false)
			}
			g.Joined = err == nil
		} else {
			return g, nil
		}
	} else {
		r, err = call(ctx, dyn("contacts.resolveUsername", map[string]any{"flags": int32(0), "username": target}))
	}
	if err != nil {
		return g, err
	}
	_ = e.accountPeers.Ingest(r)
	for _, ch := range objects(r.Fields["chats"]) {
		id, _ := asInt64(ch.Fields["id"])
		if id <= 0 || ch.Name != "channel" {
			continue
		}
		g.Title, _ = ch.Fields["title"].(string)
		g.Username, _ = ch.Fields["username"].(string)
		if ch.Fields["left"] == true {
			if !join {
				return g, nil
			}
			channel, ok := e.accountPeers.ChannelByID(id)
			if !ok {
				return g, errors.New("CHANNEL_PRIVATE")
			}
			_, err = call(ctx, dyn("channels.joinChannel", map[string]any{"channel": channel}))
			if err != nil && !strings.Contains(err.Error(), "USER_ALREADY_PARTICIPANT") {
				return g, err
			}
			g.Joined = err == nil
		}
		g.ID = id
		return g, nil
	}
	return g, invalidGroup
}

type joinRequest struct {
	Command string
	Until   time.Time
}

const pendingKey = "parser:pending"

func (e *Engine) pending(ctx context.Context) map[string]joinRequest {
	requests := map[string]joinRequest{}
	if data, ok, _ := e.store.Get(ctx, pendingKey); ok {
		_ = json.Unmarshal(data, &requests)
	}
	return requests
}
func (e *Engine) savePending(ctx context.Context, requests map[string]joinRequest) {
	data, _ := json.Marshal(requests)
	if e.store.Set(ctx, pendingKey, data, 24*time.Hour) != nil {
		e.log.Warn("cannot save pending joins")
	}
}
func (e *Engine) trackJoin(ctx context.Context, link, command string) {
	e.joinMu.Lock()
	defer e.joinMu.Unlock()
	requests := e.pending(ctx)
	requests[link] = joinRequest{command, time.Now().Add(24 * time.Hour)}
	e.savePending(ctx, requests)
}
func (e *Engine) notifyJoin(ctx context.Context, g groupInfo) {
	e.joinMu.Lock()
	defer e.joinMu.Unlock()
	requests := e.pending(ctx)
	req, pending := requests[g.Link]
	if !pending && !g.Joined {
		return
	}
	if pending {
		g.Command = req.Command
		_ = e.store.Set(ctx, fmt.Sprintf("parser:temporary:%d", g.ID), []byte("1"), 24*time.Hour)
	}
	if e.api(ctx, "sendMessage", map[string]any{"chat_id": adminChat(), "text": g.notification(), "parse_mode": "HTML"}, nil) != nil {
		e.log.Warn("join notification failed")
		return
	}
	if pending {
		delete(requests, g.Link)
		e.savePending(ctx, requests)
	}
}

func (e *Engine) watchJoins(ctx context.Context) {
	ticker := time.NewTicker(30 * time.Second)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		case <-e.joinUpdate:
		}
		e.joinMu.Lock()
		requests := e.pending(ctx)
		e.joinMu.Unlock()
		for link, req := range requests {
			if time.Now().After(req.Until) {
				continue
			}
			g, err := e.openGroup(ctx, e.account.Call, link, false)
			if wait := parseFloodWait(err); wait > 0 {
				select {
				case <-ctx.Done():
					return
				case <-time.After(wait):
				}
				break
			}
			if err == nil && g.ID != 0 {
				e.notifyJoin(ctx, g)
			}
		}
	}
}
