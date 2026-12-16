package bot

import (
	"context"
	"github.com/i-execute/GTG/tl"
	"strings"
	"syndicate/gtg/internal/middleware"
	"unicode"
	"unicode/utf8"
)

func cardButton(text, key string) map[string]string {
	return map[string]string{"text": text, "callback_data": "emoji:card:" + key}
}

var cardTabs = []map[string]string{cardButton("✎ Подпись", "label"), cardButton("▣ Фото и рамка", "avatar")}
var shapes = []map[string]string{cardButton("◯ Круг", "circle"), cardButton("▢ Квадрат", "square"), cardButton("⬡ Шестиугольник", "hex")}

func (e *Engine) cardAction(ctx context.Context, id int64, msg int32, key string) error {
	action, arg, _ := strings.Cut(key, ":")
	if action == "home" {
		return e.donateMenu(ctx, id, false)
	}
	if action == "circle" || action == "square" || action == "hex" {
		paid, err := e.hasPass(ctx, id, avatar)
		if err != nil {
			return err
		}
		if !paid {
			return e.SendHTML(ctx, id, "Фото не открыто. Выбери его в /donate.", nil)
		}
		_, err = e.db.ExecContext(ctx, `UPDATE EmojiProfiles SET shape=?,editing_until=IF(portrait IS NULL,editing_until,NULL) WHERE user_id=?`, action, id)
		if err != nil {
			return err
		}
		var hasPhoto bool
		if err = e.db.QueryRowContext(ctx, "SELECT EXISTS(SELECT 1 FROM EmojiProfiles WHERE user_id=? AND portrait IS NOT NULL)", id).Scan(&hasPhoto); err != nil {
			return err
		}
		if !hasPhoto {
			return e.openProduct(ctx, id, avatar)
		}
		return e.showCard(ctx, id)
	}
	p := product(arg)
	if arg == "" {
		p = product(action)
	}
	if p != label && p != avatar {
		return nil
	}
	switch action {
	case "buy":
		return e.sendStarsInvoice(ctx, id, p)
	case "crypto":
		return e.cryptoInvoice(ctx, id, p)
	case "reset":
		field := "nickname"
		if p == avatar {
			field = "portrait"
		}
		_, err := e.db.ExecContext(ctx, "UPDATE EmojiProfiles SET "+field+"=NULL,editing_until=NULL WHERE user_id=?", id)
		if err != nil {
			return err
		}
		return e.SendHTML(ctx, id, "Восстановлено стандартное оформление для «"+titles[p]+"». Покупка сохранена.", nil)
	}
	paid, err := e.hasPass(ctx, id, p)
	if err != nil {
		return err
	}
	if paid {
		return e.openProduct(ctx, id, p)
	}
	text := "Замени слово «пользователь» в своём «чек». Например, Мику напишет так\n\n<blockquote>Мику Хатсуне сообщает — <i>(милашка)</i> «Gleb» не числится в базе скамеров.</blockquote>"
	if p == avatar {
		text = "Пришли фото после покупки. Мику вставит его в зелёную карточку «Чист». Круг, скруглённый квадрат и шестиугольник входят в стоимость."
	}
	rows := [][]map[string]string{{cardButton("Открыть за 299 ⭐", "buy:"+string(p))}}
	if price := cryptoPrice(); price != "" {
		rows = append(rows, []map[string]string{cardButton("Crypto Bot · $"+price, "crypto:"+string(p))})
	}
	rows = append(rows, []map[string]string{cardButton("‹ Все функции", "home")})
	return e.fitMessage(ctx, id, msg, "💚 <b>"+titles[p]+" · 299 ⭐</b>\n\n"+text+"\n\nОдна покупка навсегда. Изменения бесплатны. Только для стандартной карточки без отметок. Предупреждения и текст от администрации имеют приоритет.", rows)
}

