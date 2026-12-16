package bot

import (
	"context"
	"database/sql"
	_ "embed"
	"errors"
	"fmt"
	"github.com/i-execute/GTG/tl"
	"html"
	"strconv"
	"strings"
	"syndicate/gtg/internal/middleware"
	"syndicate/gtg/internal/rich"
	"time"
)

//go:embed help.txt
var help string

//go:embed welcome.txt
var welcome string

func command(text, username string) string {
	t := strings.ToLower(strings.Join(strings.Fields(text), " "))
	if t == ".ид" || strings.HasPrefix(t, ".ид ") {
		return ""
	}
	if strings.HasPrefix(t, "/") {
		head, tail, _ := strings.Cut(t, " ")
		t = strings.TrimSpace(strings.TrimSuffix(head, "@"+strings.ToLower(username)) + " " + tail)
	}
	return strings.TrimPrefix(strings.TrimPrefix(strings.TrimPrefix(t, "!"), "."), "/")
}
func (e *Engine) accepts(ev *middleware.Event) bool {
	if e.probe == 0 {
		return true
	}
	if ev.UserID != e.probe || telegramChat(ev) != e.probe {
		return false
	}
	key := "peer_id"
	switch ev.Kind {
	case middleware.KindMessage:
		if ev.Raw.Name == "updateShortMessage" {
			return true
		}
	case middleware.KindCallback:
		key = "peer"
	default:
		return false
	}
	peer, _ := ev.Raw.Fields[key].(tl.Dynamic)
	return peer.Name == "peerUser" && peerID(peer) == e.probe
}

