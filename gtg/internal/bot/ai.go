package bot

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/i-execute/GTG/tl"
	"html"
	"io"
	"mime/multipart"
	"net/http"
	"net/textproto"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"syndicate/gtg/internal/middleware"
)

func setting(key, fallback string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return fallback
}
func aiKey() string { return setting("SCAM_AI_API_KEY", os.Getenv("OPENAI_API_KEY")) }
func openAI(ctx context.Context, key, path, kind string, b []byte, out any) error {
	if key == "" {
		return errors.New("missing AI key")
	}
	ctx, cancel := context.WithTimeout(ctx, 180*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, "POST", "https://api.openai.com/v1/"+path, bytes.NewReader(b))
	if err != nil {
		return err
	}
	req.Header.Set("Authorization", "Bearer "+key)
	req.Header.Set("Content-Type", kind)
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return errors.New("AI service unavailable")
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		return fmt.Errorf("AI HTTP %d", resp.StatusCode)
	}
	return json.NewDecoder(io.LimitReader(resp.Body, 32<<20)).Decode(out)
}
func fileAI(ctx context.Context, path, mime string, b []byte, out any) error {
	var body bytes.Buffer
	w := multipart.NewWriter(&body)
	if path == "audio/transcriptions" {
		_ = w.WriteField("model", "whisper-1")
	}
	h := textproto.MIMEHeader{}
	h.Set("Content-Disposition", `form-data; name="file"; filename="source.`+strings.TrimPrefix(strings.SplitN(mime, "/", 2)[1], "x-")+`"`)
	h.Set("Content-Type", mime)
	part, err := w.CreatePart(h)
	if err != nil {
		return err
	}
	_, _ = part.Write(b)
	_ = w.Close()
	return openAI(ctx, aiKey(), path, w.FormDataContentType(), body.Bytes(), out)
}
func provenance(ctx context.Context, mime string, data []byte) string {
	switch mime {
	case "image/jpeg", "image/png", "image/webp", "image/gif", "application/pdf", "audio/mpeg", "audio/aac", "audio/wav", "audio/ogg", "audio/pcm", "audio/flac":
	default:
		return "SynthID/C2PA • формат не поддерживается"
	}
	var res struct {
		Results []struct {
			Type, Outcome, Issuer, Model string
			Validation                   string `json:"validation_state"`
		}
	}
	if fileAI(ctx, "content_provenance_checks", mime, data, &res) != nil || len(res.Results) == 0 {
		return "SynthID/C2PA • проверка недоступна"
	}
	var lines []string
	for _, item := range res.Results {
		if item.Type != "synthid" && item.Type != "c2pa" {
			continue
		}
		status := "неизвестно"
		switch item.Outcome {
		case "detected":
			status = "обнаружен"
		case "not_detected":
			status = "не обнаружен"
		}
		lines = append(lines, strings.TrimSpace(strings.Join([]string{strings.ToUpper(item.Type), status, item.Validation, item.Issuer, item.Model}, " ")))
	}
	return strings.Join(lines, "\n")
}

type analysis struct {
	Verdict, Reason string
	Facts, Missing  []string
	Amounts         []string `json:"loss_amounts"`
}

func analyze(ctx context.Context, text string, images [][]byte, add bool) (analysis, error) {
	var result analysis
	if len(text) > 480000 || len(images) > 21 || text == "" && len(images) == 0 {
		return result, errors.New("invalid material size")
	}
	prompt := "scam_analysis.txt"
	if add {
		prompt = "scam_add_reason.txt"
	}
	content := []map[string]string{{"type": "input_text", "text": text}}
	for _, b := range images {
		mime := http.DetectContentType(b)
		if !strings.HasPrefix(mime, "image/") {
			return result, errors.New("invalid image")
		}
		content = append(content, map[string]string{"type": "input_image", "detail": "high", "image_url": "data:" + mime + ";base64," + base64.StdEncoding.EncodeToString(b)})
	}
	payload := map[string]any{"model": setting("SCAM_AI_MODEL", "gpt-6-luna"), "store": false, "max_output_tokens": 2400, "reasoning": map[string]string{"effort": "medium"}, "instructions": asset("scam_context.txt") + "\n\n" + asset(prompt), "input": []any{map[string]any{"role": "user", "content": content}}, "text": map[string]any{"format": map[string]any{"type": "json_schema", "name": "scam_analysis", "strict": true, "schema": json.RawMessage(asset("schema.json"))}}}
	data, err := json.Marshal(payload)
	if err != nil {
		return result, err
	}
	var response struct {
		Status string
		Output []struct{ Content []struct{ Type, Text string } }
	}
	if err = openAI(ctx, aiKey(), "responses", "application/json", data, &response); err != nil {
		return result, err
	}
	if response.Status == "completed" {
		for _, o := range response.Output {
			for _, c := range o.Content {
				if c.Type != "output_text" || json.Unmarshal([]byte(c.Text), &result) != nil {
					continue
				}
				if verdicts[result.Verdict] == "" || len([]rune(result.Reason)) > 150 || result.Facts == nil || result.Missing == nil || add && strings.TrimSpace(result.Reason) == "" {
					return analysis{}, errors.New("invalid AI result")
				}
				if !add && result.Verdict == "insufficient" {
					result.Reason = ""
				}
				return result, nil
			}
		}
	}
	return result, errors.New("incomplete analysis")
}

