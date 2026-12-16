package bot

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/i-execute/GTG/tl"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"syndicate/gtg/internal/config"
	"syndicate/gtg/internal/middleware"
	"syndicate/gtg/internal/rich"
	"testing"
	"time"
	"unicode/utf16"
)

func TestHelpAndRouting(t *testing.T) {
	for _, s := range []string{"Скам помощь", "!скам хелп", "/help@ExampleBot", "хелп", ".помощь"} {
		cmd := command(s, "ExampleBot")
		switch cmd {
		case "скам помощь", "скам хелп", "help", "хелп", "помощь":
		default:
			t.Fatal(cmd)
		}
	}
	plain, _, err := rich.ParseHTML(help)
	if err != nil || len(utf16.Encode([]rune(plain))) > 4096 || strings.Count(help, "<blockquote expandable>") != 6 {
		t.Fatal(err)
	}
	if command("/help@AnotherBot", "ExampleBot") == "help" {
		t.Fatal("wrong bot")
	}
	for _, s := range []string{"+скам @user\nпричина", "-скм @123456", "+скам подозр @test\nпричина", "-админ @user", "+стафф текст\n{mention}"} {
		if _, ok := parseChange(s); !ok {
			t.Fatal(s)
		}
	}
	for _, s := range []string{"чек", "-скам список @123456", "-скам список\n123456", "+скам список @777000\nтест", "-скам @777000\nтекст", "+админ username", "+админ @one @two", "-скам @bad extra"} {
		if _, ok := parseChange(s); ok {
			t.Fatal(s)
		}
	}
	if dcEndpoint(4) != "149.154.167.91:443" {
		t.Fatal("wrong DC")
	}
}
func TestSchedule(t *testing.T) {
	at := time.Date(2026, 12, 14, 18, 0, 0, 0, time.UTC)
	if !nextReport(at.Add(-time.Second)).Equal(at) || !nextReport(at).Equal(at.Add(24*time.Hour)) {
		t.Fatal("wrong time")
	}
}
func testDB(t *testing.T) *sql.DB {
	t.Helper()
	sock := os.Getenv("SYNDICATE_TEST_SOCKET")
	if sock == "" {
		t.Skip("requires disposable local MySQL")
	}
	db, err := sql.Open("mysql", "root@unix("+sock+")/syndicate_test")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { db.Close() })
	db.SetMaxOpenConns(1)
	schema, err := os.ReadFile("testdata/schema.sql")
	if err != nil {
		t.Fatal(err)
	}
	for _, stmt := range strings.Split(string(schema), ";") {
		if strings.TrimSpace(stmt) != "" {
			if _, err = db.Exec(stmt); err != nil {
				t.Fatal(err)
			}
		}
	}
	for _, schema := range []string{"moderation.sql", "chat_messages.sql", "chat_coverage.sql"} {
		if _, err = db.Exec(strings.Replace(asset(schema), "CREATE TABLE", "CREATE TEMPORARY TABLE", 1)); err != nil {
			t.Fatal(err)
		}
	}
	return db
}
func TestLocalMySQL(t *testing.T) {
	db := testDB(t)
	var err error
	ctx := context.Background()
	if _, err = db.Exec("INSERT INTO Users(id,full_name) VALUES(1,'Admin')"); err != nil {
		t.Fatal(err)
	}
	e := &Engine{db: db, cfg: config.Config{AdminIDs: map[int64]struct{}{1: {}}}}
	ev := &middleware.Event{UserID: 1, ChatID: 1, Text: "+скам @example\nтест"}
	p := person{ID: 123456, Name: "Example", Username: "example"}
	e.roster.ids = map[int64]memberEntry{1: {active: true, expires: time.Now().Add(time.Hour)}, p.ID: {expires: time.Now().Add(time.Hour)}}
	c, _ := parseChange(ev.Text)
	if err = e.apply(ctx, ev, &c, p); err != nil {
		t.Fatal(err)
	}
	if err = e.apply(ctx, ev, &c, p); !errors.Is(err, errUnchanged) {
		t.Fatal(err)
	}
	text, _, err := e.check(ctx, p)
	if err != nil || !strings.Contains(text, "находится") {
		t.Fatal(text, err)
	}
	if _, err = db.Exec("UPDATE Scam SET reason='' WHERE id=?", p.ID); err != nil {
		t.Fatal(err)
	}
	_, image, err := e.check(ctx, p)
	if err != nil || image != "user_in_scam_db" {
		t.Fatal(image, err)
	}
	t.Setenv("TRACKED_CHATS", "-1000000000042,-1000000000043")
	e.chatMeta = map[int64]chatSummary{42: {Title: "QA <&", Username: "ExampleChat"}, 43: {Title: "Closed"}}
	stats, daily, err := e.stats(ctx, time.Now(), 1)
	if err != nil || len(daily) != 1 || daily[0].added != 1 || !strings.Contains(stats, "1 внес") {
		t.Fatal(stats, err)
	}
	if !strings.Contains(stats, "за 1 дн.") || !strings.Contains(stats, ">QA</a>") || !strings.Contains(stats, "https://t.me/c/43") {
		t.Fatal(stats)
	}
	if _, _, err = rich.ParseHTML(stats); err != nil {
		t.Fatal(err)
	}
	day := time.Now()
	expected, _, err := e.stats(ctx, day, 0)
	if err != nil || !strings.Contains(expected, "за день ") {
		t.Fatal(expected, err)
	}
	t.Setenv("SETTINGS_FILE", t.TempDir()+"/settings.env")
	t.Setenv("DAILY_STATS_OPENAI_API_KEY", "")
	t.Setenv("OPENAI_API_KEY", "")
	old := http.DefaultClient
	defer func() { http.DefaultClient = old }()
	var sent []string
	http.DefaultClient = &http.Client{Transport: mockTransport(func(req *http.Request) (*http.Response, error) {
		if !strings.HasSuffix(req.URL.Path, "/sendMessage") {
			t.Fatal(req.URL.Path)
		}
		var msg struct{ Text string }
		if err := json.NewDecoder(req.Body).Decode(&msg); err != nil {
			t.Fatal(err)
		}
		sent = append(sent, msg.Text)
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(`{"ok":true,"result":{}}`))}, nil
	})}
	for _, chat := range []int64{-1000000000042, -1000000000043} {
		if err = e.dailyTo(ctx, chat, 0, day); err != nil {
			t.Fatal(err)
		}
	}
	if len(sent) != 2 || sent[0] != expected || sent[1] != expected {
		t.Fatal("scheduled and manual reports differ")
	}
	http.DefaultClient = old
	c.add = false
	if err = e.apply(ctx, ev, &c, p); err != nil {
		t.Fatal(err)
	}
	for _, kind := range []string{"скам сотрудник", "скам подозр", "скам искл", "синди партнер", "стафф текст", "стафф аватар", "админ"} {
		for _, add := range []bool{true, false} {
			c.kind = kind
			c.add = add
			if kind == "админ" {
				e.probe = 1
			}
			if err = e.apply(ctx, ev, &c, p); err != nil {
				t.Fatal(kind, err)
			}
			if (kind == "скам подозр" || kind == "скам сотрудник") && add {
				c.reason = "повтор" + kind
				if err = e.apply(ctx, ev, &c, p); err != nil {
					t.Fatal(err)
				}
				var reason string
				if err = db.QueryRow("SELECT reason FROM "+map[string]string{"скам подозр": "suspicious_users_table", "скам сотрудник": "scam_partnership_table"}[kind]+" WHERE user_id=?", p.ID).Scan(&reason); err != nil || reason != c.reason || !c.updated {
					t.Fatal(reason, err)
				}
			}

		}
	}
	logs, err := e.logs(ctx, "1")
	if err != nil || !strings.Contains(logs, "add_scam") {
		t.Fatal("missing log", err)
	}
	if e.admin(ctx, p.ID) {
		t.Fatal("role change survived rollback")
	}
	e.probe = 0
	t.Setenv("REPORT_CHAT_ID", "-1000000000051")
	t.Setenv("REPORT_TOPIC_ID", "55")
	e.names = map[int64]person{1: {ID: 1, Name: "Admin", Username: "reporter"}}
	report := &middleware.Event{ChatID: 51, UserID: 1, MessageID: 100, Text: "@Example", Raw: tl.Dynamic{Fields: map[string]any{
		"peer_id":  tl.Dynamic{Name: "peerChannel", Fields: map[string]any{"channel_id": int64(51)}},
		"reply_to": tl.Dynamic{Fields: map[string]any{"forum_topic": true, "reply_to_msg_id": int32(55)}},
	}}}
	for i, text := range []string{"@Example", "@Example", "@example", "@reporter", "@123456"} {
		report.Text = text
		report.MessageID = int32(100 + max(i-1, 0))
		if err = e.enqueueReport(ctx, report); err != nil {
			t.Fatal(err)
		}
	}
	var count, unique int
	if err = db.QueryRow("SELECT COUNT(*),COUNT(DISTINCT LOWER(identifier)) FROM scam_reports_queue WHERE status='unchecked'").Scan(&count, &unique); err != nil || count != 3 || unique != 2 {
		t.Fatal(count, unique, err)
	}
	c = change{kind: "скам", add: true, batch: true, reason: "QA"}
	if err = e.apply(ctx, ev, &c, p); err != nil {
		t.Fatal(err)
	}
	if err = db.QueryRow("SELECT COUNT(*) FROM scam_reports_queue WHERE status='unchecked'").Scan(&count); err != nil || count != 0 {
		t.Fatal(count, err)
	}
	c.add = false
	if err = e.apply(ctx, ev, &c, p); err != nil {
		t.Fatal(err)
	}
	t.Setenv("ADMIN_CHAT_ID", "-1000000000042")
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		fmt.Fprint(w, `{"ok":true,"result":{"status":"member"}}`)
	}))
	defer server.Close()
	e.probe = 0
	e.cfg.BotToken = "test"
	e.botAPIBaseURL = server.URL
	e.httpClient = server.Client()
	for _, add := range []bool{true, false, true} {
		c = change{kind: "админ", add: add}
		if err = e.apply(ctx, ev, &c, p); err != nil {
			t.Fatal(err)
		}
		text, image, err := e.check(ctx, p)
		if err != nil || e.admin(ctx, p.ID) != add || (image == "user_is_scam_admin") != add || strings.Contains(text, "частью проекта") != add {
			t.Fatal(add, text, err)
		}
	}
	actor := &middleware.Event{UserID: p.ID}
	c = change{kind: "скам искл", add: true}
	if err = e.apply(ctx, actor, &c, person{ID: 777000}); err != nil {
		t.Fatal(err)
	}
	c = change{kind: "админ", add: true}
	if err = e.apply(ctx, actor, &c, person{ID: 777000}); !errors.Is(err, errProtected) {
		t.Fatal("non-owner elevated role", err)
	}

}