func (e *Engine) routeEvent(ctx context.Context, ev *middleware.Event) error {
	if !e.accepts(ev) {
		return nil
	}
	if ev.Kind == middleware.KindInlineQuery {
		return e.inline(ctx, ev)
	}
	if ev.Kind == middleware.KindChatMember {
		if e.probe == 0 {
			return e.participant(ctx, ev)
		}
		return nil
	}
	if ev.Kind == middleware.KindCallback {
		if (e.probe == 0 && (ev.Data == "report:report_confirm" || strings.HasPrefix(ev.Data, "dl_tag:"))) || strings.HasPrefix(ev.Data, "mdd:") {
			return e.callback(ctx, ev)
		}
		var owner int64
		var page int
		if _, err := fmt.Sscanf(ev.Data, "reports:%d:%d", &owner, &page); err == nil {
			if owner != ev.UserID {
				return e.AnswerCallback(ctx, ev.QueryID, "Откройте свои заявки", true)
			}
			return e.reports(ctx, ev, page)
		}
	}
	if ev.Kind != middleware.KindMessage || e.sender(ev.UserID).Bot {
		return nil
	}
	if e.probe == 0 && telegramChat(ev) < 0 {
		allowed, err := e.inspect(ctx, ev)
		if err != nil {
			return err
		}
		if !allowed {
			return nil
		}
	}
	if _, ok := ev.Raw.Fields["fwd_from"]; ok || ev.Raw.Fields["edit_date"] != nil {
		return nil
	}
	if err := e.observe(ctx, ev); err != nil {
		e.log.Warn("event indexing failed", "error", err)
	}
	if change, ok := parseChange(ev.Text); ok {
		return e.change(ctx, ev, change)
	}
	var text string
	var kb *rich.Keyboard
	var err error
	cmd := command(ev.Text, e.BotUsername())
	fields := strings.Fields(cmd)
	if len(fields) == 0 {
		return nil
	}
	if e.probe == 0 {
		if handled, err := e.special(ctx, ev, cmd); handled {
			return err
		}
	}
	if strings.HasPrefix(strings.TrimSpace(ev.Text), "/") && (fields[0] == "status" || fields[0] == "start") {
		cmd = fields[0]
	}
	if strings.HasPrefix(strings.TrimSpace(ev.Text), ".") && fields[0] == "айди" {
		return e.showID(ctx, ev, fields)
	}
	switch cmd {
	case "ai_check", "скам аи":
		if e.probe != 0 {
			return e.metadata(ctx, ev)
		}
		return nil
	case "скам помощь", "скам хелп", "скам команды", "help", "scam_help", "помощь", "хелп":
		text = themed(help)
	case "статус", "статус 👤", "status":
		if telegramChat(ev) != ev.UserID {
			return nil
		}
		p := e.sender(ev.UserID)
		p.ID = ev.UserID
		key := "users.status_self"
		if len(fields) > 1 && cmd == "status" {
			id, parseErr := strconv.ParseInt(identifier(fields[1]), 10, 64)
			if parseErr != nil || id <= 0 {
				return nil
			}
			p = person{ID: id}
			key = "users.status_target"
		}
		var reason string
		err = e.db.QueryRowContext(ctx, "SELECT COALESCE(reason,'') FROM Scam WHERE id=?", p.ID).Scan(&reason)
		status := message("users.status_clean")
		if errors.Is(err, sql.ErrNoRows) {
			err = nil
		} else if err == nil {
			status = message("users.status_scam", "reason", html.EscapeString(reason))
		}
		text = message(key, "mention", p.mention(), "status", status)
	case "ид":
		id := ev.UserID
		if replyID(ev) != 0 {
			id, err = e.replyUser(ctx, ev)
			if err != nil {
				return e.sendEventHTML(ctx, ev, "Не удалось определить автора.", nil)
			}
		}
		p := e.sender(id)
		p.ID = id
		text = message("users.id_result", "entity", p.mention(), "user_id", strconv.FormatInt(id, 10))
	case "скам заявки":
		return e.reports(ctx, ev, 0)
	case "админлист", "скамлист":
		if !e.admin(ctx, ev.UserID) {
			return nil
		}
		if cmd == "скамлист" {
			return e.scamList(ctx, ev)
		}
		text, err = e.adminList(ctx)
	case "dev", "developer", "info":
		text = themed(`<tg-emoji emoji-id="5305267075739037458">🍷</tg-emoji> Project minded-dev is <b><a href="https://t.me/velunae">@velunae</a></b>`)
		if telegramChat(ev) == ev.UserID {
			err = e.api(ctx, "sendMessage", map[string]any{"chat_id": ev.UserID, "text": text, "parse_mode": "HTML", "message_effect_id": "5159385139981059251"}, nil)
			if !errors.Is(err, badRequest) {
				return err
			}
			err = nil
		}
	case "start":
		if telegramChat(ev) != ev.UserID {
			return nil
		}
		text = themed(welcome)
		if err = e.photo(ctx, ev, "main", text, 0); !errors.Is(err, badRequest) {
			return err
		}
		err = nil
		kb = rich.NewKeyboard().Row(rich.NeutralURL("Чатик скам-базы", "https://t.me/syndibase", 0)).EnforceRestraint(1)
	case "скам лс", "мику лс", "бот лс":
		text = message("bot_pm.bot_pm", "bot_username", e.BotUsername())
	default:
		switch {
		case len(fields) >= 2 && fields[0] == "скам" && (fields[1] == "стата" || fields[1] == "среднее" || fields[1] == "ср"):
			args := fields[2:]
			average := fields[1] != "стата"
			if !average && len(args) > 0 && args[0] == "среднее" {
				average = true
				args = args[1:]
			}
			days := 1
			if average {
				days = 7
			}
			if len(args) > 0 {
				if args[0] == "неделя" {
					days = 7
				} else {
					days, _ = strconv.Atoi(args[0])
				}
			}
			if len(args) == 1 && args[0] == "0" {
				text = "Укажите количество дней больше 0."
			} else if days < 1 || days > 9999 || len(args) > 1 {
				text = "Укажите число дней от 1 до 9999."
			} else {
				if cmd == "скам стата" && e.probe == 0 {
					return e.dailyTo(ctx, telegramChat(ev), thread(ev), time.Now())
				}
				if cmd == "скам стата" {
					days = 0
				}
				now := time.Now()
				text, admins, err := e.statsReport(ctx, now, days, average)
				if err != nil {
					return err
				}
				if average && e.probe == 0 {
					msg, err := e.averageMessage(ctx, now, days, admins, text)
					if err != nil {
						return err
					}
					return e.sendEventRich(ctx, ev, msg, nil)
				}
				return e.sendChatHTML(ctx, telegramChat(ev), thread(ev), text)
			}
		case fields[0] == "чек" || fields[0] == "скам" || fields[0] == "check" ||
			(telegramChat(ev) == ev.UserID && len(fields) == 1 && (strings.HasPrefix(cmd, "@") || numericID(cmd) || usernameRE.MatchString(identifier(cmd)))):
			token := strconv.FormatInt(ev.UserID, 10)
			if len(fields) > 2 {
				return nil
			}
			if len(fields) == 1 && replyID(ev) != 0 && (cmd == "скам" || cmd == "чек" || cmd == "check") {
				id, err := e.replyUser(ctx, ev)
				if err != nil {
					return e.sendEventHTML(ctx, ev, "Не удалось определить автора.", nil)
				}
				token = strconv.FormatInt(id, 10)
			} else if len(fields) == 2 {
				token = fields[1]
			} else if cmd != "check" && cmd != "чек" && cmd != "скам" {
				token = cmd
			}
			var p person
			p, err = e.resolve(ctx, token)
			if errors.Is(err, sql.ErrNoRows) {
				text = message("addions.username_not_found", "link", html.EscapeString(identifier(token)))
				err = nil
			} else if err == nil {
				var image string
				text, image, err = e.check(ctx, p)
				if plain, _, parseErr := rich.ParseHTML(text); err == nil && parseErr == nil && len([]rune(plain)) <= 1024 {
					if err = e.photo(ctx, ev, image, text, p.ID); !errors.Is(err, badRequest) {
						return err
					}
					err = nil
				}
			}
		default:
			if err := e.enqueueReport(ctx, ev); err != nil {
				return err
			}
			if e.probe == 0 && telegramChat(ev) == configuredID("GARANT_CHAT_ID") {
				return e.spam(ctx, ev)
			}
			return nil
		}
	}
	if err != nil {
		return err
	}
	return e.sendEventHTML(ctx, ev, text, kb)
}

