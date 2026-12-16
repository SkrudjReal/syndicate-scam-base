package bot

import (
	"encoding/json"
	"io"
	"net/http"
	"strings"
	"testing"
	"time"

	"github.com/i-execute/GTG/schema"
	"github.com/i-execute/GTG/tl"
	"github.com/i-execute/GTG/tlpack"
)

func TestHomeWire(t *testing.T) {
	m, k := startView()
	for _, v := range []tl.Dynamic{m.BuildTL(), k.BuildTL()} {
		obj, err := tlpack.DynamicToObject(schema.BuiltinRegistry(), v)
		if err != nil {
			t.Fatal(err)
		}
		if _, err = tlpack.Encode(obj); err != nil {
			t.Fatal(err)
		}
	}
	if _, _, err := m.FallbackText(); err != nil {
		t.Fatal(err)
	}
}

func TestWeeklySpread(t *testing.T) {
	now := time.Date(2026, 12, 16, 19, 30, 0, 0, moscow)
	slots := map[time.Weekday]bool{}
	for id := int64(-1000000000100); id < -1000000000000; id++ {
		due := firstReminder(id, now)
		if due.Hour() < 10 || due.Hour() >= 21 || !due.After(now) || due.Sub(now) > 7*24*time.Hour || !firstReminder(id, now.UTC()).Equal(due) {
			t.Fatal(id, due)
		}
		slots[due.Weekday()] = true
	}
	if len(slots) != 7 {
		t.Fatal(slots)
	}
}

func TestWeeklyDelivery(t *testing.T) {
	db := testDB(t)
	if _, err := db.Exec(strings.Replace(weeklyTable, "CREATE TABLE", "CREATE TEMPORARY TABLE", 1)); err != nil {
		t.Fatal(err)
	}
	if _, err := db.Exec("INSERT INTO MikuReminders VALUES(-8,0,0),(-7,1,1),(-6,2,1)"); err != nil {
		t.Fatal(err)
	}
	t.Setenv("SETTINGS_FILE", "../../../settings.env")
	now := time.Date(2026, 12, 16, 12, 30, 0, 0, moscow)
	calls := 0
	sent := 0
	old := http.DefaultClient
	defer func() { http.DefaultClient = old }()
	http.DefaultClient = &http.Client{Transport: mockTransport(func(r *http.Request) (*http.Response, error) {
		calls++
		body := `{"ok":true,"result":true}`
		switch {
		case strings.HasSuffix(r.URL.Path, "/getChat"):
			var q struct {
				ID int64 `json:"chat_id"`
			}
			if err := json.NewDecoder(r.Body).Decode(&q); err != nil {
				t.Fatal(err)
			}
			if q.ID == -7 {
				body = `{"ok":true,"result":{"type":"supergroup"}}`
			} else if q.ID == -6 {
				body = `{"ok":true,"result":{"type":"channel"}}`
			} else {
				t.Fatal(q.ID)
			}
		case strings.HasSuffix(r.URL.Path, "/sendPhoto"):
			if r.FormValue("chat_id") != "-7" || !strings.Contains(r.FormValue("reply_markup"), "example_bot?start=donate") || r.FormValue("disable_notification") != "true" {
				t.Fatal("wrong recipient or markup")
			}
			sent++
		default:
			t.Fatal(r.URL.Path)
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(body))}, nil
	})}
	for i, at := range []time.Time{now.Add(-4 * time.Hour), now, now.Add(time.Minute), now.Add(6 * 24 * time.Hour), now.Add(7 * 24 * time.Hour)} {
		e := &Engine{db: db, botUsername: "example_bot"}
		if err := e.sendWeekly(t.Context(), at); err != nil {
			t.Fatal(err)
		}
		if calls != []int{0, 2, 3, 3, 5}[i] || sent != []int{0, 1, 1, 1, 2}[i] {
			t.Fatal(i, calls, sent)
		}
	}
}

func TestWeeklyOptOutMigration(t *testing.T) {
	db := testDB(t)
	if _, err := db.Exec(strings.Replace(weeklyTable, "CREATE TABLE", "CREATE TEMPORARY TABLE", 1)); err != nil {
		t.Fatal(err)
	}
	if _, err := db.Exec("INSERT INTO MikuReminders VALUES(-8,200,0),(-1000000000007,100,1)"); err != nil {
		t.Fatal(err)
	}
	e := &Engine{db: db}
	if err := e.migrateWeekly(t.Context(), -8, -1000000000007); err != nil {
		t.Fatal(err)
	}
	var ok bool
	if err := db.QueryRow("SELECT enabled=0 AND next_at=200 FROM MikuReminders WHERE chat_id=-1000000000007").Scan(&ok); err != nil || !ok {
		t.Fatal(ok, err)
	}
}