func TestProbePeer(t *testing.T) {
	e := Engine{probe: 42}
	ev := middleware.Event{Kind: middleware.KindMessage, UserID: 42, ChatID: 42, Raw: tl.Dynamic{Fields: map[string]any{}}}
	for _, name := range []string{"peerUser", "peerChannel", "peerChat", ""} {
		ev.Raw.Fields["peer_id"] = tl.Dynamic{Name: name, Fields: map[string]any{"user_id": int64(42), "channel_id": int64(42), "chat_id": int64(42)}}
		if e.accepts(&ev) != (name == "peerUser") {
			t.Fatal(name)
		}
	}
}

func TestLegacyResponses(t *testing.T) {
	for key := range messages {
		body := message(key, "bot_username", "ExampleBot")
		if _, _, err := rich.ParseHTML(body); err != nil {
			t.Errorf("%s: %v", key, err)
		}
	}
	for _, k := range []string{"скам", "админ", "скам искл", "синди партнер", "скам подозр", "скам сотрудник", "стафф текст", "стафф аватар"} {
		for _, add := range []bool{false, true} {
			c := change{kind: k, add: add}
			for _, unchanged := range []bool{false, true} {
				if messages[c.resultKey(unchanged)] == "" {
					t.Fatal(k, add, unchanged)
				}
			}
		}
	}
	if (change{kind: "скам искл"}).ownerOnly() {
		t.Fatal("database admins must have access")
	}
	if got := message("users.status_scam", "reason", "{mention}", "mention", "bad"); !strings.Contains(got, "{mention}") {
		t.Fatal(got)
	}
	if !strings.Contains(message("admin_staffs.text_saved", "mention", "bad"), "{mention}") {
		t.Fatal("placeholder lost")
	}
	if got := strings.Join(listIDs("777000 @777000 1234567, https://t.me/1234567 tg://openmessage?user_id=999999 https://t.me/c/123456/3 2026-12-14 id123456"), ","); got != "777000,1234567,999999" {
		t.Fatal(got)
	}
}

