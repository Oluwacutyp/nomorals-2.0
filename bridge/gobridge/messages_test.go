package main

// Bridge-level pins for the status verbs (status fix,
// 2026-11-07).  The truth pass proved the Python seams against
// a RECORDING FAKE bridge — a fake that accepts any well-shaped
// call, so the bridge binaries' own call shapes were never
// exercised by any test, and that unexercised layer is exactly
// where the mined divergences lived (status mining REPORT
// §1.3-1.5).  These tests pin the SHAPES: the receipt's
// destination/time/mode and the reaction's destination/key.

import (
	"context"
	"encoding/json"
	"errors"
	"testing"
	"time"

	"go.mau.fi/whatsmeow"
	"go.mau.fi/whatsmeow/types/events"
	waCommon "go.mau.fi/whatsmeow/proto/waCommon"
	waE2E "go.mau.fi/whatsmeow/proto/waE2E"
	"go.mau.fi/whatsmeow/types"
	"google.golang.org/protobuf/proto"
)

// ── status view ─────────────────────────────────────────────

type fakeStatusViewClient struct {
	settings     types.PrivacySettings
	markErr      error
	gotIDs       []types.MessageID
	gotTimestamp time.Time
	gotChat      types.JID
	gotSender    types.JID
}

func (f *fakeStatusViewClient) MarkRead(_ context.Context,
	ids []types.MessageID, timestamp time.Time, chat,
	sender types.JID, _ ...types.ReceiptType) error {
	f.gotIDs = ids
	f.gotTimestamp = timestamp
	f.gotChat = chat
	f.gotSender = sender
	return f.markErr
}

func (f *fakeStatusViewClient) GetPrivacySettings(
	context.Context) types.PrivacySettings {
	return f.settings
}

var pnPoster = types.JID{User: "2348012345678",
	Server: types.DefaultUserServer}
var lidPoster = types.JID{User: "123456789012345",
	Server: types.HiddenUserServer}

func TestMarkStatusViewedShapeReadTimeAndMode(t *testing.T) {
	cli := &fakeStatusViewClient{settings: types.PrivacySettings{
		ReadReceipts: types.PrivacySettingAll}}
	before := time.Now()
	mode, err := markStatusViewed(context.Background(), cli,
		pnPoster, types.MessageID("POST1"))
	after := time.Now()
	if err != nil {
		t.Fatalf("markStatusViewed: %v", err)
	}
	if mode != "read" {
		t.Fatalf("receipt mode = %q, want read", mode)
	}
	if cli.gotChat != types.StatusBroadcastJID {
		t.Fatalf("receipt chat = %v, want status@broadcast",
			cli.gotChat)
	}
	if cli.gotSender != pnPoster {
		t.Fatalf("receipt sender = %v, want the poster %v",
			cli.gotSender, pnPoster)
	}
	if len(cli.gotIDs) != 1 || cli.gotIDs[0] != "POST1" {
		t.Fatalf("receipt ids = %v, want [POST1]", cli.gotIDs)
	}
	// The receipt is stamped at READ time (the phone's shape),
	// never with the post's own timestamp.
	if cli.gotTimestamp.Before(before) ||
		cli.gotTimestamp.After(after) {
		t.Fatalf("receipt timestamp %v outside the read window "+
			"[%v, %v]", cli.gotTimestamp, before, after)
	}
}

func TestMarkStatusViewedReceiptModeFollowsPrivacy(t *testing.T) {
	// Read receipts OFF on the account: whatsmeow rewrites the
	// receipt to read-self (the poster is never notified) — the
	// mode must say so, because ok alone cannot.
	cli := &fakeStatusViewClient{settings: types.PrivacySettings{
		ReadReceipts: types.PrivacySettingNone}}
	mode, err := markStatusViewed(context.Background(), cli,
		lidPoster, types.MessageID("POST2"))
	if err != nil {
		t.Fatalf("markStatusViewed: %v", err)
	}
	if mode != "read-self" {
		t.Fatalf("receipt mode = %q, want read-self", mode)
	}
	// A setting that could not be read (empty struct) is
	// "unknown" — never guessed into either real mode.
	cli2 := &fakeStatusViewClient{}
	mode, err = markStatusViewed(context.Background(), cli2,
		pnPoster, types.MessageID("POST3"))
	if err != nil {
		t.Fatalf("markStatusViewed: %v", err)
	}
	if mode != "unknown" {
		t.Fatalf("receipt mode = %q, want unknown", mode)
	}
}

