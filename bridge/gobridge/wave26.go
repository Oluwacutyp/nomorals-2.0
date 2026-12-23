// wave26.go — wave-26 department verbs for the whatsmeow rung.
//
// Mirror of bridge/whatsapp-wave26.mjs (Baileys).  The Python
// adapter layer (nomorals/social/chat/wave26_adapters.py)
// translates wave-25 department specs into bridge envelopes; three
// verbs did not exist on either bridge and land here:
//
//   sticker_react  sticker-as-reaction: an associatedChildMessage
//                  wrapping a StickerMessage, associationType 11,
//                  parented on the supplied message key.  The
//                  wrapper is built by protoreflection because
//                  whether the pinned whatsmeow proto carries
//                  associatedChildMessage is a build-time fact this
//                  code must not guess: absent field = honest
//                  refusal in words, never a plain sticker dressed
//                  as a reaction.
//   chat_theme     ChatThemeSetting (protocolMessage type 34).
//                  The department hand-encodes the wire bytes
//                  (themes/wire.py); this verb unmarshals them into
//                  the whatsmeow message (unknown fields survive
//                  the round trip, so the relay is byte-faithful
//                  even when the pinned proto predates the type)
//                  and sends.  Receipt is transport acceptance
//                  only — sent-unverified, never "applied".
//   richmsg        proto-gated rich message (requestPayment /
//                  order / product / template / liveLocation /
//                  event).  Constructed by reflection + protojson
//                  only when the pinned proto carries the field;
//                  catalog field claims are unverified, so a
//                  protojson refusal surfaces verbatim.  Creative/
//                  test labels ride untouched.
//
// Exactly-once: verbs dedupe bridge-side on dedupe_key (bounded
// cache of completed replies) and honor client_message_id as the
// stanza id, so a retried envelope collapses onto the first send
// within this process and onto one wire id across restarts where
// WhatsApp honors caller ids.
package main

import (
	"context"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"sync"

	"go.mau.fi/whatsmeow"
	waE2E "go.mau.fi/whatsmeow/proto/waE2E"
	"go.mau.fi/whatsmeow/types"
	"google.golang.org/protobuf/encoding/protojson"
	"google.golang.org/protobuf/proto"
	"google.golang.org/protobuf/reflect/protoreflect"
)

// ── dedupe cache (bridge-side exactly-once) ─────────────────────────

type wave26DedupeCache struct {
	mu    sync.Mutex
	limit int
	done  map[string]map[string]any
	order []string
}

func newWave26DedupeCache(limit int) *wave26DedupeCache {
	return &wave26DedupeCache{
		limit: limit, done: map[string]map[string]any{}}
}

func (c *wave26DedupeCache) get(key string) (map[string]any, bool) {
	if key == "" {
		return nil, false
	}
	c.mu.Lock()
	defer c.mu.Unlock()
	out, ok := c.done[key]
	return out, ok
}

func (c *wave26DedupeCache) put(key string, reply map[string]any) {
	if key == "" {
		return
	}
	c.mu.Lock()
	defer c.mu.Unlock()
	if _, exists := c.done[key]; !exists {
		c.order = append(c.order, key)
	}
	c.done[key] = reply
	for len(c.order) > c.limit {
		delete(c.done, c.order[0])
		c.order = c.order[1:]
	}
}

var wave26Dedupe = newWave26DedupeCache(512)

// wave26Cached replies from the dedupe cache when this exact
// envelope already completed; true means the caller is done.
func (b *bridge) wave26Cached(cc *clientConn, id string,
	req request) bool {
	cached, ok := wave26Dedupe.get(
		strings.TrimSpace(req.str("dedupe_key")))
	if !ok {
		return false
	}
	out := make(map[string]any, len(cached)+1)
	for k, v := range cached {
		out[k] = v
	}
	out["deduped"] = true
	b.reply(cc, id, out)
	return true
}

func (b *bridge) wave26Done(cc *clientConn, id string,
	req request, out map[string]any) {
	wave26Dedupe.put(strings.TrimSpace(req.str("dedupe_key")), out)
	b.reply(cc, id, out)
}

