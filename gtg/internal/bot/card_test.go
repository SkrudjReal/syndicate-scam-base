package bot

import (
	"bytes"
	"image/jpeg"
	"io"
	"net/http"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/i-execute/GTG/tl"
	"syndicate/gtg/internal/middleware"
)

func TestCardProducts(t *testing.T) {
	db := testDB(t)
	e := &Engine{db: db}
	ctx := t.Context()
	for _, s := range []string{emojiLedger, emojiCheckout, cryptoOrders, asset("emoji_profiles.sql")} {
		if _, err := db.Exec(strings.Replace(s, "CREATE TABLE", "CREATE TEMPORARY TABLE", 1)); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := db.Exec("INSERT INTO EmojiProfiles(user_id,nickname,product,editing_until) VALUES(7,'милашка','avatar',NOW()+INTERVAL 1 MINUTE)"); err != nil {
		t.Fatal(err)
	}
	if _, err := db.Exec("INSERT INTO EmojiPayments(charge_id,user_id) VALUES('legacy',7)"); err != nil {
		t.Fatal(err)
	}
	if got := e.personalCheck(ctx, 7, "Gleb"); strings.Contains(got, "милашка") {
		t.Fatal(got)
	}
	for _, p := range []product{emoji, label, avatar} {
		r := tl.Dynamic{Fields: map[string]any{"payload": []byte(p.payload(7)), "currency": "XTR", "total_amount": int64(299)}}
		if starsProduct(7, r) != p || starsProduct(8, r) != "" {
			t.Fatal(p)
		}
		if ok, err := e.reserveCheckout(ctx, 7, 9, p); err != nil || ok != (p != emoji) {
			t.Fatal(p, ok, err)
		}
		if p != emoji {
			if fresh, err := e.recordStars(ctx, 7, string(p), false, p); err != nil || !fresh {
				t.Fatal(err)
			}
		}
	}
	if _, err := db.Exec("INSERT INTO EmojiCryptoOrders(user_id,product,invoice_id,usd) VALUES(7,'avatar',1,3.36),(7,'emoji',2,3.36),(7,'label',3,3.36)"); err != nil {
		t.Fatal(err)
	}
	if _, err := e.cryptoOrder(ctx, 7, 2, "3.36", avatar); err == nil {
		t.Fatal("cross-product invoice")
	}
	if got := e.personalCheck(ctx, 7, "Gleb"); !strings.Contains(got, "(милашка)") || !strings.Contains(got, "Gleb") {
		t.Fatal(got)
	}
	if _, err := e.recordStars(ctx, 7, "label", true, ""); err != nil {
		t.Fatal(err)
	}
	if got := e.personalCheck(ctx, 7, "Gleb"); strings.Contains(got, "милашка") {
		t.Fatal(got)
	}
	for _, p := range []product{emoji, avatar} {
		if ok, err := e.hasPass(ctx, 7, p); !ok || err != nil {
			t.Fatal(p, err)
		}
	}
	if _, err := e.donateEvent(ctx, &middleware.Event{ChatID: 7, UserID: 7, Text: "/start"}); err != nil {
		t.Fatal(err)
	}
	var editing bool
	if err := db.QueryRow("SELECT editing_until IS NOT NULL FROM EmojiProfiles WHERE user_id=7").Scan(&editing); err != nil || editing {
		t.Fatal(editing, err)
	}
}

func TestCardRender(t *testing.T) {
	for _, s := range []string{"", "---", "<b>test", "test\u202e", "😉", strings.Repeat("x", 25)} {
		if validLabel(s) {
			t.Fatal(s)
		}
	}
	if !validLabel("милашка") {
		t.Fatal("label")
	}
	t.Setenv("SETTINGS_FILE", "../../../settings.env")
	src, err := os.ReadFile("../../../media/user_not_in_scam_db.jpg")
	if err != nil {
		t.Fatal(err)
	}
	photo, err := cropPortrait(src)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := cropPortrait([]byte("bad")); err == nil {
		t.Fatal("invalid jpeg")
	}
	var last []byte
	for _, shape := range []string{"circle", "square", "hex"} {
		data, err := renderCard(photo, shape)
		if err != nil || bytes.Equal(last, data) {
			t.Fatal(shape, err)
		}
		cfg, err := jpeg.DecodeConfig(bytes.NewReader(data))
		if err != nil || cfg.Width != 1774 || cfg.Height != 887 {
			t.Fatal(cfg, err)
		}
		last = data
	}
}

func TestCardDelivery(t *testing.T) {
	db := testDB(t)
	e := &Engine{db: db, names: map[int64]person{7: {ID: 7, Name: "Gleb"}}}
	e.roster.ids = map[int64]memberEntry{7: {expires: time.Now().Add(time.Hour)}}
	t.Setenv("SETTINGS_FILE", "../../../settings.env")
	for _, s := range []string{emojiLedger, asset("emoji_profiles.sql")} {
		if _, err := db.Exec(strings.Replace(s, "CREATE TABLE", "CREATE TEMPORARY TABLE", 1)); err != nil {
			t.Fatal(err)
		}
	}
	src, err := os.ReadFile("../../../media/user_not_in_scam_db.jpg")
	if err != nil {
		t.Fatal(err)
	}
	portrait, err := cropPortrait(src)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = db.Exec("INSERT INTO EmojiProfiles(user_id,product,editing_until,portrait) VALUES(7,'label',NOW()+INTERVAL 1 MINUTE,?)", portrait); err != nil {
		t.Fatal(err)
	}
	if _, err = db.Exec("INSERT INTO EmojiPayments(charge_id,user_id,product) VALUES('photo',7,'avatar'),('text',7,'label')"); err != nil {
		t.Fatal(err)
	}
	old := http.DefaultClient
	defer func() { http.DefaultClient = old }()
	sent := 0
	http.DefaultClient = &http.Client{Transport: mockTransport(func(r *http.Request) (*http.Response, error) {
		sent++
		f, h, err := r.FormFile("photo")
		if err != nil {
			t.Fatal(err)
		}
		defer f.Close()
		if !strings.HasSuffix(r.URL.Path, "/sendPhoto") || h.Filename != "check.jpg" || !strings.Contains(r.FormValue("caption"), "(милашка)") || !strings.Contains(r.FormValue("caption"), "Gleb") {
			t.Fatal(r.FormValue("caption"))
		}
		if _, err = jpeg.DecodeConfig(f); err != nil {
			t.Fatal(err)
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(`{"ok":true}`))}, nil
	})}
	ev := &middleware.Event{ChatID: 7, UserID: 7, Text: "милашка"}
	if ok, err := e.donateEvent(t.Context(), ev); !ok || err != nil {
		t.Fatal(ok, err)
	}
	if err = e.cardAction(t.Context(), 7, 1, "hex"); err != nil {
		t.Fatal(err)
	}
	if sent != 2 {
		t.Fatal(sent)
	}
}