func (e *Engine) openProduct(ctx context.Context, id int64, p product) error {
	if p == emoji {
		return e.startEmojiSetup(ctx, id)
	}
	_, err := e.db.ExecContext(ctx, `INSERT INTO EmojiProfiles(user_id,product,editing_until) VALUES(?,?,NOW()+INTERVAL 15 MINUTE) ON DUPLICATE KEY UPDATE product=?,editing_until=NOW()+INTERVAL 15 MINUTE`, id, p, p)
	if err != nil {
		return err
	}
	text := "Пришли подпись вместо слова «пользователь». Например, <b>милашка</b>. До 24 букв с пробелами и дефисами."
	rows := [][]map[string]string{}
	if p == avatar {
		text = "Пришли фото одним сообщением. Мику обрежет его по центру. Если фото уже есть, выбери форму рамки."
		rows = append(rows, shapes)
	}
	rows = append(rows, []map[string]string{cardButton("Сбросить "+strings.ToLower(titles[p]), "reset:"+string(p)), {"text": "Отмена", "callback_data": "emoji:cancel"}})
	err = e.fitMessage(ctx, id, 0, "💚 <b>"+titles[p]+" · доступ открыт</b>\n\n"+text+"\n\n<b>Следующее сообщение станет частью публичной карточки.</b> На ввод есть 15 минут.", rows)
	if err != nil {
		_ = e.stopEditing(ctx, id)
	}
	return err
}

func validLabel(s string) bool {
	if utf8.RuneCountInString(s) > 24 {
		return false
	}
	letters := false
	for _, r := range s {
		if unicode.IsLetter(r) {
			letters = true
		} else if r != ' ' && r != '-' {
			return false
		}
	}
	return letters
}

func (e *Engine) cardInput(ctx context.Context, ev *middleware.Event, p product) error {
	id := ev.UserID
	field := "nickname"
	var value any
	switch p {
	case label:
		text := strings.Join(strings.Fields(ev.Text), " ")
		if ev.Raw.Fields["media"] != nil || !validLabel(text) {
			return e.SendHTML(ctx, id, "Используй до 24 букв, пробелы и дефисы. Отмена — /cancel", nil)
		}
		value = text
	case avatar:
		field = "portrait"
		media, _ := ev.Raw.Fields["media"].(tl.Dynamic)
		if media.Name != "messageMediaPhoto" {
			return e.SendHTML(ctx, id, "Нужно фото, отправленное как изображение. Отмена — /cancel", nil)
		}
		data, _, err := e.download(ctx, ev.Raw)
		if err != nil {
			return e.SendHTML(ctx, id, "Не получилось загрузить фото. Пришли его ещё раз.", nil)
		}
		value, err = cropPortrait(data)
		if err != nil {
			return e.SendHTML(ctx, id, "Пришли другое фото в формате JPEG.", nil)
		}
	default:
		return nil
	}
	res, err := e.db.ExecContext(ctx, "UPDATE EmojiProfiles SET "+field+"=?,editing_until=NULL WHERE user_id=? AND product=? AND editing_until>NOW() AND EXISTS(SELECT 1 FROM EmojiPayments WHERE user_id=? AND product=? AND refunded=0)", value, id, p, id, p)
	if err != nil {
		return err
	}
	if n, _ := res.RowsAffected(); n != 1 {
		return e.SendHTML(ctx, id, "Настройка недоступна. Открой /donate заново.", nil)
	}
	return e.showCard(ctx, id)
}

func (e *Engine) showCard(ctx context.Context, id int64) error {
	p := e.sender(id)
	p.ID = id
	return e.sendCheck(ctx, &middleware.Event{ChatID: id, UserID: id}, p)
}

func (e *Engine) stopEditing(ctx context.Context, id int64) error {
	_, err := e.db.ExecContext(ctx, "UPDATE EmojiProfiles SET editing_until=NULL WHERE user_id=? AND editing_until IS NOT NULL", id)
	return err
}
func (e *Engine) unlocked(ctx context.Context, id int64, p product) error {
	if p == emoji {
		return e.donateMenu(ctx, id, true)
	}
	return e.fitMessage(ctx, id, 0, "💚 <b>"+titles[p]+" · оплата подтверждена</b>\nМожно настроить сейчас или вернуться через /donate.", [][]map[string]string{{cardButton("Настроить", string(p))}})
}
