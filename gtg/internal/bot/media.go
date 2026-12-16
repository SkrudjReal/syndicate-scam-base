package bot

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"github.com/i-execute/GTG/client"
	"github.com/i-execute/GTG/session"
	"github.com/i-execute/GTG/tl"
	"html"
	"sort"
	"strings"
	"sync"
	"syndicate/gtg/internal/middleware"
	"unicode/utf16"
)

type messageKey struct {
	chat int64
	id   int32
}
type messageCache struct {
	sync.Mutex
	items map[messageKey]tl.Dynamic
	ring  [2048]messageKey
	next  int
}

func (m *messageCache) remember(ev *middleware.Event) {
	k := messageKey{telegramChat(ev), ev.MessageID}
	if k.id <= 0 {
		return
	}
	m.Lock()
	defer m.Unlock()
	if m.items == nil {
		m.items = make(map[messageKey]tl.Dynamic)
	}
	if _, ok := m.items[k]; !ok {
		delete(m.items, m.ring[m.next])
		m.ring[m.next] = k
		m.next = (m.next + 1) % len(m.ring)
	}
	m.items[k] = ev.Raw
}
func (m *messageCache) get(chat int64, id int32) (tl.Dynamic, bool) {
	m.Lock()
	defer m.Unlock()
	v, ok := m.items[messageKey{chat, id}]
	return v, ok
}
func (e *Engine) source(ctx context.Context, ev *middleware.Event) (tl.Dynamic, error) {
	if replyID(ev) != 0 {
		return e.reply(ctx, ev)
	}
	return ev.Raw, nil
}
func staffText(ev *middleware.Event) string {
	head, body, _ := strings.Cut(ev.Text, "\n")
	start := len(utf16.Encode([]rune(head))) + 1
	units := utf16.Encode([]rune(body))
	tags := map[string]string{"messageEntityBold": "b", "messageEntityItalic": "i", "messageEntityUnderline": "u", "messageEntityStrike": "s", "messageEntityCode": "code", "messageEntitySpoiler": "tg-spoiler", "messageEntityBlockquote": "blockquote"}
	open, close := map[int]string{}, map[int]string{}
	for _, ent := range objects(ev.Raw.Fields["entities"]) {
		off, _ := asInt32(ent.Fields["offset"])
		ln, _ := asInt32(ent.Fields["length"])
		a, b := int(off)-start, int(off)+int(ln)-start
		if a < 0 || b > len(units) || a >= b {
			continue
		}
		tag := tags[ent.Name]
		attr := ""
		switch ent.Name {
		case "messageEntityCustomEmoji":
			tag = "tg-emoji"
			attr = fmt.Sprintf(` emoji-id="%d"`, ent.Fields["document_id"])
		case "messageEntityTextUrl":
			u, _ := ent.Fields["url"].(string)
			if strings.HasPrefix(u, "https://") {
				tag = "a"
				attr = ` href="` + html.EscapeString(u) + `"`
			}
		}
		if tag == "" {
			continue
		}
		open[a] += "<" + tag + attr + ">"
		close[b] = "</" + tag + ">" + close[b]
	}
	var out strings.Builder
	for i := 0; i < len(units); {
		j := i + 1
		if utf16.IsSurrogate(rune(units[i])) && j < len(units) {
			j++
		}
		out.WriteString(close[i] + open[i] + html.EscapeString(string(utf16.Decode(units[i:j]))))
		i = j
	}
	return strings.TrimSpace(out.String() + close[len(units)])
}
func (e *Engine) download(ctx context.Context, msg tl.Dynamic) ([]byte, string, error) {
	media, _ := msg.Fields["media"].(tl.Dynamic)
	file, photo := media.Fields["photo"].(tl.Dynamic)
	kind, mime := "inputPhotoFileLocation", "image/jpeg"
	var size int64
	thumb := ""
	if photo {
		for _, s := range objects(file.Fields["sizes"]) {
			n, _ := asInt64(s.Fields["size"])
			if sizes, ok := s.Fields["sizes"].([]any); ok && len(sizes) > 0 {
				n, _ = asInt64(sizes[len(sizes)-1])
			}
			if n > size {
				size = n
				thumb, _ = s.Fields["type"].(string)
			}
		}
	} else {
		file, _ = media.Fields["document"].(tl.Dynamic)
		kind = "inputDocumentFileLocation"
		mime, _ = file.Fields["mime_type"].(string)
		size, _ = asInt64(file.Fields["size"])
	}
	if size <= 0 || size > 100<<20 {
		return nil, "", errors.New("missing or oversized attachment")
	}
	loc, err := e.managed.BuildAny(kind, client.Params{"id": file.Fields["id"], "access_hash": file.Fields["access_hash"], "file_reference": file.Fields["file_reference"], "thumb_size": thumb})
	if err != nil {
		return nil, "", err
	}
	dc, _ := asInt32(file.Fields["dc_id"])
	b, _, err := client.TurboDownloadBytes(ctx, e.managed, loc, size, client.TransferOptions{TargetDC: int(dc), ConnectionsPerDC: 1, DCResolver: client.DCMapResolver(session.ProductionDCs(), client.Intermediate, false)})
	return b, mime, err
}
func (e *Engine) avatar(ctx context.Context, ev *middleware.Event) (string, error) {
	msg := ev.Raw
	if msg.Fields["media"] == nil {
		var err error
		msg, err = e.source(ctx, ev)
		if err != nil {
			return "", err
		}
	}
	b, mime, err := e.download(ctx, msg)
	if err != nil {
		return "", err
	}
	if mime != "image/jpeg" {
		return "", nil
	}
	var sent sentMessage
	fields := map[string]string{"chat_id": fmt.Sprint(telegramChat(ev)), "caption": themedIcon(icons.User).HTML() + " Аватар сотрудника", "parse_mode": "HTML"}
	if topic := thread(ev); topic != 0 {
		fields["message_thread_id"] = fmt.Sprint(topic)
	}
	err = e.upload(ctx, "sendPhoto", "photo", "avatar.jpg", fields, bytes.NewReader(b), &sent)
	if err != nil || len(sent.Photo) == 0 {
		return "", err
	}
	return sent.Photo[len(sent.Photo)-1].File, nil
}

