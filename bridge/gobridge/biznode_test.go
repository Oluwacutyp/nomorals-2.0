package main

// Wave 76: the <biz> node proof.  whatsmeow adds no <biz>
// node beside an InteractiveMessage (native_flow) and stamps
// type="single_select" beside a list — receivers show no
// buttons / drop the list without the Node bridge's shape
// (bizNodesFor in whatsapp-bridge.mjs).  These pins drive the
// real builders through the real send route (sendVia) into a
// recording fake, so the payload AND the additional nodes a
// live send would carry are asserted together: a builder
// change that drops the native_flow payload, or a send path
// that bypasses sendVia, fails here instead of live.

import (
	"context"
	"encoding/json"
	"testing"

	"go.mau.fi/whatsmeow"
	waBinary "go.mau.fi/whatsmeow/binary"
	waE2E "go.mau.fi/whatsmeow/proto/waE2E"
	"go.mau.fi/whatsmeow/types"
	"google.golang.org/protobuf/proto"
)

type fakeBizClient struct {
	sent   *waE2E.Message
	to     types.JID
	extras []whatsmeow.SendRequestExtra
}

func (f *fakeBizClient) SendMessage(_ context.Context,
	to types.JID, message *waE2E.Message,
	extra ...whatsmeow.SendRequestExtra,
) (whatsmeow.SendResponse, error) {
	f.to, f.sent, f.extras = to, message, extra
	return whatsmeow.SendResponse{ID: "BIZ-1"}, nil
}

func (f *fakeBizClient) nodes(t *testing.T) []waBinary.Node {
	t.Helper()
	if len(f.extras) != 1 ||
		f.extras[0].AdditionalNodes == nil {
		t.Fatalf("extras = %+v, want one with AdditionalNodes",
			f.extras)
	}
	return *f.extras[0].AdditionalNodes
}

var (
	bizDM = types.JID{User: "2348012345678",
		Server: types.DefaultUserServer}
	bizGroup = types.JID{User: "120363000000000000",
		Server: types.GroupServer}
)

func assertInteractiveBiz(t *testing.T, nodes []waBinary.Node,
	wantBot bool) {
	t.Helper()
	want := 1
	if wantBot {
		want = 2
	}
	if len(nodes) != want {
		t.Fatalf("nodes = %+v, want %d", nodes, want)
	}
	biz := nodes[0]
	if biz.Tag != "biz" {
		t.Fatalf("first node tag = %q, want biz", biz.Tag)
	}
	kids, ok := biz.Content.([]waBinary.Node)
	if !ok || len(kids) != 1 || kids[0].Tag != "interactive" ||
		kids[0].Attrs["type"] != "native_flow" ||
		kids[0].Attrs["v"] != "1" {
		t.Fatalf("biz child = %+v, want interactive"+
			"[type=native_flow v=1]", biz.Content)
	}
	flow, ok := kids[0].Content.([]waBinary.Node)
	if !ok || len(flow) != 1 || flow[0].Tag != "native_flow" ||
		flow[0].Attrs["v"] != "9" ||
		flow[0].Attrs["name"] != "mixed" {
		t.Fatalf("interactive child = %+v, want native_flow"+
			"[v=9 name=mixed]", kids[0].Content)
	}
	if wantBot && (nodes[1].Tag != "bot" ||
		nodes[1].Attrs["biz_bot"] != "1") {
		t.Fatalf("second node = %+v, want bot[biz_bot=1]",
			nodes[1])
	}
}

func TestInteractiveSendCarriesNativeFlowAndBizNode(t *testing.T) {
	msg := interactiveMessage("Pick one", []waButton{
		{"Games", "/help games"}, {"Shop", "/shop"}}, nil, nil)
	fake := &fakeBizClient{}
	if _, err := sendVia(context.Background(), fake,
		bizDM, msg); err != nil {
		t.Fatal(err)
	}
	// Payload leg: native_flow quick_reply buttons, version 3.
	nf := fake.sent.GetInteractiveMessage().GetNativeFlowMessage()
	if nf == nil || nf.GetMessageVersion() != 3 ||
		len(nf.GetButtons()) != 2 {
		t.Fatalf("native_flow payload wrong: %+v", nf)
	}
	for i, want := range []string{"/help games", "/shop"} {
		btn := nf.GetButtons()[i]
		if btn.GetName() != "quick_reply" {
			t.Fatalf("button %d name = %q", i, btn.GetName())
		}
		var params map[string]string
		if err := json.Unmarshal(
			[]byte(btn.GetButtonParamsJSON()),
			&params); err != nil || params["id"] != want {
			t.Fatalf("button %d params = %v, %v", i, params, err)
		}
	}
	// Stanza leg: biz>interactive>native_flow + bot in a DM.
	assertInteractiveBiz(t, fake.nodes(t), true)
}

