package bot

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"path/filepath"
	"strings"
	"testing"

	"syndicate/gtg/internal/cache"
	"syndicate/gtg/internal/domain"
	"syndicate/gtg/internal/middleware"
)

func TestScamBanMessages(t *testing.T) {
	ctx := t.Context()
	t.Setenv("SETTINGS_FILE", filepath.Join(t.TempDir(), "settings.env"))
	t.Setenv("REPORT_CHAT_ID", "-1000000000051")
	db := testDB(t)
	if _, err := db.Exec("INSERT INTO Scam(id,reason,admin) VALUES (123456,'test',1)"); err != nil {
		t.Fatal(err)
	}
	e := &Engine{db: db, selfID: 1, log: slog.Default(), store: cache.NewMemory(64),
		names: map[int64]person{123456: {Name: "❄️ тест"}},
		chatMeta: map[int64]chatSummary{
			42: {Kind: domain.ChatSupergroup, Title: "❄️ наш чат", Username: "example_chat"},
			52: {Kind: domain.ChatSupergroup, Username: "Syndibase"},
			53: {Kind: domain.ChatChannel},
		}}
	const group int64 = -1000000000042
	var bans []int64
	var notes []string
	admin, rights, success := false, true, true
	old := http.DefaultClient
	defer func() { http.DefaultClient = old }()
	http.DefaultClient = &http.Client{Transport: mockTransport(func(r *http.Request) (*http.Response, error) {
		var f map[string]any
		if err := json.NewDecoder(r.Body).Decode(&f); err != nil {
			t.Fatal(err)
		}
		result := "true"
		switch filepath.Base(r.URL.Path) {
		case "banChatMember":
			if f["user_id"] != float64(123456) || f["until_date"] != nil {
				t.Fatal(f)
			}
			bans = append(bans, int64(f["chat_id"].(float64)))
			result = fmt.Sprint(success)
		case "sendMessage":
			if f["chat_id"] == float64(group) && f["message_thread_id"] != float64(5) {
				t.Fatal("wrong topic", f)
			}
			notes = append(notes, f["text"].(string))
		case "getChat":
			result = `{"title":"Test"}`
		case "getChatMember":
			status := "member"
			if admin {
				status = "administrator"
			}
			result = fmt.Sprintf(`{"status":"%s","can_restrict_members":%t}`, status, rights)
		default:
			t.Fatal(r.URL.Path)
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(`{"ok":true,"result":` + result + "}"))}, nil
	})}
	ev := &middleware.Event{Kind: middleware.KindMessage, ChatID: 42, UserID: 123456, Raw: dyn("message", map[string]any{
		"peer_id": dyn("peerChannel", nil), "reply_to": dyn("messageReplyHeader", map[string]any{"forum_topic": true, "reply_to_msg_id": int32(5)})})}
	handle := e.scamBanMiddleware(func(ctx context.Context, ev *middleware.Event) error {
		if telegramChat(ev) >= 0 || ev.Raw.Fields["edit_date"] != nil {
			return nil
		}
		_, err := e.inspect(ctx, ev)
		return err
	})
	run := func() {
		t.Helper()
		if err := handle(ctx, ev); err != nil {
			t.Fatal(err)
		}
	}
	for _, chat := range []int64{51, 52, 53} {
		ev.ChatID = chat
		run()
	}
	ev.ChatID = 42
	ev.Raw.Fields["peer_id"] = dyn("peerUser", nil)
	run()
	ev.Raw.Fields["peer_id"] = dyn("peerChannel", nil)
	ev.Raw.Fields["edit_date"] = true
	run()
	delete(ev.Raw.Fields, "edit_date")
	ev.UserID = 444444
	run()
	if len(bans) != 0 || len(notes) != 0 {
		t.Fatal(bans, notes)
	}
	ev.Text = "-скам баны"
	run()
	if !e.guard.scamBansEnabled(group) {
		t.Fatal("ordinary member disabled protection")
	}
	admin = true
	ev.Raw.Fields["fwd_from"] = true
	run()
	delete(ev.Raw.Fields, "fwd_from")
	if !e.guard.scamBansEnabled(group) {
		t.Fatal("forwarded toggle")
	}
	run()
	var restored protection
	if err := restored.load(); err != nil || restored.scamBansEnabled(group) || !restored.scamBansEnabled(-77) {
		t.Fatal("persistence", err)
	}
	if !strings.Contains(notes[len(notes)-1], `href="https://t.me/example_chat">Наш чат</a>`) {
		t.Fatal(notes)
	}
	ev.UserID = 123456
	ev.Text = ""
	run()
	if len(bans) != 0 {
		t.Fatal(bans)
	}
	ev.UserID = 444444
	ev.Text = "+СКАМ БАНЫ"
	rights = false
	run()
	if e.guard.scamBansEnabled(group) {
		t.Fatal("no bot rights")
	}
	rights = true
	run()
	if !e.guard.scamBansEnabled(group) {
		t.Fatal("not re-enabled")
	}
	ev.ChatID = 51
	run()
	if !strings.Contains(notes[len(notes)-1], "всегда отключён") {
		t.Fatal(notes)
	}
	ev.ChatID = 42
	ev.UserID = 123456
	ev.Text = "-скам баны"
	before := len(notes)
	success = false
	run()
	if len(notes) != before || len(bans) != 1 {
		t.Fatal("unconfirmed ban", notes, bans)
	}
	success = true
	ev.Text = ""
	ev.Raw.Fields["fwd_from"] = true
	run()
	run()
	if len(notes) != before+1 || len(bans) != 2 || bans[1] != group || !strings.Contains(notes[before], `href="tg://openmessage?user_id=123456">Тест</a>`) {
		t.Fatal(notes, bans)
	}
	ev.Raw = dyn("updateShortChatMessage", nil)
	ev.ChatID = 77
	run()
	if len(bans) != 3 || bans[2] != -77 {
		t.Fatal(bans)
	}
	if _, err := db.Exec("DELETE FROM Scam WHERE id=123456"); err != nil {
		t.Fatal(err)
	}
	ev.ChatID = 78
	run()
	if len(bans) != 3 {
		t.Fatal("removed user banned")
	}
}

func TestScamBanOptOutMigration(t *testing.T) {
	t.Setenv("SETTINGS_FILE", filepath.Join(t.TempDir(), "settings.env"))
	e := &Engine{}
	if err := e.guard.setScamBans(-77, false); err != nil {
		t.Fatal(err)
	}
	ev := &middleware.Event{ChatID: 77, UserID: 99, Kind: middleware.KindMessage, Raw: dyn("messageService", map[string]any{
		"peer_id": dyn("peerChat", nil), "action": dyn("messageActionChatMigrateTo", map[string]any{"channel_id": int64(44)})})}
	run := e.scamBanMiddleware(func(context.Context, *middleware.Event) error { return nil })
	if err := run(t.Context(), ev); err != nil || e.guard.scamBansEnabled(-1000000000044) {
		t.Fatal("lost opt-out", err)
	}
}
