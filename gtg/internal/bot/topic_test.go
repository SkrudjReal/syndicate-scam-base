package bot

import (
	"testing"

	"github.com/i-execute/GTG/entities"
	"github.com/i-execute/GTG/schema"
	"github.com/i-execute/GTG/tl"
	"github.com/i-execute/GTG/tlpack"
	"syndicate/gtg/internal/middleware"
)

func TestHTMLCommandTopic(t *testing.T) {
	e := &Engine{entities: entities.New()}
	if err := e.entities.Put(entities.Entity{ID: 42, AccessHash: 100, Kind: entities.Channel}); err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct {
		name               string
		forum              bool
		parent, root, want int32
	}{
		{"topic post", true, 55, 0, 55},
		{"reply in topic", true, 123, 55, 55},
		{"general", true, 1, 0, 0},
		{"ordinary reply", false, 123, 0, 0},
		{"non-forum thread", false, 123, 55, 0},
	} {
		t.Run(tc.name, func(t *testing.T) {
			header := dyn("messageReplyHeader", map[string]any{"forum_topic": tc.forum, "reply_to_msg_id": tc.parent})
			if tc.root != 0 {
				header.Fields["reply_to_top_id"] = tc.root
			}
			ev := &middleware.Event{ChatID: 42, Text: "+скам @example", Raw: dyn("message", map[string]any{"reply_to": header})}
			req, err := e.htmlRequest(ev, "<b>OK</b>", nil)
			if err != nil {
				t.Fatal(err)
			}
			obj, err := tlpack.DynamicToObject(schema.BuiltinRegistry(), req)
			if err != nil {
				t.Fatal(err)
			}
			if _, err := tlpack.Encode(obj); err != nil {
				t.Fatal(err)
			}
			reply, hasReply := req.Fields["reply_to"].(tl.Dynamic)
			flags := req.Fields["flags"].(int32)
			if hasReply != (tc.want != 0) || (flags&1 != 0) != hasReply || flags&8 == 0 || flags&2 == 0 || req.Fields["no_webpage"] != true {
				t.Fatalf("unexpected flags %d, reply: %v", flags, reply)
			}
			if hasReply && (reply.Name != "inputReplyToMessage" || reply.Fields["reply_to_msg_id"] != tc.want) {
				t.Fatalf("expected topic %d, got %v", tc.want, reply)
			}
		})
	}
}