func (e *Engine) album(ctx context.Context, ev *middleware.Event, msg tl.Dynamic) ([]tl.Dynamic, error) {
	group, _ := asInt64(msg.Fields["grouped_id"])
	if group == 0 {
		return []tl.Dynamic{msg}, nil
	}
	id, _ := asInt32(msg.Fields["id"])
	chat := telegramChat(ev)
	var ids []any
	for n := max(1, id-9); n <= id+9; n++ {
		ids = append(ids, dyn("inputMessageID", map[string]any{"id": n}))
	}
	args := map[string]any{"id": ids}
	method := "messages.getMessages"
	if chat < -1000000000000 {
		ch, ok := e.entities.ChannelByID(chat)
		if !ok {
			return nil, errors.New("album channel unavailable")
		}
		method = "channels.getMessages"
		args["channel"] = ch
	}
	value, err := e.managed.Call(ctx, dyn(method, args))
	if err != nil {
		return nil, err
	}
	var album []tl.Dynamic
	for _, m := range objects(value.Fields["messages"]) {
		if m.Fields["grouped_id"] == group && peerID(m.Fields["peer_id"]) == ev.ChatID {
			album = append(album, m)
		}
	}
	if len(album) < 2 {
		return nil, errors.New("incomplete album")
	}
	sort.Slice(album, func(i, j int) bool {
		a, _ := asInt32(album[i].Fields["id"])
		b, _ := asInt32(album[j].Fields["id"])
		return a < b
	})
	return album, nil
}
