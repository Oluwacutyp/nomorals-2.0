package main

// peaceport.go — Go mirror of bridge/whatsapp-peaceport.mjs:
// the Peace-xmd bridge shapes (native form, webview, icon
// buttons, biz pills, admin badge, view-once album) on the
// whatsmeow engine, so the verbs answer on BOTH bridges
// instead of dying "unknown cmd" whenever the Go rung holds
// the session. Shapes mirror the Node builders field for
// field; validation mirrors validatePeacePortCmd so a bad
// shape refuses here in words before traffic.
//
// status_reaction_post is the one honest refusal: it needs a
// per-post status audience (statusJidList on Baileys), and
// whatsmeow resolves status recipients from the account's
// privacy list with no per-post override — the same limit
// cmdStatusSend already names. Posting to a wider audience
// than asked would be a lie, so the verb refuses and names
// the Node route. Capability routing, not a silent degrade.
//
// Inbound mirrors Node too: form answers broadcast as
// native_form_answer with session labels when known, and
// status reaction taps as status_reaction — neither is
// conversation, neither is auto-answered Python-side.

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"go.mau.fi/whatsmeow"
	waBinary "go.mau.fi/whatsmeow/binary"
	waCommon "go.mau.fi/whatsmeow/proto/waCommon"
	waE2E "go.mau.fi/whatsmeow/proto/waE2E"
	"go.mau.fi/whatsmeow/types"
	"google.golang.org/protobuf/proto"
)

var peacePortVerbs = []string{
	"send_native_form", "send_webview", "send_icon_buttons",
	"send_biz_pills", "admin_badge", "status_reaction_post",
	"send_vo_album", "send_native_card",
}

func isPeacePortVerb(cmd string) bool {
	for _, v := range peacePortVerbs {
		if v == cmd {
			return true
		}
	}
	return false
}

var controlChars = regexp.MustCompile(`[\x00-\x1f\x7f]+`)
var spaceRuns = regexp.MustCompile(`\s+`)

func cleanPeace(s string, cap int) string {
	s = spaceRuns.ReplaceAllString(
		controlChars.ReplaceAllString(s, " "), " ")
	s = strings.TrimSpace(s)
	return truncateRunes(s, cap)
}

func slugPeace(s string) string {
	s = strings.ToLower(cleanPeace(s, 40))
	var b strings.Builder
	lastUnderscore := true
	for _, r := range s {
		if (r >= 'a' && r <= 'z') || (r >= '0' && r <= '9') {
			b.WriteRune(r)
			lastUnderscore = false
		} else if !lastUnderscore {
			b.WriteByte('_')
			lastUnderscore = true
		}
	}
	out := strings.Trim(b.String(), "_")
	if out == "" {
		return "field"
	}
	return out
}

type formField struct {
	label    string
	options  []string
	required bool
}

func parseFormFields(req request) ([]formField, string) {
	raw, _ := req["fields"].([]any)
	if len(raw) == 0 || len(raw) > 5 {
		return nil, "send_native_form needs fields (1..5)"
	}
	var fields []formField
	for _, item := range raw {
		m, _ := item.(map[string]any)
		label := cleanPeace(mapStr(m, "label"), 60)
		if label == "" {
			return nil, "every form field needs a label"
		}
		f := formField{label: label, required: true}
		if reqVal, ok := m["required"].(bool); ok && !reqVal {
			f.required = false
		}
		if optsRaw, present := m["options"]; present && optsRaw != nil {
			opts, _ := optsRaw.([]any)
			if len(opts) < 2 || len(opts) > 6 {
				return nil, fmt.Sprintf(
					"field %q needs 2..6 options", label)
			}
			for _, o := range opts {
				text := cleanPeace(fmt.Sprint(o), 40)
				if text == "" {
					return nil, fmt.Sprintf(
						"field %q has an empty option", label)
				}
				f.options = append(f.options, text)
			}
		}
		fields = append(fields, f)
	}
	return fields, ""
}

