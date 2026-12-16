package bot

import (
	"context"
	"database/sql"
	"errors"
	"strconv"
	"strings"
	"time"

	"github.com/i-execute/GTG/tl"
	"syndicate/gtg/internal/middleware"
)

func restriction(participant any) string {
	p, _ := participant.(tl.Dynamic)
	if p.Name != "channelParticipantBanned" {
		return ""
	}
	rights, _ := p.Fields["banned_rights"].(tl.Dynamic)
	if rights.Fields["view_messages"] == true {
		return "ban"
	}
	if rights.Fields["send_messages"] == true || rights.Fields["send_plain"] == true {
		return "mute"
	}
	return ""
}

func (e *Engine) nativeModeration(ctx context.Context, ev *middleware.Event, chat int64) error {
	if ev.Raw.Name != "updateChannelParticipant" || !tracked(chat) {
		return nil
	}
	f := ev.Raw.Fields
	before, after := restriction(f["prev_participant"]), restriction(f["new_participant"])
	if after == "" || before == after || before == "ban" {
		return nil
	}
	actor, _ := asInt64(f["actor_id"])
	qts, _ := asInt32(f["qts"])
	if actor <= 0 || actor == ev.UserID || actor == e.SelfID() || e.sender(actor).Bot || qts == 0 {
		return nil
	}
	active, err := e.member(ctx, actor)
	if err != nil || !active {
		return err
	}
	return e.recordModeration(ctx, ev, chat, actor, ev.UserID, after, qts)
}

func (e *Engine) commandTarget(ctx context.Context, ev *middleware.Event, fields []string) int64 {
	if len(fields) > 1 {
		token := identifier(fields[1])
		if id, err := strconv.ParseInt(token, 10, 64); err == nil && id > 0 {
			return id
		}
		if usernameRE.MatchString(token) && token != fields[1] {
			p, err := e.resolveRecipient(ctx, token)
			if err == nil && p.ID > 0 {
				return p.ID
			}
			return 0
		}
	}
	if replyID(ev) != 0 {
		id, _ := e.replyUser(ctx, ev)
		return id
	}
	return 0
}

// One record can have both a command ID and a Telegram participant update.
// Lock the actor row so the two worker queues can deliver in either order.
func (e *Engine) recordModeration(ctx context.Context, ev *middleware.Event, chat, actor, target int64, action string, qts int32) error {
	if e.probe != 0 || !tracked(chat) || actor <= 0 || target <= 0 || (action != "delete" && actor == target) {
		return nil
	}
	ts, _ := asInt64(ev.Raw.Fields["date"])
	if ts <= 0 {
		ts = time.Now().Unix()
	}
	day := time.Unix(ts, 0).In(moscow).Format(time.DateOnly)
	name := e.sender(actor).Name
	if name == "" {
		name = strconv.FormatInt(actor, 10)
	}
	tx, err := e.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	if _, err = tx.ExecContext(ctx, "INSERT INTO Users(id,full_name) VALUES(?,?) ON DUPLICATE KEY UPDATE id=id", actor, name); err != nil {
		return err
	}
	column, source := "command_id", ev.MessageID
	if qts != 0 {
		column, source = "update_qts", qts
	}
	if source == 0 {
		return nil
	}
	var id int64
	err = tx.QueryRowContext(ctx, "SELECT id FROM AdminModeration WHERE chat_id=? AND "+column+"=?", chat, source).Scan(&id)
	if err == nil {
		return nil
	}
	if !errors.Is(err, sql.ErrNoRows) {
		return err
	}
	if action != "delete" {
		err = tx.QueryRowContext(ctx, "SELECT id FROM AdminModeration WHERE chat_id=? AND actor_id=? AND action=? AND target_id=? AND "+column+" IS NULL AND event_time BETWEEN ? AND ? ORDER BY ABS(event_time-?),id LIMIT 1 FOR UPDATE", chat, actor, action, target, ts-30, ts+30, ts).Scan(&id)
		if err == nil {
			if _, err = tx.ExecContext(ctx, "UPDATE AdminModeration SET "+column+"=? WHERE id=?", source, id); err != nil {
				return err
			}
			return tx.Commit()
		}
		if !errors.Is(err, sql.ErrNoRows) {
			return err
		}
	}
	_, err = tx.ExecContext(ctx, "INSERT INTO AdminModeration(chat_id,actor_id,target_id,action,stat_date,event_time,"+column+") VALUES(?,?,?,?,?,?,?)", chat, actor, target, action, day, ts, source)
	if err != nil {
		return err
	}
	return tx.Commit()
}

func (e *Engine) deleteForStats(ctx context.Context, ev *middleware.Event) error {
	chat := telegramChat(ev)
	target := replyID(ev)
	if target <= 0 || ev.MessageID <= 0 {
		return nil
	}
	if err := e.api(ctx, "deleteMessage", map[string]any{"chat_id": chat, "message_id": target}, nil); err != nil {
		return err
	}
	err := e.recordModeration(ctx, ev, chat, ev.UserID, int64(target), "delete", 0)
	cleanup := e.api(ctx, "deleteMessage", map[string]any{"chat_id": chat, "message_id": ev.MessageID}, nil)
	return errors.Join(err, cleanup)
}

func moderationCommand(text, username string) (string, []string) {
	first, _, _ := strings.Cut(text, "\n")
	fields := strings.Fields(command(first, username))
	if len(fields) > 0 {
		switch fields[0] {
		case "бан", "глобан", "ban":
			return "ban", fields
		case "мут", "mute":
			return "mute", fields
		}
	}
	return "", nil
}
