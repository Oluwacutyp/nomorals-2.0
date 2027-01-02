package main

import (
	"encoding/json"
	"strings"
	"testing"

	waCommon "go.mau.fi/whatsmeow/proto/waCommon"
	waE2E "go.mau.fi/whatsmeow/proto/waE2E"
	"go.mau.fi/whatsmeow/types"
	"google.golang.org/protobuf/proto"
)

func TestPeacePortVerbsKnown(t *testing.T) {
	for _, verb := range peacePortVerbs {
		if !isPeacePortVerb(verb) {
			t.Fatalf("%s not recognised", verb)
		}
	}
	if isPeacePortVerb("send_buttons") {
		t.Fatal("send_buttons is not a peaceport verb")
	}
}

func TestBuildNativeFormMessage(t *testing.T) {
	req := request{"title": "Feedback", "fields": []any{
		map[string]any{"label": "Rating",
			"options": []any{"Great", "Bad"}},
		map[string]any{"label": "Notes"},
	}}
	fields, problem := parseFormFields(req)
	if problem != "" {
		t.Fatal(problem)
	}
	msg := buildNativeFormMessage(req, fields, "abcd1234")
	native := msg.GetInteractiveMessage().GetNativeFlowMessage()
	if native.GetMessageVersion() != 1 {
		t.Fatalf("version %d", native.GetMessageVersion())
	}
	if len(native.GetButtons()) != 1 ||
		native.GetButtons()[0].GetName() != "form_message" {
		t.Fatalf("buttons %+v", native.GetButtons())
	}
	var payload map[string]any
	if err := json.Unmarshal(
		[]byte(native.GetMessageParamsJSON()), &payload); err != nil {
		t.Fatal(err)
	}
	if payload["version"] != "2" {
		t.Fatalf("payload %+v", payload)
	}
	// The form biz node names form_message, not mixed.
	nodes := bizNodesFor(
		types.JID{User: "123", Server: types.GroupServer}, msg)
	if len(nodes) == 0 {
		t.Fatal("no biz node")
	}
	found := false
	blob, _ := json.Marshal(nodes)
	if strings.Contains(string(blob), "form_message") {
		found = true
	}
	if !found {
		t.Fatalf("biz nodes %s", blob)
	}
}

func TestParseFormFieldsRefuses(t *testing.T) {
	for _, req := range []request{
		{},
		{"fields": []any{}},
		{"fields": []any{map[string]any{"label": ""}}},
		{"fields": []any{map[string]any{
			"label": "X", "options": []any{"only"}}}},
	} {
		if _, problem := parseFormFields(req); problem == "" {
			t.Fatalf("accepted %+v", req)
		}
	}
}

func TestBuildWebviewHttpsOnly(t *testing.T) {
	if _, problem := buildWebviewMessage(
		request{"url": "http://example.com"}); problem == "" {
		t.Fatal("http accepted")
	}
	msg, problem := buildWebviewMessage(
		request{"url": "https://example.com", "label": "Open"})
	if problem != "" {
		t.Fatal(problem)
	}
	btn := msg.GetInteractiveMessage().GetNativeFlowMessage().
		GetButtons()[0]
	if btn.GetName() != "cta_url" ||
		!strings.Contains(btn.GetButtonParamsJSON(),
			"in_app_webview") {
		t.Fatalf("button %+v", btn)
	}
}

func TestBuildIconButtonsGate(t *testing.T) {
	if _, problem := buildIconButtonsMessage(request{
		"buttons": []any{map[string]any{
			"label": "X", "id": "x", "icon": "STAR"}},
	}); problem == "" {
		t.Fatal("bad icon accepted")
	}
	msg, problem := buildIconButtonsMessage(request{
		"body": "Pick",
		"buttons": []any{map[string]any{
			"label": "Rate", "id": "rate", "icon": "REVIEW"}},
	})
	if problem != "" {
		t.Fatal(problem)
	}
	btn := msg.GetInteractiveMessage().GetNativeFlowMessage().
		GetButtons()[0]
	if !strings.Contains(btn.GetButtonParamsJSON(), "REVIEW") {
		t.Fatalf("params %s", btn.GetButtonParamsJSON())
	}
}

