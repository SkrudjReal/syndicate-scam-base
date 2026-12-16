package bot

import (
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"strings"
	"testing"

	"github.com/i-execute/GTG/entities"
	"syndicate/gtg/internal/middleware"
	"syndicate/gtg/internal/rich"
)

func emojiFixture(n int) *middleware.Event {
	var items []any
	for i := 0; i < n; i++ {
		items = append(items, dyn("messageEntityCustomEmoji", map[string]any{"offset": int32(i * 3), "length": int32(2), "document_id": int64(100 + i)}))
	}
	return &middleware.Event{UserID: 7, ChatID: 7, Text: strings.TrimSpace(strings.Repeat("🌸 ", n)), Raw: dyn("message", map[string]any{"entities": items})}
}

func TestEmojiSelection(t *testing.T) {

	for n := 1; n <= 3; n++ {
		ev := emojiFixture(n)
		picked := readEmojis(ev)
		if len(picked) != n {
			t.Fatal(n, picked)
		}
		text := cleanCheck("Example", picked, "")
		if strings.Count(text, `emoji-id="10`) != n || !strings.Contains(text, "Example") || !strings.Contains(text, "@syndicate_garant") {
			t.Fatal(text)
		}
		if _, _, err := rich.ParseHTML(text); err != nil {
			t.Fatal(err)
		}
		ev.Text += "x"
		if readEmojis(ev) != nil {
			t.Fatal("text accepted")
		}
	}
	if readEmojis(emojiFixture(4)) != nil || readEmojis(&middleware.Event{Text: "🌸"}) != nil {
		t.Fatal("invalid selection accepted")
	}
}

func TestDonateMenuAndSelection(t *testing.T) {
	db := testDB(t)
	e := &Engine{db: db, entities: entities.New()}
	ctx := t.Context()
	for _, s := range []string{emojiLedger, emojiDrafts, asset("emoji_profiles.sql")} {
		if _, err := db.Exec(strings.Replace(s, "CREATE TABLE", "CREATE TEMPORARY TABLE", 1)); err != nil {
			t.Fatal(err)
		}
	}
	t.Setenv("SETTINGS_FILE", "../../../settings.env")
	old := http.DefaultClient
	defer func() { http.DefaultClient = old }()
	var action string
	prompts := 0
	http.DefaultClient = &http.Client{Transport: mockTransport(func(r *http.Request) (*http.Response, error) {
		if strings.HasSuffix(r.URL.Path, "/sendMessage") {
			var msg struct {
				Text   string
				Markup json.RawMessage `json:"reply_markup"`
			}
			if err := json.NewDecoder(r.Body).Decode(&msg); err != nil {
				t.Fatal(err)
			}
			if _, _, err := rich.ParseHTML(msg.Text); err != nil {
				t.Fatal(err)
			}
			action = string(msg.Markup)
		} else {
			file, h, err := r.FormFile("animation")
			if err != nil {
				t.Fatal(err)
			}
			file.Close()
			if !strings.HasSuffix(r.URL.Path, "/sendAnimation") || r.FormValue("message_effect_id") == "" {
				t.Fatal(r.URL.Path)
			}
			if h.Filename == "miku-unlock.mp4" {
				prompts++
			}
			action = r.FormValue("reply_markup")
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(`{"ok":true}`))}, nil
	})}
	ev := &middleware.Event{UserID: 7, ChatID: 7, Text: "/start donate"}
	if handled, err := e.donateEvent(ctx, ev); err != nil || !handled || !strings.Contains(action, "emoji:buy") {
		t.Fatal(err, action)
	}
	var first int64
	for i, s := range styles {
		if err := e.previewEmoji(ctx, 7, 0, s.name, s.items); err != nil || strings.Contains(action, "emoji:apply:") || !strings.Contains(action, "emoji:buy") {
			t.Fatal(err, action)
		}
		if i == 0 {
			if err := db.QueryRow("SELECT version FROM EmojiDrafts WHERE user_id=7").Scan(&first); err != nil {
				t.Fatal(err)
			}
			if err := e.applyDraft(ctx, 7, first); err != nil {
				t.Fatal(err)
			}
		}
	}
	for _, id := range []int64{7, 8} {
		key := fmt.Sprint(id)
		receipt := &middleware.Event{UserID: id, Kind: kindStars, Raw: dyn("messageActionPaymentSentMe", map[string]any{
			"charge": dyn("paymentCharge", map[string]any{"id": key}), "currency": "XTR", "payload": []byte(emoji.payload(id)), "total_amount": int64(299),
		})}
		live := func() error { return e.processStars(ctx, receipt) }
		replay := func() error { return e.acceptPayment(ctx, id, key, false, emoji) }
		if id == 8 {
			live, replay = replay, live
		}
		if err := live(); err != nil {
			t.Fatal(err)
		}
		if err := replay(); err != nil {
			t.Fatal(err)
		}
	}
	if prompts != 2 {
		t.Fatal("expected one prompt per purchase", prompts)
	}
	if err := e.donateMenu(ctx, 7, false); err != nil || !strings.Contains(action, "emoji:try") || !strings.Contains(action, "emoji:apply:") {
		t.Fatal(err, action)
	}
	if err := e.startEmojiSetup(ctx, 7); err != nil {
		t.Fatal(err)
	}
	if ok, err := e.emojiInput(ctx, emojiFixture(3)); !ok || err != nil {
		t.Fatal(ok, err)
	}
	if ok, _ := e.emojiInput(ctx, emojiFixture(1)); ok {
		t.Fatal("setup not closed")
	}
	var version int64
	if err := db.QueryRow("SELECT version FROM EmojiDrafts WHERE user_id=7").Scan(&version); err != nil {
		t.Fatal(err)
	}
	for _, attempt := range [][2]int64{{7, first}, {8, version}} {
		if err := e.applyDraft(ctx, attempt[0], attempt[1]); err != nil {
			t.Fatal(err)
		}
	}
	var changed int
	if err := db.QueryRow("SELECT COUNT(*) FROM EmojiProfiles WHERE selection IS NOT NULL").Scan(&changed); err != nil || changed != 0 {
		t.Fatal("unpaid, stale or foreign draft applied", changed, err)
	}
	if err := e.applyDraft(ctx, 7, version); err != nil {
		t.Fatal(err)
	}
	base := cleanCheck("Example", nil, "")
	if e.personalCheck(ctx, 7, "Example") == base || e.personalCheck(ctx, 8, "Example") != base {
		t.Fatal("wrong owner")
	}
	if _, err := e.recordStars(ctx, 7, "7", true, emoji); err != nil {
		t.Fatal(err)
	}
	if e.personalCheck(ctx, 7, "Example") != base {
		t.Fatal("refunded profile active")
	}
}