// ── validation (mirrors wave26_adapters.validate_bridge_cmd) ────────

var wave26RichProtoFields = map[string]string{
	"request_payment": "requestPaymentMessage",
	"order":           "orderMessage",
	"product":         "productMessage",
	"template":        "templateMessage",
	"live_location":   "liveLocationMessage",
	"event":           "eventMessage",
}

func validateWave26Cmd(req request) []string {
	var errs []string
	cmd := req.str("cmd")
	if strings.TrimSpace(req.str("chat")) == "" {
		errs = append(errs, cmd+" needs chat")
	}
	switch cmd {
	case "sticker_react":
		if strings.TrimSpace(req.str("message_id")) == "" {
			errs = append(errs, "sticker_react needs message_id")
		}
		if req.num("association_type", 0) != 11 {
			errs = append(errs,
				"sticker_react association_type must be 11")
		}
		if strings.TrimSpace(req.str("path")) == "" &&
			strings.TrimSpace(req.str("media_ref")) == "" {
			errs = append(errs,
				"sticker_react needs path or media_ref")
		}
		key, _ := req["key"].(map[string]any)
		remote, _ := key["remoteJid"].(string)
		kid, _ := key["id"].(string)
		if strings.TrimSpace(remote) == "" ||
			strings.TrimSpace(kid) == "" {
			errs = append(errs,
				"sticker_react key needs remoteJid and id")
		}
	case "chat_theme":
		spec, _ := req["spec"].(map[string]any)
		if len(spec) == 0 &&
			strings.TrimSpace(req.str("wire_hex")) == "" {
			errs = append(errs, "chat_theme needs wire_hex or spec")
		}
	case "richmsg":
		field, ok := wave26RichProtoFields[req.str("kind")]
		if !ok {
			errs = append(errs, fmt.Sprintf(
				"richmsg kind %s has no proto-gated verb form",
				req.str("kind")))
		} else if req.str("proto_field") != field {
			errs = append(errs,
				"richmsg proto_field does not match kind")
		}
		if _, ok := req["fields"].(map[string]any); !ok {
			errs = append(errs, "richmsg needs fields")
		}
	default:
		errs = append(errs, "unknown wave26 verb "+cmd)
	}
	return errs
}

// ── protoreflection helpers ─────────────────────────────────────────
// The pinned whatsmeow proto may or may not carry the wave-26
// types; reflection turns that build-time fact into a runtime gate
// instead of a compile-time guess.

func wave26Field(desc protoreflect.MessageDescriptor,
	names ...string) protoreflect.FieldDescriptor {
	for _, name := range names {
		if fd := desc.Fields().ByName(
			protoreflect.Name(name)); fd != nil {
			return fd
		}
	}
	return nil
}

func wave26Child(m protoreflect.Message,
	fd protoreflect.FieldDescriptor) protoreflect.Message {
	child := m.NewField(fd).Message()
	m.Set(fd, protoreflect.ValueOfMessage(child))
	return child
}

func wave26SetString(m protoreflect.Message, value string,
	names ...string) bool {
	fd := wave26Field(m.Descriptor(), names...)
	if fd == nil || fd.Kind() != protoreflect.StringKind {
		return false
	}
	m.Set(fd, protoreflect.ValueOfString(value))
	return true
}

func wave26SetBool(m protoreflect.Message, value bool,
	names ...string) bool {
	fd := wave26Field(m.Descriptor(), names...)
	if fd == nil || fd.Kind() != protoreflect.BoolKind {
		return false
	}
	m.Set(fd, protoreflect.ValueOfBool(value))
	return true
}