func TestBuildBizCardScrubsAndPills(t *testing.T) {
	msg, problem := buildBizCardMessage(request{
		"number": "2348012345678",
		"name":   "Shop +2348099990000 deals",
	})
	if problem != "" {
		t.Fatal(problem)
	}
	card := msg.GetContactMessage()
	if strings.Contains(card.GetVcard(), "2348099990000") {
		t.Fatalf("number leaked into vcard: %s", card.GetVcard())
	}
	pills := card.GetContextInfo().GetBusinessInteractionPills()
	if pills == nil || len(pills.GetPills()) != 12 {
		t.Fatalf("pills %+v", pills)
	}
	if _, problem := buildBizCardMessage(
		request{"number": "08012345678"}); problem == "" {
		t.Fatal("trunk-zero number accepted")
	}
	if _, problem := buildBizCardMessage(request{
		"number": "2348012345678",
		"pills":  []any{"NOPE"},
	}); problem == "" {
		t.Fatal("bad pill accepted")
	}
}

func TestBuildAdminBadge(t *testing.T) {
	msg, text := buildAdminBadgeMessage(true, "DEVON", 123)
	if text != "DEVON" {
		t.Fatal(text)
	}
	protoMsg := msg.GetProtocolMessage()
	if protoMsg.GetType() != 30 ||
		protoMsg.GetMemberLabel().GetLabel() != "DEVON" ||
		protoMsg.GetMemberLabel().GetLabelTimestamp() != 123 {
		t.Fatalf("badge %+v", protoMsg)
	}
	if len(adminBadgeNodes()) != 1 {
		t.Fatal("meta node missing")
	}
}

func TestAlbumParentAndItems(t *testing.T) {
	items, problem := parseAlbumItems(request{"items": []any{
		map[string]any{"path": "a.jpg", "kind": "image"},
		map[string]any{"path": "b.mp4", "kind": "video"},
	}})
	if problem != "" {
		t.Fatal(problem)
	}
	parent := buildAlbumParent(items).GetAlbumMessage()
	if parent.GetExpectedImageCount() != 1 ||
		parent.GetExpectedVideoCount() != 1 {
		t.Fatalf("parent %+v", parent)
	}
	if _, problem := parseAlbumItems(request{"items": []any{
		map[string]any{"path": "a.jpg", "kind": "image"},
	}}); problem == "" {
		t.Fatal("single-item album accepted")
	}
}

func TestParseFormAnswerAndStatusReaction(t *testing.T) {
	msg := &waE2E.Message{InteractiveResponseMessage: &waE2E.InteractiveResponseMessage{
		InteractiveResponseMessage: &waE2E.InteractiveResponseMessage_NativeFlowResponseMessage_{
			NativeFlowResponseMessage: &waE2E.InteractiveResponseMessage_NativeFlowResponseMessage{
				Name:       proto.String("form_message"),
				ParamsJSON: proto.String(`{"rating_abcd1234":"great","notes_abcd1234":"more"}`),
			}}}}
	session, answers := parseFormAnswer(msg)
	if session != "abcd1234" || answers["rating"] != "great" ||
		answers["notes"] != "more" {
		t.Fatalf("session %q answers %v", session, answers)
	}
	other := &waE2E.Message{InteractiveResponseMessage: &waE2E.InteractiveResponseMessage{
		InteractiveResponseMessage: &waE2E.InteractiveResponseMessage_NativeFlowResponseMessage_{
			NativeFlowResponseMessage: &waE2E.InteractiveResponseMessage_NativeFlowResponseMessage{
				Name:       proto.String("quick_reply"),
				ParamsJSON: proto.String(`{"id":"x"}`),
			}}}}
	if s, _ := parseFormAnswer(other); s != "" {
		t.Fatal("quick_reply parsed as form answer")
	}
	tap := &waE2E.Message{StatusStickerInteractionMessage: &waE2E.StatusStickerInteractionMessage{
		StickerKey: proto.String("🔥"),
		Type:       waE2E.StatusStickerInteractionMessage_REACTION.Enum(),
		Key:        &waCommon.MessageKey{ID: proto.String("S1")},
	}}
	emoji, statusID, kind := parseStatusReaction(tap)
	if emoji != "🔥" || statusID != "S1" || kind != "sticker" {
		t.Fatalf("tap %q %q %q", emoji, statusID, kind)
	}
	b := &bridge{}
	b.rememberFormSession("abcd1234", "123@g.us", "Feedback",
		[]formField{{label: "Rating"}})
	if meta := b.formSessionFor("abcd1234"); meta == nil ||
		meta.labels["rating"] != "Rating" {
		t.Fatalf("meta %+v", meta)
	}
	if !b.markFormSeen("M1") || b.markFormSeen("M1") {
		t.Fatal("seen dedupe broken")
	}
}