func TestMarkStatusViewedErrorPropagates(t *testing.T) {
	cli := &fakeStatusViewClient{markErr: errors.New("boom")}
	mode, err := markStatusViewed(context.Background(), cli,
		pnPoster, types.MessageID("POST4"))
	if err == nil || mode != "" {
		t.Fatalf("mode=%q err=%v, want the MarkRead error", mode, err)
	}
}

// ── status react ────────────────────────────────────────────

type fakeStatusReactClient struct {
	buildChat   types.JID
	buildSender types.JID
	buildID     types.MessageID
	sendTo      types.JID
	sendMsg     *waE2E.Message
	sendErr     error
}

func (f *fakeStatusReactClient) BuildReaction(chat,
	sender types.JID, id types.MessageID,
	reaction string) *waE2E.Message {
	f.buildChat = chat
	f.buildSender = sender
	f.buildID = id
	// The payload shape the real BuildReaction produces: a
	// ReactionMessage whose key is the status post's key.
	return &waE2E.Message{ReactionMessage: &waE2E.ReactionMessage{
		Key: &waCommon.MessageKey{
			RemoteJID:   proto.String(chat.String()),
			Participant: proto.String(sender.String()),
			ID:          proto.String(string(id)),
			FromMe:      proto.Bool(false),
		},
		Text: proto.String(reaction),
	}}
}

func (f *fakeStatusReactClient) SendMessage(_ context.Context,
	to types.JID, message *waE2E.Message,
	_ ...whatsmeow.SendRequestExtra) (whatsmeow.SendResponse,
	error) {
	f.sendTo = to
	f.sendMsg = message
	return whatsmeow.SendResponse{}, f.sendErr
}

func TestSendStatusReactionGoesToThePosterNotTheBroadcast(t *testing.T) {
	for _, poster := range []types.JID{pnPoster, lidPoster} {
		cli := &fakeStatusReactClient{}
		err := sendStatusReaction(context.Background(), cli,
			poster, types.MessageID("POST9"), "❤️")
		if err != nil {
			t.Fatalf("sendStatusReaction(%v): %v", poster, err)
		}
		// The KEY is built over the status post…
		if cli.buildChat != types.StatusBroadcastJID {
			t.Fatalf("reaction key chat = %v, want "+
				"status@broadcast", cli.buildChat)
		}
		if cli.buildSender != poster || cli.buildID != "POST9" {
			t.Fatalf("reaction key = (%v, %v), want (%v, POST9)",
				cli.buildSender, cli.buildID, poster)
		}
		// …but the SEND destination is the POSTER, 1:1.  A send
		// addressed to status@broadcast fans out to the
		// account's own status audience — the mined death of
		// this verb on the Go engine.
		if cli.sendTo != poster {
			t.Fatalf("reaction destination = %v, want the "+
				"poster %v", cli.sendTo, poster)
		}
		if cli.sendTo == types.StatusBroadcastJID {
			t.Fatal("reaction was addressed to status@broadcast")
		}
		key := cli.sendMsg.GetReactionMessage().GetKey()
		if key.GetRemoteJID() != "status@broadcast" ||
			key.GetParticipant() != poster.String() ||
			key.GetID() != "POST9" {
			t.Fatalf("sent key = %v, want the status post's key",
				key)
		}
		if cli.sendMsg.GetReactionMessage().GetText() != "❤️" {
			t.Fatal("sent reaction lost its emoji")
		}
	}
}

func TestSendStatusReactionErrorPropagates(t *testing.T) {
	cli := &fakeStatusReactClient{sendErr: errors.New("boom")}
	if err := sendStatusReaction(context.Background(), cli,
		pnPoster, types.MessageID("POST10"), "❤️"); err == nil {
		t.Fatal("the send error vanished")
	}
}

// ── gapfix166: the poster's alternate form + supplied keys ──