func TestReportLengths(t *testing.T) {
	t.Setenv("TRACKED_CHATS", strings.Repeat("-1000000000042,", 40))
	e := Engine{chatMeta: map[int64]chatSummary{42: {Title: strings.Repeat("𠀀", 100)}}}
	plain, _, err := rich.ParseHTML(e.trackedChats(context.Background()))
	if err != nil || !strings.Contains(plain, "…") || len(utf16.Encode([]rune(plain))) > 1100 {
		t.Fatal(err, len(plain))
	}
	if got := reportCaption(strings.Repeat("💎", 513)); got != "" {
		t.Fatal("oversized report must be sent separately")
	}
	short := "<blockquote>" + strings.Repeat("💎", 512) + "</blockquote>"
	if got := reportCaption(short); got != short {
		t.Fatal("short caption changed")
	}
}

func TestReportButtonRevision(t *testing.T) {
	const user int64 = 123456789012345
	first := reportButtonData(user, 0, 0)
	back := reportButtonData(user, 0, -1)
	if first == back {
		t.Fatal("repeated page has unchanged callback")
	}
	for _, data := range []string{first, back, reportButtonData(user, 0, 123), "reports:123456789012345:0"} {
		var owner int64
		var page int
		if _, err := fmt.Sscanf(data, "reports:%d:%d", &owner, &page); err != nil || owner != user || page != 0 || len(data) > 64 {
			t.Fatal(data, err)
		}
	}
}