// buildFormPayload mirrors the Node a2ui_form v2 payload.
func buildFormPayload(fields []formField, session string) map[string]any {
	id := func(n string) string { return n + "_" + session }
	var components []any
	var steps []any
	choiceIdx := 0
	var inputs []formField
	for _, f := range fields {
		if len(f.options) == 0 {
			inputs = append(inputs, f)
			continue
		}
		fid := id(slugPeace(f.label))
		steps = append(steps, fid)
		component := "CompositePillWithChoicePicker"
		if choiceIdx == 0 {
			component = "ChoicePicker"
		}
		var options []any
		for _, o := range f.options {
			options = append(options, map[string]any{
				"id": slugPeace(o), "title": o})
		}
		comp := map[string]any{
			"id": fid, "component": component,
			"variant": "mutuallyExclusive", "label": f.label,
			"allow_custom_answer": false, "button": "Next",
			"options": options,
		}
		if choiceIdx == 0 {
			comp["default_id"] = slugPeace(f.options[0])
		}
		components = append(components, comp)
		choiceIdx++
	}
	if len(inputs) > 0 {
		steps = append(steps, "step_details")
		var inputFields []any
		for _, f := range inputs {
			inputFields = append(inputFields, map[string]any{
				"id": id(slugPeace(f.label)), "label": f.label,
				"type": "text", "required": f.required})
		}
		components = append(components, map[string]any{
			"id": "step_details", "component": "InputFields",
			"label": "Details", "button": "Submit",
			"fields": inputFields})
	}
	components = append([]any{map[string]any{
		"id": "form", "component": "form", "children": steps}},
		components...)
	return map[string]any{
		"version": "2",
		"payload": map[string]any{
			"type": "a2ui_form",
			"data": map[string]any{
				"root": "form", "components": components}}}
}

func peaceInteractive(header, subtitle, body, footer string,
	buttons []flowButton, paramsJSON string) *waE2E.Message {
	flowButtons := make(
		[]*waE2E.InteractiveMessage_NativeFlowMessage_NativeFlowButton,
		0, len(buttons))
	for _, btn := range buttons {
		params, _ := json.Marshal(btn.params)
		flowButtons = append(flowButtons,
			&waE2E.InteractiveMessage_NativeFlowMessage_NativeFlowButton{
				Name:             proto.String(btn.name),
				ButtonParamsJSON: proto.String(string(params)),
			})
	}
	native := &waE2E.InteractiveMessage_NativeFlowMessage{
		Buttons:        flowButtons,
		MessageVersion: proto.Int32(1),
	}
	if paramsJSON != "" {
		native.MessageParamsJSON = proto.String(paramsJSON)
	}
	if footer == "" {
		footer = "Devon · peacethefirst"
	}
	return &waE2E.Message{InteractiveMessage: &waE2E.InteractiveMessage{
		Header: &waE2E.InteractiveMessage_Header{
			Title:    proto.String(cleanPeace(header, 60)),
			Subtitle: proto.String(cleanPeace(subtitle, 60)),
		},
		Body: &waE2E.InteractiveMessage_Body{
			Text: proto.String(body)},
		Footer: &waE2E.InteractiveMessage_Footer{
			Text: proto.String(cleanPeace(footer, 60))},
		InteractiveMessage: &waE2E.InteractiveMessage_NativeFlowMessage_{
			NativeFlowMessage: native},
	}}
}

func buildNativeFormMessage(req request, fields []formField,
	session string) *waE2E.Message {
	title := cleanPeace(req.str("title"), 60)
	if title == "" {
		title = "Form"
	}
	payload, _ := json.Marshal(buildFormPayload(fields, session))
	body := cleanPeace(req.str("body"), 500)
	if body == "" {
		steps := "steps"
		if len(fields) == 1 {
			steps = "step"
		}
		body = fmt.Sprintf("📋 *%s*\n%d %s — tap below.",
			title, len(fields), steps)
	}
	buttonText := cleanPeace(req.str("button_text"), 40)
	if buttonText == "" {
		buttonText = "📋 Open form"
	}
	header := cleanPeace(req.str("header"), 60)
	if header == "" {
		header = "Devon"
	}
	return peaceInteractive(header, title, body, req.str("footer"),
		[]flowButton{{"form_message",
			map[string]any{"display_text": buttonText}}},
		string(payload))
}

