package bot

import (
	"encoding/json"
	"github.com/i-execute/GTG/entities"
	"io"
	"math/big"
	"net/http"
	"strings"
	"testing"
)

func TestCryptoInvoiceVerification(t *testing.T) {
	var inv invoice
	if err := json.Unmarshal([]byte(`{"invoice_id":42,"currency_type":"fiat","fiat":"USD","amount":"4.9900","payload":"buyer","status":"paid"}`), &inv); err != nil {
		t.Fatal(err)
	}
	valid := func(i invoice) bool { return matches(i, 42, "buyer", big.NewRat(499, 100)) }
	if !valid(inv) {
		t.Fatal("valid invoice rejected")
	}
	for _, edit := range []func(*invoice){
		func(i *invoice) { i.ID++ }, func(i *invoice) { i.Payload = "other" }, func(i *invoice) { i.Amount = "4.98" }, func(i *invoice) { i.Status = "unknown" }, func(i *invoice) { i.Fiat = "EUR" }, func(i *invoice) { i.Type = "crypto" },
	} {
		i := inv
		edit(&i)
		if valid(i) {
			t.Fatal(i)
		}
	}
}

func TestCryptoEntitlement(t *testing.T) {
	db := testDB(t)
	e := &Engine{db: db, entities: entities.New()}
	ctx := t.Context()
	for _, s := range []string{emojiLedger, cryptoOrders, emojiDrafts, asset("emoji_profiles.sql")} {
		if _, err := db.Exec(strings.Replace(s, "CREATE TABLE", "CREATE TEMPORARY TABLE", 1)); err != nil {
			t.Fatal(err)
		}
	}
	t.Setenv("EMOJI_PRICE_USD", "4.99")
	t.Setenv("CRYPTO_BOT_TOKEN", "test")
	t.Setenv("EMOJI_CRYPTO_ENABLED", "0")
	if cryptoPrice() != "" {
		t.Fatal("disabled provider offered")
	}
	t.Setenv("EMOJI_CRYPTO_ENABLED", "1")
	status := "active"
	old := http.DefaultTransport
	defer func() { http.DefaultTransport = old }()
	http.DefaultTransport = mockTransport(func(r *http.Request) (*http.Response, error) {
		body := `{"ok":true,"result":true}`
		if r.URL.Host != "pay.crypt.bot" {
			t.Fatal("unexpected message on verify")
		}
		if r.URL.Host == "pay.crypt.bot" {
			if r.Header.Get("Crypto-Pay-API-Token") != "test" || r.URL.Path != "/api/getInvoices" {
				t.Fatal("incorrect request")
			}
			body = `{"ok":true,"result":{"items":[{"invoice_id":42,"currency_type":"fiat","fiat":"USD","amount":"4.99","payload":"syndicate:check-emoji:v1:7","status":"paid"}]}}`
		}
		body = strings.Replace(body, "paid", status, 1)
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(body))}, nil
	})
	if _, err := db.Exec("INSERT INTO EmojiCryptoOrders(user_id,invoice_id,usd) VALUES(7,42,4.99)"); err != nil {
		t.Fatal(err)
	}
	t.Setenv("EMOJI_PRICE_USD", "5.99")
	if _, err := e.cryptoOrder(ctx, 8, 42, "5.99", emoji); err == nil {
		t.Fatal("wrong buyer")
	}
	for _, st := range []string{"active", "expired"} {
		status = st
		if notice, unlock := e.verifyCrypto(ctx, 7, 42, emoji); unlock || notice == "" {
			t.Fatal(st, notice)
		}
	}
	status = "paid"
	if notice, unlock := e.verifyCrypto(ctx, 7, 42, emoji); !unlock {
		t.Fatal(notice)
	}
	if _, unlock := e.verifyCrypto(ctx, 7, 42, emoji); unlock {
		t.Fatal("duplicate unlock")
	}
	if ok, err := e.hasEmojiPass(ctx, 7); !ok || err != nil {
		t.Fatal(ok, err)
	}
	if ok, err := e.hasEmojiPass(ctx, 8); ok || err != nil {
		t.Fatal(ok, err)
	}
}