func TestPosterJIDPrefersFromAlt(t *testing.T) {
	// Both forms sent: the receipt/react must carry the
	// alternate form WhatsApp keyed the status under.
	jid, err := request{"from": lidPoster.String(),
		"from_alt": pnPoster.String()}.posterJID()
	if err != nil || jid != pnPoster {
		t.Fatalf("posterJID = %v, %v, want the alt %v",
			jid, err, pnPoster)
	}
	// No alt: the primary form, exactly as before.
	jid, err = request{"from": lidPoster.String()}.posterJID()
	if err != nil || jid != lidPoster {
		t.Fatalf("posterJID = %v, %v, want %v", jid, err,
			lidPoster)
	}
	// A bad alt refuses instead of falling back to the wrong
	// form silently.  ("@" parses to an empty JID —
	// whatsmeow's ParseJID never errors, it returns empty
	// for garbage — so emptiness is the refusal signal.)
	if _, err := (request{"from": lidPoster.String(),
		"from_alt": "@"}).posterJID(); err == nil {
		t.Fatal("an alt that parses to an empty JID was accepted")
	}
}

func TestSuppliedReactKeyShapes(t *testing.T) {
	self := types.JID{User: "2348000000000",
		Server: types.DefaultUserServer}
	group := types.JID{User: "120363025000000000",
		Server: types.GroupServer}
	// Group key: the participant is the sender.
	chat, sender, id, ok := suppliedReactKey(map[string]any{
		"remoteJid": group.String(), "id": "m1",
		"participant": pnPoster.String(), "fromMe": false,
	}, self)
	if !ok || chat != group || sender != pnPoster || id != "m1" {
		t.Fatalf("group key = (%v, %v, %v, %v), want (%v, %v, m1, true)",
			chat, sender, id, ok, group, pnPoster)
	}
	// DM key from the other party: no participant, so the
	// sender is the chat itself.
	chat, sender, id, ok = suppliedReactKey(map[string]any{
		"remoteJid": pnPoster.String(), "id": "m2",
		"fromMe": false,
	}, self)
	if !ok || chat != pnPoster || sender != pnPoster || id != "m2" {
		t.Fatalf("DM key = (%v, %v, %v, %v), want (%v, %v, m2, true)",
			chat, sender, id, ok, pnPoster, pnPoster)
	}
	// The account's own DM message: no participant, fromMe —
	// the sender is the account, or the reaction key would
	// claim the other party sent it.
	chat, sender, id, ok = suppliedReactKey(map[string]any{
		"remoteJid": pnPoster.String(), "id": "m3",
		"fromMe": true,
	}, self)
	if !ok || sender != self {
		t.Fatalf("own DM key sender = %v, want self %v",
			sender, self)
	}
	// Malformed keys refuse: no remoteJid, no id, a remoteJid
	// that parses to empty, a bad participant — never a
	// half-built reaction.
	for _, key := range []map[string]any{
		{"id": "m4"},
		{"remoteJid": pnPoster.String()},
		{"remoteJid": "@", "id": "m4"},
		{"remoteJid": group.String(), "id": "m4",
			"participant": "@"},
	} {
		if _, _, _, ok := suppliedReactKey(key, self); ok {
			t.Fatalf("malformed key %v was accepted", key)
		}
	}
}

// ── authored keyboards (buttons completion, 2026-11-08) ─────

func TestParseButtonsFlattensRowsInOrder(t *testing.T) {
	req := request{"buttons": []any{
		[]any{[]any{"A", "a"}, []any{"B", "b"}},
		[]any{[]any{"C", "c"}},
		[]any{"junk"},
	}}
	flat := parseButtons(req)
	if len(flat) != 3 || flat[0].cmd != "a" || flat[1].cmd != "b" ||
		flat[2].cmd != "c" {
		t.Fatalf("parseButtons = %+v, want a,b,c in order", flat)
	}
	if got := parseButtons(request{}); len(got) != 0 {
		t.Fatalf("parseButtons(no buttons) = %+v, want empty", got)
	}
}

func TestSplitNativeCapsAtThreeAndLinesTheOverflow(t *testing.T) {
	flat := []waButton{{"1", "a"}, {"2", "b"}, {"3", "c"}, {"4", "d"}}
	native, body := splitNative(flat, "pick")
	if len(native) != 3 {
		t.Fatalf("native = %d, want 3", len(native))
	}
	if body != "pick\n• 4 — ```/d```" {
		t.Fatalf("body = %q, want the overflow as a text line", body)
	}
	native, body = splitNative(flat[:2], "pick")
	if len(native) != 2 || body != "pick" {
		t.Fatalf("small keyboard changed: %v %q", native, body)
	}
}