func buildWebviewMessage(req request) (*waE2E.Message, string) {
	url := strings.TrimSpace(req.str("url"))
	if !strings.HasPrefix(strings.ToLower(url), "https://") {
		return nil, "send_webview takes https links only"
	}
	body := cleanPeace(req.str("body"), 500)
	if body == "" {
		body = "🌐 Tap to open inside WhatsApp:\n" + url
	}
	label := cleanPeace(req.str("label"), 40)
	if label == "" {
		label = "Open site"
	}
	header := cleanPeace(req.str("header"), 60)
	if header == "" {
		header = "Devon"
	}
	params, _ := json.Marshal(map[string]any{
		"landing_page_url": url, "webview_interaction": true})
	return peaceInteractive(header, "In-app open", body,
		req.str("footer"),
		[]flowButton{{"cta_url", map[string]any{
			"display_text": label, "url": url,
			"merchant_url": url, "webview_interaction": true,
			"in_app_webview": true}}},
		string(params)), ""
}

var buttonIcons = map[string]bool{
	"REVIEW": true, "DEFAULT": true,
	"PROMOTION": true, "DOCUMENT": true,
}

func buildIconButtonsMessage(req request) (*waE2E.Message, string) {
	raw, _ := req["buttons"].([]any)
	if len(raw) == 0 || len(raw) > 3 {
		return nil, "send_icon_buttons needs 1..3 buttons"
	}
	var buttons []flowButton
	for _, item := range raw {
		m, _ := item.(map[string]any)
		label := cleanPeace(mapStr(m, "label"), 40)
		id := strings.TrimSpace(mapStr(m, "id"))
		icon := strings.ToUpper(strings.TrimSpace(mapStr(m, "icon")))
		if label == "" || id == "" {
			return nil, "every icon button needs a label and an id"
		}
		if !buttonIcons[icon] {
			return nil, fmt.Sprintf(
				"unknown button icon %s (one of "+
					"REVIEW/DEFAULT/PROMOTION/DOCUMENT)", icon)
		}
		if len(id) > 256 {
			id = id[:256]
		}
		buttons = append(buttons, flowButton{"quick_reply",
			map[string]any{"display_text": label, "id": id,
				"icon": icon}})
	}
	body := cleanPeace(req.str("body"), 500)
	if body == "" {
		body = "🎛️ Tap one."
	}
	header := cleanPeace(req.str("header"), 60)
	if header == "" {
		header = "Devon"
	}
	subtitle := cleanPeace(req.str("subtitle"), 60)
	if subtitle == "" {
		subtitle = "Native button icons"
	}
	return peaceInteractive(header, subtitle, body,
		req.str("footer"), buttons, ""), ""
}

// ── business pills ──────────────────────────────────────────

var pillTypes = map[string]int32{
	"VIEW_BUSINESS": 1, "CHAT": 2, "CALL": 3, "CATALOG": 4,
	"CHANNEL": 5, "BOOK_APPOINTMENT": 6, "OFFERS": 7,
	"BESTSELLERS": 8, "MENU": 9, "ABOUT": 10, "SHOP": 11,
	"ORDER": 12,
}

var (
	bizJIDRe   = regexp.MustCompile(`\b\d{7,15}(:\d+)?@(s\.whatsapp\.net|lid|g\.us)\b`)
	bizPhoneRe = regexp.MustCompile(`\+\d[\d\s().-]{6,}\d`)
	bizAtRe    = regexp.MustCompile(`@\d{7,}\b`)
	bizRunRe   = regexp.MustCompile(`\b\d{11,15}\b`)
)

// cleanBiz mirrors the Node display-field scrub: a caller-typed
// name cannot dress a stranger's number as the business or
// inject vcard lines.
func cleanBiz(s string) string {
	s = controlChars.ReplaceAllString(s, " ")
	s = bizJIDRe.ReplaceAllString(s, "@member")
	s = bizPhoneRe.ReplaceAllString(s, "@member")
	s = bizAtRe.ReplaceAllString(s, "@member")
	s = bizRunRe.ReplaceAllString(s, "@member")
	return strings.TrimSpace(spaceRuns.ReplaceAllString(s, " "))
}

