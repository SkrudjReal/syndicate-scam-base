package bot

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math/rand/v2"
	"net/http"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"syndicate/gtg/internal/middleware"
	"syndicate/gtg/internal/rich"
	"time"
	"unicode/utf16"
)

func (e *Engine) miku(ctx context.Context, ev *middleware.Event) error {
	var prompts []string
	if err := json.Unmarshal([]byte(asset("miku_prompts.json")), &prompts); err != nil {
		return err
	}
	key := os.Getenv("PIXAZO_API_KEY")
	if key == "" {
		return e.sendEventHTML(ctx, ev, "Не настроен ключ генерации изображений.", nil)
	}
	payload, _ := json.Marshal(map[string]any{"prompt": prompts[rand.IntN(len(prompts))], "num_steps": 8, "seed": rand.IntN(999999) + 1, "height": 1024, "width": 1024})
	ctx, cancel := context.WithTimeout(ctx, time.Minute)
	defer cancel()
	req, _ := http.NewRequestWithContext(ctx, "POST", "https://gateway.pixazo.ai/flux-1-schnell/v1/getData", bytes.NewReader(payload))
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Ocp-Apim-Subscription-Key", key)
	client := http.Client{CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	r, err := client.Do(req)
	if err != nil {
		return err
	}
	defer r.Body.Close()
	var result struct{ Output string }
	if r.StatusCode != 200 || json.NewDecoder(io.LimitReader(r.Body, 1<<20)).Decode(&result) != nil || !strings.HasPrefix(result.Output, "https://") {
		return e.sendEventHTML(ctx, ev, themed("❌ Не удалось сгенерировать изображение, попробуйте позже."), nil)
	}
	fields := map[string]any{"chat_id": telegramChat(ev), "photo": result.Output}
	if topic := thread(ev); topic != 0 {
		fields["message_thread_id"] = topic
	}
	return e.api(ctx, "sendPhoto", fields, nil)
}
func dailyPrompt(day string, rows []adminStat) string {
	var names []string
	var score int
	for _, row := range rows {
		points := row.score()
		if points == 0 {
			continue
		}
		if len(names) == 0 {
			score = points
		}
		if score != points {
			break
		}
		names = append(names, row.displayName())
	}
	if len(names) == 0 {
		return ""
	}
	var palette struct {
		Categories                               map[string][]string `json:"ART_CATEGORIES"`
		Scenes, Cameras, Palettes, Effects, Gags []string
	}
	if json.Unmarshal([]byte(asset("styles.json")), &palette) != nil {
		return ""
	}
	seed := sha256.Sum256([]byte(day))
	rng := rand.New(rand.NewChaCha8(seed))
	pick := func(v []string) string { return v[rng.IntN(len(v))] }
	category := pick([]string{"dogs", "anime", "cosplay", "cats"})
	subject := pick(palette.Categories[category])
	if category == "anime" || category == "cosplay" {
		var chars struct{ Characters map[string][]string }
		if json.Unmarshal([]byte(asset("daily_stats_characters.json")), &chars) != nil {
			return ""
		}
		var games []string
		for game, roster := range chars.Characters {
			if game != "Piapro / Vocaloid" && len(roster) > 0 {
				games = append(games, game)
			}
		}
		if len(games) == 0 {
			return ""
		}
		slices.Sort(games)
		game := pick(games)
		subject += fmt.Sprintf(" The sole protagonist is Hatsune Miku. Keep her unmistakable long turquoise twin-tails, teal eyes, black and red hair clips and headset microphone. Reimagine her outfit with the silhouette, fabrics, palette and signature accessories of %s from %s. Borrow only costume and scenery motifs. Preserve Miku's face and hair. No second character, no pets. Include a tiny leek charm.", pick(chars.Characters[game]), game)
	} else {
		subject += " One animal only. No human figures, humanoids, wigs, cosplay, idols or background characters."
	}
	values := map[string]string{"subject": subject, "gag": pick(palette.Gags), "scene": pick(palette.Scenes), "direction": strings.Join([]string{pick(palette.Cameras), pick(palette.Palettes), pick(palette.Effects)}, ", "), "leaders": strings.Join(names, ", "), "date": day}
	var pairs []string
	for k, v := range values {
		b, _ := json.Marshal(v)
		pairs = append(pairs, "{"+k+"}", string(b))
	}
	return strings.NewReplacer(pairs...).Replace(asset("daily_stats_image.txt"))
}
func (e *Engine) dailyImage(ctx context.Context, prompt string) []byte {
	key := setting("DAILY_STATS_OPENAI_API_KEY", os.Getenv("OPENAI_API_KEY"))
	if prompt == "" || key == "" {
		return nil
	}
	e.imageMu.Lock()
	defer e.imageMu.Unlock()
	model := setting("DAILY_STATS_MODEL", "gpt-image-2.6-sunburst")
	dir := rootFile(".cache/daily-stats")
	path := filepath.Join(dir, fmt.Sprintf("%x.jpg", sha256.Sum256([]byte(model+prompt+"medium-medium-1024x1536-v1"))))
	if b, err := os.ReadFile(path); err == nil && len(b) > 0 {
		return b
	}
	if e.failedPrompt == path && time.Now().Before(e.imageRetry) {
		return nil
	}
	e.failedPrompt = path
	e.imageRetry = time.Now().Add(15 * time.Minute)
	payload, _ := json.Marshal(map[string]any{"model": model, "prompt": prompt, "n": 1, "size": "1024x1536", "quality": "medium", "complexity": "medium", "output_format": "jpeg"})
	var result struct {
		Data []struct {
			B64 string `json:"b64_json"`
		}
	}
	if openAI(ctx, key, "images/generations", "application/json", payload, &result) != nil || len(result.Data) == 0 {
		return nil
	}
	image, err := base64.StdEncoding.DecodeString(result.Data[0].B64)
	if err != nil {
		return nil
	}
	if os.MkdirAll(dir, 0700) == nil && os.WriteFile(path+".tmp", image, 0600) == nil {
		_ = os.Rename(path+".tmp", path)
	}
	return image
}

// Preserve the full report (including both blockquotes) in a separate
// message when it exceeds Telegram's photo caption limit.
func reportCaption(text string) string {
	plain, _, err := rich.ParseHTML(text)
	if err != nil || len(utf16.Encode([]rune(plain))) > 1024 {
		return ""
	}
	return text
}
func (e *Engine) sendReport(ctx context.Context, chat int64, topic int32, day, text string, rows []adminStat) error {
	if b := e.dailyImage(ctx, dailyPrompt(day, rows)); len(b) > 0 {
		caption := reportCaption(text)
		f := map[string]string{"chat_id": fmt.Sprint(chat)}
		if caption != "" {
			f["caption"], f["parse_mode"] = caption, "HTML"
		}
		if topic != 0 {
			f["message_thread_id"] = fmt.Sprint(topic)
		}
		err := e.upload(ctx, "sendPhoto", "photo", "daily.jpg", f, bytes.NewReader(b), nil)
		if err == nil && caption != "" {
			return nil
		}
		if err != nil && !errors.Is(err, badRequest) {
			return err
		}
	}
	return e.sendChatHTML(ctx, chat, topic, text)
}

func (e *Engine) sendChatHTML(ctx context.Context, chat int64, topic int32, text string) error {
	f := map[string]any{"chat_id": chat, "text": text, "parse_mode": "HTML"}
	if topic != 0 {
		f["message_thread_id"] = topic
	}
	return e.api(ctx, "sendMessage", f, nil)
}