func TestInteractiveMessageShape(t *testing.T) {
	long := "abcdefghijklmnopqrstuvwxyz0123456789" // 36 runes
	msg := interactiveMessage("body", []waButton{
		{long, "cmd1"}, {"B", "cmd2"}}, nil, nil)
	im := msg.GetInteractiveMessage()
	if im == nil || im.GetBody().GetText() != "body" {
		t.Fatalf("interactive body wrong: %+v", im)
	}
	nf := im.GetNativeFlowMessage()
	if nf == nil || nf.GetMessageVersion() != 3 ||
		len(nf.GetButtons()) != 2 {
		t.Fatalf("native flow wrong: %+v", nf)
	}
	first := nf.GetButtons()[0]
	if first.GetName() != "quick_reply" {
		t.Fatalf("button name = %q, want quick_reply", first.GetName())
	}
	var params map[string]string
	if err := json.Unmarshal([]byte(first.GetButtonParamsJSON()),
		&params); err != nil {
		t.Fatalf("button params not JSON: %v", err)
	}
	if params["id"] != "cmd1" ||
		len([]rune(params["display_text"])) != 25 {
		t.Fatalf("params = %+v, want id cmd1 + label cut at 25 runes",
			params)
	}
}

func TestInteractiveMessageMediaHeader(t *testing.T) {
	img := &waE2E.ImageMessage{URL: proto.String("https://x")}
	header := &waE2E.InteractiveMessage_Header{
		HasMediaAttachment: proto.Bool(true),
		Media: &waE2E.InteractiveMessage_Header_ImageMessage{
			ImageMessage: img}}
	msg := interactiveMessage("cap", []waButton{{"A", "a"}},
		nil, header)
	h := msg.GetInteractiveMessage().GetHeader()
	if h == nil || !h.GetHasMediaAttachment() ||
		h.GetImageMessage() != img {
		t.Fatalf("media header wrong: %+v", h)
	}
}

func TestBuildListMessageShape(t *testing.T) {
	// One page in, one section out: the builder never sections
	// an over-cap keyboard into a single ListMessage (Meta's
	// cap is 10 rows TOTAL) — callers chunk first.
	var flat []waButton
	for i := 0; i < 10; i++ {
		flat = append(flat, waButton{"L", "cmd"})
	}
	msg := buildListMessage("pick one", flat, nil)
	lm := msg.GetListMessage()
	if lm == nil || lm.GetListType() !=
		waE2E.ListMessage_SINGLE_SELECT {
		t.Fatalf("list type wrong: %+v", lm)
	}
	if lm.GetDescription() != "pick one" ||
		lm.GetButtonText() != "Choose" {
		t.Fatalf("list body wrong: %q / %q",
			lm.GetDescription(), lm.GetButtonText())
	}
	if len(lm.GetSections()) != 1 ||
		len(lm.GetSections()[0].GetRows()) != 10 {
		t.Fatalf("sections = %+v, want one section of 10 rows",
			lm.GetSections())
	}
	if lm.GetTitle() != "Actions 1/1" ||
		lm.GetSections()[0].GetTitle() != "Actions 1/1" {
		t.Fatalf("titles = %q / %q, want Actions 1/1",
			lm.GetTitle(), lm.GetSections()[0].GetTitle())
	}
	if lm.GetSections()[0].GetRows()[0].GetRowID() != "cmd" {
		t.Fatalf("row id must carry the command")
	}
	// A continuation page carries its own title + body.
	page := buildListMessagePage(continuedBody(2, 5),
		flat[:4], pageTitle(2, 5), nil).GetListMessage()
	if page.GetTitle() != "Actions 2/5" ||
		page.GetDescription() != "continued 2/5" ||
		len(page.GetSections()[0].GetRows()) != 4 {
		t.Fatalf("continuation page wrong: %+v", page)
	}
}

func TestButtonsFormName(t *testing.T) {
	flat := []waButton{{"A", "a"}}
	if buttonsFormName("", flat) != "interactive" ||
		buttonsFormName("list", flat) != "list" ||
		buttonsFormName("text", flat) != "text" ||
		buttonsFormName("list", nil) != "" {
		t.Fatal("form names wrong")
	}
}

