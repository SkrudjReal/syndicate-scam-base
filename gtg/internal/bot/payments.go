package bot

import (
	"context"
	"fmt"
	"time"

	"github.com/i-execute/GTG/tl"
	"syndicate/gtg/internal/middleware"
)

const emojiStars = 299

type product string

const (
	emoji  product = "emoji"
	label  product = "label"
	avatar product = "avatar"
)

var titles = map[product]string{emoji: "Эмодзи", label: "Подпись", avatar: "Фото"}

func (p product) payload(id int64) string { return fmt.Sprintf("check-%s:v1:%d", p, id) }
func orderProduct(id int64, payload string) product {
	for p := range titles {
		if payload == p.payload(id) {
			return p
		}
	}
	return ""
}

const emojiLedger = `CREATE TABLE IF NOT EXISTS EmojiPayments (
 charge_id VARBINARY(255) PRIMARY KEY,
 user_id BIGINT NOT NULL,
 product VARCHAR(12) NOT NULL DEFAULT 'emoji',
 refunded BOOLEAN NOT NULL DEFAULT FALSE,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 KEY active(user_id,refunded)
)`
const emojiCheckout = `CREATE TABLE IF NOT EXISTS EmojiCheckout (
 user_id BIGINT, product VARCHAR(12) NOT NULL DEFAULT 'emoji', PRIMARY KEY(user_id,product),
 query_id BIGINT NOT NULL,
 expires DATETIME NOT NULL
)`

func (e *Engine) ensurePayments(ctx context.Context) error {
	for _, stmt := range []string{emojiLedger, emojiCheckout, cryptoOrders, emojiDrafts, asset("emoji_profiles.sql")} {
		if _, err := e.db.ExecContext(ctx, stmt); err != nil {
			return err
		}
	}
	for table, extra := range map[string]string{
		"EmojiPayments":     "ADD product VARCHAR(12) NOT NULL DEFAULT 'emoji'",
		"EmojiCheckout":     "ADD product VARCHAR(12) NOT NULL DEFAULT 'emoji', DROP PRIMARY KEY, ADD PRIMARY KEY(user_id,product)",
		"EmojiCryptoOrders": "ADD product VARCHAR(12) NOT NULL DEFAULT 'emoji', DROP PRIMARY KEY, ADD PRIMARY KEY(user_id,product)",
		"EmojiProfiles":     "ADD product VARCHAR(12) NOT NULL DEFAULT 'emoji', ADD nickname VARCHAR(100), ADD portrait MEDIUMBLOB, ADD shape VARCHAR(12) DEFAULT 'circle'",
	} {
		var exists int
		if err := e.db.QueryRowContext(ctx, "SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name=? AND column_name='product'", table).Scan(&exists); err != nil {
			return err
		}
		if exists == 0 {
			if _, err := e.db.ExecContext(ctx, "ALTER TABLE "+table+" "+extra); err != nil {
				return err
			}
		}
	}
	return nil
}

func (e *Engine) hasEmojiPass(ctx context.Context, id int64) (bool, error) {
	return e.hasPass(ctx, id, emoji)
}
func (e *Engine) hasPass(ctx context.Context, id int64, p product) (bool, error) {
	var paid bool
	err := e.db.QueryRowContext(ctx, "SELECT EXISTS(SELECT 1 FROM EmojiPayments WHERE user_id=? AND refunded=0 AND product=?)", id, p).Scan(&paid)
	return paid, err
}

func (e *Engine) sendStarsInvoice(ctx context.Context, id int64, p product) error {
	if e.probe != 0 || id <= 0 {
		return fmt.Errorf("payments unavailable")
	}
	active, err := e.hasPass(ctx, id, p)
	if err != nil {
		return err
	}
	if active {
		return e.openProduct(ctx, id, p)
	}
	return e.api(ctx, "sendInvoice", map[string]any{
		"chat_id": id, "title": titles[p] + " для «чек»", "description": titles[p] + " в стандартной карточке. Один платёж, менять можно сколько угодно.",
		"currency": "XTR", "payload": p.payload(id), "start_parameter": "donate",
		"prices": []map[string]any{{"label": "Оформление «чек»", "amount": emojiStars}},
	}, nil)
}

func starsProduct(id int64, raw tl.Dynamic) product {
	amount, _ := asInt64(raw.Fields["total_amount"])
	payload, _ := raw.Fields["payload"].([]byte)
	if id <= 0 || raw.Fields["currency"] != "XTR" || amount != emojiStars {
		return ""
	}
	return orderProduct(id, string(payload))
}

// Reserve a checkout per buyer while Telegram processes the payment.
// A repeated delivery of the same pre-checkout query is safe.
func (e *Engine) reserveCheckout(ctx context.Context, id, query int64, p product) (bool, error) {
	_, err := e.db.ExecContext(ctx, `INSERT INTO EmojiCheckout(user_id,product,query_id,expires) VALUES (?,?,?,NOW()+INTERVAL 2 MINUTE)
 ON DUPLICATE KEY UPDATE user_id=user_id`, id, p, query)
	if err != nil {
		return false, err
	}
	var approved bool
	err = e.db.QueryRowContext(ctx, `SELECT query_id=? AND expires>NOW() AND NOT EXISTS(SELECT 1 FROM EmojiPayments WHERE user_id=? AND refunded=0 AND product=?)
 FROM EmojiCheckout WHERE user_id=? AND product=?`, query, id, p, id, p).Scan(&approved)
	return approved, err
}

