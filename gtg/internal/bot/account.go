package bot

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/i-execute/GTG/client"
	"github.com/i-execute/GTG/entities"
	"github.com/i-execute/GTG/session"
	"github.com/i-execute/GTG/tl"
	"github.com/i-execute/GTG/tlpack"
	_ "modernc.org/sqlite"
	"syndicate/gtg/internal/middleware"
)

func rootFile(name string) string {
	return filepath.Join(filepath.Dir(os.Getenv("SETTINGS_FILE")), name)
}
func dyn(name string, f map[string]any) tl.Dynamic { return tl.Dynamic{Name: name, Fields: f} }
func objects(v any) []tl.Dynamic {
	items, _ := v.([]any)
	out := make([]tl.Dynamic, 0, len(items))
	for _, item := range items {
		if m, ok := item.(tl.Dynamic); ok {
			out = append(out, m)
		}
	}
	return out
}
func (e *Engine) startAccount(ctx context.Context) error {
	path := os.Getenv("HELPER_SESSION")
	if path == "" {
		path = rootFile("core/sessions/ses.session")
	}
	db, err := sql.Open("sqlite", "file:"+path+"?mode=ro")
	if err != nil {
		return err
	}
	defer db.Close()
	var key []byte
	var dc int
	var id int64
	if err = db.QueryRowContext(ctx, "SELECT dc_id,auth_key,user_id FROM sessions WHERE test_mode=0").Scan(&dc, &key, &id); err != nil {
		return err
	}
	if len(key) != 256 || dc < 1 || dc > 5 || id <= 0 {
		return errors.New("invalid helper session")
	}
	if err = e.guard.load(); err != nil {
		return err
	}
	cfg := client.Config{UpdateBuffer: 4096, Endpoint: dcEndpoint(dc), Transport: client.Intermediate, AuthKey: key, APIID: e.cfg.APIID, APIHash: []byte(e.cfg.APIHash), DeviceModel: e.cfg.AppName, SystemVersion: "Linux", AppVersion: "1.0", Language: "en", DC: dc, SchemaLoader: e.schemaLoader}
	a, err := client.DialManaged(cfg, client.DCMapResolver(session.ProductionDCs(), client.Intermediate, false), client.RetryPolicy{MaxAttempts: 4, Backoff: time.Second, MaxFloodWait: 30 * time.Second})
	if err != nil {
		return err
	}
	self, err := a.Call(ctx, dyn("users.getUsers", map[string]any{"id": []any{dyn("inputUserSelf", nil)}}))
	if err != nil {
		a.Close()
		return err
	}
	users := objects(self.Fields["items"])
	if len(users) != 1 || users[0].Fields["id"] != id || users[0].Fields["bot"] == true {
		a.Close()
		return errors.New("unexpected helper identity")
	}
	e.accountID = id
	e.accountPeers = entities.New()
	rows, err := db.QueryContext(ctx, "SELECT id,access_hash FROM peers WHERE id < -1000000000000 AND access_hash IS NOT NULL")
	if err != nil {
		a.Close()
		return err
	}
	defer rows.Close()
	for rows.Next() {
		var cid, hash int64
		if err = rows.Scan(&cid, &hash); err != nil {
			a.Close()
			return err
		}
		if hash != 0 {
			e.accountPeers.Put(entities.Entity{ID: -cid - 1000000000000, AccessHash: hash, Kind: entities.Channel})
		}
	}
	if err = rows.Err(); err != nil {
		a.Close()
		return err
	}
	e.account = a
	return nil
}
func (e *Engine) watchAccount(ctx context.Context) error {
	return runUpdates(ctx, e.account, func(c context.Context, res *client.ObjectResult) error {
		if res == nil || res.Object() == nil {
			return nil
		}
		_ = e.accountPeers.IngestObject(res.Object())
		obj := tlpack.ObjectToDynamic(res.Object())
		for _, u := range append(objects(obj.Fields["updates"]), obj) {
			if u.Name == "updateChannel" || u.Name == "updateChannelParticipant" {
				select {
				case e.joinUpdate <- struct{}{}:
				default:
				}
				break
			}
		}
		return nil
	})
}
func (e *Engine) accountSend(ctx context.Context, chat int64, text string) error {
	peer, ok := e.accountPeers.PeerByID(chat)
	if !ok {
		return errors.New("helper has no access to this chat")
	}
	_, err := e.account.Call(ctx, dyn("messages.sendMessage", map[string]any{"peer": peer, "message": text, "random_id": randomInt64(), "flags": noWebpage, "no_webpage": true}))
	return err
}
func (e *Engine) notify(ctx context.Context, ev *middleware.Event, c change, p person) error {
	sign := "-"
	if c.add {
		sign = "+"
	}
	var logErr, globalErr error
	if dest := configuredID("COMMAND_LOG_CHAT_ID"); dest != 0 {
		logErr = e.reserveAPI(ctx, "sendMessage", map[string]any{"chat_id": dest, "parse_mode": "HTML", "text": themedIcon(icons.Edit).HTML() + " " + e.sender(ev.UserID).mention() + " <code>" + sign + c.kind + "</code> " + p.mention()}, nil)
	}
	if !c.automatic && c.kind == "скам" && (c.batch && c.add || telegramChat(ev) == configuredID("REPORT_CHAT_ID")) && configuredID("GLOBAL_CHAT_ID") != 0 {
		text := fmt.Sprintf("Глоразбан @%d", p.ID)
		if c.add {
			text = fmt.Sprintf("Глобан @%d\n%s", p.ID, strings.ReplaceAll(c.reason, "@", ""))
		}
		globalErr = e.accountSend(ctx, configuredID("GLOBAL_CHAT_ID"), text)
	}
	return errors.Join(logErr, globalErr)
}

type sentMessage struct {
	ID    int32 `json:"message_id"`
	Photo []struct {
		File string `json:"file_id"`
	}
}

func (e *Engine) reserve(ctx context.Context, ev *middleware.Event, target int64) (string, error) {
	dest := configuredID("RESERVE_CHAT_ID")
	if dest == 0 {
		return "", errors.New("reserve chat missing")
	}
	src, err := e.source(ctx, ev)
	if err != nil {
		return "", err
	}
	items, err := e.album(ctx, ev, src)
	if err != nil {
		return "", err
	}
	var ids []int32
	for _, msg := range items {
		id, _ := asInt32(msg.Fields["id"])
		if id <= 0 {
			return "", errors.New("missing message")
		}
		ids = append(ids, id)
	}
	var copied []sentMessage
	err = e.reserveAPI(ctx, "copyMessages", map[string]any{"chat_id": dest, "from_chat_id": telegramChat(ev), "message_ids": ids}, &copied)
	if err != nil || len(copied) != len(ids) {
		return "", errors.New("incomplete proof copy")
	}
	var receipt sentMessage
	text := fmt.Sprintf("%s Доказательства по @%d • автор @%d", themedIcon(icons.Folder).HTML(), target, peerID(src.Fields["from_id"]))
	err = e.reserveAPI(ctx, "sendMessage", map[string]any{"chat_id": dest, "parse_mode": "HTML", "text": text, "reply_parameters": map[string]any{"message_id": copied[len(copied)-1].ID}}, &receipt)
	if err != nil {
		return "", err
	}
	return fmt.Sprintf("https://t.me/c/%d/%d", -dest-1000000000000, receipt.ID), nil
}
