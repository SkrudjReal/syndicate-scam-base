package bot

import (
	"strings"
	"testing"

	"github.com/i-execute/GTG/schema"
	"github.com/i-execute/GTG/tl"
	"github.com/i-execute/GTG/tlpack"
	"syndicate/gtg/internal/middleware"
)

func TestStarsEvents(t *testing.T) {
	const buyer = int64(200)
	for _, kind := range []string{"updateBotPrecheckoutQuery", "messageActionPaymentSentMe", "messageActionPaymentRefunded"} {
		fields := map[string]any{"currency": "XTR", "payload": []byte(emoji.payload(buyer)), "total_amount": int64(299)}
		update := tl.Dynamic{Name: kind, Fields: fields}
		if kind == "updateBotPrecheckoutQuery" {
			fields["query_id"] = int64(123)
			fields["user_id"] = buyer
		} else {
			peer := tl.Dynamic{Name: "peerUser", Fields: map[string]any{"user_id": buyer}}
			fields["charge"] = tl.Dynamic{Name: "paymentCharge", Fields: map[string]any{"id": "receipt", "provider_charge_id": ""}}
			if kind == "messageActionPaymentRefunded" {
				fields["peer"] = peer
				delete(fields, "payload")
			}
			msg := tl.Dynamic{Name: "messageService", Fields: map[string]any{"id": int32(2), "date": int32(1), "peer_id": peer, "action": update}}
			update = tl.Dynamic{Name: "updateNewMessage", Fields: map[string]any{"message": msg, "pts": int32(1), "pts_count": int32(1)}}
		}
		obj, err := tlpack.DynamicToObject(schema.BuiltinRegistry(), update)
		if err != nil {
			t.Fatal(err)
		}
		wire, err := tlpack.Encode(obj)
		if err != nil {
			t.Fatal(err)
		}
		obj, _, err = tlpack.DecodeWith(schema.BuiltinRegistry(), wire, tlpack.DefaultLimits())
		if err != nil {
			t.Fatal(err)
		}
		ev := new(Engine).extractEvent(obj)
		if ev == nil || ev.UserID != buyer || ev.Raw.Name != kind || ev.Kind != kindStars && ev.Kind != middleware.KindPrecheckout {
			t.Fatalf("%s: %+v", kind, ev)
		}
		if kind == "messageActionPaymentRefunded" {
			continue
		}
		if starsProduct(buyer, ev.Raw) != emoji || starsProduct(buyer+1, ev.Raw) != "" {
			t.Fatal(kind)
		}
		ev.Raw.Fields["currency"] = "USD"
		if starsProduct(buyer, ev.Raw) != "" {
			t.Fatal("wrong currency accepted")
		}
		ev.Raw.Fields["currency"] = "XTR"
		ev.Raw.Fields["total_amount"] = int64(298)
		if starsProduct(buyer, ev.Raw) != "" {
			t.Fatal("underpayment accepted")
		}
	}
}

func TestStarsLedger(t *testing.T) {
	db := testDB(t)
	e := &Engine{db: db}
	ctx := t.Context()
	for _, stmt := range []string{emojiLedger, emojiCheckout} {
		if _, err := db.Exec(strings.Replace(stmt, "CREATE TABLE", "CREATE TEMPORARY TABLE", 1)); err != nil {
			t.Fatal(err)
		}
	}
	for _, query := range []int64{123, 123, 456} {
		if ok, err := e.reserveCheckout(ctx, 7, query, emoji); err != nil || ok != (query == 123) {
			t.Fatal(query, ok, err)
		}
	}
	if _, err := db.Exec("UPDATE EmojiCheckout SET expires=NOW()-INTERVAL 5 MINUTE"); err != nil {
		t.Fatal(err)
	}
	if ok, err := e.reserveCheckout(ctx, 7, 456, emoji); err != nil || ok {
		t.Fatal("expired checkout reopened without reconciliation", err)
	}
	for _, step := range []struct {
		charge                string
		refund, fresh, active bool
	}{
		{"one", false, true, true},
		{"one", false, false, true},
		{"one", true, false, false},
		{"one", false, false, false},
		{"two", true, false, false},
		{"two", false, false, false},
		{"three", false, true, true},
		{"one", true, false, true},
	} {
		if fresh, err := e.recordStars(ctx, 7, step.charge, step.refund, emoji); err != nil || fresh != step.fresh {
			t.Fatal(step, err)
		}
		if active, err := e.hasEmojiPass(ctx, 7); err != nil || active != step.active {
			t.Fatal(step, err)
		}
		if active, err := e.hasEmojiPass(ctx, 8); err != nil || active {
			t.Fatal("another user unlocked", err)
		}
	}
	if ok, err := e.reserveCheckout(ctx, 7, 123, emoji); err != nil || ok {
		t.Fatal("approved despite entitlement", err)
	}
}
