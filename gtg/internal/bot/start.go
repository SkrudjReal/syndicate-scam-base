package bot

import (
	"context"
	"errors"
	"slices"
	"syndicate/gtg/internal/middleware"
	"syndicate/gtg/internal/rich"
)

func startView() (*rich.Message, *rich.Keyboard) {
	m := rich.NewMessage().NoAutoLink().
		Title(rich.Emoji(icons.Shield), rich.Plain(" SYNDICATE · Скам-база")).
		Subtitle(rich.Plain("Проверь собеседника до сделки")).
		Paragraph(rich.Emoji(icons.Search), rich.Plain(" Отправь мне "), rich.Code(rich.Plain("@username")), rich.Plain(" или числовой ID. В группе ответь на сообщение словом "), rich.Code(rich.Plain("чек")), rich.Plain(".")).
		Paragraph(rich.Emoji(icons.Folder), rich.Bold(rich.Plain(" Нашёл мошенника? ")), rich.Plain("Отправь доказательства в "), rich.Link(rich.Plain("@syndibase"), "https://t.me/syndibase"), rich.Plain(".")).
		Blockquote(false, rich.Plain("★★★★★ Набор Мику"), rich.Plain("Добавь в «чек» свои эмодзи, подпись или фото в рамке. Примерка эмодзи бесплатна.")).
		FallbackHTML(themed(welcome))
	kb := rich.NewKeyboard().Row(rich.PrimaryCallback("Проверить себя", "home:check", icons.Search.ID)).
		Row(rich.NeutralCallback("Команды", "home:help", icons.Help.ID), rich.NeutralURL("Чат базы", "https://t.me/syndibase", icons.Chat.ID)).
		Row(rich.NeutralCallback("Примерить стиль Мику", "home:donate", styles[0].items[0].ID))
	return m, kb
}

func (e *Engine) homeAction(ctx context.Context, ev *middleware.Event) error {
	if ev.UserID != telegramChat(ev) {
		return e.AnswerCallback(ctx, ev.QueryID, "Открой /start в личке", false)
	}
	if err := e.AnswerCallback(ctx, ev.QueryID, "", false); err != nil {
		return err
	}
	switch ev.Data {
	case "home:donate":
		if e.probe != 0 {
			return e.SendHTML(ctx, ev.UserID, "В тестовом режиме оплата отключена.", nil)
		}
		return e.donateMenu(ctx, ev.UserID, false)
	case "home:help":
		return e.SendHTML(ctx, ev.UserID, themed(help), e.styleLink())
	case "home:check":
		p := e.sender(ev.UserID)
		p.ID = ev.UserID
		return e.sendCheck(ctx, ev, p)
	}
	return nil
}

func (e *Engine) styleLink() *rich.Keyboard {
	return rich.NewKeyboard().Row(rich.NeutralURL("Примерить стиль Мику", "https://t.me/"+e.BotUsername()+"?start=donate", styles[0].items[0].ID))
}

type menuCommand struct {
	Command     string `json:"command"`
	Description string `json:"description"`
}

// An empty scope inherits the default menu. Preserve that menu when adding /donate.
func (e *Engine) syncMenus(ctx context.Context) error {
	for _, kind := range []string{"default", "all_group_chats", "all_private_chats", "all_chat_administrators"} {
		scope := map[string]string{"type": kind}
		var commands []menuCommand
		if err := e.api(ctx, "getMyCommands", map[string]any{"scope": scope}, &commands); err != nil {
			return err
		}
		if (len(commands) == 0 && kind != "default") || slices.ContainsFunc(commands, func(c menuCommand) bool { return c.Command == "donate" }) {
			continue
		}
		commands = append(commands, menuCommand{"donate", "Набор Мику · примерить стиль для «чек»"})
		if err := e.api(ctx, "setMyCommands", map[string]any{"scope": scope, "commands": commands}, nil); err != nil {
			return err
		}
	}
	return nil
}

func (e *Engine) sendCheck(ctx context.Context, ev *middleware.Event, p person) error {
	text, image, err := e.check(ctx, p)
	if err != nil {
		return err
	}
	if plain, _, parseErr := rich.ParseHTML(text); parseErr == nil && len([]rune(plain)) <= 1024 {
		if err = e.photo(ctx, ev, image, text, p.ID); !errors.Is(err, badRequest) {
			return err
		}
	}
	return e.sendEventHTML(ctx, ev, text, nil)
}
