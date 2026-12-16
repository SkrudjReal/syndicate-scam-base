package bot

import (
	"bytes"
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"mime/multipart"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"syndicate/gtg/internal/middleware"
	"time"
)

// A newly authorised bot does not have private channel access hashes.
// Use the Bot API only for operations which need a Bot API chat ID.
func (e *Engine) api(ctx context.Context, method string, fields map[string]any, out any) error {
	return botJSON(ctx, e.cfg.BotToken, method, fields, out)
}

var badRequest = errors.New("Telegram rejected message")

func (e *Engine) request(ctx context.Context, method, contentType string, body io.Reader, out any) error {
	return requestBot(ctx, e.cfg.BotToken, method, contentType, body, out)
}
func (e *Engine) reserveAPI(ctx context.Context, method string, fields map[string]any, out any) error {
	token := os.Getenv("RESERVE_BOT_TOKEN")
	if token == "" {
		token = e.cfg.BotToken
	}
	return botJSON(ctx, token, method, fields, out)
}

func botJSON(ctx context.Context, token, method string, fields map[string]any, out any) error {
	if method == "sendMessage" || method == "editMessageText" {
		fields["link_preview_options"] = map[string]bool{"is_disabled": true}
	}
	data, err := json.Marshal(fields)
	if err != nil {
		return err
	}
	return requestBot(ctx, token, method, "application/json", bytes.NewReader(data), out)
}
func requestBot(ctx context.Context, token, method, contentType string, body io.Reader, out any) error {
	ctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, "POST", "https://api.telegram.org/bot"+token+"/"+method, body)
	if err != nil {
		return errors.New("invalid Telegram configuration")
	}
	req.Header.Set("Content-Type", contentType)
	r, err := http.DefaultClient.Do(req)
	if err != nil {
		return fmt.Errorf("%s unavailable", method)
	}
	defer r.Body.Close()
	if r.StatusCode == 400 {
		return fmt.Errorf("%s: %w", method, badRequest)
	}
	var envelope struct {
		Parameters struct {
			RetryAfter int `json:"retry_after"`
		}
		OK     bool
		Result json.RawMessage
	}
	if err = json.NewDecoder(r.Body).Decode(&envelope); err != nil {
		return err
	}
	if !envelope.OK {
		if envelope.Parameters.RetryAfter > 0 {
			return fmt.Errorf("FLOOD_WAIT_%d", envelope.Parameters.RetryAfter)
		}
		return fmt.Errorf("Telegram %s failed (%d)", method, r.StatusCode)
	}
	if out == nil {
		return nil
	}
	return json.Unmarshal(envelope.Result, out)
}

type memberEntry struct {
	active, bot bool
	expires     time.Time
}
type roster struct {
	mu         sync.Mutex
	ids        map[int64]memberEntry
	generation int
}

func adminChat() int64 { v, _ := strconv.ParseInt(os.Getenv("ADMIN_CHAT_ID"), 10, 64); return v }
func (e *Engine) invalidateMembers() {
	e.roster.mu.Lock()
	defer e.roster.mu.Unlock()
	e.roster.generation++
	clear(e.roster.ids)
}
func (e *Engine) member(ctx context.Context, id int64) (bool, error) {
	m, err := e.rosterMember(ctx, id)
	return m.active, err
}

func (e *Engine) rosterMember(ctx context.Context, id int64) (memberEntry, error) {
	if id <= 0 {
		return memberEntry{}, nil
	}
	r := &e.roster
	r.mu.Lock()
	existing, ok := r.ids[id]
	gen := r.generation
	r.mu.Unlock()
	if ok && time.Now().Before(existing.expires) {
		return existing, nil
	}
	m, err := e.GetChatMember(ctx, adminChat(), id)
	if err != nil {
		return memberEntry{}, err
	}
	r.mu.Lock()
	defer r.mu.Unlock()
	if r.ids == nil || len(r.ids) > 10000 {
		r.ids = make(map[int64]memberEntry)
	}
	entry := memberEntry{active: m.IsMember, bot: m.IsBot, expires: time.Now().Add(5 * time.Minute)}
	if r.generation == gen {
		r.ids[id] = entry
	}
	return entry, nil
}

func (e *Engine) photo(ctx context.Context, ev *middleware.Event, image, caption string, target int64) error {
	fields := map[string]string{"chat_id": strconv.FormatInt(telegramChat(ev), 10), "caption": caption, "parse_mode": "HTML"}
	if topic := thread(ev); topic != 0 {
		fields["message_thread_id"] = strconv.Itoa(int(topic))
	}
	if image == "user_not_in_scam_db" && target == ev.UserID && telegramChat(ev) == ev.UserID && strings.Contains(caption, "не числится в базе скамеров") {
		fields["reply_markup"] = `{"inline_keyboard":[[{"text":"Примерить стиль Мику","callback_data":"home:donate"}]]}`
	} else if image == "user_is_scam_admin" {
		var file string
		if err := e.db.QueryRowContext(ctx, "SELECT COALESCE(MAX(photo_file_id),'') FROM admin_staffs WHERE user_id=?", target).Scan(&file); err != nil {
			return err
		}
		if file != "" {
			fields["photo"] = file
		} else {
			var profile struct {
				Photos [][]struct {
					File string `json:"file_id"`
				}
			}
			if err := e.api(ctx, "getUserProfilePhotos", map[string]any{"user_id": target, "limit": 1}, &profile); err == nil && len(profile.Photos) > 0 && len(profile.Photos[0]) > 0 {
				sizes := profile.Photos[0]
				fields["photo"] = sizes[len(sizes)-1].File
			}
		}
	}
	var src io.Reader
	if image == "user_not_in_scam_db" && e.probe == 0 && target > 0 {
		if photo, err := e.cardPhoto(ctx, target); err == nil && photo != nil {
			return e.upload(ctx, "sendPhoto", "photo", "check.jpg", fields, bytes.NewReader(photo), nil)
		} else if err != nil && !errors.Is(err, sql.ErrNoRows) {
			e.log.Warn("card photo unavailable", "error", err)
		}
	}
	if fields["photo"] == "" {
		file, err := os.Open(filepath.Join(filepath.Dir(os.Getenv("SETTINGS_FILE")), "media", image+".jpg"))
		if err != nil {
			return err
		}
		defer file.Close()
		src = file
	}
	return e.upload(ctx, "sendPhoto", "photo", image+".jpg", fields, src, nil)
}
func (e *Engine) upload(ctx context.Context, method, kind, name string, fields map[string]string, src io.Reader, out any) error {
	var buf bytes.Buffer
	writer := multipart.NewWriter(&buf)
	for key, value := range fields {
		if err := writer.WriteField(key, value); err != nil {
			return err
		}
	}
	if src != nil {
		part, err := writer.CreateFormFile(kind, name)
		if err != nil {
			return err
		}
		if _, err = io.Copy(part, src); err != nil {
			return err
		}
	}
	if err := writer.Close(); err != nil {
		return err
	}
	return e.request(ctx, method, writer.FormDataContentType(), &buf, out)
}