var verdicts = map[string]string{
	"supports_scam": "Есть конкретные признаки скама в материалах",
	"suspicious":    "Есть подозрения, доказательств недостаточно",
	"insufficient":  "Оснований для причины вноса недостаточно",
}

func (a analysis) format() string {
	s := themed("🔎 <b>Анализ материалов</b>\n\n<b>Вывод:</b> ") + verdicts[a.Verdict]
	if a.Reason != "" {
		s += "\n\n<b>Вариант причины:</b>\n<code>" + html.EscapeString(a.Reason) + "</code>"
	}
	for _, part := range []struct {
		name   string
		values []string
		limit  int
	}{{"Что видно", a.Facts, 5}, {"Что не подтверждено", a.Missing, 4}} {
		if len(part.values) == 0 {
			continue
		}
		lines := make([]string, 0, part.limit)
		for _, v := range part.values[:min(len(part.values), part.limit)] {
			if r := []rune(v); len(r) > 160 {
				v = string(r[:157])
				if i := strings.LastIndexByte(v, ' '); i >= 0 {
					v = v[:i]
				}
				v += "…"
			}
			lines = append(lines, "• "+html.EscapeString(v))
		}
		s += "\n\n<b>" + part.name + ":</b>\n<blockquote expandable>" + strings.Join(lines, "\n") + "</blockquote>"
	}
	return s + "\n\n<i>Черновик для проверки администратором.</i>"
}
func audiovisual(ctx context.Context, data []byte, video bool) ([][]byte, string, error) {
	dir, err := os.MkdirTemp("", "syndicate-media-")
	if err != nil {
		return nil, "", err
	}
	defer os.RemoveAll(dir)
	src := filepath.Join(dir, "input")
	if err = os.WriteFile(src, data, 0600); err != nil {
		return nil, "", err
	}
	c, cancel := context.WithTimeout(ctx, 60*time.Second)
	defer cancel()
	run := func(args ...string) ([]byte, error) {
		return exec.CommandContext(c, "ffmpeg", append([]string{"-v", "error", "-nostdin", "-protocol_whitelist", "file,pipe", "-format_whitelist", "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,ogg,mp3,wav,aac,flac,avi,mpeg,mpegts", "-threads", "2", "-i", src, "-t", "300"}, args...)...).Output()
	}
	var photos [][]byte
	if video {
		_, err = run("-vf", "fps=2:start_time=0:round=up,scale=384:512:force_original_aspect_ratio=decrease,pad=384:512:(ow-iw)/2:(oh-ih)/2,tile=5x6", "-frames:v", "20", filepath.Join(dir, "%02d.jpg"))
		if err != nil {
			return nil, "", err
		}
		files, _ := filepath.Glob(filepath.Join(dir, "*.jpg"))
		for _, f := range files {
			b, err := os.ReadFile(f)
			if err != nil {
				return nil, "", err
			}
			photos = append(photos, b)
		}
	}
	audio, err := run("-vn", "-ac", "1", "-ar", "16000", "-f", "mp3", "pipe:1")
	if err != nil && len(photos) > 0 {
		return photos, "", nil
	}
	if err != nil || len(audio) == 0 {
		return nil, "", errors.New("audio unavailable")
	}
	var result struct{ Text string }
	if err = fileAI(ctx, "audio/transcriptions", "audio/mpeg", audio, &result); err != nil {
		if len(photos) > 0 {
			return photos, "Распознавание аудио недоступно.", nil
		}
		return nil, "", err
	}
	return photos, result.Text, nil
}

var htmlTags = regexp.MustCompile("(?s)<[^>]{1,500}>")

