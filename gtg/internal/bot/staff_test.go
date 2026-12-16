package bot

import (
	"context"
	"strings"
	"testing"
	"time"
	"unicode/utf16"

	"syndicate/gtg/internal/config"
	"syndicate/gtg/internal/middleware"
	"syndicate/gtg/internal/rich"
)

func TestStaffCaptionOnOrdinaryAccount(t *testing.T) {
	ctx := context.Background()
	db := testDB(t)
	e := &Engine{db: db, cfg: config.Config{AdminIDs: map[int64]struct{}{1: {}}}}
	p := person{ID: 777000, Name: "Telegram"}
	e.roster.ids = map[int64]memberEntry{p.ID: {expires: time.Now().Add(time.Hour)}}
	const head = "+стафф текст @777000\n"
	offset := len(utf16.Encode([]rune(head)))
	ev := &middleware.Event{UserID: 1, Text: head + "🌸 {mention}\nПример", Raw: dyn("message", map[string]any{"entities": []any{
		dyn("messageEntityCustomEmoji", map[string]any{"offset": offset, "length": 2, "document_id": rich.DefaultIcons.User.ID}),
		dyn("messageEntityBlockquote", map[string]any{"offset": offset + 13, "length": 6}),
	}})}
	c, ok := parseChange(ev.Text)
	if !ok {
		t.Fatal("command not recognized")
	}
	c.reason = staffText(ev)
	if err := e.apply(ctx, ev, &c, p); err != nil {
		t.Fatal(err)
	}
	text, image, err := e.check(ctx, p)
	if err != nil || image != "user_not_in_scam_db" || !strings.Contains(text, p.mention()) || !strings.Contains(text, "<blockquote>Пример</blockquote>") || !strings.Contains(text, "<tg-emoji") {
		t.Fatal(text, image, err)
	}
	if _, _, err := rich.ParseHTML(text); err != nil {
		t.Fatal(err)
	}

	// The cached chat membership can outlive a role removal.
	e.roster.ids[p.ID] = memberEntry{active: true, expires: time.Now().Add(time.Hour)}
	if _, err := db.Exec("INSERT INTO Scam(id,reason,admin) VALUES(?,?,1)", p.ID, "risk"); err != nil {
		t.Fatal(err)
	}
	text, image, err = e.check(ctx, p)
	if err != nil || image != "user_in_scam_db" || strings.Contains(text, "Пример") || !strings.Contains(text, "risk") {
		t.Fatal(text, image, err)
	}
	if _, err := db.Exec("DELETE FROM Scam WHERE id=?", p.ID); err != nil {
		t.Fatal(err)
	}
	if _, err := db.Exec("INSERT INTO ScamAdminActionLogs(admin_id,action,target_id) VALUES(1,'remove_scamdb_admin',?)", p.ID); err != nil {
		t.Fatal(err)
	}
	text, image, err = e.check(ctx, p)
	if err != nil || image != "user_not_in_scam_db" || strings.Contains(text, "Пример") {
		t.Fatal(text, image, err)
	}

	// An explicit assignment after demotion restores the caption only, even
	// when the text is identical and the chat membership cache is stale.
	if err := e.apply(ctx, ev, &c, p); err != nil {
		t.Fatal(err)
	}
	text, image, title, err := e.checkResult(ctx, p)
	if err != nil || image != "user_not_in_scam_db" || strings.Contains(title, "Админ") || !strings.Contains(text, "<tg-emoji") || !strings.Contains(text, "Пример") {
		t.Fatal(text, image, title, err)
	}
	if _, err := db.Exec("INSERT INTO ScamAdminActionLogs(admin_id,action,target_id) VALUES(1,'remove_scamdb_admin',?)", p.ID); err != nil {
		t.Fatal(err)
	}
	text, _, err = e.check(ctx, p)
	if err != nil || strings.Contains(text, "Пример") {
		t.Fatal("old caption visible", err)
	}
	c.reason = "Новая подпись {mention}"
	if err := e.apply(ctx, ev, &c, p); err != nil {
		t.Fatal(err)
	}
	text, image, err = e.check(ctx, p)
	if err != nil || image != "user_not_in_scam_db" || text != "Новая подпись "+p.mention() {
		t.Fatal(text, image, err)
	}
}
