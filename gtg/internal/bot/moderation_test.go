package bot

import (
	"context"
	"io"
	"net/http"
	"strings"
	"testing"
	"time"

	"github.com/i-execute/GTG/tl"
	"syndicate/gtg/internal/middleware"
)

func restricted(target int64, permission string) tl.Dynamic {
	rights := map[string]any{"until_date": int32(0), permission: true}
	return dyn("channelParticipantBanned", map[string]any{"peer": dyn("peerUser", map[string]any{"user_id": target}), "kicked_by": int64(10), "date": int32(1), "banned_rights": dyn("chatBannedRights", rights)})
}

func TestBotModeration(t *testing.T) {
	db := testDB(t)
	ctx := context.Background()
	t.Setenv("TRACKED_CHATS", "-1000000000042")
	t.Setenv("GARANT_CHAT_ID", "-1000000000042")
	const chat int64 = -1000000000042
	e := &Engine{db: db, names: map[int64]person{10: {ID: 10, Name: "Admin"}}}
	e.roster.ids = map[int64]memberEntry{}
	for _, id := range []int64{10, 11, 12, 13} {
		e.roster.ids[id] = memberEntry{active: true, expires: time.Now().Add(time.Hour)}
	}
	now := time.Now()
	ts := int32(now.Unix())
	target := int64(777000)
	native := func(qts int32, before, after tl.Dynamic) {
		f := map[string]any{"channel_id": int64(42), "actor_id": int64(10), "user_id": target, "date": ts, "qts": qts, "prev_participant": before, "new_participant": after}
		ev := e.extractEvent(testObject(t, dyn("updateChannelParticipant", f)))
		if ev == nil || ev.UserID != target {
			t.Fatal("missing participant update")
		}
		if err := e.routeEvent(ctx, ev); err != nil {
			t.Fatal(err)
		}
	}
	member := dyn("channelParticipant", map[string]any{"user_id": target, "date": ts})
	mute, ban := restricted(target, "send_messages"), restricted(target, "view_messages")
	ev := &middleware.Event{ChatID: 42, UserID: 10, MessageID: 100, Text: "!мут @777000", Raw: dyn("message", map[string]any{"date": ts, "peer_id": dyn("peerChannel", map[string]any{"channel_id": int64(42)})})}
	if err := e.observe(ctx, ev); err != nil {
		t.Fatal(err)
	}
	native(1, member, mute)
	native(1, member, mute)
	native(2, mute, mute)
	native(3, mute, ban)
	ev.MessageID++
	ev.Text = "/ban @777000"
	if err := e.observe(ctx, ev); err != nil {
		t.Fatal(err)
	}
	native(4, ban, member)
	native(5, member, restricted(target, "send_media"))
	native(6, member, restricted(target, "send_plain"))
	native(7, member, ban)
	native(8, ban, mute)
	ev.MessageID++
	ev.Text = "глобан @777001"
	if err := e.observe(ctx, ev); err != nil {
		t.Fatal(err)
	}
	if err := e.recordModeration(ctx, ev, chat, 10, 777001, "ban", 0); err != nil {
		t.Fatal(err)
	}
	for _, phrase := range []string{"бан был вчера", "мут", "/ban", "бан @10", "!мут @bad"} {
		ev.Text = phrase
		ev.MessageID++
		if err := e.observe(ctx, ev); err != nil {
			t.Fatal(err)
		}
	}
	var count int
	if err := db.QueryRow("SELECT COUNT(*) FROM AdminModeration WHERE update_qts IS NOT NULL AND command_id IS NOT NULL").Scan(&count); err != nil || count != 2 {
		t.Fatal("unpaired", count, err)
	}
	if _, err := db.Exec("INSERT INTO Users(id,full_name) VALUES(11,'Added'),(12,'Talker'),(13,'Tie')"); err != nil {
		t.Fatal(err)
	}
	if _, err := db.Exec("INSERT INTO AdminStatsHistory(stat_date,user_id,msg_count,add_scammers_count,ban_count) VALUES(?,11,1,3,0),(?,12,14,0,0),(?,13,2,2,2)", now.In(moscow).Format(time.DateOnly), now.In(moscow).Format(time.DateOnly), now.In(moscow).Format(time.DateOnly)); err != nil {
		t.Fatal(err)
	}
	ev.MessageID++
	ev.Raw.Fields["reply_to"] = dyn("messageReplyHeader", map[string]any{"reply_to_msg_id": int32(44)})
	old := http.DefaultClient
	defer func() { http.DefaultClient = old }()
	calls := 0
	http.DefaultClient = &http.Client{Transport: mockTransport(func(r *http.Request) (*http.Response, error) {
		calls++
		if !strings.HasSuffix(r.URL.Path, "/deleteMessage") {
			t.Fatal("unexpected method")
		}
		status := 200
		if calls == 3 {
			status = 400
		}
		return &http.Response{StatusCode: status, Body: io.NopCloser(strings.NewReader(`{"ok":true,"result":true}`))}, nil
	})}
	if err := e.deleteForStats(ctx, ev); err != nil {
		t.Fatal(err)
	}
	ev.MessageID++
	if err := e.deleteForStats(ctx, ev); err == nil {
		t.Fatal("failed deletion")
	}
	for _, period := range []int{0, 1, 7} {
		text, rows, err := e.stats(ctx, now, period)
		if err != nil || len(rows) != 4 {
			t.Fatal(err, text)
		}
		if rows[3].messages != 0 || !strings.Contains(text, "(без смс)") || !strings.HasSuffix(text, "смс — 1 · внос — 4 · бан — 2 · мут — 2 · удаление — 1") || strings.Contains(text, " / 0 ") || strings.Contains(text, "</a> 0 смс") || !strings.Contains(text, "14 смс\n") {
			t.Fatal(text)
		}
		if rows[0].ID != 12 || rows[1].ID != 13 || rows[2].ID != 11 || rows[3].ID != 10 || rows[0].score() != 14 || rows[3].score() != 11 || !strings.Contains(text, "3 банов / 2 мутов / 1 удалено") {
			t.Fatal(rows, text)
		}
		if !strings.Contains(dailyPrompt("date", rows), "Talker, Tie") {
			t.Fatal("wrong daily leaders")
		}
	}
}