func (e *Engine) precheckout(ctx context.Context, ev *middleware.Event) error {
	fields := map[string]any{"query_id": ev.QueryID, "error": "Платёж недоступен или уже обрабатывается. Проверьте /donate."}
	if p := starsProduct(ev.UserID, ev.Raw); p != "" {
		check, cancel := context.WithTimeout(ctx, 4*time.Second)
		ok, err := e.reserveCheckout(check, ev.UserID, ev.QueryID, p)
		cancel()
		if err != nil {
			e.log.Warn("checkout unavailable")
		} else if ok {
			delete(fields, "error")
			fields["success"] = true
		}
	}
	_, err := e.managed.Call(ctx, tl.Dynamic{Name: "messages.setBotPrecheckoutResults", Fields: fields})
	return err
}

// Refunds are terminal for this charge, even if delivered before the receipt.
func (e *Engine) recordStars(ctx context.Context, id int64, charge string, refund bool, p product) (bool, error) {
	if id <= 0 || charge == "" || len(charge) > 255 {
		return false, fmt.Errorf("invalid Stars receipt")
	}
	res, err := e.db.ExecContext(ctx, `INSERT INTO EmojiPayments(charge_id,user_id,refunded,product) VALUES(?,?,?,?)
 ON DUPLICATE KEY UPDATE refunded=refunded OR (user_id=? AND ?)`, charge, id, refund, p, id, refund)
	if err != nil {
		return false, err
	}
	n, err := res.RowsAffected()
	return n == 1 && !refund, err
}

const kindStars middleware.EventKind = "stars"

func starsEvent(msg tl.Dynamic) *middleware.Event {
	if msg.Name != "messageService" {
		return nil
	}
	action, _ := msg.Fields["action"].(tl.Dynamic)
	if action.Name != "messageActionPaymentSentMe" && action.Name != "messageActionPaymentRefunded" {
		return nil
	}
	peer, _ := msg.Fields["peer_id"].(tl.Dynamic)
	if peer.Name != "peerUser" {
		return nil
	}
	id := peerID(peer)
	return &middleware.Event{Kind: kindStars, UserID: id, ChatID: id, Raw: action}
}

func (e *Engine) processStars(ctx context.Context, ev *middleware.Event) error {
	if ev.Kind == middleware.KindPrecheckout {
		return e.precheckout(ctx, ev)
	}
	action := ev.Raw
	refund := action.Name == "messageActionPaymentRefunded"
	p := starsProduct(ev.UserID, action)
	if !refund && p == "" {
		return nil
	}
	if action.Fields["currency"] != "XTR" {
		return nil
	}
	charge, _ := action.Fields["charge"].(tl.Dynamic)
	key, _ := charge.Fields["id"].(string)
	return e.acceptPayment(ctx, ev.UserID, key, refund, p)
}

func (e *Engine) acceptPayment(ctx context.Context, id int64, key string, refund bool, p product) error {
	fresh, err := e.recordStars(ctx, id, key, refund, p)
	if err != nil || !fresh {
		return err
	}
	return e.unlocked(ctx, id, p)
}

// MTProto updates can be missed while offline. Replay the chronological Stars
// ledger once at startup and continue at the next offset thereafter.
func (e *Engine) reconcileStars(ctx context.Context) {
	offset := 0
	for ctx.Err() == nil {
		var page struct {
			Transactions []struct {
				ID               string
				Amount           int
				Source, Receiver *struct {
					User    struct{ ID int64 }
					Payload string `json:"invoice_payload"`
				}
			}
		}
		err := e.api(ctx, "getStarTransactions", map[string]any{"offset": offset, "limit": 100}, &page)
		if err == nil {
			for _, tx := range page.Transactions {
				peer := tx.Source
				refund := peer == nil
				if refund {
					peer = tx.Receiver
				}
				if peer != nil && peer.User.ID > 0 && tx.Amount == emojiStars && (orderProduct(peer.User.ID, peer.Payload) != "" || refund && peer.Payload == "") {
					if err = e.acceptPayment(ctx, peer.User.ID, tx.ID, refund, orderProduct(peer.User.ID, peer.Payload)); err != nil {
						break
					}
				}
				offset++
			}
		}
		// Do not permit a second checkout after a timeout until a successful
		// ledger read covers the previous reservation. Leave a grace period
		// longer than the HTTP timeout for purchases made during the request.
		if err == nil && len(page.Transactions) < 100 {
			_, err = e.db.ExecContext(ctx, "DELETE FROM EmojiCheckout WHERE expires<NOW()-INTERVAL 1 MINUTE")
		}
		if err != nil {
			e.log.Warn("Stars reconciliation deferred")
		} else if len(page.Transactions) == 100 {
			continue
		}
		select {
		case <-ctx.Done():
			return
		case <-time.After(2 * time.Minute):
		}
	}
}