func wave26SetInt(m protoreflect.Message, value int64,
	names ...string) bool {
	fd := wave26Field(m.Descriptor(), names...)
	if fd == nil {
		return false
	}
	switch fd.Kind() {
	case protoreflect.EnumKind:
		m.Set(fd, protoreflect.ValueOfEnum(
			protoreflect.EnumNumber(value)))
	case protoreflect.Int32Kind, protoreflect.Sint32Kind,
		protoreflect.Sfixed32Kind:
		m.Set(fd, protoreflect.ValueOfInt32(int32(value)))
	case protoreflect.Int64Kind, protoreflect.Sint64Kind,
		protoreflect.Sfixed64Kind:
		m.Set(fd, protoreflect.ValueOfInt64(value))
	case protoreflect.Uint32Kind, protoreflect.Fixed32Kind:
		m.Set(fd, protoreflect.ValueOfUint32(uint32(value)))
	case protoreflect.Uint64Kind, protoreflect.Fixed64Kind:
		m.Set(fd, protoreflect.ValueOfUint64(uint64(value)))
	default:
		return false
	}
	return true
}

// buildAssociatedChildMessage wraps a sticker in the
// associationType-11 associated-child envelope parented on key.
// A pinned proto without the field is an honest refusal.
func buildAssociatedChildMessage(
	sticker *waE2E.StickerMessage,
	key map[string]any) (*waE2E.Message, error) {
	msg := &waE2E.Message{}
	mr := msg.ProtoReflect()
	fd := wave26Field(mr.Descriptor(), "associatedChildMessage")
	if fd == nil {
		return nil, errors.New(
			"this whatsmeow build has no associatedChildMessage " +
				"proto field — sticker reactions are unavailable " +
				"on this bridge (bump the whatsmeow pin; refusing " +
				"to send a plain sticker dressed as a reaction)")
	}
	child := wave26Child(mr, fd)
	innerFd := wave26Field(child.Descriptor(), "message")
	if innerFd == nil {
		return nil, errors.New(
			"associatedChildMessage carries no message field in " +
				"this whatsmeow build — sticker reactions " +
				"unavailable")
	}
	inner := wave26Child(child, innerFd)
	stickerFd := wave26Field(inner.Descriptor(), "stickerMessage")
	if stickerFd == nil {
		return nil, errors.New(
			"associated child message carries no stickerMessage " +
				"field in this whatsmeow build")
	}
	inner.Set(stickerFd,
		protoreflect.ValueOfMessage(sticker.ProtoReflect()))
	assocFd := wave26Field(child.Descriptor(), "messageAssociation")
	if assocFd == nil {
		return nil, errors.New(
			"associatedChildMessage carries no messageAssociation " +
				"field in this whatsmeow build")
	}
	assoc := wave26Child(child, assocFd)
	if !wave26SetInt(assoc, 11, "associationType") {
		return nil, errors.New(
			"messageAssociation carries no associationType field " +
				"in this whatsmeow build")
	}
	parentFd := wave26Field(assoc.Descriptor(), "parentMessageKey")
	if parentFd == nil {
		return nil, errors.New(
			"messageAssociation carries no parentMessageKey field " +
				"in this whatsmeow build")
	}
	parent := wave26Child(assoc, parentFd)
	remote, _ := key["remoteJid"].(string)
	kid, _ := key["id"].(string)
	fromMe, _ := key["fromMe"].(bool)
	participant, _ := key["participant"].(string)
	wave26SetString(parent, remote, "remoteJid", "remoteJID")
	wave26SetString(parent, kid, "id")
	wave26SetBool(parent, fromMe, "fromMe")
	if strings.TrimSpace(participant) != "" {
		wave26SetString(parent, participant, "participant")
	}
	return msg, nil
}

