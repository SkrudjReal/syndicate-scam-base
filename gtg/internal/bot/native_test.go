package bot

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"slices"
	"strings"
	"testing"
	"time"
	"unicode/utf16"

	"github.com/i-execute/GTG/tl"
	"syndicate/gtg/internal/middleware"
	"syndicate/gtg/internal/rich"
)

func TestIconsMatchTelegramCatalog(t *testing.T) {
	v := reflect.ValueOf(icons)
	for i := 0; i < v.NumField(); i++ {
		icon := v.Field(i).Interface().(rich.CustomEmoji)
		entry, ok := rich.DefaultCatalog().ByID(icon.ID)
		if !ok || entry.Alt != icon.Fallback {
			t.Errorf("%s: catalog mismatch", v.Type().Field(i).Name)
		}
	}
	text, ents, err := rich.ParseHTML(help)
	if err != nil {
		t.Fatal(err)
	}
	count := 0
	units := utf16.Encode([]rune(text))
	for _, raw := range ents {
		ent := raw.(tl.Dynamic)
		if ent.Name != "messageEntityCustomEmoji" {
			continue
		}
		count++
		off, _ := asInt32(ent.Fields["offset"])
		ln, _ := asInt32(ent.Fields["length"])
		id, _ := asInt64(ent.Fields["document_id"])
		entry, ok := rich.DefaultCatalog().ByID(id)
		if !ok || entry.Alt != string(utf16.Decode(units[off:off+ln])) {
			t.Fatal("invalid custom emoji bounds")
		}
	}
	if count != 7 {
		t.Fatalf("got %d icons, expected %d", count, 7)
	}
}
func TestAIAddTarget(t *testing.T) {
	for _, s := range []string{"alice123", "@alice123", "http://t.me/alice123", "https://t.me/alice123", "@777000", "-1000000000012"} {
		target, context, ok := parseAIAdd("+скам аи " + s + " контекст")
		if !ok || target != s || context != "контекст" {
			t.Fatal(s, target, context)
		}
	}
	target, body, ok := parseAIAdd("+скм аи\nalice123 контекст")
	if !ok || target != "" || body != "alice123 контекст" {
		t.Fatal(target, body)
	}
	for _, bad := range []string{"@?", "https://not-telegram.invalid", "123oops", "@short!", "777000000000000000000"} {
		if _, _, ok = parseAIAdd("+скам аи " + bad); ok {
			t.Fatal("unsafe fallback", bad)
		}
	}
	if command("/check@ExampleBot @user", "ExampleBot") != "check @user" {
		t.Fatal("addressed command")
	}
	if _, ok := parseChange("-скам tg://openmessage?user_id=777000"); !ok {
		t.Fatal("deep link")
	}
}
func TestGuardPersistence(t *testing.T) {
	t.Setenv("SETTINGS_FILE", filepath.Join(t.TempDir(), "settings.env"))
	t.Setenv("TRACKED_CHATS", "-1001,-1002,-1001,44")
	var g protection
	if err := g.load(); err != nil {
		t.Fatal(err)
	}
	g.remember(-1003)
	g.remember(-1003)
	g.Chats = []int64{-1002}
	g.Blacklist = []int64{45}
	if err := g.save(); err != nil {
		t.Fatal(err)
	}
	var copy protection
	if err := copy.load(); err != nil {
		t.Fatal(err)
	}
	if !slices.Equal(copy.Known, []int64{-1001, -1002, -1003}) {
		t.Fatal(copy.Known)
	}
	if active, bad := copy.state(-1002, 45); !active || !bad {
		t.Fatal("state not restored")
	}
}
func TestMessageFormatting(t *testing.T) {
	prefix := "+стафф текст\n"
	off := len(utf16.Encode([]rune(prefix)))
	ev := &middleware.Event{Text: prefix + "🌍 <&", Raw: dyn("message", map[string]any{"entities": []any{dyn("messageEntityBold", map[string]any{"offset": off, "length": 2})}})}
	if got := staffText(ev); got != "<b>🌍</b> &lt;&amp;" {
		t.Fatal(got)
	}
	if got := proofLink(`<a href="https://t.me/c/123/44">test</a>`); got != `<a href="https://t.me/c/123/44">ссылка</a>` {
		t.Fatal(got)
	}
	if strings.Contains(proofLink("<script>"), "<") {
		t.Fatal("unescaped")
	}
}