// ── button pagination (2026-12-11) ──────────────────────────

func TestChunkButtonsPagesAtTheCeilings(t *testing.T) {
	// The 44-button shop: five list pages, never one 44-row
	// ListMessage; native pages at three.
	var flat []waButton
	for i := 0; i < 44; i++ {
		flat = append(flat, waButton{"L", "cmd"})
	}
	pages := chunkButtons(flat, listPageMax)
	if len(pages) != 5 {
		t.Fatalf("list pages = %d, want 5", len(pages))
	}
	for i, want := range []int{10, 10, 10, 10, 4} {
		if len(pages[i]) != want {
			t.Fatalf("list page %d = %d rows, want %d",
				i+1, len(pages[i]), want)
		}
	}
	native := chunkButtons(flat, nativePageMax)
	if len(native) != 15 || len(native[14]) != 2 {
		t.Fatalf("native pages = %d (last %d), want 15 (last 2)",
			len(native), len(native[14]))
	}
	if got := chunkButtons(nil, listPageMax); len(got) != 0 {
		t.Fatalf("empty keyboard chunked to %v", got)
	}
	// Authored order survives chunking.
	ordered := []waButton{{"1", "a"}, {"2", "b"}, {"3", "c"},
		{"4", "d"}}
	chunks := chunkButtons(ordered, 3)
	if chunks[0][2].cmd != "c" || chunks[1][0].cmd != "d" {
		t.Fatalf("chunk order wrong: %+v", chunks)
	}
}

func TestButtonPageSizeClampsToTheCeiling(t *testing.T) {
	// Absent/zero/negative = platform maximum; above the
	// ceiling clamps down; smaller pages more finely.
	if buttonPageSize("list", request{}) != 10 ||
		buttonPageSize("native", request{}) != 3 {
		t.Fatal("default page sizes must be the ceilings")
	}
	if buttonPageSize("list", request{
		"buttons_page_size": float64(44)}) != 10 {
		t.Fatal("list page size must clamp to 10")
	}
	if buttonPageSize("native", request{
		"buttons_page_size": float64(10)}) != 3 {
		t.Fatal("native page size must clamp to 3")
	}
	if buttonPageSize("list", request{
		"buttons_page_size": float64(4)}) != 4 {
		t.Fatal("a smaller configured page size must be honoured")
	}
	if buttonPageSize("list", request{
		"buttons_page_size": float64(0)}) != 10 {
		t.Fatal("zero page size means the platform maximum")
	}
}

func TestButtonOverflowDefaultsToPaginate(t *testing.T) {
	if buttonOverflow(request{}) != "paginate" ||
		buttonOverflow(request{
			"buttons_overflow": "text"}) != "text" ||
		buttonOverflow(request{
			"buttons_overflow": "junk"}) != "paginate" {
		t.Fatal("overflow mode wrong")
	}
}

func TestButtonsReplyShape(t *testing.T) {
	reply := buttonsReply([]string{"M1", "M2", "M3"}, "list", 3)
	if reply["ok"] != true || reply["message_id"] != "M1" ||
		reply["buttons_form"] != "list" ||
		reply["buttons_pages"] != 3 {
		t.Fatalf("reply wrong: %+v", reply)
	}
	ids, ok := reply["message_ids"].([]string)
	if !ok || len(ids) != 3 || ids[2] != "M3" {
		t.Fatalf("message_ids wrong: %+v", reply["message_ids"])
	}
}

func TestSplitNativeSizeHonoursConfiguredPage(t *testing.T) {
	flat := []waButton{{"1", "a"}, {"2", "b"}, {"3", "c"}}
	native, body := splitNativeSize(flat, "pick", 2)
	if len(native) != 2 || body != "pick\n• 3 — ```/c```" {
		t.Fatalf("split at 2 wrong: %v %q", native, body)
	}
}