func escVcard(s string) string {
	r := strings.NewReplacer(
		`\`, `\\`, ";", `\;`, ",", `\,`, "\r", `\n`, "\n", `\n`)
	return r.Replace(s)
}

func buildBizCardMessage(req request) (*waE2E.Message, string) {
	digits := digitsOnly(req.str("number"))
	if len(digits) < 7 || len(digits) > 15 || digits[0] == '0' {
		return nil, "send_biz_pills needs a valid phone number"
	}
	name := truncateRunes(cleanBiz(req.str("name")), 64)
	if name == "" {
		name = "Devon"
	}
	var types []int32
	seen := map[int32]bool{}
	add := func(t int32) {
		if !seen[t] {
			seen[t] = true
			types = append(types, t)
		}
	}
	if raw, present := req["pills"]; present && raw != nil {
		list, _ := raw.([]any)
		if len(list) == 0 || len(list) > 64 {
			return nil, "pills must name 1..64 pill types"
		}
		for _, p := range list {
			switch v := p.(type) {
			case float64:
				t := int32(v)
				if t < 1 || t > 12 {
					return nil, fmt.Sprintf("unknown pill: %v", v)
				}
				add(t)
			case string:
				t, ok := pillTypes[strings.ToUpper(v)]
				if !ok {
					return nil, "unknown pill: " + v
				}
				add(t)
			default:
				return nil, fmt.Sprintf("unknown pill: %v", p)
			}
		}
	} else {
		for t := int32(1); t <= 12; t++ {
			add(t)
		}
	}
	description := truncateRunes(
		cleanBiz(req.str("description")), 200)
	if description == "" {
		description = name
	}
	vcard := strings.Join([]string{
		"BEGIN:VCARD", "VERSION:3.0", "N:;;;;",
		"FN:" + escVcard(name),
		"item1.TEL;waid=" + digits + ":+" + digits,
		"item1.X-ABLabel:Mobile",
		"X-WA-BIZ-NAME:" + escVcard(name),
		"X-WA-BIZ-DESCRIPTION:" + escVcard(description),
		"END:VCARD",
	}, "\n")
	pills := make(
		[]*waE2E.ContextInfo_BusinessInteractionPills_Pill,
		0, len(types))
	for _, t := range types {
		pillType := waE2E.ContextInfo_BusinessInteractionPills_PillType(t)
		pills = append(pills,
			&waE2E.ContextInfo_BusinessInteractionPills_Pill{
				PillType: &pillType})
	}
	entryPoint := waE2E.ContextInfo_BusinessInteractionPills_CONTACT_CARD_SHARING
	return &waE2E.Message{ContactMessage: &waE2E.ContactMessage{
		DisplayName: proto.String(name),
		Vcard:       proto.String(vcard),
		ContextInfo: &waE2E.ContextInfo{
			BusinessInteractionPills: &waE2E.ContextInfo_BusinessInteractionPills{
				BusinessJID: proto.String(digits + "@s.whatsapp.net"),
				Pills:       pills,
				EntryPoint:  &entryPoint,
			}},
	}}, ""
}

// ── admin badge ─────────────────────────────────────────────

func buildAdminBadgeMessage(on bool, label string,
	now int64) (*waE2E.Message, string) {
	text := truncateRunes(cleanBiz(label), 30)
	return &waE2E.Message{ProtocolMessage: &waE2E.ProtocolMessage{
		Type: waE2E.ProtocolMessage_GROUP_MEMBER_LABEL_CHANGE.Enum(),
		MemberLabel: &waE2E.MemberLabel{
			Label:          proto.String(text),
			LabelTimestamp: proto.Int64(now),
			ShowAdminBadge: proto.Bool(on),
		},
	}}, text
}

func adminBadgeNodes() []waBinary.Node {
	return []waBinary.Node{{
		Tag: "meta",
		Attrs: waBinary.Attrs{
			"tag_reason": "user_update", "appdata": "member_tag"},
	}}
}

// ── view-once album ─────────────────────────────────────────

type albumItem struct{ path, kind string }

func parseAlbumItems(req request) ([]albumItem, string) {
	raw, _ := req["items"].([]any)
	if len(raw) < 2 || len(raw) > 10 {
		return nil, "send_vo_album needs 2..10 items"
	}
	var items []albumItem
	for _, item := range raw {
		m, _ := item.(map[string]any)
		path := strings.TrimSpace(mapStr(m, "path"))
		kind := strings.ToLower(strings.TrimSpace(mapStr(m, "kind")))
		if path == "" {
			return nil, "every album item needs a path"
		}
		if kind != "image" && kind != "video" {
			return nil, "album item kind must be image or video, not " + kind
		}
		items = append(items, albumItem{path, kind})
	}
	return items, ""
}

func buildAlbumParent(items []albumItem) *waE2E.Message {
	var images, videos uint32
	for _, it := range items {
		if it.kind == "image" {
			images++
		} else {
			videos++
		}
	}
	return &waE2E.Message{AlbumMessage: &waE2E.AlbumMessage{
		ExpectedImageCount: proto.Uint32(images),
		ExpectedVideoCount: proto.Uint32(videos),
	}}
}

// ── dispatch ────────────────────────────────────────────────

func (b *bridge) handlePeacePortCommand(ctx context.Context,
	cc *clientConn, id string, req request) bool {
	cmd := req.str("cmd")
	if !isPeacePortVerb(cmd) {
		return false
	}
	if cmd == "send_native_card" {
		b.reply(cc, id, map[string]any{"ok": false, "error": "send_native_card rides the " +
			"Node/Baileys bridge — this engine has no rich-response " +
			"card shape wired; nothing was sent"})
		return true
	}
	if cmd == "status_reaction_post" {
		b.reply(cc, id, map[string]any{"ok": false, "error": "status_reaction_post needs a per-post status " +
			"audience, which this engine can't set — whatsmeow " +
			"posts to your account's status privacy audience; " +
			"the Node/Baileys bridge carries this verb " +
			"(statusJidList), or change the account list with " +
			"status_audience_set"})
		return true
	}
	chat, err := parseJID(req.str("chat"))
	if err != nil {
		b.fail(cc, id, err)
		return true
	}
	switch cmd {
	case "send_native_form":
		fields, problem := parseFormFields(req)
		if problem != "" {
			b.reply(cc, id, map[string]any{
				"ok": false, "error": problem})
			return true
		}
		raw := make([]byte, 4)
		_, _ = rand.Read(raw)
		session := hex.EncodeToString(raw)
		mid, serr := b.sendAndRemember(ctx, chat,
			buildNativeFormMessage(req, fields, session),
			"native form")
		if serr != nil {
			b.fail(cc, id, serr)
			return true
		}
		title := cleanPeace(req.str("title"), 60)
		if title == "" {
			title = "Form"
		}
		b.rememberFormSession(session, chat.String(), title, fields)
		b.reply(cc, id, map[string]any{"ok": true,
			"message_id": string(mid), "session": session})
	case "send_webview":
		msg, problem := buildWebviewMessage(req)
		if problem != "" {
			b.reply(cc, id, map[string]any{
				"ok": false, "error": problem})
			return true
		}
		mid, serr := b.sendAndRemember(ctx, chat, msg, "webview")
		if serr != nil {
			b.fail(cc, id, serr)
			return true
		}
		b.reply(cc, id, map[string]any{"ok": true,
			"message_id": string(mid)})
	case "send_icon_buttons":
		msg, problem := buildIconButtonsMessage(req)
		if problem != "" {
			b.reply(cc, id, map[string]any{
				"ok": false, "error": problem})
			return true
		}
		mid, serr := b.sendAndRemember(ctx, chat, msg,
			"icon buttons")
		if serr != nil {
			b.fail(cc, id, serr)
			return true
		}
		b.reply(cc, id, map[string]any{"ok": true,
			"message_id": string(mid)})
	case "send_biz_pills":
		if chat.Server != types.DefaultUserServer &&
			chat.Server != types.HiddenUserServer {
			b.reply(cc, id, map[string]any{"ok": false, "error": "send_biz_pills is DM-only — pills do not " +
				"render in groups/channels; send it to a DM chat"})
			return true
		}
		msg, problem := buildBizCardMessage(req)
		if problem != "" {
			b.reply(cc, id, map[string]any{
				"ok": false, "error": problem})
			return true
		}
		mid, serr := b.sendAndRemember(ctx, chat, msg, "biz card")
		if serr != nil {
			b.fail(cc, id, serr)
			return true
		}
		b.reply(cc, id, map[string]any{"ok": true,
			"message_id": string(mid), "mode": "pills"})
	case "admin_badge":
		if chat.Server != types.GroupServer {
			b.reply(cc, id, map[string]any{"ok": false,
				"error": "admin_badge needs a group chat (@g.us)"})
			return true
		}
		on := true
		if v, ok := req["on"].(bool); ok {
			on = v
		}
		label, present := req["label"].(string)
		if !present {
			label = "DEVON"
		}
		msg, text := buildAdminBadgeMessage(
			on, label, time.Now().Unix())
		nodes := adminBadgeNodes()
		_, serr := b.sendMessage(ctx, chat, msg,
			whatsmeow.SendRequestExtra{AdditionalNodes: &nodes})
		if serr != nil {
			b.fail(cc, id, serr)
			return true
		}
		b.reply(cc, id, map[string]any{
			"ok": true, "on": on, "label": text})
	case "send_vo_album":
		b.cmdSendVoAlbum(ctx, cc, id, req, chat)
	}
	return true
}

func (b *bridge) cmdSendVoAlbum(ctx context.Context,
	cc *clientConn, id string, req request, chat types.JID) {
	items, problem := parseAlbumItems(req)
	if problem != "" {
		b.reply(cc, id, map[string]any{
			"ok": false, "error": problem})
		return
	}
	for _, it := range items {
		if _, err := os.Stat(it.path); err != nil {
			b.reply(cc, id, map[string]any{"ok": false,
				"error": "album item not found: " + it.path})
			return
		}
	}
	parentID, err := b.sendAndRemember(ctx, chat,
		buildAlbumParent(items), "view-once album")
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	ids := []string{}
	for i, it := range items {
		data, err := os.ReadFile(it.path)
		if err != nil {
			b.fail(cc, id, err)
			return
		}
		mediaType := whatsmeow.MediaImage
		if it.kind == "video" {
			mediaType = whatsmeow.MediaVideo
		}
		up, err := b.cli.Upload(ctx, data, mediaType)
		if err != nil {
			b.fail(cc, id, err)
			return
		}
		mime := extMIME[strings.ToLower(filepath.Ext(it.path))]
		assoc := &waE2E.MessageContextInfo{
			MessageAssociation: &waE2E.MessageAssociation{
				AssociationType: waE2E.MessageAssociation_MEDIA_ALBUM.Enum(),
				ParentMessageKey: &waCommon.MessageKey{
					RemoteJID: proto.String(chat.String()),
					FromMe:    proto.Bool(true),
					ID:        proto.String(string(parentID)),
				},
				MessageIndex: proto.Int32(int32(i)),
			}}
		var msg *waE2E.Message
		if it.kind == "image" {
			msg = &waE2E.Message{
				ImageMessage: &waE2E.ImageMessage{
					URL:           proto.String(up.URL),
					DirectPath:    proto.String(up.DirectPath),
					MediaKey:      up.MediaKey,
					Mimetype:      proto.String(mime),
					FileSHA256:    up.FileSHA256,
					FileEncSHA256: up.FileEncSHA256,
					FileLength:    proto.Uint64(up.FileLength),
					ViewOnce:      proto.Bool(true),
				},
				MessageContextInfo: assoc}
		} else {
			msg = &waE2E.Message{
				VideoMessage: &waE2E.VideoMessage{
					URL:           proto.String(up.URL),
					DirectPath:    proto.String(up.DirectPath),
					MediaKey:      up.MediaKey,
					Mimetype:      proto.String(mime),
					FileSHA256:    up.FileSHA256,
					FileEncSHA256: up.FileEncSHA256,
					FileLength:    proto.Uint64(up.FileLength),
					ViewOnce:      proto.Bool(true),
				},
				MessageContextInfo: assoc}
		}
		mid, serr := b.sendAndRemember(ctx, chat, msg,
			"view-once album item")
		if serr != nil {
			b.fail(cc, id, serr)
			return
		}
		ids = append(ids, string(mid))
		if i < len(items)-1 {
			time.Sleep(400 * time.Millisecond)
		}
	}
	images := 0
	for _, it := range items {
		if it.kind == "image" {
			images++
		}
	}
	b.reply(cc, id, map[string]any{"ok": true,
		"parent_id": string(parentID), "message_ids": ids,
		"images": images, "videos": len(items) - images})
}

// ── inbound: form answers + status reaction taps ────────────

type formSession struct {
	chat   string
	title  string
	labels map[string]string
	at     time.Time
}

func (b *bridge) rememberFormSession(session, chat, title string,
	fields []formField) {
	labels := map[string]string{}
	for _, f := range fields {
		labels[slugPeace(f.label)] = f.label
	}
	b.formMu.Lock()
	defer b.formMu.Unlock()
	if b.formSessions == nil {
		b.formSessions = map[string]*formSession{}
	}
	b.formSessions[session] = &formSession{
		chat: chat, title: title, labels: labels, at: time.Now()}
	b.formOrder = append(b.formOrder, session)
	for len(b.formOrder) > 50 {
		delete(b.formSessions, b.formOrder[0])
		b.formOrder = b.formOrder[1:]
	}
}

func (b *bridge) formSessionFor(session string) *formSession {
	b.formMu.Lock()
	defer b.formMu.Unlock()
	meta := b.formSessions[session]
	if meta == nil || time.Since(meta.at) > time.Hour {
		if meta != nil {
			delete(b.formSessions, session)
		}
		return nil
	}
	return meta
}

// markFormSeen dedupes answer broadcasts by message id.
func (b *bridge) markFormSeen(id string) bool {
	if id == "" {
		return false
	}
	b.formMu.Lock()
	defer b.formMu.Unlock()
	if b.formSeen == nil {
		b.formSeen = map[string]bool{}
	}
	if b.formSeen[id] {
		return false
	}
	b.formSeen[id] = true
	if len(b.formSeen) > 200 {
		b.formSeen = map[string]bool{id: true}
	}
	return true
}

var formAnswerKey = regexp.MustCompile(`_([a-z0-9]{4,})$`)

// parseFormAnswer mirrors the Node parseFormAnswer: the
// interactive response whose native-flow name is form_message,
// answers keyed <field>_<session>.
func parseFormAnswer(m *waE2E.Message) (string, map[string]string) {
	flow := m.GetInteractiveResponseMessage().
		GetNativeFlowResponseMessage()
	if flow == nil || flow.GetName() != "form_message" {
		return "", nil
	}
	var answers map[string]any
	if err := json.Unmarshal(
		[]byte(flow.GetParamsJSON()), &answers); err != nil {
		return "", nil
	}
	if len(answers) == 1 {
		if inner, ok := answers["response"].(string); ok {
			var nested map[string]any
			if err := json.Unmarshal(
				[]byte(inner), &nested); err == nil {
				answers = nested
			}
		}
	}
	session := ""
	for k := range answers {
		if match := formAnswerKey.FindStringSubmatch(k); match != nil {
			session = match[1]
			break
		}
	}
	if session == "" {
		return "", nil
	}
	out := map[string]string{}
	for k, v := range answers {
		if !strings.HasSuffix(k, "_"+session) {
			continue
		}
		var text string
		switch value := v.(type) {
		case string:
			text = value
		case []any:
			parts := make([]string, 0, len(value))
			for _, item := range value {
				parts = append(parts, fmt.Sprint(item))
			}
			text = strings.Join(parts, ", ")
		default:
			text = fmt.Sprint(v)
		}
		out[strings.TrimSuffix(k, "_"+session)] = cleanPeace(text, 300)
	}
	if len(out) == 0 {
		return "", nil
	}
	return session, out
}

// parseStatusReaction mirrors the Node parseStatusReaction.
func parseStatusReaction(m *waE2E.Message) (emoji, statusID, kind string) {
	if inter := m.GetStatusStickerInteractionMessage(); inter != nil &&
		inter.GetType() == waE2E.StatusStickerInteractionMessage_REACTION &&
		inter.GetStickerKey() != "" {
		return inter.GetStickerKey(), inter.GetKey().GetID(), "sticker"
	}
	if react := m.GetReactionMessage(); react != nil &&
		react.GetText() != "" {
		return react.GetText(), react.GetKey().GetID(), "reaction"
	}
	return "", "", ""
}
