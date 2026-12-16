package bot

import (
	"github.com/i-execute/GTG/tl"
	"strings"
	"syndicate/gtg/internal/middleware"
	"syndicate/gtg/internal/rich"
	"testing"
)

func TestSecondaryUsername(t *testing.T) {
	r := dyn("contacts.resolvedPeer", map[string]any{
		"peer":  dyn("peerUser", map[string]any{"user_id": int64(42)}),
		"users": []any{dyn("user", map[string]any{"id": int64(43), "username": "alias"}), dyn("user", map[string]any{"id": int64(42), "username": "primary", "first_name": "A & B"})},
	})
	p, err := resolvedPerson(r, "alias")
	if err != nil || p.ID != 42 || p.Username != "alias" {
		t.Fatal(p, err)
	}
	r.Fields["peer"] = tl.Dynamic{Name: "peerUser", Fields: map[string]any{"user_id": int64(44)}}
	if _, err = resolvedPerson(r, "alias"); err == nil {
		t.Fatal("unrelated user accepted")
	}
	plain, ents, err := rich.ParseHTML(idCard(p))
	if err != nil || !strings.Contains(plain, "A B") || !strings.Contains(plain, "@42") || len(ents) < 4 {
		t.Fatal(plain, ents, err)
	}
}

func TestStoredUsername(t *testing.T) {
	db := testDB(t)
	e := &Engine{db: db}
	e.names = map[int64]person{42: {ID: 42, Name: "Example", partial: true}}
	if _, err := db.Exec("INSERT INTO Users(id,full_name,username) VALUES(42,'Example','ExampleAlias')"); err != nil {
		t.Fatal(err)
	}
	if err := e.observe(t.Context(), &middleware.Event{ChatID: 42, UserID: 42}); err != nil {
		t.Fatal(err)
	}
	for _, token := range []string{"@examplealias", "ExampleAlias", "https://t.me/EXAMPLEALIAS", "@42"} {
		p, err := e.resolve(t.Context(), token)
		if err != nil || p.ID != 42 || p.Name != "Example" {
			t.Fatal(token, p, err)
		}
	}
	if _, err := e.resolveRecipient(t.Context(), "@examplealias"); err == nil {
		t.Fatal("unverified recipient")
	}
	if _, err := db.Exec("INSERT INTO Users(id,full_name,username) VALUES(43,'Other','examplealias')"); err != nil {
		t.Fatal(err)
	}
	if _, err := e.resolve(t.Context(), "@examplealias"); err == nil {
		t.Fatal("ambiguous username")
	}
}

func TestIgnoreConflictingDotID(t *testing.T) {
	for _, input := range []string{".ид", " .ИД  @exampleuser", ".ид @777000"} {
		if got := command(input, ""); got != "" {
			t.Fatal(input, got)
		}
	}
	if command("ид", "") != "ид" || command(".айди @777000", "") != "айди @777000" || strings.Contains(help, ".ид ") {
		t.Fatal("ID commands or help changed unexpectedly")
	}
}

func TestCleanMention(t *testing.T) {
	for _, tc := range []struct{ raw, user, want string }{
		{"✨ 𝓵𝓲𝓴𝓾𝓵𝔂𝓪 🩵", "alias", "Likulya"},
		{"🔥катана рубUP", "", "Катана рубUP"},
		{"123 aBc test", "", "123 ABc test"},
		{"👨‍👩‍👧‍👦  𝙁𝗿𝗼𝘀𝘁 | ММ🔥", "", "Frost ММ"},
		{"И\u0306ван\u200b  Пётр\u202e", "", "Йван Пётр"},
		{"\u3164\u115f\u1160\u2800\ufe0f\u200d", "alias", "@alias"},
		{"1️⃣⭐️ • ™ &amp; !!!", "", "42"},
		{"\u0301\u0301", "bad<>", "42"},
		{"А" + strings.Repeat("\u0336", 500) + "ндрей", "", "Андрей"},
		{"李 明 １２３", "", "李 明 123"},
	} {
		p := person{ID: 42, Name: tc.raw, Username: tc.user}
		plain, ents, err := rich.ParseHTML(p.mention())
		if err != nil || plain != tc.want || len(ents) != 1 {
			t.Errorf("%q => %q want %q (%v)", tc.raw, plain, tc.want, err)
		}
	}
}