// Striker F3: list form + buttons_overflow == "text" must honour
// text overflow like native does — first page (pageSize rows)
// tappable, the rest as "• label — /cmd" description lines,
// exactly one page reported — instead of paginating every page
// while the Python planner/journal plan one page + text lines.
// sendPaginatedButtons is the send AND media-follow-up path;
// the edit path shares splitTextOverflow.
func TestListTextOverflowSendsOnePageWithTextLines(t *testing.T) {
	var flat []waButton
	for _, n := range []string{"1", "2", "3", "4", "5", "6",
		"7", "8", "9", "10", "11", "12"} {
		flat = append(flat, waButton{n, "cmd" + n})
	}
	for _, tc := range []struct {
		pageSize int
		rows     int
		desc     string
	}{
		{listPageMax, 10,
			"pick\n• 11 — ```/cmd11```\n• 12 — ```/cmd12```"},
		{4, 4, "pick\n• 5 — ```/cmd5```\n• 6 — ```/cmd6```" +
			"\n• 7 — ```/cmd7```\n• 8 — ```/cmd8```" +
			"\n• 9 — ```/cmd9```\n• 10 — ```/cmd10```" +
			"\n• 11 — ```/cmd11```\n• 12 — ```/cmd12```"},
	} {
		var sent []*waE2E.Message
		send := func(msg *waE2E.Message) (types.MessageID, error) {
			sent = append(sent, msg)
			return types.MessageID("M1"), nil
		}
		ids, pages, form, err := (&bridge{}).sendPaginatedButtons(
			send, "pick", flat, "list", "text", tc.pageSize, nil)
		if err != nil || form != "list" || pages != 1 ||
			len(ids) != 1 || len(sent) != 1 {
			t.Fatalf("pageSize %d: ids=%v pages=%d form=%q "+
				"sent=%d err=%v, want one list page",
				tc.pageSize, ids, pages, form, len(sent), err)
		}
		lm := sent[0].GetListMessage()
		if lm == nil || lm.GetTitle() != "Actions 1/1" ||
			lm.GetDescription() != tc.desc ||
			len(lm.GetSections()) != 1 ||
			len(lm.GetSections()[0].GetRows()) != tc.rows {
			t.Fatalf("pageSize %d: list = %+v, want %d rows, "+
				"Actions 1/1, desc %q",
				tc.pageSize, lm, tc.rows, tc.desc)
		}
		if got := lm.GetSections()[0].GetRows()[0].GetRowID(); got != "cmd1" {
			t.Fatalf("first row id = %q, want cmd1", got)
		}
	}
	// Paginate mode still spreads the same keyboard over pages.
	var sent []*waE2E.Message
	send := func(msg *waE2E.Message) (types.MessageID, error) {
		sent = append(sent, msg)
		return types.MessageID("M"), nil
	}
	_, pages, _, err := (&bridge{}).sendPaginatedButtons(
		send, "pick", flat, "list", "paginate", listPageMax, nil)
	if err != nil || pages != 2 || len(sent) != 2 {
		t.Fatalf("paginate: pages=%d sent=%d err=%v, want 2/2",
			pages, len(sent), err)
	}
}

// The list form on media (2026-12-10): a ListMessage cannot head
// media, so a buttons_style == "list" media send must take the
// follow-up ListMessage path — the interactive header is never
// built for it. cmdSendMedia branches on mediaTakesListForm, so
// this pins the live decision; the follow-up shape itself is a
// ListMessage whose rows carry the commands (never an
// InteractiveMessage).
func TestMediaTakesListForm(t *testing.T) {
	flat := []waButton{{"A", "a"}, {"B", "b"}}
	if !mediaTakesListForm("list", flat) {
		t.Fatal("buttons_style list + buttons must take the list path")
	}
	if mediaTakesListForm("", flat) {
		t.Fatal("no buttons_style must keep the interactive header path")
	}
	if mediaTakesListForm("list", nil) {
		t.Fatal("buttons_style list with no buttons takes no list path")
	}
	msg := buildListMessage("cap", flat, nil)
	if msg.GetListMessage() == nil || msg.GetInteractiveMessage() != nil {
		t.Fatalf("list follow-up wrong: %+v", msg)
	}
	lm := msg.GetListMessage()
	if lm.GetDescription() != "cap" ||
		lm.GetSections()[0].GetRows()[0].GetRowID() != "a" {
		t.Fatalf("list follow-up must carry the caption + commands: %+v", lm)
	}
	// The text form likewise never heads media.
	if !mediaTakesTextForm("text", flat) ||
		mediaTakesTextForm("list", flat) ||
		mediaTakesTextForm("text", nil) {
		t.Fatal("mediaTakesTextForm wrong")
	}
}

