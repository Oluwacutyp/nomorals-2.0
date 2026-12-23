package main

// Wave-26 verb gates: validation mirrors the Python adapter,
// dedupe collapses retries, and the proto-gated builders either
// construct a message carrying the field or refuse in words —
// whichever the pinned whatsmeow proto dictates.  No live session:
// builders and validators only.

import (
	"strings"
	"testing"

	waE2E "go.mau.fi/whatsmeow/proto/waE2E"
	"google.golang.org/protobuf/proto"
)

func TestWave26Validate(t *testing.T) {
	good := request{
		"cmd": "sticker_react", "chat": "123@g.us",
		"message_id": "M1", "association_type": float64(11),
		"path": "/tmp/s.webp",
		"key":  map[string]any{"remoteJid": "123@g.us", "id": "M1"},
	}
	if errs := validateWave26Cmd(good); len(errs) != 0 {
		t.Fatalf("good sticker_react refused: %v", errs)
	}
	bad := request{
		"cmd": "sticker_react", "chat": "123@g.us",
		"association_type": float64(7),
	}
	errs := validateWave26Cmd(bad)
	if len(errs) < 3 {
		t.Fatalf("bad sticker_react should name its holes: %v", errs)
	}
	theme := request{"cmd": "chat_theme", "chat": "123@g.us"}
	if errs := validateWave26Cmd(theme); len(errs) != 1 {
		t.Fatalf("empty chat_theme should refuse: %v", errs)
	}
	rich := request{
		"cmd": "richmsg", "chat": "123@g.us",
		"kind": "request_payment", "proto_field": "orderMessage",
		"fields": map[string]any{},
	}
	if errs := validateWave26Cmd(rich); len(errs) != 1 ||
		!strings.Contains(errs[0], "proto_field") {
		t.Fatalf("mismatched richmsg should refuse: %v", errs)
	}
}

func TestWave26DedupeCache(t *testing.T) {
	c := newWave26DedupeCache(2)
	c.put("a", map[string]any{"ok": true})
	c.put("b", map[string]any{"ok": true})
	c.put("c", map[string]any{"ok": true})
	if _, ok := c.get("a"); ok {
		t.Fatal("oldest dedupe entry should be evicted at limit")
	}
	if _, ok := c.get("c"); !ok {
		t.Fatal("newest dedupe entry should be present")
	}
	if _, ok := c.get(""); ok {
		t.Fatal("empty key must never dedupe")
	}
}

func TestBuildAssociatedChildGate(t *testing.T) {
	sticker := &waE2E.StickerMessage{
		Mimetype: proto.String("image/webp")}
	key := map[string]any{
		"remoteJid": "123@g.us", "id": "M1", "fromMe": false,
		"participant": "456@s.whatsapp.net",
	}
	msg, err := buildAssociatedChildMessage(sticker, key)
	if err != nil {
		// Honest refusal is the other correct outcome: the pinned
		// proto lacks the field and the verb must say so.
		if !strings.Contains(err.Error(), "associatedChildMessage") {
			t.Fatalf("refusal must name the missing field: %v", err)
		}
		return
	}
	if proto.Size(msg) == 0 {
		t.Fatal("built associated-child message is empty")
	}
	raw, merr := proto.Marshal(msg)
	if merr != nil || len(raw) == 0 {
		t.Fatalf("built message does not marshal: %v", merr)
	}
}

func TestBuildChatThemeWireRoundTrip(t *testing.T) {
	// Message{protocolMessage{type:34}} hand-encoded:
	// field 12 (protocolMessage) len 2 { field 2 varint 34 }.
	wire := []byte{0x62, 0x02, 0x10, 0x22}
	msg, _, err := buildChatThemeMessage(
		"62021022", nil)
	if err != nil {
		t.Fatalf("wire theme refused: %v", err)
	}
	raw, merr := proto.Marshal(msg)
	if merr != nil {
		t.Fatalf("theme message does not marshal: %v", merr)
	}
	// Byte-faithful relay: unknown fields survive the round trip.
	if string(raw) != string(wire) {
		t.Fatalf("wire round trip changed bytes: %x != %x", raw, wire)
	}
	if _, _, err := buildChatThemeMessage("zz", nil); err == nil {
		t.Fatal("non-hex wire must refuse")
	}
	if _, _, err := buildChatThemeMessage("", nil); err == nil {
		t.Fatal("empty theme must refuse")
	}
}

func TestBuildRichMessageGate(t *testing.T) {
	msg, err := buildRichMessage("request_payment", map[string]any{
		"currencyCodeIso4217": "BRL",
		"amount1000":          float64(1000),
		"amount_minor":        float64(100),
		"requestFrom":         "123@s.whatsapp.net",
	})
	if err != nil {
		if !strings.Contains(err.Error(), "requestPaymentMessage") &&
			!strings.Contains(err.Error(), "do not fit") {
			t.Fatalf("refusal must name the gate: %v", err)
		}
		return
	}
	if proto.Size(msg) == 0 {
		t.Fatal("built rich message is empty")
	}
	if _, err := buildRichMessage("send_payment",
		map[string]any{}); err == nil {
		t.Fatal("unknown/spec-only kind must refuse")
	}
}