func TestIgnoreBotMessages(t *testing.T) {
	e := &Engine{}
	u := dyn("user", map[string]any{"id": int64(88), "bot": true, "bot_info_version": int32(1)})
	e.ingestUsersFromObject(testObject(t, dyn("updates", map[string]any{"updates": []any{}, "users": []any{u}, "chats": []any{}, "date": int32(1), "seq": int32(1)})))
	if !e.sender(88).Bot {
		t.Fatal("bot flag lost")
	}
	if err := e.routeEvent(context.Background(), &middleware.Event{Kind: middleware.KindMessage, UserID: 88, ChatID: 88, Text: "скам помощь"}); err != nil {
		t.Fatal(err)
	}
}

func TestModerationBoundaries(t *testing.T) {
	db := testDB(t)
	e := &Engine{db: db}
	ctx := context.Background()
	t.Setenv("TRACKED_CHATS", "-1000000000042,-1000000000043")
	const chat int64 = -1000000000042
	midnight := time.Date(2026, 12, 15, 0, 0, 0, 0, moscow).Unix()
	record := func(group, actor, at int64, msg, qts int32) {
		ev := &middleware.Event{MessageID: msg, Raw: dyn("message", map[string]any{"date": at})}
		if err := e.recordModeration(ctx, ev, group, actor, 777000, "ban", qts); err != nil {
			t.Fatal(err)
		}
	}
	record(chat, 10, midnight-1, 1, 0)
	record(chat, 10, midnight+1, 0, 2)
	record(chat, 11, midnight+1, 0, 3)
	record(chat-1, 10, midnight+1, 0, 2)
	record(chat-2, 10, midnight+1, 0, 2)
	record(chat, 10, midnight+33, 0, 4)
	record(chat, 10, midnight+66, 2, 0)
	var today, yesterday int
	if err := db.QueryRow("SELECT SUM(stat_date='2026-12-15'),SUM(stat_date='2026-12-14') FROM AdminModeration").Scan(&today, &yesterday); err != nil || today != 4 || yesterday != 1 {
		t.Fatal(today, yesterday, err)
	}
}

func TestBanOptionalReason(t *testing.T) {
	e := new(Engine)
	peer := dyn("peerChannel", map[string]any{"channel_id": int64(42)})
	e.media.remember(&middleware.Event{ChatID: 42, MessageID: 7, Raw: dyn("message", map[string]any{
		"peer_id": peer, "from_id": dyn("peerUser", map[string]any{"user_id": int64(777001)}),
	})})
	for _, reason := range []string{"", "\nпричина @999999", "\r\n@999999\nещё текст"} {
		for _, first := range []string{"бан @user", "бан @777000", "бан"} {
			t.Run(first+reason, func(t *testing.T) {
				action, fields := moderationCommand(first+reason, "ExampleBot")
				if action != "ban" || strings.Join(fields, " ") != first {
					t.Fatal(action, fields)
				}
				if first == "бан @user" {
					if !usernameRE.MatchString(identifier(fields[1])) {
						t.Fatal(fields)
					}
					return
				}
				ev := &middleware.Event{ChatID: 42, Raw: dyn("message", map[string]any{"peer_id": peer})}
				want := int64(777000)
				if first == "бан" {
					if got := e.commandTarget(context.Background(), ev, fields); got != 0 {
						t.Fatal("target from reason", got)
					}
					ev.Raw.Fields["reply_to"] = dyn("messageReplyHeader", map[string]any{"reply_to_msg_id": int32(7)})
					want = 777001
				}
				if got := e.commandTarget(context.Background(), ev, fields); got != want {
					t.Fatal(got, want)
				}
			})
		}
	}
}