// ── withheld view-once (2026-12-08, Nov 2026 platform change) ────

func TestWithheldViewOnceWrapperWithNilInner(t *testing.T) {
	// The empty envelope: wrapper present, inner absent.
	for _, msg := range []*waE2E.Message{
		{ViewOnceMessage: &waE2E.FutureProofMessage{}},
		{ViewOnceMessageV2: &waE2E.FutureProofMessage{}},
		{ViewOnceMessageV2Extension: &waE2E.FutureProofMessage{}},
	} {
		v := &events.Message{Message: msg}
		if !withheldViewOnce(v) {
			t.Fatalf("nil-inner wrapper not named withheld: %#v", msg)
		}
	}
}

func TestWithheldViewOnceIgnoresContentShapes(t *testing.T) {
	// A real view-once (IsViewOnce set, inner present) is NOT
	// withheld — it has content to download.
	inner := &waE2E.Message{
		ImageMessage: &waE2E.ImageMessage{
			Mimetype: proto.String("image/jpeg"),
		},
	}
	v := &events.Message{
		Message:   &waE2E.Message{ViewOnceMessage: &waE2E.FutureProofMessage{Message: inner}},
		IsViewOnce: true,
	}
	if withheldViewOnce(v) {
		t.Fatal("content view-once named withheld")
	}
	// A plain message is not withheld either.
	if withheldViewOnce(&events.Message{Message: &waE2E.Message{}}) {
		t.Fatal("plain message named withheld")
	}
	if withheldViewOnce(nil) {
		t.Fatal("nil event named withheld")
	}
}

func TestWithheldUndecryptableGate(t *testing.T) {
	info := types.MessageInfo{ID: "wvo1"}
	if !isWithheldUndecryptable(&events.UndecryptableMessage{
		Info: info, IsUnavailable: true,
		UnavailableType: events.UnavailableTypeViewOnce,
	}) {
		t.Fatal("view_once unavailable not gated in")
	}
	// Other unavailable types and decrypt failures stay silent.
	for _, v := range []*events.UndecryptableMessage{
		{Info: info, IsUnavailable: true,
			UnavailableType: events.UnavailableTypeUnknown},
		{Info: info, IsUnavailable: false,
			UnavailableType: events.UnavailableTypeViewOnce},
		nil,
	} {
		if isWithheldUndecryptable(v) {
			t.Fatalf("non-withheld event gated in: %#v", v)
		}
	}
	// The handler itself never panics on any of these (it
	// broadcasts to zero clients — a no-op — for the gated-in
	// one, and returns for the rest).
	b := &bridge{}
	for _, v := range []*events.UndecryptableMessage{
		{Info: info, IsUnavailable: true,
			UnavailableType: events.UnavailableTypeViewOnce},
		{Info: info, IsUnavailable: true,
			UnavailableType: events.UnavailableTypeUnknown},
		nil,
	} {
		b.onUndecryptable(v)
	}
}

func TestViewOnceWithheldEventShape(t *testing.T) {
	info := types.MessageInfo{
		ID:        "wvo9",
		Chat:      types.JID{User: "2347111111111", Server: types.DefaultUserServer},
		Sender:    types.JID{User: "2347111111111", Server: types.DefaultUserServer},
		Timestamp: time.Unix(1760000000, 0),
		PushName:  "Ada",
	}
	ev := viewOnceWithheldEvent(info)
	if ev["type"] != "view_once_withheld" {
		t.Fatalf("type = %v", ev["type"])
	}
	if ev["id"] != "wvo9" {
		t.Fatalf("id = %v", ev["id"])
	}
	chat, ok := ev["chat"].(map[string]any)
	if !ok || chat["id"] != "2347111111111@s.whatsapp.net" {
		t.Fatalf("chat = %#v", ev["chat"])
	}
	from, ok := ev["from"].(map[string]any)
	if !ok || from["id"] != "2347111111111@s.whatsapp.net" || from["name"] != "Ada" {
		t.Fatalf("from = %#v", ev["from"])
	}
	if ev["ts"] != int64(1760000000000) {
		t.Fatalf("ts = %v", ev["ts"])
	}
}