func (e *Engine) materials(ctx context.Context, ev *middleware.Event, text, target string) (string, [][]byte, error) {
	src, err := e.source(ctx, ev)
	if err != nil {
		return "", nil, err
	}
	submitted := ""
	if replyID(ev) != 0 {
		submitted, _ = src.Fields["message"].(string)
	}
	var attachments, visual, transcripts []map[string]any
	var captions []string
	items, err := e.album(ctx, ev, src)
	if err != nil {
		return "", nil, err
	}
	if ev.Raw.Fields["media"] != nil && replyID(ev) != 0 && (src.Fields["grouped_id"] == nil || src.Fields["grouped_id"] != ev.Raw.Fields["grouped_id"]) {
		extra, err := e.album(ctx, ev, ev.Raw)
		if err != nil {
			return "", nil, err
		}
		items = append(items, extra...)
	}
	var images [][]byte
	total := 0
	for _, m := range items {
		media, _ := m.Fields["media"].(tl.Dynamic)
		if media.Name != "messageMediaPhoto" && media.Name != "messageMediaDocument" {
			continue
		}
		caption, _ := m.Fields["message"].(string)
		if caption == ev.Text {
			caption = ""
		}
		if caption != "" && caption != submitted {
			captions = append(captions, caption)
		}
		b, mime, err := e.download(ctx, m)
		if err != nil {
			return "", nil, err
		}
		total += len(b)
		if total > 120<<20 {
			return "", nil, errors.New("album too large")
		}
		switch {
		case strings.HasPrefix(mime, "image/"):
			if len(b) > 20<<20 || len(visual) >= 10 {
				return "", nil, errors.New("too many images")
			}
			images = append(images, b)
			visual = append(visual, map[string]any{"label": fmt.Sprintf("Photo %d", len(images)), "caption": caption})
		case strings.HasPrefix(mime, "text/") && len(b) <= 2<<20:
			s := string(b)
			if mime == "text/html" {
				s = html.UnescapeString(htmlTags.ReplaceAllString(s, " "))
			}
			if len(attachments) >= 5 {
				return "", nil, errors.New("too many documents")
			}
			attachments = append(attachments, map[string]any{"text": s, "kind": mime, "caption": caption})
		case strings.HasPrefix(mime, "video/") || strings.HasPrefix(mime, "audio/"):
			frames, transcript, err := audiovisual(ctx, b, strings.HasPrefix(mime, "video/"))
			if err != nil {
				return "", nil, err
			}
			images = append(images, frames...)
			label := fmt.Sprintf("V%d", len(transcripts)+1)
			visual = append(visual, map[string]any{"label": label, "caption": caption, "sheets": len(frames), "interval_ms": 500})
			transcripts = append(transcripts, map[string]any{"video": label, "text": transcript})
		default:
			return "", nil, errors.New("unsupported attachment")
		}
	}
	if strings.TrimSpace(text+submitted) == "" && len(images)+len(attachments)+len(transcripts) == 0 {
		return "", nil, errors.New("empty input")
	}
	size := 0
	for _, b := range images {
		size += len(b)
	}
	if size > 30<<20 {
		return "", nil, errors.New("images too large")
	}
	data, err := json.Marshal(map[string]any{"operator_request": text, "case_context": target, "submitted_message": map[string]string{"text": submitted}, "album_captions": captions, "attachments": attachments, "visual_sources": visual, "video_transcripts": transcripts})
	if len([]rune(string(data))) > 120000 {
		return "", nil, errors.New("too much text")
	}
	return string(data), images, err
}

var aiTarget = regexp.MustCompile(`(?i)^(?:@?-?[0-9]{1,14}|@?[a-z][a-z0-9_]{3,31}|https?://t\.me/[a-z0-9_]{4,32}|tg://openmessage\?user_id=[0-9]{1,14})$`)

func parseAIAdd(text string) (target, context string, valid bool) {
	line, rest, _ := strings.Cut(text, "\n")
	fields := strings.Fields(line)
	if len(fields) < 2 {
		return "", "", false
	}
	fields = fields[2:]
	if len(fields) > 0 {
		first := fields[0]
		if aiTarget.MatchString(first) {
			target = first
			fields = fields[1:]
		} else if strings.ContainsAny(first, "@:/") || first[0] < 128 {
			return "", "", false
		}
	}
	return target, strings.TrimSpace(strings.Join(fields, " ") + "\n" + rest), true
}
func (e *Engine) ai(ctx context.Context, ev *middleware.Event, op string) error {
	say := func(text string) error { return e.sendEventHTML(ctx, ev, text, nil) }
	if op == "ai_img" {
		return e.miku(ctx, ev)
	}
	_, text, _ := strings.Cut(strings.ReplaceAll(ev.Text, "\n", " "), " ")
	add := op == "ai_add"
	target := ""
	if add {
		var valid bool
		target, text, valid = parseAIAdd(ev.Text)
		if !valid || target == "" && replyID(ev) == 0 {
			return say("Укажите пользователя или ответьте на сообщение.")
		}
		if target == "" {
			id, err := e.replyUser(ctx, ev)
			if err != nil {
				return say("Не удалось определить автора.")
			}
			target = fmt.Sprint(id)
		}
		person, err := e.resolveRecipient(ctx, target)
		if err != nil || person.ID == 0 {
			return say("Пользователь не найден.")
		}
		target = fmt.Sprint(person.ID)
	}
	text, images, err := e.materials(ctx, ev, text, target)
	if err != nil || text == "" && len(images) == 0 {
		return say("Не удалось прочитать материалы. Пришлите текст, фото, видео, TXT или HTML.")
	}
	result, err := analyze(ctx, text, images, add)
	if err != nil {
		return say("Не удалось завершить анализ. База не изменена.")
	}
	if add {
		return e.change(ctx, ev, change{kind: "скам", add: true, token: target, reason: result.Reason, proof: "Нету", reserve: "Нету"})
	}
	return say(result.format())
}
