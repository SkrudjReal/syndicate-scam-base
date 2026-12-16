package bot

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"os"
	"regexp"
	"strings"
	"syndicate/gtg/internal/middleware"
	"syscall"
)

var autoTrigger = regexp.MustCompile("(?i)скам|фейк|кидает чеки тестового крипто-бота")
var autoCommand = regexp.MustCompile(`(?i)^[./!]?(глобан|бан|ban)(?:[ \t]+(@[a-z0-9_]{4,32}|https?://t\.me/[a-z0-9_]{4,32}|tg://openmessage\?user_id=[0-9]{4,19}))?[ \t]*\n([\s\S]+)$`)
var aiAdd = regexp.MustCompile(`(?i)^\+(скам|скм)\s+аи(\s|$)`)

func (e *Engine) special(ctx context.Context, ev *middleware.Event, cmd string) (bool, error) {
	fields := strings.Fields(cmd)
	if len(fields) == 0 {
		return false, nil
	}
	chat := telegramChat(ev)
	say := func(s string) error { return e.sendEventHTML(ctx, ev, s, nil) }
	job := func(op string) (bool, error) { return true, e.job(ctx, op, ev) }
	if c := autoCommand.FindStringSubmatch(ev.Text); c != nil && tracked(chat) && autoTrigger.MatchString(c[3]) {
		return true, e.change(ctx, ev, change{kind: "скам", add: true, automatic: true, token: c[2], reason: c[3], proof: "Нету"})
	}
	switch {
	case cmd == "скам аи" || fields[0] == "ai_check" || fields[0] == "ai" || fields[0] == "ai_img":
		active, err := e.member(ctx, ev.UserID)
		if err != nil {
			return true, err
		}
		if !active {
			return true, say("AI-команды доступны только участникам админ-чата.")
		}
		if cmd == "скам аи" {
			return job("ai_check")
		}
		return job(fields[0])
	case aiAdd.MatchString(ev.Text):
		var granted bool
		if err := e.db.QueryRowContext(ctx, "SELECT EXISTS(SELECT 1 FROM ScamAdmins WHERE user_id=?)", ev.UserID).Scan(&granted); err != nil {
			return true, err
		}
		if !granted {
			return true, nil
		}
		return job("ai_add")
	case strings.TrimLeft(fields[0], ".!+/") == "скампарс":
		if !e.admin(ctx, ev.UserID) {
			return true, nil
		}
		return job("parser")
	case fields[0] == "гаранты" && strings.ContainsAny(ev.Text[:1], "!./"):
		return job("guarantors")
	case cmd == "мику хатсуне":
		return job("quote")
	case fields[0] == "скам" && len(fields) >= 2 && fields[1] == "логи":
		if !e.cfg.IsAdmin(ev.UserID) {
			return true, nil
		}
		return job("logs")
	}
	owner := e.cfg.IsAdmin(ev.UserID)
	helper := e.accountID > 0 && ev.UserID == e.accountID
	if !owner && !helper {
		return false, nil
	}
	args := map[string]any{"chat_id": chat}
	target := func() (person, error) {
		if len(fields) != 2 {
			return person{}, fmt.Errorf("missing target")
		}
		return e.resolveRecipient(ctx, fields[1])
	}
	switch {
	case cmd == "линк" && strings.HasPrefix(ev.Text, "."):
		var info struct {
			Username string
			Link     string `json:"invite_link"`
		}
		if err := e.api(ctx, "getChat", args, &info); err != nil {
			return true, err
		}
		if info.Username != "" {
			info.Link = "https://t.me/" + info.Username
		}
		if info.Link == "" && chat < 0 {
			if err := e.api(ctx, "createChatInviteLink", args, &info); err != nil {
				return true, err
			}
		}
		if info.Link == "" {
			return true, say("Нет доступной ссылки чата.")
		}
		return true, say(info.Link)
	case fields[0] == "анбан" || strings.HasPrefix(strings.ToLower(ev.Text), ".апрув "):
		if chat >= 0 {
			return true, say("Используйте команду в группе.")
		}
		p, err := target()
		if err != nil || p.ID <= 0 {
			return true, say("Укажите пользователя.")
		}
		args["user_id"] = p.ID
		method := "approveChatJoinRequest"
		if fields[0] == "анбан" {
			method = "unbanChatMember"
			args["only_if_banned"] = true
		}
		if err = e.api(ctx, method, args, nil); err != nil {
			return true, say("Не удалось выполнить команду. Проверьте права бота.")
		}
		return true, say("Готово: " + p.mention())
	case !owner:
		return false, nil
	case strings.EqualFold(ev.Text, "!рестарт"):
		if err := say("♻️ Перезапускаю бота..."); err != nil {
			return true, err
		}
		return true, syscall.Kill(os.Getpid(), syscall.SIGTERM)
	case strings.HasPrefix(strings.ToLower(ev.Text), ".текст "):
		_, body, _ := strings.Cut(ev.Text, " ")
		args["text"] = body
		if thread(ev) != 0 {
			args["message_thread_id"] = thread(ev)
		}
		return true, e.api(ctx, "sendMessage", args, nil)
	case strings.HasPrefix(ev.Text, ".") && (cmd == "сдел" || cmd == "спин" || fields[0] == "пересыл"):
		id := replyID(ev)
		if id == 0 {
			if fields[0] == "пересыл" {
				return true, say("Команду нужно отправить ответом на сообщение.")
			}
			return true, say("Ответьте на сообщение.")
		}
		args["message_id"] = id
		switch fields[0] {
		case "сдел":
			return true, e.deleteForStats(ctx, ev)
		case "спин":
			args["disable_notification"] = true
			return true, e.api(ctx, "pinChatMessage", args, nil)
		case "пересыл":
			if len(fields) != 2 {
				return true, say("Укажите получателя.")
			}
			token := identifier(fields[1])
			if !usernameRE.MatchString(token) && !numericID(token) {
				return true, say("Укажите получателя.")
			}
			p, err := target()
			if err != nil && !errors.Is(err, sql.ErrNoRows) {
				return true, say("Не удалось проверить получателя. Попробуйте позже.")
			}
			if err != nil || p.ID <= 0 {
				return true, say("Пользователь @" + token + " не найден.")
			}
			args["from_chat_id"] = chat
			args["chat_id"] = p.ID
			if err = e.api(ctx, "copyMessage", args, nil); err != nil {
				return true, say("Не удалось отправить сообщение пользователю @" + token + ".")
			}
			return true, say(themed("✅ Сообщение отправлено пользователю @") + token + ".")
		}
	}
	return false, nil
}
