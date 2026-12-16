package bot

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"strings"
	"testing"

	"github.com/i-execute/GTG/entities"
	"github.com/i-execute/GTG/tl"
	"syndicate/gtg/internal/cache"
	"syndicate/gtg/internal/middleware"
	"syndicate/gtg/internal/rich"
)

func TestParserApprovalAndResult(t *testing.T) {
	const link = "https://t.me/+Example_Invite"
	ev := &middleware.Event{ChatID: 42, UserID: 42, Text: "Скампарс чат " + link}
	e := &Engine{store: cache.NewMemory(64), accountPeers: entities.New(), log: slog.Default()}
	approved := false
	left := 0
	ch := dyn("channel", map[string]any{"id": int64(714), "access_hash": int64(555), "title": "❄️ тест & чат"})
	rpc := func(ctx context.Context, q tl.Dynamic) (tl.Dynamic, error) {
		switch q.Name {
		case "messages.checkChatInvite":
			if approved {
				return dyn("chatInviteAlready", map[string]any{"chat": ch}), nil
			}
			return dyn("chatInvite", nil), nil
		case "messages.importChatInvite":
			return tl.Dynamic{}, errors.New("RPC 400 INVITE_REQUEST_SENT")
		case "channels.getFullChannel":
			return dyn("messages.chatFull", nil), nil
		case "channels.getParticipants":
			u := dyn("user", map[string]any{"id": int64(123456), "access_hash": int64(1)})
			return dyn("channels.channelParticipants", map[string]any{"users": []any{u, u}}), nil
		case "messages.search":
			return dyn("messages.messagesSlice", map[string]any{"count": int32(2)}), nil
		case "channels.leaveChannel":
			left++
			return tl.Dynamic{}, nil
		default:
			t.Fatal(q.Name)
			return tl.Dynamic{}, nil
		}
	}
	old := http.DefaultClient
	defer func() { http.DefaultClient = old }()
	sends, notifications := 0, 0
	var last string
	http.DefaultClient = &http.Client{Transport: mockTransport(func(r *http.Request) (*http.Response, error) {
		var f map[string]any
		if err := json.NewDecoder(r.Body).Decode(&f); err != nil {
			t.Fatal(err)
		}
		if opts, ok := f["link_preview_options"].(map[string]any); !ok || opts["is_disabled"] != true {
			t.Fatal("link previews enabled", r.URL.Path)
		}
		text := f["text"].(string)
		if _, _, err := rich.ParseHTML(text); err != nil {
			t.Fatal(text, err)
		}
		switch {
		case strings.HasSuffix(r.URL.Path, "/sendMessage"):
			if strings.Contains(text, "одобрена") {
				notifications++
				if !strings.Contains(text, `<b><a href="`+link+`">Тест чат</a></b>`) || !strings.Contains(text, ev.Text) {
					t.Fatal(text)
				}
			} else {
				sends++
				if !strings.Contains(text, "Подключаюсь") {
					t.Fatal(text)
				}
			}
		case strings.HasSuffix(r.URL.Path, "/editMessageText"):
			if f["message_id"] != float64(777) {
				t.Fatal(f)
			}
			last = text
		default:
			t.Fatal(r.URL.Path)
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(`{"ok":true,"result":{"message_id":777}}`))}, nil
	})}
	ctx := t.Context()
	if err := e.parseGroup(ctx, ev, rpc); err != nil || last != waitingApproval || sends != 1 || notifications != 0 {
		t.Fatal(err, last)
	}
	approved = true
	g, err := e.openGroup(ctx, rpc, link, false)
	if err != nil {
		t.Fatal(err)
	}
	e.notifyJoin(ctx, g)
	e.notifyJoin(ctx, g)
	if err = e.parseGroup(ctx, ev, rpc); err != nil || left != 1 || sends != 2 || notifications != 1 || !strings.Contains(last, "<blockquote expandable>123456</blockquote>\nВсего: 1") {
		t.Fatal(err, last, sends, notifications, left)
	}
	if err = e.parseGroup(ctx, ev, rpc); err != nil || left != 1 {
		t.Fatal("pre-existing membership", err, left)
	}
}

func TestParserLimits(t *testing.T) {
	for _, s := range []string{"скампарс чат 0 https://t.me/example", "скампарс чат https://t.me/example 10", "скампарс чат https://t.me/example?x", "скампарс чат 1000001 https://t.me/example"} {
		if _, n := parseTarget(s); n != 0 {
			t.Fatal(s)
		}
	}
	if _, n := parseTarget("скампарс чат 1000000 https://t.me/example"); n != 1000000 {
		t.Fatal(n)
	}
	if !fitsMessage("<b>"+strings.Repeat("я", 4096)+"</b>") || fitsMessage(strings.Repeat("я", 4097)) {
		t.Fatal("visible text limit")
	}
	if !strings.Contains(parserError(errors.New("INVITE_HASH_EXPIRED")), "приглашение отозвано") {
		t.Fatal("expired invite")
	}
}