func TestEmojiOfferPricing(t *testing.T) {
	for _, tc := range []struct {
		paid     bool
		amount   string
		discount bool
		count    int
	}{
		{false, "3.36", true, 2}, {false, "4.99", false, 2}, {false, "", false, 1}, {true, "3.36", false, 0},
	} {
		caption, rows := emojiOffer(tc.paid, tc.amount)
		if len(rows) != tc.count || strings.Contains(caption, "25%") != tc.discount || len(rows) > 0 && strings.Contains(rows[len(rows)-1][0]["text"], "−25%") != tc.discount {
			t.Fatal(caption, rows)
		}
		if tc.discount && (!strings.Contains(caption, "299 ⭐ ≈ $4.49") || !strings.Contains(caption, "$3.36")) {
			t.Fatal(caption)
		}
		if tc.paid && !strings.Contains(caption, "открыт") {
			t.Fatal(rows)
		}
		if _, _, err := rich.ParseHTML(caption); err != nil {
			t.Fatal(err)
		}
	}
}

func TestFittingEditsInPlace(t *testing.T) {
	old := http.DefaultClient
	defer func() { http.DefaultClient = old }()
	var methods []string
	http.DefaultClient = &http.Client{Transport: mockTransport(func(r *http.Request) (*http.Response, error) {
		var msg struct {
			ID            int32 `json:"message_id"`
			Text, Caption string
		}
		if err := json.NewDecoder(r.Body).Decode(&msg); err != nil || msg.ID != 42 {
			t.Fatal(err, msg.ID)
		}
		method := strings.TrimPrefix(r.URL.Path, "/bot/")
		methods = append(methods, method)
		status := 200
		if method == "editMessageCaption" && msg.Caption == "legacy" {
			status = 400
		}
		return &http.Response{StatusCode: status, Body: io.NopCloser(strings.NewReader(`{"ok":true}`))}, nil
	})}
	e := &Engine{}
	for _, text := range []string{"video", "legacy"} {
		if err := e.fitMessage(t.Context(), 7, 42, text, styleButtons()); err != nil {
			t.Fatal(err)
		}
	}
	if strings.Join(methods, ",") != "editMessageCaption,editMessageCaption,editMessageText" {
		t.Fatal(methods)
	}
}