// buildChatThemeMessage builds the theme message from the
// department's hand-encoded wire bytes (preferred: byte-faithful
// raw relay) or, absent bytes, from the spec dict when the pinned
// proto carries chatThemeSetting.  protoCarried reports whether
// the pinned proto knows the type (evidence, not a gate on the
// wire-bytes path).
func buildChatThemeMessage(wireHex string,
	spec map[string]any) (msg *waE2E.Message, protoCarried bool,
	err error) {
	msg = &waE2E.Message{}
	if pmFd := wave26Field(msg.ProtoReflect().Descriptor(),
		"protocolMessage"); pmFd != nil {
		pm := msg.ProtoReflect().NewField(pmFd).Message()
		protoCarried = wave26Field(pm.Descriptor(),
			"chatThemeSetting") != nil
	}
	if strings.TrimSpace(wireHex) != "" {
		raw, derr := hex.DecodeString(strings.TrimSpace(wireHex))
		if derr != nil {
			return nil, protoCarried, fmt.Errorf(
				"chat_theme wire_hex is not hex: %w", derr)
		}
		if uerr := proto.Unmarshal(raw, msg); uerr != nil {
			return nil, protoCarried, fmt.Errorf(
				"chat_theme wire bytes do not decode: %w", uerr)
		}
		if proto.Size(msg) == 0 {
			return nil, protoCarried, errors.New(
				"chat_theme wire bytes decode to an empty message")
		}
		return msg, protoCarried, nil
	}
	if !protoCarried {
		return nil, false, errors.New(
			"this whatsmeow build has no chatThemeSetting proto " +
				"field and no wire bytes were supplied — chat " +
				"themes need the hand-encoded wire form or a " +
				"newer whatsmeow pin")
	}
	pmSpec, _ := spec["protocolMessage"].(map[string]any)
	cts, _ := pmSpec["chatThemeSetting"].(map[string]any)
	if len(cts) == 0 {
		return nil, protoCarried, errors.New(
			"chat_theme spec carries no " +
				"protocolMessage.chatThemeSetting")
	}
	pmFd := wave26Field(msg.ProtoReflect().Descriptor(),
		"protocolMessage")
	pm := wave26Child(msg.ProtoReflect(), pmFd)
	blob, merr := json.Marshal(map[string]any{
		"type": 34, "chatThemeSetting": cts})
	if merr != nil {
		return nil, protoCarried, merr
	}
	if uerr := (protojson.UnmarshalOptions{
		DiscardUnknown: false}).Unmarshal(
		blob, pm.Interface()); uerr != nil {
		return nil, protoCarried, fmt.Errorf(
			"chat_theme spec does not fit the pinned proto: %w",
			uerr)
	}
	return msg, protoCarried, nil
}

// buildRichMessage constructs a proto-gated rich message from the
// department fields.  Helper keys the spec carries for humans
// (minor-unit mirrors) are stripped; labels are not.
func buildRichMessage(kind string,
	fields map[string]any) (*waE2E.Message, error) {
	field, ok := wave26RichProtoFields[kind]
	if !ok {
		return nil, fmt.Errorf(
			"richmsg kind %s has no proto-gated verb form", kind)
	}
	msg := &waE2E.Message{}
	mr := msg.ProtoReflect()
	fd := wave26Field(mr.Descriptor(), field)
	if fd == nil {
		return nil, fmt.Errorf(
			"this whatsmeow build has no %s proto field — "+
				"richmsg.%s is unavailable on this bridge",
			field, kind)
	}
	clean := make(map[string]any, len(fields))
	for k, v := range fields {
		if k == "amount_minor" || k == "total_minor" {
			continue
		}
		clean[k] = v
	}
	if prod, ok := clean["product"].(map[string]any); ok {
		prodCopy := make(map[string]any, len(prod))
		for k, v := range prod {
			if k != "price_minor" {
				prodCopy[k] = v
			}
		}
		clean["product"] = prodCopy
	}
	child := wave26Child(mr, fd)
	blob, err := json.Marshal(clean)
	if err != nil {
		return nil, err
	}
	if err := (protojson.UnmarshalOptions{
		DiscardUnknown: false}).Unmarshal(
		blob, child.Interface()); err != nil {
		return nil, fmt.Errorf(
			"richmsg.%s fields do not fit the pinned proto "+
				"(catalog claims are unverified): %w", kind, err)
	}
	return msg, nil
}

// ── verbs ───────────────────────────────────────────────────────────

func (b *bridge) wave26Extra(req request) whatsmeow.SendRequestExtra {
	extra := whatsmeow.SendRequestExtra{}
	if mid := strings.TrimSpace(req.str("client_message_id")); mid != "" {
		extra.ID = types.MessageID(mid)
	}
	return extra
}