// Wave 49: nav tokens never leak into text degradations, and taps
// (list row / native-flow params, slash-prefixed or not, wa_page
// nav included) route back as exactly one-slash commands.
func TestButtonLinesDropsNavTokens(t *testing.T) {
	lines := buttonLines([]waButton{
		{"Games", "help games"},
		{"Next ›", "wa_page abc123 2"},
		{"‹ Back", "/wa_page abc123 1"},
	})
	if contains(lines, "wa_page") {
		t.Fatalf("nav token leaked into text lines: %q", lines)
	}
	if !contains(lines, "Games") {
		t.Fatalf("real button dropped: %q", lines)
	}
	if !isNavData("wa_page k 2") || isNavData("wa_page k x") ||
		isNavData("help wa_page") {
		t.Fatalf("isNavData verdicts wrong")
	}
}

func TestTextOfTapRouting(t *testing.T) {
	listTap := &waE2E.Message{ListResponseMessage: &waE2E.ListResponseMessage{
		SingleSelectReply: &waE2E.ListResponseMessage_SingleSelectReply{
			SelectedRowID: proto.String("/help games")}}}
	if got := textOf(listTap); got != "/help games" {
		t.Fatalf("list tap = %q, want /help games (one slash)", got)
	}
	flowTap := &waE2E.Message{InteractiveResponseMessage: &waE2E.InteractiveResponseMessage{
		InteractiveResponseMessage: &waE2E.InteractiveResponseMessage_NativeFlowResponseMessage_{
			NativeFlowResponseMessage: &waE2E.InteractiveResponseMessage_NativeFlowResponseMessage{
				ParamsJSON: proto.String(
					`{"id":"wa_page abc123 2","display_text":"Next"}`)}}}}
	if got := textOf(flowTap); got != "/wa_page abc123 2" {
		t.Fatalf("nav tap = %q, want /wa_page abc123 2", got)
	}
}

// Wave 68: authored interactive verbs (send_list/send_buttons/
// send_flow) — the builders carry sections/descriptions and CTA
// kinds whole; before this the verbs were unknown to the bridge.
func TestAuthoredListMessageShape(t *testing.T) {
	msg := buildAuthoredListMessage("Pick", "Open",
		[]authoredSection{
			{title: "Food", rows: []authoredRow{
				{id: "pizza", title: "Pizza", description: "Hot"},
				{id: "sushi", title: "Sushi"},
			}},
			{title: "Drink", rows: []authoredRow{
				{id: "tea", title: "Tea"},
			}},
		})
	lm := msg.GetListMessage()
	if lm == nil || lm.GetButtonText() != "Open" ||
		lm.GetDescription() != "Pick" ||
		len(lm.GetSections()) != 2 ||
		lm.GetSections()[0].GetTitle() != "Food" ||
		lm.GetSections()[0].GetRows()[0].GetRowID() != "pizza" ||
		lm.GetSections()[0].GetRows()[0].GetDescription() != "Hot" {
		t.Fatalf("authored list wrong: %+v", lm)
	}
}

func TestAuthoredButtonsFlowShape(t *testing.T) {
	buttons := []authoredButton{
		{id: "yes", title: "Yes", kind: "quick_reply"},
		{id: "site", title: "Site", kind: "url",
			url: "https://example.com"},
		{id: "call", title: "Call", kind: "call",
			phone: "+2348011111111"},
		{id: "copy", title: "Copy", kind: "copy_code",
			code: "ABC123"},
	}
	msg := buildNativeFlowMessage("Choose",
		authoredButtonsFlow(buttons))
	nf := msg.GetInteractiveMessage().GetNativeFlowMessage()
	if nf == nil || len(nf.GetButtons()) != 4 {
		t.Fatalf("native flow wrong: %+v", nf)
	}
	want := []string{"quick_reply", "cta_url", "cta_call", "cta_copy"}
	for i, name := range want {
		if nf.GetButtons()[i].GetName() != name {
			t.Fatalf("button %d name = %q, want %q",
				i, nf.GetButtons()[i].GetName(), name)
		}
	}
	var params map[string]any
	if err := json.Unmarshal([]byte(
		nf.GetButtons()[1].GetButtonParamsJSON()), &params); err != nil ||
		params["url"] != "https://example.com" {
		t.Fatalf("cta_url params wrong: %v %v", params, err)
	}
	if lines := authoredButtonLines(buttons); lines == "" {
		t.Fatal("degrade lines empty")
	}
}
