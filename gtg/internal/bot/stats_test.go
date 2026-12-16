package bot

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"strings"
	"testing"
	"time"

	"github.com/i-execute/GTG/schema"
	"github.com/i-execute/GTG/tl"
	"github.com/i-execute/GTG/tlpack"
	"syndicate/gtg/internal/middleware"
)

func TestLongStatsPeriods(t *testing.T) {
	db := testDB(t)
	t.Setenv("ADMIN_CHAT_ID", "-1000000000051")
	t.Setenv("TRACKED_CHATS", "-1000000000042")
	e := &Engine{db: db, probe: 1, chatMeta: map[int64]chatSummary{42: {Title: "12345678901234💎XYZ"}}}
	e.cfg.BotToken = "test"
	e.roster.ids = map[int64]memberEntry{1: {active: true, expires: time.Now().Add(time.Hour)}}
	if _, err := db.Exec("INSERT INTO Users(id,full_name) VALUES(1,'Current'),(2,'Former')"); err != nil {
		t.Fatal(err)
	}
	now := time.Now().In(moscow)
	for i, offset := range []int{998, 999, 9998, 9999} {
		day := now.AddDate(0, 0, -offset).Format(time.DateOnly)
		if _, err := db.Exec("INSERT INTO AdminStatsHistory(stat_date,user_id,msg_count) VALUES(?,1,?),(?,2,99)", day, 1<<i, day); err != nil {
			t.Fatal(err)
		}
	}
	old := http.DefaultClient
	t.Cleanup(func() { http.DefaultClient = old })
	var sent struct{ Text string }
	http.DefaultClient = &http.Client{Transport: mockTransport(func(req *http.Request) (*http.Response, error) {
		switch {
		case strings.HasSuffix(req.URL.Path, "/getChatMember"):
			return &http.Response{StatusCode: 400, Body: io.NopCloser(strings.NewReader(`{"ok":false,"description":"Bad Request: member not found"}`))}, nil
		case strings.HasSuffix(req.URL.Path, "/sendMessage"):
			if err := json.NewDecoder(req.Body).Decode(&sent); err != nil {
				t.Fatal(err)
			}
			return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(`{"ok":true}`))}, nil
		default:
			t.Fatal(req.URL.Path)
			return nil, nil
		}
	})}
	for days, messages := range map[int]int{999: 1, 9999: 7} {
		ev := &middleware.Event{UserID: 1, ChatID: 1, Kind: middleware.KindMessage, Text: fmt.Sprintf("скам стата %d", days), Raw: dyn("updateShortMessage", nil)}
		if err := e.routeEvent(context.Background(), ev); err != nil {
			t.Fatal(err)
		}
		if !strings.Contains(sent.Text, fmt.Sprintf("за %d дн.", days)) || !strings.Contains(sent.Text, fmt.Sprintf("</a> %d смс", messages)) ||
			strings.Contains(sent.Text, "Former") || !strings.Contains(sent.Text, "12345678901234...</a>") {
			t.Fatal(sent.Text)
		}
	}
	if _, err := db.Exec("INSERT INTO AdminStatsHistory(stat_date,user_id,msg_count,add_scammers_count,ban_count,mute_count) VALUES(?,1,14,1,7,3),(?,1,6,0,0,0)", now.Format(time.DateOnly), now.AddDate(0, 0, -7).Format(time.DateOnly)); err != nil {
		t.Fatal(err)
	}
	for _, alias := range []string{"скам среднее", "скам стата среднее", "скам ср"} {
		for suffix, want := range map[string]string{"": "смс 2 / баны 1\n</blockquote>", " 10": "смс 2 / баны 1\n</blockquote>", " 30": "смс 1\n</blockquote>"} {
			sent.Text = ""
			ev := &middleware.Event{UserID: 1, ChatID: 1, Kind: middleware.KindMessage, Text: alias + suffix, Raw: dyn("updateShortMessage", nil)}
			if err := e.routeEvent(t.Context(), ev); err != nil || !strings.Contains(sent.Text, want) || !strings.Contains(sent.Text, "в сутки") {
				t.Fatal(ev.Text, sent.Text, err)
			}
		}
	}

}

func TestLongDailyReportKeepsFullTextAndThread(t *testing.T) {
	t.Setenv("SETTINGS_FILE", t.TempDir()+"/settings.env")
	t.Setenv("DAILY_STATS_OPENAI_API_KEY", "test")
	text := "<b>📊 Статистика админов</b>\n\n<blockquote>" + strings.Repeat("строка\n", 180) + "</blockquote>\n\n<b>📡 Отслеживаемые чаты:</b>\n<blockquote expandable>• Чат</blockquote>"
	old := http.DefaultClient
	t.Cleanup(func() { http.DefaultClient = old })
	var calls []string
	http.DefaultClient = &http.Client{Transport: mockTransport(func(req *http.Request) (*http.Response, error) {
		method := req.URL.Path[strings.LastIndex(req.URL.Path, "/")+1:]
		calls = append(calls, method)
		body := `{"ok":true}`
		switch method {
		case "generations":
			body = `{"data":[{"b64_json":"YWJj"}]}`
		case "sendPhoto":
			if req.FormValue("message_thread_id") != "7" || req.FormValue("caption") != "" {
				t.Fatal("wrong topic or truncated caption")
			}
		case "sendMessage":
			var sent map[string]any
			if err := json.NewDecoder(req.Body).Decode(&sent); err != nil || sent["text"] != text || sent["parse_mode"] != "HTML" || sent["message_thread_id"] != float64(7) {
				t.Fatal("report or topic changed", err)
			}
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(body))}, nil
	})}
	e := &Engine{}
	if err := e.sendReport(context.Background(), -1000000000042, 7, "14-12-2026", text, []adminStat{{person: person{Name: "Current"}, added: 1}}); err != nil {
		t.Fatal(err)
	}
	if strings.Join(calls, ",") != "generations,sendPhoto,sendMessage" {
		t.Fatal(calls)
	}
}