func TestInteractiveBizNodeGroupHasNoBotNode(t *testing.T) {
	msg := buildNativeFlowMessage("Choose",
		authoredButtonsFlow([]authoredButton{
			{id: "yes", title: "Yes", kind: "quick_reply"},
			{id: "site", title: "Site", kind: "url",
				url: "https://example.com"},
		}))
	fake := &fakeBizClient{}
	if _, err := sendVia(context.Background(), fake,
		bizGroup, msg); err != nil {
		t.Fatal(err)
	}
	assertInteractiveBiz(t, fake.nodes(t), false)
}

func TestListSendCarriesProductListBizNode(t *testing.T) {
	msg := buildListMessage("pick",
		[]waButton{{"A", "a"}, {"B", "b"}}, nil)
	fake := &fakeBizClient{}
	if _, err := sendVia(context.Background(), fake,
		bizDM, msg); err != nil {
		t.Fatal(err)
	}
	nodes := fake.nodes(t)
	if len(nodes) != 2 || nodes[0].Tag != "biz" {
		t.Fatalf("nodes = %+v, want biz + bot", nodes)
	}
	kids, ok := nodes[0].Content.([]waBinary.Node)
	if !ok || len(kids) != 1 || kids[0].Tag != "list" ||
		kids[0].Attrs["type"] != "product_list" ||
		kids[0].Attrs["v"] != "2" {
		t.Fatalf("biz child = %+v, want list"+
			"[type=product_list v=2] (single_select is the "+
			"undelivered shape)", nodes[0].Content)
	}
}

func TestBizNodesSurviveEnvelopes(t *testing.T) {
	inner := interactiveMessage("body",
		[]waButton{{"A", "a"}}, nil, nil)
	wrapped := map[string]*waE2E.Message{
		"edit": {ProtocolMessage: &waE2E.ProtocolMessage{
			EditedMessage: inner}},
		"viewOnce": {ViewOnceMessage: &waE2E.FutureProofMessage{
			Message: inner}},
		"viewOnceV2": {ViewOnceMessageV2: &waE2E.FutureProofMessage{
			Message: inner}},
		"ephemeral": {EphemeralMessage: &waE2E.FutureProofMessage{
			Message: inner}},
		"docCaption": {DocumentWithCaptionMessage: &waE2E.FutureProofMessage{
			Message: inner}},
	}
	for name, msg := range wrapped {
		assertInteractiveBiz(t,
			bizNodesFor(bizGroup, msg), false)
		_ = name
	}
}

func TestPlainSendGetsNoBizNodeAndKeepsExtra(t *testing.T) {
	msg := &waE2E.Message{
		Conversation: proto.String("hello")}
	fake := &fakeBizClient{}
	extra := whatsmeow.SendRequestExtra{ID: "FIXED-ID"}
	if _, err := sendVia(context.Background(), fake,
		bizDM, msg, extra); err != nil {
		t.Fatal(err)
	}
	if len(fake.extras) != 1 ||
		fake.extras[0].ID != "FIXED-ID" ||
		fake.extras[0].AdditionalNodes != nil {
		t.Fatalf("plain send extra mutated: %+v", fake.extras)
	}
	if got := bizNodesFor(bizDM, msg); got != nil {
		t.Fatalf("plain message biz nodes = %+v, want nil", got)
	}
}

func TestBizNodesMergeIntoCallerExtra(t *testing.T) {
	// wave26Extra / newsletter MediaHandle ride the same
	// extra: merging must preserve them, not replace.
	msg := interactiveMessage("body",
		[]waButton{{"A", "a"}}, nil, nil)
	fake := &fakeBizClient{}
	extra := whatsmeow.SendRequestExtra{
		ID: "FIXED-ID", MediaHandle: "handle-1"}
	if _, err := sendVia(context.Background(), fake,
		bizGroup, msg, extra); err != nil {
		t.Fatal(err)
	}
	if fake.extras[0].ID != "FIXED-ID" ||
		fake.extras[0].MediaHandle != "handle-1" {
		t.Fatalf("caller extra fields lost: %+v", fake.extras[0])
	}
	assertInteractiveBiz(t, fake.nodes(t), false)
}