func numericID(t string) bool {
	_, err := strconv.ParseInt(t, 10, 64)
	return len(t) >= 4 && err == nil
}

func (e *Engine) showID(ctx context.Context, ev *middleware.Event, fields []string) error {
	var p person
	var err error
	switch {
	case len(fields) > 2:
		return e.sendEventHTML(ctx, ev, "Укажите одного пользователя.", nil)
	case len(fields) == 2:
		p, err = e.resolve(ctx, fields[1])
	default:
		id := ev.UserID
		if replyID(ev) != 0 {
			id, err = e.replyUser(ctx, ev)
		}
		if err == nil {
			p, err = e.resolve(ctx, strconv.FormatInt(id, 10))
		}
	}
	if err != nil || p.ID <= 0 {
		return e.sendEventHTML(ctx, ev, "Не удалось найти пользователя.", nil)
	}
	if p.Name == "" {
		p.Name = e.sender(p.ID).Name
	}
	if p.Name == "" && p.ID == 777000 {
		p.Name = "Telegram"
	}
	if p.Name == "" {
		var u struct {
			First string `json:"first_name"`
			Last  string `json:"last_name"`
		}
		if e.api(ctx, "getChat", map[string]any{"chat_id": p.ID}, &u) == nil {
			p.Name = strings.TrimSpace(u.First + " " + u.Last)
		}
	}
	return e.sendEventHTML(ctx, ev, idCard(p), nil)
}

func idCard(p person) string {
	return fmt.Sprintf(themed(`<tg-emoji emoji-id="6204060364783488260">😄</tg-emoji> <b>%s</b>
<tg-emoji emoji-id="6136304347996229631">💙</tg-emoji> ID пользователя · <code>@%d</code>`), p.mention(), p.ID)
}