func TestStatsExcludeBots(t *testing.T) {
	db := testDB(t)
	t.Setenv("ADMIN_CHAT_ID", "-1000000000051")
	t.Setenv("TRACKED_CHATS", "")
	e := &Engine{db: db}
	e.cfg.BotToken = "test"
	e.httpClient = &http.Client{Transport: mockTransport(func(req *http.Request) (*http.Response, error) {
		var q struct {
			ID int64 `json:"user_id"`
		}
		if err := json.NewDecoder(req.Body).Decode(&q); err != nil {
			t.Fatal(err)
		}
		body := fmt.Sprintf(`{"ok":true,"result":{"status":"administrator","user":{"is_bot":%t}}}`, q.ID == 2)
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(body))}, nil
	})}
	if _, err := db.Exec("INSERT INTO Users(id,full_name) VALUES(1,'Robot'),(2,'Helper')"); err != nil {
		t.Fatal(err)
	}
	now := time.Now().In(moscow)
	if _, err := db.Exec("INSERT INTO AdminStatsHistory(stat_date,user_id,msg_count) VALUES(?,1,1),(?,2,100)", now.Format(time.DateOnly), now.Format(time.DateOnly)); err != nil {
		t.Fatal(err)
	}
	for _, days := range []int{0, 9999} {
		text, rows, err := e.stats(t.Context(), now, days)
		if err != nil || len(rows) != 1 || rows[0].ID != 1 || strings.Contains(text, "Helper") || !strings.Contains(text, "1. ") {
			t.Fatal(text, rows, err)
		}
	}
	if active, err := e.member(t.Context(), 2); err != nil || !active {
		t.Fatal("bot membership changed", err)
	}
	m := parseChannelParticipant(dyn("channels.channelParticipant", map[string]any{"participant": dyn("channelParticipantAdmin", nil), "users": []any{dyn("user", map[string]any{"id": int64(1)}), dyn("user", map[string]any{"id": int64(2), "bot": true})}}), 2)
	if !m.IsBot || !m.IsMember {
		t.Fatal(m)
	}
}

func TestChatAverageTable(t *testing.T) {
	for n, want := range map[int]int{1: 0, 5: 1, 14: 1, 15: 2, 17: 2} {
		if got := dailyMean(n, 10); got != want {
			t.Fatal(n, got)
		}
	}
	ctx := t.Context()
	db := testDB(t)
	t.Setenv("TRACKED_CHATS", "-1000000000042,-1000000000043,-1000000000044")
	t.Setenv("GARANT_CHAT_ID", "-1000000000044")
	now := time.Now().In(moscow)
	e := &Engine{db: db, names: map[int64]person{1: {ID: 1, Name: "test"}}, chatMeta: map[int64]chatSummary{42: {Title: "💎 𝓪lpha 🐵"}, 43: {Title: "💎", Username: "chat_alias"}, 44: {Title: "Excluded"}}}
	e.roster.ids = map[int64]memberEntry{1: {active: true, expires: now.Add(time.Hour)}}
	for _, day := range []time.Time{now.AddDate(0, 0, -1), now} {
		if err := e.startChatCoverage(ctx, day); err != nil {
			t.Fatal(err)
		}
	}
	for i, id := range []int64{42, 42, 42, 42, 42, 42, 42, 44} {
		ev := &middleware.Event{ChatID: id, UserID: 1, MessageID: int32(i + 1), Text: "hello", Raw: dyn("message", map[string]any{"peer_id": dyn("peerChannel", map[string]any{"channel_id": id})})}
		if err := e.observe(ctx, ev); err != nil {
			t.Fatal(err)
		}
	}
	text, data, err := e.statsReport(ctx, now, 7, true)
	if err != nil || len(data) != 1 || data[0].messages != 7 || strings.Contains(text, "Отслеживаемые") || strings.Contains(text, "смс 0") {
		t.Fatal(text, data, err)
	}
	msg, err := e.averageMessage(ctx, now, 7, data, text)
	if err != nil {
		t.Fatal(err)
	}
	raw := msg.BuildTL()
	if !strings.Contains(fmt.Sprint(raw), "по чатам · 7 дн.") || !strings.Contains(fmt.Sprint(raw), now.AddDate(0, 0, -1).Format("02.01.2006")) {
		t.Fatal(raw)
	}
	obj, err := tlpack.DynamicToObject(schema.BuiltinRegistry(), raw)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = tlpack.Encode(obj); err != nil {
		t.Fatal(err)
	}
	for _, block := range objects(raw.Fields["blocks"]) {
		if block.Name != "pageBlockTable" {
			continue
		}
		rows := objects(block.Fields["rows"])
		if len(rows) != 2 || strings.Contains(fmt.Sprint(rows), "Excluded") || !strings.Contains(fmt.Sprint(rows), "Alpha") || strings.Contains(fmt.Sprint(rows), "дн.") || strings.Contains(fmt.Sprint(rows), "💎") || !strings.Contains(fmt.Sprint(rows), "@chat_alias") {
			t.Fatal(rows)
		}
		cells := objects(rows[1].Fields["cells"])
		if len(cells) != 3 || cells[1].Fields["text"].(tl.Dynamic).Fields["text"] != "1" || cells[2].Fields["text"].(tl.Dynamic).Fields["text"] != "—" {
			t.Fatal(cells)
		}
		return
	}
	t.Fatal("missing table")
}