type mockTransport func(*http.Request) (*http.Response, error)

func (m mockTransport) RoundTrip(r *http.Request) (*http.Response, error) { return m(r) }
func TestNativeAIAndCachedReport(t *testing.T) {
	t.Setenv("SETTINGS_FILE", filepath.Join(t.TempDir(), "settings.env"))
	t.Setenv("SCAM_AI_API_KEY", "test")
	t.Setenv("DAILY_STATS_OPENAI_API_KEY", "test")
	old := http.DefaultClient
	defer func() { http.DefaultClient = old }()
	calls := 0
	http.DefaultClient = &http.Client{Transport: mockTransport(func(req *http.Request) (*http.Response, error) {
		calls++
		var body string
		switch req.URL.Path {
		case "/v1/responses":
			var in map[string]any
			if json.NewDecoder(req.Body).Decode(&in) != nil || in["store"] != false || in["text"] == nil {
				t.Fatal("request contract")
			}
			body = fmt.Sprintf(`{"status":"completed","output":[{"content":[{"type":"output_text","text":%q}]}]}`, `{"verdict":"supports_scam","reason":"тест <&","facts":["факт"],"missing":[],"loss_amounts":[]}`)
		case "/v1/images/generations":
			body = `{"data":[{"b64_json":"aW1hZ2U="}]}`
		case "/v1/content_provenance_checks":
			body = `{"results":[{"type":"synthid","outcome":"detected"}]}`
		default:
			t.Fatalf("unexpected request %s", req.URL.Path)
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(body))}, nil
	})}
	ctx := context.Background()
	result, err := analyze(ctx, "test", nil, true)
	if err != nil || !strings.Contains(result.format(), "тест &lt;&amp;") {
		t.Fatal(err, result)
	}
	row := func(name string, n int) adminStat {
		return adminStat{person: person{Name: name}, deleted: n}
	}
	rows := []adminStat{row("First_User", 4), row("Second_User", 4), row("Third_User", 2)}
	prompt := dailyPrompt("01-01-2026", rows)
	if !strings.Contains(prompt, "First User, Second User") || strings.Contains(prompt, "Third") || prompt != dailyPrompt("01-01-2026", rows) {
		t.Fatal("leader selection")
	}
	e := Engine{}
	for range 2 {
		if string(e.dailyImage(ctx, prompt)) != "image" {
			t.Fatal("daily image")
		}
	}
	if !strings.Contains(provenance(ctx, "image/jpeg", []byte("test")), "обнаружен") || calls != 3 {
		t.Fatal("unexpected external calls", calls)
	}
}
func TestVideoSheet(t *testing.T) {
	if _, err := exec.LookPath("ffmpeg"); err != nil {
		t.Skip("no ffmpeg")
	}
	path := filepath.Join(t.TempDir(), "fixture.mp4")
	if output, err := exec.Command("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=64x64:d=1", "-c:v", "mpeg4", path).CombinedOutput(); err != nil {
		t.Fatal(err, string(output))
	}
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	t.Setenv("SCAM_AI_API_KEY", "")
	t.Setenv("OPENAI_API_KEY", "")
	frames, _, err := audiovisual(context.Background(), data, true)
	if err != nil || len(frames) != 1 {
		t.Fatal("video extraction", len(frames), err)
	}
}

