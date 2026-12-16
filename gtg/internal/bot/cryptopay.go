package bot

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math/big"
	"net/http"
	"os"
	"regexp"
	"strconv"
	"time"

	"syndicate/gtg/internal/rich"
)

type invoice struct {
	ID                            int64  `json:"invoice_id"`
	Type                          string `json:"currency_type"`
	URL                           string `json:"bot_invoice_url"`
	Amount, Fiat, Payload, Status string
}

var price = regexp.MustCompile(`^(0|[1-9][0-9]{0,5})(\.[0-9]{1,2})?$`)

func cryptoCall(ctx context.Context, method string, fields map[string]any, out any) error {
	token := os.Getenv("CRYPTO_BOT_TOKEN")
	if token == "" {
		return errors.New("CRYPTO_BOT_TOKEN required")
	}
	data, err := json.Marshal(fields)
	if err != nil {
		return err
	}
	req, err := http.NewRequestWithContext(ctx, "POST", "https://pay.crypt.bot/api/"+method, bytes.NewReader(data))
	if err != nil {
		return err
	}
	req.Header.Set("Crypto-Pay-API-Token", token)
	req.Header.Set("Content-Type", "application/json")
	client := http.Client{Timeout: 10 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	res, err := client.Do(req)
	if err != nil {
		return err
	}
	defer res.Body.Close()
	var reply struct {
		OK     bool
		Result json.RawMessage
	}
	if res.StatusCode != 200 || json.NewDecoder(io.LimitReader(res.Body, 1<<20)).Decode(&reply) != nil || !reply.OK {
		return fmt.Errorf("Crypto Pay %s rejected (HTTP %d)", method, res.StatusCode)
	}
	return json.Unmarshal(reply.Result, out)
}

func cryptoPrice() string {
	amount := os.Getenv("EMOJI_PRICE_USD")
	if os.Getenv("EMOJI_CRYPTO_ENABLED") != "1" || os.Getenv("CRYPTO_BOT_TOKEN") == "" || !price.MatchString(amount) {
		return ""
	}
	want, ok := new(big.Rat).SetString(amount)
	if !ok || want.Sign() <= 0 {
		return ""
	}
	return amount
}

const cryptoOrders = `CREATE TABLE IF NOT EXISTS EmojiCryptoOrders(
 user_id BIGINT,product VARCHAR(12) NOT NULL DEFAULT 'emoji',PRIMARY KEY(user_id,product),invoice_id BIGINT UNIQUE,usd DECIMAL(8,2)
)`

// Serialize repeated taps per buyer. Only replace an invoice confirmed expired.
func (e *Engine) cryptoOrder(ctx context.Context, user, requested int64, amount string, p product) (invoice, error) {
	var inv invoice
	tx, err := e.db.BeginTx(ctx, nil)
	if err != nil {
		return inv, err
	}
	defer tx.Rollback()
	_, err = tx.ExecContext(ctx, "INSERT INTO EmojiCryptoOrders(user_id,product) VALUES(?,?) ON DUPLICATE KEY UPDATE user_id=user_id", user, p)
	if err != nil {
		return inv, err
	}
	var id int64
	var usd string
	err = tx.QueryRowContext(ctx, "SELECT COALESCE(invoice_id,0),COALESCE(usd,0) FROM EmojiCryptoOrders WHERE user_id=? AND product=? FOR UPDATE", user, p).Scan(&id, &usd)
	if err != nil {
		return inv, err
	}
	if requested != 0 && requested != id {
		return inv, errors.New("incorrect invoice")
	}
	payload := "syndicate:" + p.payload(user)
	if id != 0 {
		var page struct{ Items []invoice }
		if err = cryptoCall(ctx, "getInvoices", map[string]any{"invoice_ids": strconv.FormatInt(id, 10)}, &page); err != nil {
			return inv, err
		}
		want, ok := new(big.Rat).SetString(usd)
		if !ok || len(page.Items) != 1 || !matches(page.Items[0], id, payload, want) {
			return inv, errors.New("invoice mismatch")
		}
		if page.Items[0].Status != "expired" || requested != 0 {
			return page.Items[0], nil
		}
	}
	err = cryptoCall(ctx, "createInvoice", map[string]any{"currency_type": "fiat", "fiat": "USD", "amount": amount, "payload": payload, "description": "SYNDICATE · " + titles[p], "expires_in": 900}, &inv)
	if err != nil {
		return inv, err
	}
	want, ok := new(big.Rat).SetString(amount)
	if !ok || inv.ID <= 0 || inv.URL == "" || inv.Status != "active" || !matches(inv, inv.ID, payload, want) {
		return inv, errors.New("invalid invoice")
	}
	if _, err = tx.ExecContext(ctx, "UPDATE EmojiCryptoOrders SET invoice_id=?,usd=? WHERE user_id=? AND product=?", inv.ID, amount, user, p); err != nil {
		return inv, err
	}
	return inv, tx.Commit()
}

func (e *Engine) verifyCrypto(ctx context.Context, user, id int64, p product) (string, bool) {
	const failed = "Не удалось проверить оплату. Попробуй ещё раз."
	amount := cryptoPrice()
	if amount == "" || id <= 0 || user <= 0 || e.probe != 0 {
		return "Проверка недоступна", false
	}
	paid, err := e.hasPass(ctx, user, p)
	if err != nil {
		return failed, false
	}
	if paid {
		return "Набор уже открыт ♡", false
	}
	inv, err := e.cryptoOrder(ctx, user, id, amount, p)
	if err != nil {
		return failed, false
	}
	switch inv.Status {
	case "active":
		return "Оплата пока не поступила", false
	case "expired":
		return "Срок счёта истёк. Открой /donate заново.", false
	case "paid":
		fresh, err := e.recordStars(ctx, user, fmt.Sprintf("cryptopay:%d", inv.ID), false, p)
		if err == nil {
			return "Оплата подтверждена ♡", fresh
		}
	}
	return failed, false
}

func (e *Engine) cryptoInvoice(ctx context.Context, user int64, p product) error {
	amount := cryptoPrice()
	if amount == "" || user <= 0 || e.probe != 0 {
		return e.SendHTML(ctx, user, "Оплата криптовалютой недоступна.", nil)
	}
	paid, err := e.hasPass(ctx, user, p)
	if err != nil {
		return err
	}
	if paid {
		return e.openProduct(ctx, user, p)
	}
	inv, err := e.cryptoOrder(ctx, user, 0, amount, p)
	if err != nil {
		return e.SendHTML(ctx, user, "Не удалось проверить счёт. Повтори попытку позже. Помощь — /paysupport", nil)
	}
	switch inv.Status {
	case "paid":
		return e.acceptPayment(ctx, user, fmt.Sprintf("cryptopay:%d", inv.ID), false, p)
	case "active":
		kb := rich.NewKeyboard().Row(rich.RecommendedURL("Оплатить "+inv.Amount+" USD", inv.URL, icons.Wallet.ID)).Row(rich.NeutralCallback("Проверить оплату", fmt.Sprintf("emoji:verify:%s:%d", p, inv.ID), icons.Refresh.ID))
		return e.SendHTML(ctx, user, "💗 <b>"+titles[p]+" · Crypto Bot</b>\nВыбери валюту в счёте. Он действует 15 минут с момента создания. После оплаты нажми «Проверить оплату».", kb)
	default:
		return e.SendHTML(ctx, user, "Срок действия счёта истёк. Открой /donate заново.", nil)
	}
}

func matches(inv invoice, id int64, payload string, want *big.Rat) bool {
	got, ok := new(big.Rat).SetString(inv.Amount)
	return ok && got.Cmp(want) == 0 && inv.ID == id && inv.Payload == payload && (inv.Status == "paid" || inv.Status == "active" || inv.Status == "expired") && inv.Type == "fiat" && inv.Fiat == "USD"
}