func (b *bridge) cmdStickerReact(ctx context.Context,
	cc *clientConn, id string, req request) {
	if b.wave26Cached(cc, id, req) {
		return
	}
	if errs := validateWave26Cmd(req); len(errs) > 0 {
		b.reply(cc, id, map[string]any{
			"ok": false, "error": strings.Join(errs, "; ")})
		return
	}
	chat, err := parseJID(req.str("chat"))
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	path := strings.TrimSpace(req.str("path"))
	if path == "" {
		path = strings.TrimSpace(req.str("media_ref"))
	}
	if strings.ToLower(filepath.Ext(path)) != ".webp" {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "a sticker reaction needs a WebP sticker"})
		return
	}
	data, err := os.ReadFile(path)
	if err != nil {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "sticker file not found: " + path})
		return
	}
	var up whatsmeow.UploadResponse
	if chat.Server == types.NewsletterServer {
		up, err = b.cli.UploadNewsletter(ctx, data,
			whatsmeow.MediaImage)
	} else {
		up, err = b.cli.Upload(ctx, data, whatsmeow.MediaImage)
	}
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	sticker := &waE2E.StickerMessage{
		URL: proto.String(up.URL), DirectPath: proto.String(up.DirectPath),
		MediaKey: up.MediaKey, Mimetype: proto.String("image/webp"),
		FileSHA256: up.FileSHA256, FileEncSHA256: up.FileEncSHA256,
		FileLength: proto.Uint64(up.FileLength),
		IsAnimated: proto.Bool(webpIsAnimated(data)),
	}
	key, _ := req["key"].(map[string]any)
	msg, err := buildAssociatedChildMessage(sticker, key)
	if err != nil {
		b.reply(cc, id, map[string]any{
			"ok": false, "error": err.Error()})
		return
	}
	resp, err := b.cli.SendMessage(ctx, chat, msg, b.wave26Extra(req))
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	b.wave26Done(cc, id, req, map[string]any{
		"ok": true, "message_id": string(resp.ID)})
}

func (b *bridge) cmdChatTheme(ctx context.Context,
	cc *clientConn, id string, req request) {
	if b.wave26Cached(cc, id, req) {
		return
	}
	if errs := validateWave26Cmd(req); len(errs) > 0 {
		b.reply(cc, id, map[string]any{
			"ok": false, "error": strings.Join(errs, "; ")})
		return
	}
	chat, err := parseJID(req.str("chat"))
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	spec, _ := req["spec"].(map[string]any)
	msg, protoCarried, err := buildChatThemeMessage(
		req.str("wire_hex"), spec)
	if err != nil {
		b.reply(cc, id, map[string]any{
			"ok": false, "error": err.Error()})
		return
	}
	resp, err := b.cli.SendMessage(ctx, chat, msg, b.wave26Extra(req))
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	// Transport acceptance only: WhatsApp gives no applied
	// confirmation (themes department: sent-unverified).
	b.wave26Done(cc, id, req, map[string]any{
		"ok": true, "message_id": string(resp.ID),
		"verification": "sent-unverified",
		"proto_carried": protoCarried})
}

func (b *bridge) cmdRichMsg(ctx context.Context,
	cc *clientConn, id string, req request) {
	if b.wave26Cached(cc, id, req) {
		return
	}
	if errs := validateWave26Cmd(req); len(errs) > 0 {
		b.reply(cc, id, map[string]any{
			"ok": false, "error": strings.Join(errs, "; ")})
		return
	}
	chat, err := parseJID(req.str("chat"))
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	fields, _ := req["fields"].(map[string]any)
	msg, err := buildRichMessage(req.str("kind"), fields)
	if err != nil {
		b.reply(cc, id, map[string]any{
			"ok": false, "error": err.Error()})
		return
	}
	resp, err := b.cli.SendMessage(ctx, chat, msg, b.wave26Extra(req))
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	b.wave26Done(cc, id, req, map[string]any{
		"ok": true, "message_id": string(resp.ID)})
}