func TestParserHistoryOnlyWhenUnavailable(t *testing.T) {
	e := &Engine{accountPeers: entities.New()}
	_ = e.accountPeers.Put(entities.Entity{Kind: entities.Channel, ID: 77, AccessHash: 77})
	for _, hidden := range []bool{false, true} {
		rpc := func(ctx context.Context, q tl.Dynamic) (tl.Dynamic, error) {
			switch q.Name {
			case "channels.getFullChannel":
				return dyn("messages.chatFull", map[string]any{"full_chat": dyn("channelFull", map[string]any{"participants_hidden": hidden})}), nil
			case "channels.getParticipant":
				return dyn("channels.channelParticipant", nil), nil
			case "channels.getParticipants":
				if hidden {
					t.Fatal("hidden list")
				}
				return dyn("channels.channelParticipants", nil), nil
			case "messages.getHistory":
				if !hidden {
					t.Fatal("empty list should stay empty")
				}
				author := dyn("peerUser", map[string]any{"user_id": int64(123456)})
				m := dyn("message", map[string]any{"id": int32(5), "from_id": author})
				return dyn("messages.messages", map[string]any{"messages": []any{m, m, dyn("messageService", nil)}}), nil
			default:
				t.Fatal(q.Name)
				return tl.Dynamic{}, nil
			}
		}
		ids, _, err := e.scanGroup(t.Context(), rpc, groupInfo{ID: 77}, 3, func(string) {})
		if err != nil || hidden && len(ids) != 1 || !hidden && len(ids) != 0 {
			t.Fatal(hidden, ids, err)
		}
	}
}

func TestParserLongResult(t *testing.T) {
	e := &Engine{store: cache.NewMemory(64), accountPeers: entities.New(), log: slog.Default()}
	ev := &middleware.Event{ChatID: 42, UserID: 42, Text: "скампарс чат 500 https://t.me/example_chat"}
	next := int64(1000000000)
	rpc := func(ctx context.Context, q tl.Dynamic) (tl.Dynamic, error) {
		switch q.Name {
		case "contacts.resolveUsername":
			return dyn("contacts.resolvedPeer", map[string]any{"chats": []any{dyn("channel", map[string]any{"id": int64(111), "access_hash": int64(1), "title": "example"})}}), nil
		case "channels.getFullChannel":
			return dyn("messages.chatFull", nil), nil
		case "channels.getParticipants":
			return tl.Dynamic{}, errors.New("CHAT_ADMIN_REQUIRED")
		case "messages.getHistory":
			var msgs []any
			for range 100 {
				next++
				msgs = append(msgs, dyn("message", map[string]any{"id": int32(next), "from_id": dyn("peerUser", map[string]any{"user_id": next})}))
			}
			return dyn("messages.messages", map[string]any{"messages": msgs}), nil
		default:
			t.Fatal(q.Name)
			return tl.Dynamic{}, nil
		}
	}
	old := http.DefaultClient
	defer func() { http.DefaultClient = old }()
	sends, files := 0, 0
	var last string
	http.DefaultClient = &http.Client{Transport: mockTransport(func(r *http.Request) (*http.Response, error) {
		if strings.HasSuffix(r.URL.Path, "/sendDocument") {
			files++
			f, h, err := r.FormFile("document")
			if err != nil {
				t.Fatal(err)
			}
			defer f.Close()
			data, err := io.ReadAll(f)
			if err != nil || h.Filename != "-1000000000111.txt" || !strings.HasSuffix(string(data), "\nВсего: 500") {
				t.Fatal(h.Filename, err)
			}
		} else {
			var f map[string]any
			if err := json.NewDecoder(r.Body).Decode(&f); err != nil {
				t.Fatal(err)
			}
			if strings.HasSuffix(r.URL.Path, "/sendMessage") {
				sends++
			} else if f["message_id"] != float64(777) {
				t.Fatal(f)
			}
			last = f["text"].(string)
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(`{"ok":true,"result":{"message_id":777}}`))}, nil
	})}
	if err := e.parseGroup(t.Context(), ev, rpc); err != nil || files != 1 || sends != 1 || !strings.Contains(last, "Найдено: 500. Список отправлен файлом.") {
		t.Fatal(err, last)
	}
}