func TestSyndicateEmojiEntities(t *testing.T) {
	for _, tc := range []struct {
		body string
		want []int64
	}{
		{themed(welcome), []int64{5316598530905753046, 5348442887317122089}},
		{message("addions.add_scam_added"), []int64{5348442887317122089, 5258500400918587241}},
		{message("addions.user_not_in_scam"), []int64{5350727663889708002}},
		{message("addions.scam_check_is_scam"), []int64{6136645776421426803, 5348449183739180542, 5348039246290644036, 5348558911563655592}},
		{message("addions.scam_check_is_suspicious"), []int64{6136330530116867116, 5447644880824181073, 5348465225442028247, 5350660864263350280, 5348558911563655592}},
		{message("addions.scam_check_is_not_scam"), []int64{6136304347996229631, 5348558911563655592}},
		{message("addions.scam_check_is_admin"), []int64{6136304347996229631, 5316598530905753046}},
	} {
		_, entities, err := rich.ParseHTML(tc.body)
		if err != nil {
			t.Fatal(err)
		}
		var got []int64
		for _, raw := range entities {
			ent := raw.(tl.Dynamic)
			if ent.Name == "messageEntityCustomEmoji" {
				id, _ := asInt64(ent.Fields["document_id"])
				got = append(got, id)
			}
		}
		if newYearActive(time.Now()) {
			for i, id := range tc.want {
				tc.want[i] = newYearIcons[id].ID
			}
			if tc.body == themed(welcome) {
				tc.want = append(tc.want, 5438629456707075929, 5438629456707075929)
			}
		}
		if !slices.Equal(got, tc.want) {
			t.Errorf("got %v, want %v", got, tc.want)
		}
	}
}

func TestNewYearTemplates(t *testing.T) {
	start := time.Date(2026, 12, 15, 0, 0, 0, 0, moscow)
	end := time.Date(2027, 1, 15, 0, 0, 0, 0, moscow)
	if newYearActive(start.Add(-1)) || !newYearActive(start) || !newYearActive(end.Add(-1)) || newYearActive(end) {
		t.Fatal("incorrect Moscow season boundaries")
	}
	const unknown = `<tg-emoji emoji-id="123">✅</tg-emoji>`
	if got := winterTemplate("📊" + unknown); got != `<tg-emoji emoji-id="5197576684961808524">🎆</tg-emoji>`+unknown {
		t.Fatal(got)
	}
	for k, body := range messages {
		if _, _, err := rich.ParseHTML(winterTemplate(strings.ReplaceAll(body, "{bot_username}", "example_bot"))); err != nil {
			t.Errorf("%s: %v", k, err)
		}
	}
}

func TestDailyPosterSubjects(t *testing.T) {
	rows := []adminStat{{person: person{ID: 1, Name: "🎄 𝓪𝓶𝓲𝓼𝓱𝓴𝓪"}, added: 1}, {person: person{ID: 42, Name: "✨"}, added: 1}}
	var miku, cat, dog bool
	for day := 0; day < 90; day++ {
		date := time.Date(2026, 12, 15+day, 0, 0, 0, 0, time.UTC).Format("02-01-2006")
		prompt := dailyPrompt(date, rows)
		if !strings.Contains(prompt, `"Amishka, 42"`) || strings.ContainsAny(prompt, "{}🎄✨") || strings.Contains(prompt, "Piapro / Vocaloid") {
			t.Fatal(date, prompt)
		}
		if day == 0 {
			t.Log(strings.Split(prompt, "\n")[2])
		}
		if strings.Contains(prompt, "One animal only") {
			if strings.Contains(prompt, "Miku") {
				t.Fatal(date, "mixed subjects")
			}
			dog = dog || strings.Contains(prompt, "corgi")
			cat = cat || strings.Contains(prompt, "kitten")
		} else if strings.Contains(prompt, "sole protagonist is Hatsune Miku") && strings.Contains(prompt, "accessories of ") {
			miku = true
		} else {
			t.Fatal(date, "missing subject")
		}
	}
	if !miku || !dog || !cat {
		t.Fatal(miku, dog, cat)
	}
}
