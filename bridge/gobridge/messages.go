// messages.go — the adapter protocol's core: inbound message /
// receipt events and the send / send_media / typing / history /
// search / read / chats / status commands. Shapes are the old bridge's,
// field for field (see whatsapp-bridge.mjs's header, now deleted —
// the contract lives on here and in the Python adapter's docstring).
package main

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"go.mau.fi/whatsmeow"
	"go.mau.fi/whatsmeow/appstate"
	waBinary "go.mau.fi/whatsmeow/binary"
	waE2E "go.mau.fi/whatsmeow/proto/waE2E"
	"go.mau.fi/whatsmeow/types"
	"go.mau.fi/whatsmeow/types/events"
	"google.golang.org/protobuf/proto"
)

const maxKeepPerChat = 200

// ── request decoding helpers (the wire is dynamic JSON) ───────────

type request map[string]any

func (r request) str(key string) string {
	if v, ok := r[key].(string); ok {
		return v
	}
	return ""
}

func (r request) num(key string, def int) int {
	switch v := r[key].(type) {
	case float64:
		return int(v)
	case string:
		if n, err := strconv.Atoi(v); err == nil {
			return n
		}
	}
	return def
}

// flt reads a JSON number as float64.  The second return is
// presence: coordinates are float-typed AND tri-state (an
// absent latitude is not 0.0 — 0,0 is a real place in the
// Gulf of Guinea, and a missing one is a shape error).
func (r request) flt(key string) (float64, bool) {
	switch v := r[key].(type) {
	case float64:
		return v, true
	case string:
		if f, err := strconv.ParseFloat(v, 64); err == nil {
			return f, true
		}
	}
	return 0, false
}

func (r request) boolean(key string) bool {
	v, _ := r[key].(bool)
	return v
}

// has reports whether the key is present at all — chat_modify's
// fields are tri-state (absent = leave it, present = set it),
// which a zero-value read cannot express.
func (r request) has(key string) bool {
	_, ok := r[key]
	return ok
}

// strList reads a JSON array of strings (the group verbs'
// participants shape): absent or non-array reads as empty,
// non-string entries are dropped, entries are trimmed and
// empties skipped.
func (r request) strList(key string) []string {
	raw, ok := r[key].([]any)
	if !ok {
		return nil
	}
	out := make([]string, 0, len(raw))
	for _, item := range raw {
		if s, ok := item.(string); ok {
			if s = strings.TrimSpace(s); s != "" {
				out = append(out, s)
			}
		}
	}
	return out
}

// ── TCP client serving + command dispatch ─────────────────────────

func (b *bridge) serveClient(cc *clientConn) {
	defer b.dropClient(cc)
	scanner := bufio.NewScanner(cc.conn)
	scanner.Buffer(make([]byte, 64*1024), 16*1024*1024)
	for scanner.Scan() {
		line := strings.TrimSpace(scanner.Text())
		if line == "" {
			continue
		}
		var req request
		if err := json.Unmarshal([]byte(line), &req); err != nil {
			continue
		}
		if cmd, _ := req["cmd"].(string); cmd != "" {
			go b.handleCommand(cc, req)
		}
	}
}

func (b *bridge) handleCommand(cc *clientConn, req request) {
	id := req.str("id")
	cmd := req.str("cmd")
	ctx, cancel := context.WithTimeout(context.Background(), 90*time.Second)
	defer cancel()
	switch cmd {
	case "send":
		b.cmdSend(ctx, cc, id, req)
	case "edit":
		b.cmdEdit(ctx, cc, id, req)
	case "send_media":
		b.cmdSendMedia(ctx, cc, id, req)
	case "send_list":
		b.cmdSendList(ctx, cc, id, req)
	case "send_buttons":
		b.cmdSendButtons(ctx, cc, id, req)
	case "send_flow":
		b.cmdSendFlow(ctx, cc, id, req)
	case "typing":
		b.cmdTyping(ctx, cc, id, req)
	case "history":
		b.cmdHistory(cc, id, req)
	case "search":
		b.cmdSearch(cc, id, req)
	case "read":
		b.cmdRead(ctx, cc, id, req)
	case "redownload":
		b.cmdRedownload(ctx, cc, id, req)
	case "presence":
		b.cmdPresence(ctx, cc, id, req)
	case "status_view":
		b.cmdStatusView(ctx, cc, id, req)
	case "status_send":
		b.cmdStatusSend(ctx, cc, id, req)
	case "group_status_send":
		b.cmdGroupStatusSend(ctx, cc, id, req)
	case "status_audience":
		b.cmdStatusAudience(ctx, cc, id, req)
	case "status_audience_set":
		b.cmdStatusAudienceSet(ctx, cc, id, req)
	case "status_viewers":
		b.cmdStatusViewers(cc, id, req)
	case "status_react":
		b.cmdStatusReact(ctx, cc, id, req)
	case "react":
		b.cmdReact(ctx, cc, id, req)
	case "forward":
		b.cmdForward(ctx, cc, id, req)
	case "chat_modify":
		b.cmdChatModify(ctx, cc, id, req)
	case "message_star":
		b.cmdMessageStar(ctx, cc, id, req)
	case "reject_call":
		b.cmdRejectCall(ctx, cc, id, req)
	case "blocklist":
		b.cmdBlocklist(ctx, cc, id, req)
	case "chat_disappear":
		b.cmdChatDisappear(ctx, cc, id, req)
	case "profile_get":
		b.cmdProfileGet(ctx, cc, id, req)
	case "contact_info":
		b.cmdContactInfo(ctx, cc, id, req)
	case "profile_set":
		b.cmdProfileSet(ctx, cc, id, req)
	case "privacy_get":
		b.cmdPrivacyGet(ctx, cc, id, req)
	case "privacy_set":
		b.cmdPrivacySet(ctx, cc, id, req)
	case "send_poll":
		b.cmdSendPoll(ctx, cc, id, req)
	case "poll_results":
		b.cmdPollResults(ctx, cc, id, req)
	case "send_location":
		b.cmdSendLocation(ctx, cc, id, req)
	case "send_contact":
		b.cmdSendContact(ctx, cc, id, req)
	case "labels":
		b.cmdLabels(ctx, cc, id, req)
	case "label_edit":
		b.cmdLabelEdit(ctx, cc, id, req)
	case "label_chat":
		b.cmdLabelChat(ctx, cc, id, req)
	case "label_message":
		b.cmdLabelMessage(ctx, cc, id, req)
	case "catalog":
		b.cmdCatalog(cc, id, req)
	case "catalog_product":
		b.cmdCatalogProduct(cc, id, req)
	case "sticker_react":
		b.cmdStickerReact(ctx, cc, id, req)
	case "chat_theme":
		b.cmdChatTheme(ctx, cc, id, req)
	case "richmsg":
		b.cmdRichMsg(ctx, cc, id, req)
	case "check_number":
		b.cmdCheckNumber(ctx, cc, id, req)
	case "chats":
		b.cmdChats(cc, id, req)
	case "status":
		state := "closed"
		if b.cli.IsLoggedIn() {
			state = "open"
		}
		b.reply(cc, id, map[string]any{"ok": true, "program": bridgeVersion, "build": bridgeBuildInfo(), "port": b.port, "user": b.meJID, "user_name": b.myPushName(), "lid": b.myLID(), "state": state})
	default:
		if b.handlePeacePortCommand(ctx, cc, id, req) {
			return
		}
		if b.handleGroupCommand(ctx, cc, id, req) {
			return
		}
		if b.handleGroupAdminCommand(ctx, cc, id, req) {
			return
		}
		b.reply(cc, id, map[string]any{"ok": false, "error": "unknown cmd: " + cmd})
	}
}

func (b *bridge) fail(cc *clientConn, id string, err error) {
	b.reply(cc, id, map[string]any{"ok": false, "error": err.Error()})
}

// scrubSecrets mirrors core.logging_setup.scrub_secrets for
// error text that leaves the bridge in a reply (e.g. the
// degraded partial-success note): token-bearing URLs and
// credential shapes are redacted, the rest stays readable.
var scrubPatterns = []struct {
	re   *regexp.Regexp
	repl string
}{
	{regexp.MustCompile(`bot(\d+):[A-Za-z0-9_-]{20,}`), "bot$1:***"},
	{regexp.MustCompile(`(?i)\b(bearer|basic)\s+[A-Za-z0-9._\-+/=]{8,}`), "[REDACTED_AUTH]"},
	{regexp.MustCompile(`\b(sk|hf|pk|ghp|gho|ghs|github_pat)_[A-Za-z0-9_-]{12,}\b`), "[REDACTED_KEY]"},
	{regexp.MustCompile(`(?i)\b(api[_-]?key|apikey|access[_-]?token|refresh[_-]?token|token|secret|password|passwd|client[_-]?secret)\b\s*[:=]\s*\S{6,}`), "$1=[REDACTED]"},
}

func scrubSecrets(text string) string {
	for _, p := range scrubPatterns {
		text = p.re.ReplaceAllString(text, p.repl)
	}
	return text
}

// ── text / media extraction from an E2E message ───────────────────

// textOf mirrors the old bridge: button/list taps re-enter as the
// command they carry ("/" + id) so a keyboard authored once works
// on every platform; otherwise conversation / extended text /
// media caption.
func textOf(m *waE2E.Message) string {
	if m == nil {
		return ""
	}
	btnID := ""
	switch {
	case m.GetButtonsResponseMessage() != nil:
		btnID = m.GetButtonsResponseMessage().GetSelectedButtonID()
	case m.GetTemplateButtonReplyMessage() != nil:
		btnID = m.GetTemplateButtonReplyMessage().GetSelectedID()
	case m.GetListResponseMessage() != nil:
		btnID = m.GetListResponseMessage().GetSingleSelectReply().GetSelectedRowID()
	}
	if btnID != "" {
		return "/" + strings.TrimPrefix(btnID, "/")
	}
	if flow := m.GetInteractiveResponseMessage().GetNativeFlowResponseMessage().GetParamsJSON(); flow != "" {
		var parsed map[string]any
		if err := json.Unmarshal([]byte(flow), &parsed); err == nil {
			if fid, ok := parsed["id"].(string); ok && fid != "" {
				return "/" + strings.TrimPrefix(fid, "/")
			}
		}
	}
	switch {
	case m.GetConversation() != "":
		return m.GetConversation()
	case m.GetExtendedTextMessage() != nil:
		return m.GetExtendedTextMessage().GetText()
	case m.GetImageMessage() != nil:
		return m.GetImageMessage().GetCaption()
	case m.GetVideoMessage() != nil:
		return m.GetVideoMessage().GetCaption()
	case m.GetLiveLocationMessage() != nil:
		// A live-location share's caption is its text, the
		// same way a photo's caption is.
		return m.GetLiveLocationMessage().GetCaption()
	}
	return ""
}

// fromOf builds the wire "from" object for an inbound event:
// the sender's addressing id + push name, plus "alt" — the
// sender's OTHER addressing form (LID ↔ phone JID) when
// whatsmeow reports one. Identity resolution on the Python
// side folds both forms of one person into one identity;
// without alt, an LID-addressed sender and the same person
// number-addressed look like two different people.
func fromOf(v *events.Message) map[string]any {
	from := map[string]any{
		"id":   v.Info.Sender.ToNonAD().String(),
		"name": v.Info.PushName,
	}
	if alt := v.Info.SenderAlt.ToNonAD(); !alt.IsEmpty() {
		from["alt"] = alt.String()
	}
	return from
}

// keyOf builds the message's full original key for the wire
// (gapfix166) — the key WhatsApp itself assigned the message
// (remoteJid/id/participant/participantAlt/fromMe), which the
// adapter stamps on the delivered message so a reaction to it
// can carry the original key instead of rebuilding it from
// bridge memory.  The participant is the sender for group
// messages only — a DM key carries none, exactly like Baileys'
// WAMessageKey — and participantAlt is the sender's other
// addressing form (LID <-> phone) when whatsmeow reports one.
func keyOf(v *events.Message, chat, sender types.JID,
	kind string) map[string]any {
	key := map[string]any{
		"remoteJid": chat.String(),
		"id":        string(v.Info.ID),
		"fromMe":    v.Info.IsFromMe,
	}
	if kind == "group" {
		key["participant"] = sender.String()
		if alt := v.Info.SenderAlt.ToNonAD(); !alt.IsEmpty() {
			key["participantAlt"] = alt.String()
		}
	}
	return key
}

func contextInfoOf(m *waE2E.Message) *waE2E.ContextInfo {
	if m == nil {
		return nil
	}
	candidates := []*waE2E.ContextInfo{
		m.GetExtendedTextMessage().GetContextInfo(),
		m.GetImageMessage().GetContextInfo(),
		m.GetVideoMessage().GetContextInfo(),
		m.GetPtvMessage().GetContextInfo(),
		m.GetAudioMessage().GetContextInfo(),
		m.GetDocumentMessage().GetContextInfo(),
		m.GetStickerMessage().GetContextInfo(),
		// Button/list taps: the response's context stanza names
		// the message that carried the buttons — the live-session
		// presentation path edits THAT message in place, so a tap
		// must report it as reply_to like a quote does.
		m.GetButtonsResponseMessage().GetContextInfo(),
		m.GetTemplateButtonReplyMessage().GetContextInfo(),
		m.GetListResponseMessage().GetContextInfo(),
		m.GetInteractiveResponseMessage().GetContextInfo(),
	}
	for _, ci := range candidates {
		if ci != nil {
			return ci
		}
	}
	return nil
}

func mediaKindOf(m *waE2E.Message) string {
	switch {
	case m == nil:
		return ""
	case m.GetImageMessage() != nil:
		return "image"
	case m.GetVideoMessage() != nil:
		return "video"
	case m.GetPtvMessage() != nil:
		// A video note arrives as PtvMessage — a VideoMessage
		// in its own field, NOT in VideoMessage — so without
		// this case it classified as kind "" on arrival while
		// the send side has called the same form "video_note"
		// since bundle #10 (census re-grade gap, 2026-11-09).
		// The PTV field is the discriminator: an ordinary
		// video (VideoMessage set) still reads "video".
		return "video_note"
	case m.GetAudioMessage() != nil:
		if m.GetAudioMessage().GetPTT() {
			return "voice"
		}
		return "audio"
	case m.GetDocumentMessage() != nil:
		return "file"
	case m.GetStickerMessage() != nil:
		return "sticker"
	}
	return ""
}

// locationOf extracts the wire "location" object for an
// inbound event: the position the SENDER supplied in a
// location share, in the shape the Python adapter stamps
// into message meta (the M6/M9 inbound seam).  Two proto
// shapes carry one:
//
//   - LocationMessage — a static pin; with name/address set
//     it is WhatsApp's venue form.  Its IsLive flag can also
//     mark the opening frame of a live share.
//   - LiveLocationMessage — one update of a running live
//     share (the protocol keeps no period on the update; the
//     share simply goes quiet when it ends).
//
// Field honesty: the protos are all-optional pointers, so a
// field rides ONLY when the source message actually carries
// it — name/address/accuracy are absent from the wire object
// when absent from the message, never zero-filled into fake
// precision.  Coordinates are the exception that proves the
// object: without BOTH degrees there is no location at all
// (nil), and degrees failing the send side's own shape rule
// (locationShapeError — non-finite or out of range) drop the
// object too: broadcast marshals the whole event as one JSON
// line, and a NaN coordinate would take the entire message
// down with it.
func locationOf(m *waE2E.Message) map[string]any {
	if m == nil {
		return nil
	}
	if loc := m.GetLocationMessage(); loc != nil {
		if loc.DegreesLatitude == nil ||
			loc.DegreesLongitude == nil {
			return nil
		}
		lat, lon := loc.GetDegreesLatitude(),
			loc.GetDegreesLongitude()
		if locationShapeError(lat, lon, true, true) != "" {
			return nil
		}
		out := map[string]any{
			"lat": lat, "lon": lon,
			"live": loc.GetIsLive(),
		}
		if name := loc.GetName(); name != "" {
			out["name"] = name
		}
		if address := loc.GetAddress(); address != "" {
			out["address"] = address
		}
		if loc.AccuracyInMeters != nil {
			out["accuracy"] = loc.GetAccuracyInMeters()
		}
		return out
	}
	if live := m.GetLiveLocationMessage(); live != nil {
		if live.DegreesLatitude == nil ||
			live.DegreesLongitude == nil {
			return nil
		}
		lat, lon := live.GetDegreesLatitude(),
			live.GetDegreesLongitude()
		if locationShapeError(lat, lon, true, true) != "" {
			return nil
		}
		out := map[string]any{
			"lat": lat, "lon": lon, "live": true,
		}
		if live.AccuracyInMeters != nil {
			out["accuracy"] = live.GetAccuracyInMeters()
		}
		return out
	}
	return nil
}

var unsafeIDChars = regexp.MustCompile(`[^a-zA-Z0-9_-]`)

// unwrapInbound resolves the message an inbound event actually
// carries, and whether it is view-once in ANY real shape.
//
// whatsmeow's dispatch runs events.Message.UnwrapRaw before
// handlers see the event, so on the standard path v.Message is
// already the inner message and v.IsViewOnce names the wrapper
// shapes (ViewOnceMessage / V2 / V2Extension, ephemeral-wrapped
// included).  Two real shapes survive that unwrap, and both
// were invisible to this bridge for the feature's whole life —
// the owner's journal held zero view-once rows of any kind
// while his capture toggle sat ON:
//
//   - the FLAG form: a bare ImageMessage / VideoMessage /
//     AudioMessage carrying ViewOnce=true, no wrapper at all.
//     UnwrapRaw never folds the media flag into IsViewOnce, so
//     the arrival stamped view_once:false and read as an
//     ordinary photo — no capture attempted, nothing journaled.
//   - an event that reaches this handler STILL wrapped (any
//     dispatch path that skipped UnwrapRaw): the media sits
//     inside the wrapper where mediaKindOf cannot see it, so
//     nothing downloads either.
//
// Classification therefore happens here, once, over every
// container and the flag, and the returned message — wrappers
// resolved — is what text/media/context extraction reads.
func unwrapInbound(v *events.Message) (*waE2E.Message, bool) {
	msg := v.Message
	viewOnce := v.IsViewOnce
	for depth := 0; depth < 4 && msg != nil; depth++ {
		inner := msg
		switch {
		case msg.GetDeviceSentMessage().GetMessage() != nil:
			inner = msg.GetDeviceSentMessage().GetMessage()
		case msg.GetEphemeralMessage().GetMessage() != nil:
			inner = msg.GetEphemeralMessage().GetMessage()
		case msg.GetViewOnceMessage().GetMessage() != nil:
			inner = msg.GetViewOnceMessage().GetMessage()
			viewOnce = true
		case msg.GetViewOnceMessageV2().GetMessage() != nil:
			inner = msg.GetViewOnceMessageV2().GetMessage()
			viewOnce = true
		case msg.GetViewOnceMessageV2Extension().GetMessage() != nil:
			inner = msg.GetViewOnceMessageV2Extension().GetMessage()
			viewOnce = true
		}
		if inner == msg {
			break
		}
		msg = inner
	}
	if msg != nil && (msg.GetImageMessage().GetViewOnce() ||
		msg.GetVideoMessage().GetViewOnce() ||
		msg.GetAudioMessage().GetViewOnce()) {
		viewOnce = true
	}
	return msg, viewOnce
}

// downloadInbound fetches a message's media into the media dir and
// returns its wire row {path, mime, kind}, or nil.
func (b *bridge) downloadInbound(ctx context.Context, msg *waE2E.Message, idStr string) map[string]any {
	return b.downloadMediaOf(ctx, msg, idStr)
}

// mediaPartsOf extracts the downloadable media one message proto
// carries: its kind, the whatsmeow download handle, the mime,
// and (documents only) the sender-given file name.
func mediaPartsOf(msg *waE2E.Message) (kind string,
	dl whatsmeow.DownloadableMessage, mime, fileName string) {
	kind = mediaKindOf(msg)
	switch kind {
	case "image":
		dl, mime = msg.GetImageMessage(), msg.GetImageMessage().GetMimetype()
	case "video":
		dl, mime = msg.GetVideoMessage(), msg.GetVideoMessage().GetMimetype()
	case "video_note":
		dl, mime = msg.GetPtvMessage(), msg.GetPtvMessage().GetMimetype()
	case "voice", "audio":
		dl, mime = msg.GetAudioMessage(), msg.GetAudioMessage().GetMimetype()
	case "file":
		dl = msg.GetDocumentMessage()
		mime = msg.GetDocumentMessage().GetMimetype()
		fileName = msg.GetDocumentMessage().GetFileName()
	case "sticker":
		dl, mime = msg.GetStickerMessage(), msg.GetStickerMessage().GetMimetype()
	}
	return kind, dl, mime, fileName
}

// mediaExtFor is the cache file extension for one media kind:
// a document's own file name wins, the kind map covers the rest.
func mediaExtFor(kind, fileName string) string {
	if idx := strings.LastIndex(fileName, "."); idx >= 0 {
		return strings.ToLower(fileName[idx:])
	}
	ext := map[string]string{
		"image": ".jpg", "video": ".mp4", "video_note": ".mp4", "voice": ".ogg",
		"audio": ".ogg", "sticker": ".webp",
	}[kind]
	if ext == "" {
		ext = ".bin"
	}
	return ext
}

// mediaCacheName maps one media identity (a WhatsApp message
// id) + extension to the ONE cache filename that identity ever
// gets — the dedup key of the whole cache (media-cache
// discipline, 2026-11-08).  The name used to be
// "<download-time-millis>-<id fragment>", which made every
// download of the same media a new file by construction: the
// channel sweep re-served the newest posts every housekeeping
// cycle and one 76MB channel video accumulated ~145 copies in a
// morning, 11.07 GB in the directory, until the disk filled and
// /update died on it.  The identity is the FULL sanitized id
// (capped at 64 chars — real ids fit whole), never the old
// 12-char fragment, so two different messages cannot collide
// into one file.  "" when there is no identity to dedup by.
func mediaCacheName(idStr, ext string) string {
	short := unsafeIDChars.ReplaceAllString(idStr, "")
	if len(short) > 64 {
		short = short[:64]
	}
	if short == "" {
		return ""
	}
	return short + ext
}

// probeMedia is the cache's existence check: the wire row for
// a message whose media identity already has a complete file
// in the media dir, or false.  Both layers use it — the
// trigger sites (the channel_fetch loop, which re-serves the
// same posts every sweep) check before asking for a download,
// and downloadMediaOf checks again at the writer, so a
// duplicate event that slips past a trigger (a redelivery, a
// concurrent handler) still cannot produce a sibling copy.
func (b *bridge) probeMedia(msg *waE2E.Message, idStr string) (map[string]any, bool) {
	kind, _, mime, fileName := mediaPartsOf(msg)
	if kind == "" {
		return nil, false
	}
	name := mediaCacheName(idStr, mediaExtFor(kind, fileName))
	if name == "" {
		return nil, false
	}
	p := filepath.Join(b.mediaDir, name)
	st, err := os.Stat(p)
	if err != nil || st.IsDir() || st.Size() == 0 {
		return nil, false
	}
	if mime == "" {
		mime = "application/octet-stream"
	}
	return withSound(map[string]any{"path": p, "mime": mime,
		"kind": kind}, msg), true
}

// mediaLock is the per-identity download lock: one download of
// an identity at a time per bridge process, so concurrent
// triggers of the same media serialize into ONE fetch + write
// and the rest serve the finished file through the probe.
func (b *bridge) mediaLock(name string) *sync.Mutex {
	m, _ := b.mediaLocks.LoadOrStore(name, &sync.Mutex{})
	return m.(*sync.Mutex)
}

// mediaDownloader is the one whatsmeow call downloadMediaOf
// makes: fetch + decrypt a message's media bytes. The live
// bridge wires the real client; tests substitute a scripted
// stub so the arrival/redownload paths run without a session.
type mediaDownloader interface {
	Download(ctx context.Context, msg whatsmeow.DownloadableMessage) ([]byte, error)
}

// errNoDownloader is the download failure a bridge with no
// client wired reports: the arrival still journals its miss
// instead of the handler panicking on a nil client.
var errNoDownloader = errors.New("bridge client not connected")

// downloadMediaOf downloads the media carried by one message proto
// (a live message, or the quoted message inside a reply's
// contextInfo — the bytes are addressed the same way) into the
// media dir and returns its wire row {path, mime, kind}, or nil.
// A media identity that already has its file is SERVED, never
// re-downloaded (see mediaCacheName).
func (b *bridge) downloadMediaOf(ctx context.Context, msg *waE2E.Message, idStr string) map[string]any {
	kind, dl, mime, fileName := mediaPartsOf(msg)
	if kind == "" || dl == nil {
		return nil
	}
	if mime == "" {
		mime = "application/octet-stream"
	}
	if row, ok := b.probeMedia(msg, idStr); ok {
		return row
	}
	ext := mediaExtFor(kind, fileName)
	name := mediaCacheName(idStr, ext)
	if name == "" {
		// No identity to dedup by: the legacy timestamped name
		// keeps the bytes reachable.  Every real WhatsApp
		// message carries an id, so this is the defensive
		// path, not the operating one.
		name = strconv.FormatInt(time.Now().UnixMilli(), 10) +
			"-anon" + ext
	} else {
		lock := b.mediaLock(name)
		lock.Lock()
		defer lock.Unlock()
		if row, ok := b.probeMedia(msg, idStr); ok {
			return row
		}
	}
	var data []byte
	var err error
	if b.dl == nil {
		// No downloader wired (a bridge with no client yet):
		// report the failure instead of panicking on a nil
		// client — the arrival still journals its miss.
		err = errNoDownloader
	} else {
		data, err = b.dl.Download(ctx, dl)
	}
	if err != nil {
		// The media ARRIVED but its bytes could not be fetched:
		// emit the entry with an empty path so the payload carries
		// the trace (media arrived, unseen) instead of looking like
		// no media at all. The Python side stamps pathless entries
		// media_unavailable. The error string rides along
		// (download_error) so the miss journal names the reason.
		logf("media download failed: %v", err)
		return withSound(map[string]any{"path": "", "mime": mime,
			"kind": kind, "download_error": err.Error()}, msg)
	}
	p := filepath.Join(b.mediaDir, name)
	// Write to a sibling temp and rename into place: a reader
	// (the Python side copying a capture into the vault) never
	// meets a half-written file, and a writer that loses a race
	// across processes serves the winner's complete file
	// instead of clobbering it.
	tmp := p + ".part"
	if err := os.WriteFile(tmp, data, 0o644); err != nil {
		logf("media write failed: %v", err)
		return withSound(map[string]any{"path": "", "mime": mime,
			"kind": kind, "download_error": err.Error()}, msg)
	}
	if err := os.Rename(tmp, p); err != nil {
		os.Remove(tmp)
		if _, statErr := os.Stat(p); statErr == nil {
			return withSound(map[string]any{"path": p, "mime": mime,
				"kind": kind}, msg)
		}
		logf("media write failed: %v", err)
		return withSound(map[string]any{"path": "", "mime": mime,
			"kind": kind, "download_error": err.Error()}, msg)
	}
	return withSound(map[string]any{"path": p, "mime": mime,
		"kind": kind}, msg)
}

// quotedOf resolves a message's reply quote: the quoted message
// proto inside the contextInfo, or nil when the message quotes
// nothing. A reply on WhatsApp carries the quoted message IN the
// reply itself — the stanza id alone (all the event used to send)
// tells the Python side THAT a message was quoted, never WHAT.
func quotedOf(m *waE2E.Message) *waE2E.Message {
	ci := contextInfoOf(m)
	if ci == nil {
		return nil
	}
	return ci.GetQuotedMessage()
}

// stampQuoted adds the reply quote's payload to an inbound event:
// "quoted_media" (the quoted message's media, downloaded now —
// the only moment its bytes are reachable) and "quoted_text".
// Reply-media commands (/sticker on a replied photo, /convert,
// /steal) read these; without them they saw a bare stanza id and
// fell back to usage text while the photo sat in the quote.
func (b *bridge) stampQuoted(ctx context.Context, out map[string]any, m *waE2E.Message) {
	q := quotedOf(m)
	if q == nil {
		return
	}
	if text := textOf(q); text != "" {
		out["quoted_text"] = text
	}
	stanza := ""
	if ci := contextInfoOf(m); ci != nil {
		stanza = ci.GetStanzaID()
		// Whose message was quoted — /fakequote attributes
		// its fabricated bubble to this participant.
		if p := ci.GetParticipant(); p != "" {
			out["quoted_participant"] = p
			// The quoted message's author (contextInfo
			// participant): reply-target commands (getpp, mod
			// doors) read it as reply_to_sender Python-side.
			out["quoted_sender"] = p
		}
	}
	if row := b.downloadMediaOf(ctx, q, stanza); row != nil {
		out["quoted_media"] = []map[string]any{row}
	}
}

// ── inbound events ────────────────────────────────────────────────

// viewOnceWithheldEvent is the wire shape for an empty envelope:
// a view-once that reached this companion, but whose content
// WhatsApp withheld before it arrived (November 2026). The
// Python side journals it as a withheld-arrival trace row so
// /vv can name it instead of reporting "zero trace rows".
func viewOnceWithheldEvent(info types.MessageInfo) map[string]any {
	chat := info.Chat.ToNonAD()
	sender := info.Sender.ToNonAD()
	return map[string]any{
		"type": "view_once_withheld", "id": string(info.ID),
		"chat": map[string]any{"id": chat.String(), "kind": kindOf(chat)},
		"from": map[string]any{"id": sender.String(), "name": info.PushName},
		"ts":   info.Timestamp.UnixMilli(),
	}
}

// isWithheldUndecryptable is the gate: only a message WhatsApp
// marked unavailable as view-once counts as a withheld arrival.
func isWithheldUndecryptable(v *events.UndecryptableMessage) bool {
	return v != nil && v.IsUnavailable &&
		v.UnavailableType == events.UnavailableTypeViewOnce
}

// onUndecryptable handles messages WhatsApp never sent this
// companion the ciphertext for. The library already asks the
// phone to resend; this bridge only speaks for the one type
// that is a deliberate withholding, not a decrypt failure:
// <unavailable type="view_once"> — a view-once the server
// withheld from this linked device (whatsmeow #1362: "expected
// behavior"). Anything else stays silent, as before.
func (b *bridge) onUndecryptable(v *events.UndecryptableMessage) {
	if !isWithheldUndecryptable(v) {
		return
	}
	b.broadcast(viewOnceWithheldEvent(v.Info))
}

// withheldViewOnce names the empty envelope WhatsApp sends a
// web-class companion for a view-once since November 2026: the
// ViewOnceMessage wrapper is present but its inner message is
// absent — the content was withheld server-side before it ever
// arrived. whatsmeow's UnwrapRaw only sets IsViewOnce when the
// inner is non-nil, so this shape reaches onMessage with
// IsViewOnce false and no media; without this check it
// broadcasts as an empty ordinary message and the arrival is
// invisible.
func withheldViewOnce(v *events.Message) bool {
	if v == nil || v.IsViewOnce || v.Message == nil {
		return false
	}
	msg := v.Message
	if w := msg.GetViewOnceMessage(); w != nil && w.GetMessage() == nil {
		return true
	}
	if w := msg.GetViewOnceMessageV2(); w != nil && w.GetMessage() == nil {
		return true
	}
	if w := msg.GetViewOnceMessageV2Extension(); w != nil &&
		w.GetMessage() == nil {
		return true
	}
	return false
}

func (b *bridge) onMessage(v *events.Message) {
	if v.Message == nil {
		return
	}
	if withheldViewOnce(v) {
		b.broadcast(viewOnceWithheldEvent(v.Info))
		return
	}
	chat := v.Info.Chat.ToNonAD()
	sender := v.Info.Sender.ToNonAD()
	tsMs := v.Info.Timestamp.UnixMilli()

	// Protocol messages are not conversation: REVOKE (0) is a
	// delete-for-everyone, MESSAGE_EDIT arrives unwrapped
	// (IsEdit) with its target in the raw wrapper. Broadcast as
	// the evidentiary feeds the Python adapter carries.
	if pm := v.Message.GetProtocolMessage(); pm != nil {
		target := pm.GetKey().GetID()
		if target != "" {
			switch pm.GetType() {
			case waE2E.ProtocolMessage_REVOKE:
				b.broadcast(map[string]any{
					"type": "revoke", "id": target,
					"chat": map[string]any{"id": chat.String(), "kind": kindOf(chat)},
					"from": map[string]any{"id": sender.String()},
					"ts":   tsMs,
				})
				return
			}
		}
	}
	if v.IsEdit {
		target := ""
		if pm := v.RawMessage.GetProtocolMessage(); pm != nil {
			target = pm.GetKey().GetID()
		}
		if target != "" {
			b.broadcast(map[string]any{
				"type": "edit", "id": target,
				"chat": map[string]any{"id": chat.String(), "kind": kindOf(chat)},
				"from": map[string]any{"id": sender.String(), "name": v.Info.PushName},
				"text": textOf(v.Message),
				"ts":   tsMs,
			})
			return
		}
		logf("edit event without a target id — dropped (message %s)", v.Info.ID)
		return
	}

	ctx, cancel := context.WithTimeout(context.Background(), 60*time.Second)
	defer cancel()

	// Classify once, here: the message this event actually
	// carries (wrappers resolved) and whether it is view-once
	// in any real shape.  Everything below — text, media
	// download, context, the view_once stamp — reads these,
	// never the raw event fields, so a shape the upstream
	// unwrap missed cannot slip past as an ordinary message.
	msg, isViewOnce := unwrapInbound(v)

	// Poll memory (parity G3): creations teach the bridge a
	// poll's option names; votes arrive encrypted and are
	// tallied as they decrypt.  Neither is conversation — the
	// capture is a side ledger on the same event, and the
	// message itself flows on untouched below.
	b.notePollEvent(ctx, v)

	if chat == types.StatusBroadcastJID {
		if v.Info.IsFromMe {
			return
		}
		// A reaction-sticker tap is not a status post:
		// broadcasting it as one fed the saving surface an
		// empty post and dropped the tap whole (Node twin).
		if emoji, statusID, tapKind := parseStatusReaction(msg); emoji != "" {
			b.broadcast(map[string]any{
				"type":  "status_reaction",
				"id":    string(v.Info.ID),
				"from":  fromOf(v),
				"emoji": emoji, "status_id": statusID,
				"kind": tapKind, "ts": tsMs,
			})
			return
		}
		var media []map[string]any
		if m := b.downloadInbound(ctx, msg, string(v.Info.ID)); m != nil {
			media = []map[string]any{m}
		}
		b.broadcast(map[string]any{
			"type": "status_post", "id": string(v.Info.ID),
			"from":      fromOf(v),
			"text":      textOf(msg),
			"media":     media,
			"view_once": isViewOnce,
			"ts":        tsMs,
		})
		return
	}

	// Native form answers (peaceport): not conversation text —
	// surface as its own event with the session's labels when
	// the form is still known; unknown still broadcasts
	// (known:false), never a silent drop.
	if !v.Info.IsFromMe {
		if session, answers := parseFormAnswer(msg); session != "" &&
			b.markFormSeen(string(v.Info.ID)) {
			meta := b.formSessionFor(session)
			title, labels := "", map[string]string{}
			if meta != nil {
				title, labels = meta.title, meta.labels
			}
			b.broadcast(map[string]any{
				"type": "native_form_answer",
				"id":   string(v.Info.ID),
				"chat": map[string]any{
					"id": chat.String(), "kind": kindOf(chat)},
				"from":    fromOf(v),
				"session": session,
				"known":   meta != nil,
				"title":   title,
				"labels":  labels,
				"answers": answers,
				"ts":      tsMs,
			})
			return
		}
	}

	kind := kindOf(chat)
	if v.Info.IsFromMe {
		ownReplyTo := ""
		if ci := contextInfoOf(msg); ci != nil {
			ownReplyTo = ci.GetStanzaID()
		}
		ownName := v.Info.PushName
		if ownName == "" {
			ownName = b.myPushName()
		}
		out := map[string]any{
			"type": "own_message", "id": string(v.Info.ID),
			"chat": map[string]any{
				"id": chat.String(), "kind": kind, "title": b.titleOf(chat),
			},
			// The sender IS the account itself. Name it: the
			// adapter resolves the owner's display identity from
			// this — without it, his own turns arrive nameless
			// and downstream identity resolution degrades to a
			// placeholder (register #29).
			"from":      map[string]any{"id": sender.String(), "name": ownName},
			"key":       keyOf(v, chat, sender, kind),
			"text":      textOf(msg),
			"reply_to":  ownReplyTo,
			"view_once": isViewOnce,
			"ts":        tsMs,
		}
		// The owner's own pin is the WhatsApp Flow B shape:
		// he arms a mark, then drops the pin from this same
		// account — it must cross the wire like anyone's.
		if loc := locationOf(msg); loc != nil {
			out["location"] = loc
		}
		// The owner's own view-once (sent from another device)
		// is captured exactly like anyone else's: download now,
		// at arrival, before the bytes can vanish — the
		// own-message path used to stamp view_once and never
		// fetch, so a view-once he sent himself was never in
		// the vault.  The proto is cached too, so a failed
		// arrival download can be retried by redownload.
		if m := b.downloadInbound(ctx, msg, string(v.Info.ID)); m != nil {
			out["media"] = []map[string]any{m}
		}
		b.stampQuoted(ctx, out, msg)
		if v.Info.ID != "" {
			b.cacheMessage(string(v.Info.ID), msg, sender)
		}
		b.remember(chat, &remembered{
			incoming: false, text: out["text"].(string),
			id: v.Info.ID, chatJID: chat, senderJID: sender, tsMs: tsMs,
		})
		b.broadcast(out)
		return
	}

	title := b.titleFor(ctx, chat, kind, v.Info.PushName, sender)
	var media []map[string]any
	if m := b.downloadInbound(ctx, msg, string(v.Info.ID)); m != nil {
		media = []map[string]any{m}
	}
	mentioned := false
	mentionList := []string{}
	if ci := contextInfoOf(msg); ci != nil {
		for _, mj := range ci.GetMentionedJID() {
			mentionList = append(mentionList, mj)
			parsed, err := types.ParseJID(mj)
			if err != nil {
				continue
			}
			if b.isMe(parsed.ToNonAD()) {
				mentioned = true
			}
		}
	}
	replyTo := ""
	if ci := contextInfoOf(msg); ci != nil {
		replyTo = ci.GetStanzaID()
	}
	from := fromOf(v)
	out := map[string]any{
		"type": "message", "id": string(v.Info.ID),
		"chat":      map[string]any{"id": chat.String(), "kind": kind, "title": title},
		"from":      from,
		"key":       keyOf(v, chat, sender, kind),
		"text":      textOf(msg),
		"media":     media,
		"reply_to":  replyTo,
		"mentioned": mentioned,
		// The full mention payload (chat & privacy wave — the
		// antitag sensor counts it; the Python envelope already
		// reads a "mentions" list when a bridge sends one).
		"mentions":  mentionList,
		"view_once": isViewOnce,
		"ts":        tsMs,
	}
	if loc := locationOf(msg); loc != nil {
		out["location"] = loc
	}
	b.stampQuoted(ctx, out, msg)
	if v.Info.ID != "" {
		b.cacheMessage(string(v.Info.ID), msg, sender)
	}
	b.remember(chat, &remembered{
		incoming: true, text: out["text"].(string), sender: v.Info.PushName,
		media: media, replyTo: replyTo,
		id: v.Info.ID, chatJID: chat, senderJID: sender, tsMs: tsMs,
	})
	b.broadcast(out)
}

func (b *bridge) isMe(jid types.JID) bool {
	if b.cli.Store.ID != nil && jid == b.cli.Store.ID.ToNonAD() {
		return true
	}
	if !b.cli.Store.LID.IsEmpty() && jid == b.cli.Store.LID.ToNonAD() {
		return true
	}
	return false
}

func (b *bridge) titleOf(chat types.JID) string {
	b.memMu.Lock()
	defer b.memMu.Unlock()
	return b.titles[chat.String()]
}

// titleFor resolves a chat title like the old bridge: groups from
// metadata (cached after first fetch), DMs from the push name.
func (b *bridge) titleFor(ctx context.Context, chat types.JID, kind, pushName string, sender types.JID) string {
	key := chat.String()
	b.memMu.Lock()
	title := b.titles[key]
	b.memMu.Unlock()
	if title == "" && kind == "group" {
		gctx, cancel := context.WithTimeout(ctx, 10*time.Second)
		if info, err := b.cli.GetGroupInfo(gctx, chat); err == nil && info.Name != "" {
			title = info.Name
		}
		cancel()
		if title != "" {
			b.memMu.Lock()
			b.titles[key] = title
			b.memMu.Unlock()
		}
	}
	if title == "" && kind == "channel" {
		// A channel post's sender IS the channel — there is no
		// push name to fall back to. The newsletter metadata
		// carries the channel's real name; cache it like a
		// group's, so the registry note names the channel
		// instead of filing it under its numeric JID.
		gctx, cancel := context.WithTimeout(ctx, 10*time.Second)
		if meta, err := b.cli.GetNewsletterInfo(gctx, chat); err == nil && meta.ThreadMeta.Name.Text != "" {
			title = meta.ThreadMeta.Name.Text
		}
		cancel()
		if title != "" {
			b.memMu.Lock()
			b.titles[key] = title
			b.memMu.Unlock()
		}
	}
	if title == "" {
		title = pushName
	}
	if title == "" {
		title = sender.User
	}
	if kind == "dm" && pushName != "" {
		b.memMu.Lock()
		b.titles[key] = pushName
		b.memMu.Unlock()
	}
	return title
}

func (b *bridge) remember(chat types.JID, rec *remembered) {
	key := chat.String()
	b.memMu.Lock()
	defer b.memMu.Unlock()
	arr := b.recent[key]
	arr = append(arr, rec)
	if len(arr) > maxKeepPerChat {
		arr = arr[len(arr)-maxKeepPerChat:]
	}
	b.recent[key] = arr
}

// cachedSender returns the author of a remembered message, or
// types.EmptyJID when the bridge never saw it. Message-moderation
// verbs (revoke, pin) need the author to build the message key
// for someone else's message.
func (b *bridge) cachedSender(id string) types.JID {
	b.memMu.Lock()
	defer b.memMu.Unlock()
	if cached, ok := b.msgCache[id]; ok && cached != nil {
		return cached.sender
	}
	return types.EmptyJID
}

func (b *bridge) cacheMessage(id string, msg *waE2E.Message, sender types.JID) {
	b.memMu.Lock()
	defer b.memMu.Unlock()
	if _, ok := b.msgCache[id]; !ok {
		b.cacheKeys = append(b.cacheKeys, id)
	}
	b.msgCache[id] = &cachedMsg{msg: msg, sender: sender}
	for len(b.msgCache) > 2000 {
		// evict oldest down to 1500, like the old bridge
		drop := len(b.msgCache) - 1500
		for _, k := range b.cacheKeys[:drop] {
			delete(b.msgCache, k)
		}
		b.cacheKeys = b.cacheKeys[drop:]
	}
}

// onReceipt maps whatsmeow receipt types onto the wire buckets the
// adapter tracks: "" (delivered), "read"/"played" → read.
func (b *bridge) onReceipt(v *events.Receipt) {
	var kind string
	switch v.Type {
	case types.ReceiptTypeDelivered:
		kind = "delivered"
	case types.ReceiptTypeRead, types.ReceiptTypePlayed:
		kind = "read"
	default:
		return
	}
	if len(v.MessageIDs) == 0 {
		return
	}
	ids := make([]string, 0, len(v.MessageIDs))
	for _, id := range v.MessageIDs {
		if id != "" {
			ids = append(ids, string(id))
		}
	}
	if len(ids) == 0 {
		return
	}
	// A read receipt on the status broadcast chat IS a status
	// view: the receipt's sender is the viewer.  Remember it
	// (parity #13) — the only viewer record a linked device
	// ever gets.  The owner's own views (from another of
	// their devices) are not views of their status.
	if kind == "read" &&
		v.Chat.ToNonAD() == types.StatusBroadcastJID {
		viewer := v.Sender.ToNonAD().String()
		own := ""
		if b.cli != nil && b.cli.Store != nil &&
			b.cli.Store.ID != nil {
			own = b.cli.Store.ID.ToNonAD().String()
		}
		if viewer != "" && viewer != own {
			for _, mid := range ids {
				b.noteStatusView(mid, viewer,
					v.Timestamp.UnixMilli())
			}
		}
	}
	b.broadcast(map[string]any{
		"type": "receipt", "chat": v.Chat.ToNonAD().String(),
		"ids": ids, "kind": kind,
	})
}

// ── outbound commands ─────────────────────────────────────────────

// fakeQuoteContext fabricates a quote context (/fakequote):
// stanza + participant + quoted body, no real message in cache.
// Invalid shapes return an error — never a plain send instead.
func fakeQuoteContext(req request) (*waE2E.ContextInfo, error) {
	raw, ok := req["fake_quote"].(map[string]any)
	if !ok || raw == nil {
		return nil, nil
	}
	participant, _ := raw["participant"].(string)
	text, _ := raw["text"].(string)
	stanza, _ := raw["stanza_id"].(string)
	text = strings.TrimSpace(text)
	if !strings.Contains(participant, "@") || text == "" ||
		len(text) > 1000 || stanza == "" || len(stanza) > 64 {
		return nil, errors.New("fake_quote needs participant JID, quoted words, stanza id")
	}
	for _, r := range stanza {
		if !(r >= '0' && r <= '9' || r >= 'a' && r <= 'z' ||
			r >= 'A' && r <= 'Z') {
			return nil, errors.New("fake_quote stanza id must be alphanumeric")
		}
	}
	return &waE2E.ContextInfo{
		StanzaID:      proto.String(stanza),
		Participant:   proto.String(participant),
		QuotedMessage: &waE2E.Message{Conversation: proto.String(text)},
	}, nil
}

func (b *bridge) quoteContext(replyTo string) *waE2E.ContextInfo {
	if replyTo == "" {
		return nil
	}
	b.memMu.Lock()
	cached := b.msgCache[replyTo]
	b.memMu.Unlock()
	if cached == nil {
		return nil
	}
	return &waE2E.ContextInfo{
		StanzaID:      proto.String(replyTo),
		Participant:   proto.String(cached.sender.String()),
		QuotedMessage: cached.msg,
	}
}

// ── authored keyboards (buttons completion, 2026-11-08) ───────────
// One keyboard contract serves text sends, media sends and edits,
// on BOTH bridges (the Baileys bridge builds the same shapes):
//
//   * rows of (label, command) pairs flatten in authored order;
//   * the quick_reply form is an InteractiveMessage carrying a
//     NativeFlow button set — at most three native buttons per
//     message;
//   * the list form (buttons_style == "list") is a ListMessage —
//     at most ten rows TOTAL per message (Meta's cap, not ten
//     per section), row ids carrying the command, so taps
//     return through the same ListResponseMessage mapping as
//     everything else;
//   * a keyboard wider than its form's ceiling PAGINATES
//     (button pagination, 2026-12-11): several messages, each
//     inside the ceiling, titled "Actions i/n", the body on
//     page one and "continued i/n" after — a 44-button shop is
//     five ListMessages (10,10,10,10,4), never one 44-row
//     ListMessage no client is obliged to render. The caller
//     may ask for the old overflow instead
//     (buttons_overflow == "text": first page tappable, the
//     rest as "• label — /cmd" body lines) and may page more
//     finely (buttons_page_size, clamped to the ceiling);
//   * buttons_style == "text" degrades the WHOLE keyboard to
//     copyable text lines on purpose — the evidence ladder's
//     last rung when neither tappable form proves it renders;
//   * a refused first page likewise degrades the WHOLE keyboard
//     to text lines, and the reply names what actually went
//     out: buttons_form, buttons_pages, message_ids (every
//     page) and message_id (the first, for compatibility) —
//     so the Python side journals the truth instead of passing
//     in silence.

type waButton struct{ label, cmd string }

func parseButtons(req request) []waButton {
	var flat []waButton
	if rows, ok := req["buttons"].([]any); ok {
		for _, rowAny := range rows {
			row, _ := rowAny.([]any)
			for _, bAny := range row {
				pair, _ := bAny.([]any)
				if len(pair) >= 2 {
					label, _ := pair[0].(string)
					cmd, _ := pair[1].(string)
					flat = append(flat, waButton{label, cmd})
				}
			}
		}
	}
	return flat
}

// isNavData reports internal next/back nav data
// (wa_page <key> <n>): adapter plumbing, never user copy
// (wave 48) — text degradations drop nav buttons instead of
// printing the token.
func isNavData(cmd string) bool {
	fields := strings.Fields(strings.TrimPrefix(
		strings.TrimSpace(cmd), "/"))
	if len(fields) != 3 || fields[0] != "wa_page" {
		return false
	}
	for _, r := range fields[2] {
		if r < '0' || r > '9' {
			return false
		}
	}
	return fields[1] != ""
}

func buttonLines(items []waButton) string {
	parts := make([]string, 0, len(items))
	for _, it := range items {
		if isNavData(it.cmd) {
			continue
		}
		// The command rides WhatsApp monospace (```/cmd```) so
		// it is individually long-press-copyable (2026-12-11).
		parts = append(parts, "• "+it.label+" — ```/"+
			strings.TrimPrefix(it.cmd, "/")+"```")
	}
	return strings.Join(parts, "\n")
}

// The per-message ceilings WhatsApp imposes, mirrored from
// nomorals/social/chat/button_pagination.py (the bridges cannot
// import Python, so the constants live on both sides of the
// wire and the tests pin them equal in effect).
const (
	listPageMax   = 10 // ListMessage rows TOTAL (Meta's cap)
	nativePageMax = 3  // NativeFlow quick_reply buttons
)

// buttonPageSize is the effective page size for a form: the
// caller's buttons_page_size clamped to the form's ceiling,
// with absent/zero/negative meaning the ceiling itself.
func buttonPageSize(form string, req request) int {
	ceiling := nativePageMax
	if form == "list" {
		ceiling = listPageMax
	}
	size := req.num("buttons_page_size", 0)
	if size <= 0 || size > ceiling {
		return ceiling
	}
	return size
}

// buttonOverflow is the overflow mode: "text" only when the
// caller explicitly asks for it, else "paginate" — every
// button stays tappable across pages.
func buttonOverflow(req request) string {
	if req.str("buttons_overflow") == "text" {
		return "text"
	}
	return "paginate"
}

// chunkButtons splits a flattened keyboard into pages of at
// most size buttons, in authored order.
func chunkButtons(flat []waButton, size int) [][]waButton {
	if size <= 0 {
		size = 1
	}
	var pages [][]waButton
	for start := 0; start < len(flat); start += size {
		end := start + size
		if end > len(flat) {
			end = len(flat)
		}
		pages = append(pages, flat[start:end])
	}
	return pages
}

// pageTitle heads page index (1-based) of total.
func pageTitle(index, total int) string {
	return "Actions " + strconv.Itoa(index) + "/" +
		strconv.Itoa(total)
}

// continuedBody is the body/description a continuation page
// carries; page one carries the message's own body instead.
func continuedBody(index, total int) string {
	return "continued " + strconv.Itoa(index) + "/" +
		strconv.Itoa(total)
}

// buttonsReply is the reply shape for a button-carrying send:
// the form that went out, how many pages it spread over, every
// message id, and message_id as the first id for callers that
// predate pagination.
func buttonsReply(ids []string, form string, pages int) map[string]any {
	first := ""
	if len(ids) > 0 {
		first = ids[0]
	}
	if ids == nil {
		ids = []string{}
	}
	return map[string]any{
		"ok": true, "message_id": first, "message_ids": ids,
		"buttons_form": form, "buttons_pages": pages}
}

// splitTextOverflow is the buttons_overflow == "text" shape for
// either form: the first page (size buttons) stays tappable and
// the rest fold into the body/description as text lines, so the
// send is exactly one page — the shape the Python planner
// (plan_pages) journals for text overflow, list included.
func splitTextOverflow(flat []waButton, body string,
	size int) ([]waButton, string) {
	if size <= 0 {
		size = 1
	}
	if len(flat) <= size {
		return flat, body
	}
	if body != "" {
		body += "\n"
	}
	return flat[:size], body + buttonLines(flat[size:])
}

// splitNative caps the native button set at three (the quick_reply
// ceiling current clients render) and folds the overflow into the
// body as text lines — the buttons_overflow == "text" shape.
func splitNative(flat []waButton, body string) ([]waButton, string) {
	return splitNativeSize(flat, body, nativePageMax)
}

// splitNativeSize is splitNative at a configured page size.
func splitNativeSize(flat []waButton, body string,
	size int) ([]waButton, string) {
	if size <= 0 || size > nativePageMax {
		size = nativePageMax
	}
	return splitTextOverflow(flat, body, size)
}

// ── the <biz> node beside interactive/list sends (wave 76) ──────
//
// Receivers show no buttons without a <biz> binary node beside
// the stanza — the protobuf alone is not enough.  whatsmeow
// (checked at v0.0.0-20261222190848-64f7de68a738, send.go
// getButtonTypeFromMessage/getMessageContent) adds that node
// only for ButtonsMessage and ListMessage, and for a list it
// stamps type=<listType> ("single_select" for our lists) —
// the shape Baileys 7.3.0's getBizNodeForMessage documents as
// undelivered / error 405, requiring type="product_list".
// For InteractiveMessage (the native_flow form every button
// send here rides) whatsmeow adds NOTHING.  The old comment
// claiming whatsmeow handled this was wrong, which is why the
// Go bridge's buttons could arrive buttonless while the Node
// bridge's (bizNodesFor in whatsapp-bridge.mjs) rendered.
//
// So this bridge builds the node itself, byte-for-byte the
// Node bridge's shape, and attaches it via
// SendRequestExtra.AdditionalNodes on EVERY send (sendVia /
// bridge.sendMessage are the only SendMessage routes left):
//
//	interactive: biz > interactive[type=native_flow v=1] >
//	             native_flow[v=9 name=mixed]
//	list:        biz > list[type=product_list v=2]
//
// plus <bot biz_bot="1"/> outside groups, as official clients
// emit in private chats.  A list stanza therefore carries our
// biz node first and whatsmeow's own second; receivers read
// the first <biz> child (GetChildByTag semantics), and ours
// is the product_list shape they accept.  Envelopes an
// interactive/list message can ride inside (edit, view-once,
// ephemeral, captioned document) are unwrapped before
// deciding, mirroring bizNodesFor — checking only the top
// level silently dropped the node for wrapped sends.
func unwrapForBiz(msg *waE2E.Message) *waE2E.Message {
	for depth := 0; depth < 6 && msg != nil; depth++ {
		var next *waE2E.Message
		switch {
		case msg.GetProtocolMessage().GetEditedMessage() != nil:
			next = msg.GetProtocolMessage().GetEditedMessage()
		case msg.GetViewOnceMessage().GetMessage() != nil:
			next = msg.GetViewOnceMessage().GetMessage()
		case msg.GetViewOnceMessageV2().GetMessage() != nil:
			next = msg.GetViewOnceMessageV2().GetMessage()
		case msg.GetViewOnceMessageV2Extension().GetMessage() != nil:
			next = msg.GetViewOnceMessageV2Extension().GetMessage()
		case msg.GetEphemeralMessage().GetMessage() != nil:
			next = msg.GetEphemeralMessage().GetMessage()
		case msg.GetDocumentWithCaptionMessage().GetMessage() != nil:
			next = msg.GetDocumentWithCaptionMessage().GetMessage()
		}
		if next == nil {
			return msg
		}
		msg = next
	}
	return msg
}

// bizNodesFor is the Go twin of whatsapp-bridge.mjs's
// bizNodesFor: the additional stanza nodes an interactive or
// list send must carry, nil for every other message.
func bizNodesFor(chat types.JID, msg *waE2E.Message) []waBinary.Node {
	inner := unwrapForBiz(msg)
	var biz *waBinary.Node
	switch {
	case inner.GetInteractiveMessage() != nil:
		// A form_message button rides its own biz name (the
		// Node FORM_BIZ_NODES shape); every other native-flow
		// send is the mixed v9 node.
		flowName := "mixed"
		flowAttrs := waBinary.Attrs{"v": "9", "name": flowName}
		for _, btn := range inner.GetInteractiveMessage().
			GetNativeFlowMessage().GetButtons() {
			if btn.GetName() == "form_message" {
				flowAttrs = waBinary.Attrs{
					"name": "form_message"}
				break
			}
		}
		biz = &waBinary.Node{
			Tag: "biz",
			Content: []waBinary.Node{{
				Tag: "interactive",
				Attrs: waBinary.Attrs{
					"type": "native_flow", "v": "1"},
				Content: []waBinary.Node{{
					Tag:   "native_flow",
					Attrs: flowAttrs,
				}},
			}},
		}
	case inner.GetListMessage() != nil:
		biz = &waBinary.Node{
			Tag: "biz",
			Content: []waBinary.Node{{
				Tag: "list",
				Attrs: waBinary.Attrs{
					"type": "product_list", "v": "2"},
			}},
		}
	default:
		return nil
	}
	nodes := []waBinary.Node{*biz}
	if chat.Server != types.GroupServer {
		nodes = append(nodes, waBinary.Node{
			Tag:   "bot",
			Attrs: waBinary.Attrs{"biz_bot": "1"},
		})
	}
	return nodes
}

// messageSender is the slice of *whatsmeow.Client every send
// rides; the poll/pin/reaction interfaces all satisfy it.
type messageSender interface {
	SendMessage(ctx context.Context, to types.JID,
		message *waE2E.Message,
		extra ...whatsmeow.SendRequestExtra,
	) (whatsmeow.SendResponse, error)
}

// withBizNodes folds bizNodesFor into the caller's extra
// (preserving its ID/MediaHandle/…), or mints one.  Plain
// sends pass through untouched — no extra is invented.
func withBizNodes(chat types.JID, msg *waE2E.Message,
	extras []whatsmeow.SendRequestExtra,
) []whatsmeow.SendRequestExtra {
	nodes := bizNodesFor(chat, msg)
	if len(nodes) == 0 {
		return extras
	}
	if len(extras) == 0 {
		extras = []whatsmeow.SendRequestExtra{{}}
	}
	merged := extras[0]
	combined := make([]waBinary.Node, 0,
		len(nodes)+len(derefNodes(merged.AdditionalNodes)))
	combined = append(combined, nodes...)
	combined = append(combined,
		derefNodes(merged.AdditionalNodes)...)
	merged.AdditionalNodes = &combined
	return []whatsmeow.SendRequestExtra{merged}
}

func derefNodes(nodes *[]waBinary.Node) []waBinary.Node {
	if nodes == nil {
		return nil
	}
	return *nodes
}

// sendVia is the one SendMessage route: every send in this
// package goes through it so an interactive/list payload can
// never leave without its <biz> node, whichever verb built it.
func sendVia(ctx context.Context, cli messageSender,
	chat types.JID, msg *waE2E.Message,
	extras ...whatsmeow.SendRequestExtra,
) (whatsmeow.SendResponse, error) {
	return cli.SendMessage(ctx, chat, msg,
		withBizNodes(chat, msg, extras)...)
}

func (b *bridge) sendMessage(ctx context.Context,
	chat types.JID, msg *waE2E.Message,
	extras ...whatsmeow.SendRequestExtra,
) (whatsmeow.SendResponse, error) {
	return sendVia(ctx, b.cli, chat, msg, extras...)
}

// interactiveMessage builds the NativeFlow quick_reply form. A
// header (media sends) attaches the uploaded media so the photo /
// video / document itself carries the buttons.
func interactiveMessage(body string, native []waButton,
	quote *waE2E.ContextInfo,
	header *waE2E.InteractiveMessage_Header) *waE2E.Message {
	flowButtons := make(
		[]*waE2E.InteractiveMessage_NativeFlowMessage_NativeFlowButton,
		0, len(native))
	for _, it := range native {
		label := it.label
		if runes := []rune(label); len(runes) > 25 {
			label = string(runes[:25])
		}
		params, _ := json.Marshal(map[string]string{
			"id": it.cmd, "display_text": label})
		flowButtons = append(flowButtons,
			&waE2E.InteractiveMessage_NativeFlowMessage_NativeFlowButton{
				Name:             proto.String("quick_reply"),
				ButtonParamsJSON: proto.String(string(params)),
			})
	}
	return &waE2E.Message{InteractiveMessage: &waE2E.InteractiveMessage{
		Header: header,
		Body: &waE2E.InteractiveMessage_Body{
			Text: proto.String(body)},
		InteractiveMessage: &waE2E.InteractiveMessage_NativeFlowMessage_{
			NativeFlowMessage: &waE2E.InteractiveMessage_NativeFlowMessage{
				Buttons:        flowButtons,
				MessageVersion: proto.Int32(3),
			},
		},
		ContextInfo: quote,
	}}
}

// buildListMessage builds ONE page of the LIST form: a
// ListMessage whose rows carry the commands as row ids. The
// caller chunks the keyboard first (chunkButtons at
// listPageMax) — a ListMessage holds at most 10 rows TOTAL,
// so this builder takes a single page and never sections an
// over-cap keyboard into one message. Row titles truncate at
// 24 runes (the client's row title budget); the body text
// rides as the list description.
func buildListMessage(body string, flat []waButton,
	quote *waE2E.ContextInfo) *waE2E.Message {
	return buildListMessagePage(body, flat, pageTitle(1, 1), quote)
}

// buildListMessagePage is buildListMessage with the page's
// "Actions i/n" title.
func buildListMessagePage(body string, flat []waButton,
	title string, quote *waE2E.ContextInfo) *waE2E.Message {
	rows := make([]*waE2E.ListMessage_Row, 0, len(flat))
	for _, it := range flat {
		rowTitle := it.label
		if runes := []rune(rowTitle); len(runes) > 24 {
			rowTitle = string(runes[:24])
		}
		rows = append(rows, &waE2E.ListMessage_Row{
			RowID: proto.String(it.cmd),
			Title: proto.String(rowTitle),
		})
	}
	return &waE2E.Message{ListMessage: &waE2E.ListMessage{
		Title:       proto.String(title),
		Description: proto.String(body),
		ButtonText:  proto.String("Choose"),
		ListType:    waE2E.ListMessage_SINGLE_SELECT.Enum(),
		Sections: []*waE2E.ListMessage_Section{{
			Title: proto.String(title),
			Rows:  rows,
		}},
		ContextInfo: quote,
	}}
}

// ── authored interactive verbs (wave 68) ─────────────────────────
// send_list / send_buttons / send_flow existed only Python-side:
// neither bridge implemented them, so authored list/CTA/flow
// sends died "unknown cmd" live while fake-bridge tests passed.
// These ride the same sendVia path as keyboard sends, which
// attaches the <biz> node receivers require (bizNodesFor —
// whatsmeow does not add it for interactive messages). A refused
// list/buttons send degrades to text lines naming
// buttons_form=text (that send's route failure, the cmdSend
// precedent); a refused flow fails verbatim — no text lookalike.

type authoredRow struct{ id, title, description string }
type authoredSection struct {
	title string
	rows  []authoredRow
}
type authoredButton struct {
	id, title, kind, url, phone, code string
}

func mapStr(m map[string]any, key string) string {
	v, _ := m[key].(string)
	return v
}

func parseAuthoredSections(req request) []authoredSection {
	raw, _ := req["sections"].([]any)
	var sections []authoredSection
	for _, secAny := range raw {
		sec, _ := secAny.(map[string]any)
		if sec == nil {
			continue
		}
		out := authoredSection{title: mapStr(sec, "title")}
		rows, _ := sec["rows"].([]any)
		for _, rowAny := range rows {
			row, _ := rowAny.(map[string]any)
			if row == nil {
				continue
			}
			out.rows = append(out.rows, authoredRow{
				id:          mapStr(row, "id"),
				title:       mapStr(row, "title"),
				description: mapStr(row, "description"),
			})
		}
		sections = append(sections, out)
	}
	return sections
}

func parseAuthoredButtons(req request) []authoredButton {
	raw, _ := req["buttons"].([]any)
	var buttons []authoredButton
	for _, btnAny := range raw {
		btn, _ := btnAny.(map[string]any)
		if btn == nil {
			continue
		}
		buttons = append(buttons, authoredButton{
			id: mapStr(btn, "id"), title: mapStr(btn, "title"),
			kind: mapStr(btn, "kind"), url: mapStr(btn, "url"),
			phone: mapStr(btn, "phone"), code: mapStr(btn, "code"),
		})
	}
	return buttons
}

func truncateRunes(text string, max int) string {
	if runes := []rune(text); len(runes) > max {
		return string(runes[:max])
	}
	return text
}

// buildAuthoredListMessage carries the authored sections whole
// (titles + row descriptions), unlike the keyboard list form's
// single synthetic section.
func buildAuthoredListMessage(body, buttonText string,
	sections []authoredSection) *waE2E.Message {
	if buttonText == "" {
		buttonText = "Choose"
	}
	out := make([]*waE2E.ListMessage_Section, 0, len(sections))
	for _, sec := range sections {
		rows := make([]*waE2E.ListMessage_Row, 0, len(sec.rows))
		for _, row := range sec.rows {
			rows = append(rows, &waE2E.ListMessage_Row{
				RowID:       proto.String(row.id),
				Title:       proto.String(truncateRunes(row.title, 24)),
				Description: proto.String(truncateRunes(row.description, 72)),
			})
		}
		out = append(out, &waE2E.ListMessage_Section{
			Title: proto.String(truncateRunes(sec.title, 24)),
			Rows:  rows,
		})
	}
	return &waE2E.Message{ListMessage: &waE2E.ListMessage{
		Description: proto.String(body),
		ButtonText:  proto.String(truncateRunes(buttonText, 20)),
		ListType:    waE2E.ListMessage_SINGLE_SELECT.Enum(),
		Sections:    out,
	}}
}

type flowButton struct {
	name   string
	params map[string]any
}

// buildNativeFlowMessage is interactiveMessage generalised past
// quick_reply: CTA and flow buttons ride the same NativeFlow set.
func buildNativeFlowMessage(body string,
	buttons []flowButton) *waE2E.Message {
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
	return &waE2E.Message{InteractiveMessage: &waE2E.InteractiveMessage{
		Body: &waE2E.InteractiveMessage_Body{
			Text: proto.String(body)},
		InteractiveMessage: &waE2E.InteractiveMessage_NativeFlowMessage_{
			NativeFlowMessage: &waE2E.InteractiveMessage_NativeFlowMessage{
				Buttons:        flowButtons,
				MessageVersion: proto.Int32(3),
			},
		},
	}}
}

func authoredButtonsFlow(buttons []authoredButton) []flowButton {
	flow := make([]flowButton, 0, len(buttons))
	for _, btn := range buttons {
		label := truncateRunes(btn.title, 25)
		switch btn.kind {
		case "url":
			flow = append(flow, flowButton{"cta_url", map[string]any{
				"display_text": label, "url": btn.url,
				"merchant_url": btn.url}})
		case "call":
			flow = append(flow, flowButton{"cta_call", map[string]any{
				"display_text": label, "phone_number": btn.phone}})
		case "copy_code":
			flow = append(flow, flowButton{"cta_copy", map[string]any{
				"display_text": label, "copy_code": btn.code}})
		default:
			flow = append(flow, flowButton{"quick_reply",
				map[string]any{
					"display_text": label, "id": btn.id}})
		}
	}
	return flow
}

func authoredButtonLines(buttons []authoredButton) string {
	parts := make([]string, 0, len(buttons))
	for _, btn := range buttons {
		switch btn.kind {
		case "url":
			parts = append(parts, "• "+btn.title+" — "+btn.url)
		case "call":
			parts = append(parts, "• "+btn.title+" — "+btn.phone)
		case "copy_code":
			parts = append(parts,
				"• "+btn.title+" — ```"+btn.code+"```")
		default:
			parts = append(parts, "• "+btn.title+" — ```/"+
				strings.TrimPrefix(btn.id, "/")+"```")
		}
	}
	return strings.Join(parts, "\n")
}

// sendAndRemember dispatches one message and records it exactly
// like cmdSend's send closure (edit targets + forward cache).
func (b *bridge) sendAndRemember(ctx context.Context, chat types.JID,
	msg *waE2E.Message, text string) (types.MessageID, error) {
	resp, err := b.sendMessage(ctx, chat, msg)
	if err != nil {
		return "", err
	}
	rec := &remembered{
		incoming: false, text: text,
		id: resp.ID, chatJID: chat, tsMs: time.Now().UnixMilli(),
	}
	if b.cli.Store != nil && b.cli.Store.ID != nil {
		rec.senderJID = b.cli.Store.ID.ToNonAD()
	}
	b.remember(chat, rec)
	b.cacheMessage(string(resp.ID), msg, rec.senderJID)
	return resp.ID, nil
}

func (b *bridge) cmdSendList(ctx context.Context,
	cc *clientConn, id string, req request) {
	chat, err := parseJID(req.str("chat"))
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	body := req.str("body")
	sections := parseAuthoredSections(req)
	total := 0
	for _, sec := range sections {
		total += len(sec.rows)
	}
	if strings.TrimSpace(body) == "" || total == 0 || total > 10 {
		b.reply(cc, id, map[string]any{"ok": false, "error": "send_list needs body and 1..10 rows"})
		return
	}
	mid, serr := b.sendAndRemember(ctx, chat,
		buildAuthoredListMessage(body, req.str("button_text"),
			sections), body)
	if serr != nil {
		var flat []waButton
		for _, sec := range sections {
			for _, row := range sec.rows {
				flat = append(flat, waButton{row.title, row.id})
			}
		}
		tmid, terr := b.sendAndRemember(ctx, chat,
			b.textMessage(body+"\n"+buttonLines(flat), nil), body)
		if terr != nil {
			b.fail(cc, id, terr)
			return
		}
		b.reply(cc, id, buttonsReply(
			[]string{string(tmid)}, "text", 1))
		return
	}
	b.reply(cc, id, buttonsReply([]string{string(mid)}, "list", 1))
}

func (b *bridge) cmdSendButtons(ctx context.Context,
	cc *clientConn, id string, req request) {
	chat, err := parseJID(req.str("chat"))
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	body := req.str("body")
	buttons := parseAuthoredButtons(req)
	if strings.TrimSpace(body) == "" || len(buttons) == 0 {
		b.reply(cc, id, map[string]any{"ok": false, "error": "send_buttons needs body and buttons"})
		return
	}
	mid, serr := b.sendAndRemember(ctx, chat,
		buildNativeFlowMessage(body, authoredButtonsFlow(buttons)),
		body)
	if serr != nil {
		tmid, terr := b.sendAndRemember(ctx, chat,
			b.textMessage(body+"\n"+authoredButtonLines(buttons),
				nil), body)
		if terr != nil {
			b.fail(cc, id, terr)
			return
		}
		b.reply(cc, id, buttonsReply(
			[]string{string(tmid)}, "text", 1))
		return
	}
	b.reply(cc, id, buttonsReply(
		[]string{string(mid)}, "interactive", 1))
}

func (b *bridge) cmdSendFlow(ctx context.Context,
	cc *clientConn, id string, req request) {
	chat, err := parseJID(req.str("chat"))
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	if strings.TrimSpace(req.str("flow_id")) == "" ||
		strings.TrimSpace(req.str("flow_token")) == "" {
		b.reply(cc, id, map[string]any{"ok": false, "error": "send_flow needs flow_id and flow_token"})
		return
	}
	body := req.str("body")
	if body == "" {
		body = "Open the form"
	}
	cta := truncateRunes(req.str("cta"), 20)
	if cta == "" {
		cta = "Open"
	}
	msg := buildNativeFlowMessage(body, []flowButton{{"flow",
		map[string]any{
			"flow_message_version": "3",
			"flow_id":              req.str("flow_id"),
			"flow_token":           req.str("flow_token"),
			"flow_cta":             cta,
			"flow_action":          "navigate",
			"flow_action_payload": map[string]any{
				"screen": req.str("screen")},
		}}})
	mid, serr := b.sendAndRemember(ctx, chat, msg, body)
	if serr != nil {
		b.fail(cc, id, serr)
		return
	}
	b.reply(cc, id, buttonsReply(
		[]string{string(mid)}, "interactive", 1))
}

// buttonsFormName names the form a (style, keyboard) pair went out
// in, for reply payloads.
func buttonsFormName(style string, flat []waButton) string {
	if len(flat) == 0 {
		return ""
	}
	if style == "list" || style == "text" {
		return style
	}
	return "interactive"
}

// mediaTakesListForm reports whether a media send's keyboard must
// ride the follow-up ListMessage instead of the media's own
// interactive header: the list form cannot head media (a
// ListMessage has no media header), so a buttons_style == "list"
// request takes the follow-up path. This is the predicate
// cmdSendMedia branches on, so the test below pins the live
// decision, not a copy of it.
func mediaTakesListForm(style string, flat []waButton) bool {
	return style == "list" && len(flat) > 0
}

// mediaTakesTextForm is mediaTakesListForm's text twin: a
// buttons_style == "text" keyboard never heads media — the
// whole keyboard rides as copyable lines, by design.
func mediaTakesTextForm(style string, flat []waButton) bool {
	return style == "text" && len(flat) > 0
}

// sendPaginatedButtons sends one keyboard in its requested
// form through send (the caller's own dispatch, so remembering
// and caching stay the caller's), paging past the form's
// ceiling: list pages of at most listPageMax rows, native
// pages of at most nativePageMax buttons, body on page one
// and "continued i/n" after, titles "Actions i/n". In
// buttons_overflow == "text" mode either form keeps the old
// shape (first page tappable, overflow as body/description
// lines, one page reported); buttons_style == "text" sends
// the whole keyboard as lines.
//
// It returns every message id sent, the planned page count and
// the form that went out. An error with NO ids means nothing
// landed and the caller degrades the whole keyboard to text;
// an error WITH ids means a later page failed after earlier
// pages landed — the remaining buttons are then sent as text
// lines (so no action is dropped and no retry can duplicate
// the landed pages) and the error is reported beside the ids
// for the caller to journal, not to fail the send on.
func (b *bridge) sendPaginatedButtons(
	send func(*waE2E.Message) (types.MessageID, error),
	body string, flat []waButton, style, overflow string,
	pageSize int, quote *waE2E.ContextInfo,
) (ids []string, pages int, form string, err error) {
	if style == "text" {
		full := body
		if full != "" {
			full += "\n"
		}
		full += buttonLines(flat)
		mid, serr := send(b.textMessage(full, quote))
		if serr != nil {
			return nil, 1, "text", serr
		}
		return []string{string(mid)}, 1, "text", nil
	}
	if style == "list" {
		if overflow == "text" {
			rows, desc := splitTextOverflow(flat, body, pageSize)
			mid, serr := send(buildListMessagePage(
				desc, rows, pageTitle(1, 1), quote))
			if serr != nil {
				return nil, 1, "list", serr
			}
			return []string{string(mid)}, 1, "list", nil
		}
		chunks := chunkButtons(flat, pageSize)
		pages = len(chunks)
		for i, chunk := range chunks {
			pageBody := continuedBody(i+1, pages)
			pageQuote := (*waE2E.ContextInfo)(nil)
			if i == 0 {
				pageBody = body
				pageQuote = quote
			}
			mid, serr := send(buildListMessagePage(
				pageBody, chunk, pageTitle(i+1, pages),
				pageQuote))
			if serr != nil {
				if len(ids) == 0 {
					return nil, pages, "list", serr
				}
				rest := flat[i*pageSize:]
				if tmid, terr := send(b.textMessage(
					buttonLines(rest), nil)); terr == nil {
					ids = append(ids, string(tmid))
				}
				return ids, pages, "list", serr
			}
			ids = append(ids, string(mid))
		}
		return ids, pages, "list", nil
	}
	// Native quick_reply.
	if overflow == "text" {
		native, text := splitNativeSize(flat, body, pageSize)
		mid, serr := send(interactiveMessage(
			text, native, quote, nil))
		if serr != nil {
			return nil, 1, "interactive", serr
		}
		return []string{string(mid)}, 1, "interactive", nil
	}
	chunks := chunkButtons(flat, pageSize)
	pages = len(chunks)
	for i, chunk := range chunks {
		pageBody := continuedBody(i+1, pages)
		pageQuote := (*waE2E.ContextInfo)(nil)
		if i == 0 {
			pageBody = body
			pageQuote = quote
		}
		mid, serr := send(interactiveMessage(
			pageBody, chunk, pageQuote, nil))
		if serr != nil {
			if len(ids) == 0 {
				return nil, pages, "interactive", serr
			}
			rest := flat[i*pageSize:]
			if tmid, terr := send(b.textMessage(
				buttonLines(rest), nil)); terr == nil {
				ids = append(ids, string(tmid))
			}
			return ids, pages, "interactive", serr
		}
		ids = append(ids, string(mid))
	}
	return ids, pages, "interactive", nil
}

func (b *bridge) cmdSend(ctx context.Context, cc *clientConn, id string, req request) {
	chat, err := parseJID(req.str("chat"))
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	text := req.str("text")
	replyTo := req.str("reply_to")
	quote := b.quoteContext(replyTo)
	if fq, err := fakeQuoteContext(req); err != nil {
		b.fail(cc, id, err)
		return
	} else if fq != nil {
		quote = fq
	}

	flat := parseButtons(req)
	send := func(msg *waE2E.Message) (types.MessageID, error) {
		resp, err := b.sendMessage(ctx, chat, msg)
		if err != nil {
			return "", err
		}
		// Remember our own sends: the edit command (progressive
		// display) may only target messages this bridge sent,
		// and chat history should show them too. whatsmeow does
		// not echo a client's own SendMessage back as an event,
		// so without this the send is invisible to both.
		rec := &remembered{
			incoming: false, text: textOf(msg),
			id: resp.ID, chatJID: chat, tsMs: time.Now().UnixMilli(),
		}
		if b.cli.Store != nil && b.cli.Store.ID != nil {
			rec.senderJID = b.cli.Store.ID.ToNonAD()
		}
		b.remember(chat, rec)
		// Cache the payload too: forwarding (cmdForward) needs
		// the original message, and the owner's own sends are
		// exactly the messages he forwards most.
		b.cacheMessage(string(resp.ID), msg, rec.senderJID)
		return resp.ID, nil
	}

	if len(flat) > 0 {
		// The legacy ButtonsMessage is dead on current WhatsApp
		// clients for unofficial multi-device senders: WhatsApp
		// deprecated the form and clients simply do not render it,
		// so button-carrying messages landed as bare text with no
		// error anywhere (the owner's "WhatsApp has no buttons"
		// report, 2026-11-07).  The form clients render today is
		// an InteractiveMessage carrying a NativeFlow quick_reply
		// button set; a tap returns as an
		// InteractiveResponseMessage whose params JSON carries
		// the button id — textOf already maps it back to "/<id>",
		// so one authored keyboard works before and after.  The
		// adapter may ask for the LIST form instead
		// (buttons_style == "list") when this account's probe /
		// degradation evidence says quick_reply does not render
		// on its client — same commands, ListMessage shape.
		degrade := func() {
			// Every action degrades to a text line; none are
			// silently dropped, and the reply NAMES the degraded
			// form so the Python side journals it.
			full := text
			if full != "" {
				full += "\n"
			}
			full += buttonLines(flat)
			mid, err := send(b.textMessage(full, quote))
			if err != nil {
				b.fail(cc, id, err)
				return
			}
			b.reply(cc, id, buttonsReply(
				[]string{string(mid)}, "text", 1))
		}
		// The adapter may ask for the LIST form instead
		// (buttons_style == "list") when this account's probe /
		// degradation evidence says quick_reply does not render
		// on its client — same commands, ListMessage shape,
		// paginated at Meta's 10-row cap — or for the TEXT form
		// when list evidence failed too. Native pages at three
		// unless buttons_overflow == "text" keeps the old
		// overflow-lines shape.
		style := req.str("buttons_style")
		form := "native"
		if style == "list" {
			form = "list"
		}
		ids, pages, sentForm, err := b.sendPaginatedButtons(
			send, text, flat, style, buttonOverflow(req),
			buttonPageSize(form, req), quote)
		if err != nil && len(ids) == 0 {
			// Nothing landed: the whole keyboard degrades.
			// (A text-style send that failed has nothing to
			// degrade to — degrade() is the same text shape,
			// so it simply retries the one form there is and
			// fails honestly if that fails too.)
			degrade()
			return
		}
		// err with ids: a later page failed after earlier
		// pages landed and the remainder went out as text
		// lines — the send as a whole landed, and failing
		// the reply would invite a duplicate retry.
		b.reply(cc, id, buttonsReply(ids, sentForm, pages))
		return
	}

	// Mentions (chat & privacy wave — /tagall): JID strings the
	// text must notify without necessarily naming.  They ride
	// the extended text's context info, merged over any quote.
	var mentionJIDs []string
	if raw, ok := req["mentions"].([]any); ok {
		for _, m := range raw {
			if s, ok := m.(string); ok && strings.TrimSpace(s) != "" {
				mentionJIDs = append(mentionJIDs, s)
			}
		}
	}
	var plain *waE2E.Message
	if len(mentionJIDs) > 0 {
		ci := &waE2E.ContextInfo{}
		if quote != nil {
			ci = quote
		}
		ci.MentionedJID = mentionJIDs
		plain = &waE2E.Message{ExtendedTextMessage: &waE2E.ExtendedTextMessage{
			Text: proto.String(text), ContextInfo: ci}}
	} else {
		plain = b.textMessage(text, quote)
	}
	mid, err := send(plain)
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	b.reply(cc, id, map[string]any{"ok": true, "message_id": string(mid)})
}

func (b *bridge) textMessage(text string, quote *waE2E.ContextInfo) *waE2E.Message {
	if quote != nil {
		return &waE2E.Message{ExtendedTextMessage: &waE2E.ExtendedTextMessage{
			Text:        proto.String(text),
			ContextInfo: quote,
		}}
	}
	return &waE2E.Message{Conversation: proto.String(text)}
}

// cmdEdit edits one of this bridge's OWN already-sent text
// messages in place (progressive display, register #31):
// WhatsApp message edits are a protocol message wrapping the
// replacement body (whatsmeow BuildEdit wraps ANY message body —
// the wrap is content-agnostic, so since the buttons completion
// the replacement may itself be an interactive/list message, or a
// plain body when the keyboard is being CLEARED). The protocol
// only allows editing your own messages, and only within
// WhatsApp's edit window (~15 minutes) — both are enforced
// server-side and any refusal comes back as the send error,
// surfaced verbatim. The bridge additionally refuses a target it
// never sent (not in its own remembered history for the chat), so
// a stale or foreign id fails fast with a named reason instead of
// a protocol round-trip.
//
// The buttons field is PRESENCE-significant: absent means the
// original text-only edit; present (even as an empty list) means
// "the settled render is this text with this keyboard" — an empty
// list clears the keyboard the earlier render carried.
func (b *bridge) cmdEdit(ctx context.Context, cc *clientConn, id string, req request) {
	chat, err := parseJID(req.str("chat"))
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	mid := strings.TrimSpace(req.str("message_id"))
	if mid == "" {
		b.reply(cc, id, map[string]any{"ok": false, "error": "edit needs a message_id"})
		return
	}
	text := req.str("text")
	key := chat.String()
	b.memMu.Lock()
	var target *remembered
	for _, rec := range b.recent[key] {
		if rec != nil && !rec.incoming && string(rec.id) == mid {
			target = rec
			break
		}
	}
	b.memMu.Unlock()
	if target == nil {
		b.reply(cc, id, map[string]any{
			"ok": false,
			"error": "edit target " + mid + " is not one of this bridge's own " +
				"messages in that chat (only own messages can be edited)",
		})
		return
	}
	if _, hasButtons := req["buttons"]; hasButtons {
		flat := parseButtons(req)
		style := req.str("buttons_style")
		overflow := buttonOverflow(req)
		// An edit replaces ONE message, so page one rides the
		// edit and any further pages follow as new messages —
		// the same pagination a fresh send gets, never one
		// over-cap replacement. Text style folds everything
		// into the edited body; overflow == "text" (either
		// form, list included) keeps page one tappable and
		// folds the rest into the edited body/description,
		// one page reported.
		form := "native"
		if style == "list" {
			form = "list"
		}
		pageSize := buttonPageSize(form, req)
		var chunks [][]waButton
		if len(flat) > 0 && style != "text" &&
			overflow != "text" {
			chunks = chunkButtons(flat, pageSize)
		}
		pages := len(chunks)
		if pages == 0 && len(flat) > 0 {
			pages = 1
		}
		var content *waE2E.Message
		switch {
		case len(flat) == 0:
			// Keyboard cleared: the settled render is plain text.
			content = &waE2E.Message{Conversation: proto.String(text)}
		case style == "text":
			full := text
			if full != "" {
				full += "\n"
			}
			full += buttonLines(flat)
			content = &waE2E.Message{
				Conversation: proto.String(full)}
		case style == "list" && overflow == "text":
			rows, desc := splitTextOverflow(flat, text, pageSize)
			content = buildListMessagePage(
				desc, rows, pageTitle(1, 1), nil)
		case style == "list":
			content = buildListMessagePage(
				text, chunks[0], pageTitle(1, pages), nil)
		case overflow == "text":
			native, body := splitNativeSize(flat, text, pageSize)
			content = interactiveMessage(body, native, nil, nil)
		default:
			content = interactiveMessage(
				text, chunks[0], nil, nil)
		}
		edit := b.cli.BuildEdit(chat, types.MessageID(mid), content)
		if _, err := b.sendMessage(ctx, chat, edit); err != nil {
			b.fail(cc, id, err)
			return
		}
		b.memMu.Lock()
		target.text = text
		b.memMu.Unlock()
		ids := []string{mid}
		// Continuation pages as fresh messages, remembered
		// like any own send. A failed page degrades its
		// remainder to text lines; the edit itself already
		// landed, so the reply stays ok either way.
		for i := 1; i < len(chunks); i++ {
			var page *waE2E.Message
			if style == "list" {
				page = buildListMessagePage(
					continuedBody(i+1, pages), chunks[i],
					pageTitle(i+1, pages), nil)
			} else {
				page = interactiveMessage(
					continuedBody(i+1, pages), chunks[i],
					nil, nil)
			}
			resp, err := b.sendMessage(ctx, chat, page)
			if err != nil {
				rest := flat[i*pageSize:]
				if tresp, terr := b.sendMessage(ctx, chat,
					b.textMessage(buttonLines(rest),
						nil)); terr == nil {
					ids = append(ids, string(tresp.ID))
				}
				break
			}
			rec := &remembered{
				incoming: false, text: textOf(page),
				id: resp.ID, chatJID: chat,
				tsMs: time.Now().UnixMilli(),
			}
			if b.cli.Store != nil && b.cli.Store.ID != nil {
				rec.senderJID = b.cli.Store.ID.ToNonAD()
				b.cacheMessage(string(resp.ID), page,
					rec.senderJID)
			}
			b.remember(chat, rec)
			ids = append(ids, string(resp.ID))
		}
		reply := map[string]any{"ok": true, "message_id": mid}
		if formName := buttonsFormName(style, flat); formName != "" {
			reply["buttons_form"] = formName
			reply["buttons_pages"] = pages
			reply["message_ids"] = ids
		}
		b.reply(cc, id, reply)
		return
	}
	edit := b.cli.BuildEdit(chat, types.MessageID(mid),
		&waE2E.Message{Conversation: proto.String(text)})
	if _, err := b.sendMessage(ctx, chat, edit); err != nil {
		b.fail(cc, id, err)
		return
	}
	b.memMu.Lock()
	target.text = text
	b.memMu.Unlock()
	b.reply(cc, id, map[string]any{"ok": true, "message_id": mid})
}

// specialFormRefusal names why a requested send form cannot
// ride this media type, or "" when it can (parity bundle #10).
// The check runs before any upload: a form the media cannot
// carry is refused by name, never silently sent plain.
func specialFormRefusal(viewOnce, ptv bool,
	mediaType whatsmeow.MediaType) string {
	if viewOnce && mediaType != whatsmeow.MediaImage &&
		mediaType != whatsmeow.MediaVideo {
		return "view-once applies to photos and videos only"
	}
	if ptv && mediaType != whatsmeow.MediaVideo {
		return "a video note (ptv) needs a video file"
	}
	return ""
}

// stickerRefusal is the sticker kind's honest gate, called
// BEFORE any upload (the specialFormRefusal pattern): a .webm
// can never be a WhatsApp sticker — WhatsApp stickers are
// WebP, static or animated — so a .webm sent as kind sticker
// is refused in words instead of silently landing as a
// document wearing a content-hash name (the 2026-11-26
// /sticker-on-WhatsApp incident). A sticker cannot carry
// view-once either: applyViewOnce only touches Image/Video,
// so without this the flag would silently drop.
func stickerRefusal(kind, ext string, viewOnce bool) string {
	if kind != "sticker" {
		return ""
	}
	if ext == ".webm" {
		return "a .webm sticker cannot be sent on WhatsApp — " +
			"WhatsApp stickers are WebP; the maker must " +
			"produce an animated WebP"
	}
	if viewOnce {
		return "a sticker cannot be sent view-once"
	}
	return ""
}

// soundStickerRefusal is the sound form's honest gate, called
// BEFORE any upload alongside stickerRefusal: sound audio only
// rides on a sticker (the bridge nests it on StickerMessage
// field 26), the sticker must be WebP, the audio must be OGG
// Opus, and a sound sticker cannot be view-once.  No audio
// means no sound send — the gate is silent, and the silent
// sticker path is untouched.
func soundStickerRefusal(kind, ext, audioPath string,
	viewOnce bool) string {
	if audioPath == "" {
		return ""
	}
	if kind != "sticker" {
		if kind == "" {
			kind = "unknown"
		}
		return "sound audio only rides on a sticker — this is " +
			"a " + kind + " attachment"
	}
	if ext != ".webp" {
		return "a sound sticker needs a WebP sticker to ride on"
	}
	if strings.ToLower(filepath.Ext(audioPath)) != ".ogg" {
		return "sound audio must be OGG Opus (.ogg) — the " +
			"maker transcodes it"
	}
	if viewOnce {
		return "a sound sticker cannot be sent view-once"
	}
	return ""
}

// stickerHasSound reports whether an inbound sticker carries
// audio on StickerMessage field 26 — a sound sticker, not a
// silent one.
func stickerHasSound(msg *waE2E.Message) bool {
	st := msg.GetStickerMessage()
	return st != nil && st.GetAudioMessage() != nil
}

// withSound adds the sound flag to an inbound media row when
// the message is a sound sticker; silent media rows are
// byte-identical to before.
func withSound(row map[string]any, msg *waE2E.Message) map[string]any {
	if stickerHasSound(msg) {
		row["sound"] = true
	}
	return row
}

// webpIsAnimated sniffs a WebP's bytes by walking its RIFF
// chunks: a VP8X chunk with the animation flag (bit 0x02) or
// an ANIM chunk means animated. Malformed input reads false
// (the upload fails on it anyway); the sniff never panics.
func webpIsAnimated(data []byte) bool {
	if len(data) < 12 || string(data[0:4]) != "RIFF" ||
		string(data[8:12]) != "WEBP" {
		return false
	}
	off := 12
	for off+8 <= len(data) {
		id := string(data[off : off+4])
		size := int(data[off+4]) | int(data[off+5])<<8 |
			int(data[off+6])<<16 | int(data[off+7])<<24
		if id == "ANIM" {
			return true
		}
		if id == "VP8X" && off+8+1 <= len(data) &&
			data[off+8]&0x02 != 0 {
			return true
		}
		// Chunks are word-aligned: an odd-sized chunk carries
		// one pad byte.
		off += 8 + size
		if size%2 != 0 {
			off++
		}
	}
	return false
}

// applyViewOnce sets the view-once flag on the media message
// itself (bundle #10) — the flag form this bridge's
// unwrapInbound recognizes on arrival, and the form current
// clients send.
func applyViewOnce(msg *waE2E.Message) {
	if msg.ImageMessage != nil {
		msg.ImageMessage.ViewOnce = proto.Bool(true)
	}
	if msg.VideoMessage != nil {
		msg.VideoMessage.ViewOnce = proto.Bool(true)
	}
}

// asVideoNote re-forms a built video message as a ROUND video
// note (bundle #10): the VideoMessage rides as the message's
// PtvMessage. No client renders a caption on a video note, so
// the caption is lifted out of the proto — the caller sends it
// as a follow-up text message (degraded, never dropped).
func asVideoNote(msg *waE2E.Message) *waE2E.Message {
	msg.VideoMessage.Caption = nil
	return &waE2E.Message{PtvMessage: msg.VideoMessage}
}

var extMIME = map[string]string{
	".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
	".webp": "image/webp", ".gif": "image/gif", ".mp4": "video/mp4",
	".mov": "video/quicktime", ".mp3": "audio/mpeg", ".ogg": "audio/ogg",
	".oga": "audio/ogg", ".wav": "audio/wav", ".m4a": "audio/mp4",
	".pdf": "application/pdf",
}

// uploadSoundAudio uploads the OGG Opus audio that rides a sound
// sticker and shapes it as the nested AudioMessage for
// StickerMessage field 26. The mimetype is the Opus form the
// client expects; seconds rides only when the caller knows it
// (0 = omitted, the client measures it). The newsletter upload
// branch mirrors the sticker upload's own.
func (b *bridge) uploadSoundAudio(ctx context.Context, chat types.JID,
	audioPath string, audioSeconds float64) (*waE2E.AudioMessage, error) {
	audioData, err := os.ReadFile(audioPath)
	if err != nil {
		return nil, errors.New("sound audio file not found: " +
			audioPath)
	}
	var up whatsmeow.UploadResponse
	if chat.Server == types.NewsletterServer {
		up, err = b.cli.UploadNewsletter(ctx, audioData,
			whatsmeow.MediaAudio)
	} else {
		up, err = b.cli.Upload(ctx, audioData, whatsmeow.MediaAudio)
	}
	if err != nil {
		return nil, err
	}
	audio := &waE2E.AudioMessage{
		URL: proto.String(up.URL), DirectPath: proto.String(up.DirectPath),
		MediaKey:   up.MediaKey,
		Mimetype:   proto.String("audio/ogg; codecs=opus"),
		FileSHA256: up.FileSHA256, FileEncSHA256: up.FileEncSHA256,
		FileLength: proto.Uint64(up.FileLength),
	}
	if audioSeconds > 0 {
		audio.Seconds = proto.Uint32(uint32(audioSeconds))
	}
	return audio, nil
}

func (b *bridge) cmdSendMedia(ctx context.Context, cc *clientConn, id string, req request) {
	chat, err := parseJID(req.str("chat"))
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	p := req.str("path")
	data, err := os.ReadFile(p)
	if err != nil {
		b.reply(cc, id, map[string]any{"ok": false, "error": "media file not found: " + p})
		return
	}
	ext := strings.ToLower(filepath.Ext(p))
	mime := extMIME[ext]
	caption := req.str("caption")
	ptt := req.boolean("ptt")
	// The kind the caller sent the media AS (§21): the Python
	// adapter passes media_kind on every send_media, and a
	// sticker must reach the bridge as what it is — the
	// extension alone cannot tell a sticker WebP from a photo
	// WebP, and a .webm sticker is not a WhatsApp sticker at
	// all. Honored below: a .webp with kind sticker becomes a
	// StickerMessage, a .webm with kind sticker is refused
	// before any upload.
	mediaKind := req.str("media_kind")
	// Sound-sticker audio (the OGG Opus file that rides a
	// sticker, nested on StickerMessage field 26): the
	// adapter passes it alongside media_kind "sticker".
	// Empty on every silent send.
	audioPath := req.str("audio_path")
	audioSeconds, _ := req.flt("audio_seconds")
	// Special forms (parity bundle #10): view_once wraps a
	// photo/video so the recipient gets one look (the flag form
	// on the media message — the same shape this bridge's
	// unwrapInbound recognizes on arrival); ptv sends a video
	// as a ROUND video note (the protocol's PtvMessage form).
	// Both are validated against the media type BEFORE any
	// upload: a form the media cannot carry is an honest
	// refusal, never a silent plain send.
	viewOnce := req.boolean("view_once")
	ptv := req.boolean("ptv")

	var mediaType whatsmeow.MediaType
	switch {
	case ext == ".jpg" || ext == ".jpeg" || ext == ".png" || ext == ".webp":
		mediaType = whatsmeow.MediaImage
	case ext == ".mp4" || ext == ".mov" || ext == ".gif":
		mediaType = whatsmeow.MediaVideo
	case ext == ".mp3" || ext == ".ogg" || ext == ".oga" || ext == ".wav" || ext == ".m4a":
		mediaType = whatsmeow.MediaAudio
	default:
		mediaType = whatsmeow.MediaDocument
	}
	if refusal := specialFormRefusal(viewOnce, ptv, mediaType); refusal != "" {
		b.reply(cc, id, map[string]any{"ok": false, "error": refusal})
		return
	}
	if refusal := stickerRefusal(mediaKind, ext, viewOnce); refusal != "" {
		b.reply(cc, id, map[string]any{"ok": false, "error": refusal})
		return
	}
	if refusal := soundStickerRefusal(mediaKind, ext, audioPath,
		viewOnce); refusal != "" {
		b.reply(cc, id, map[string]any{"ok": false, "error": refusal})
		return
	}
	var up whatsmeow.UploadResponse
	if chat.Server == types.NewsletterServer {
		up, err = b.cli.UploadNewsletter(ctx, data, mediaType)
	} else {
		up, err = b.cli.Upload(ctx, data, mediaType)
	}
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	var msg *waE2E.Message
	switch mediaType {
	case whatsmeow.MediaImage:
		if mediaKind == "sticker" && ext == ".webp" {
			// A sticker WebP rides as the protocol's
			// StickerMessage, not a photo: the upload
			// already used MediaImage (whatsmeow maps
			// StickerMessage to it), and the mimetype is
			// image/webp. IsAnimated comes from the bytes,
			// so an animated WebP animates on the client
			// instead of freezing on its first frame.
			// (Width/Height are omitted, the bridge's own
			// ImageMessage convention.)
			msg = &waE2E.Message{StickerMessage: &waE2E.StickerMessage{
				URL: proto.String(up.URL), DirectPath: proto.String(up.DirectPath),
				MediaKey: up.MediaKey, Mimetype: proto.String("image/webp"),
				FileSHA256: up.FileSHA256, FileEncSHA256: up.FileEncSHA256,
				FileLength: proto.Uint64(up.FileLength),
				IsAnimated: proto.Bool(webpIsAnimated(data)),
			}}
			if audioPath != "" {
				// A sound sticker: the audio is a SECOND
				// media upload, nested on StickerMessage
				// field 26 (the transport pinned from
				// @aunucore/baileys 2.7.0) — the audio bytes
				// do NOT travel inside the WebP; the hash in
				// the WebP EXIF is only the client-side
				// pairing link. The sticker upload above
				// already landed; a failed audio upload is
				// an honest refusal, never a silent sticker.
				audioMsg, err := b.uploadSoundAudio(ctx, chat,
					audioPath, audioSeconds)
				if err != nil {
					b.reply(cc, id, map[string]any{
						"ok": false, "error": err.Error()})
					return
				}
				msg.StickerMessage.Audio =
					&waE2E.StickerMessage_AudioMessage{
						AudioMessage: audioMsg}
			}
		} else {
			msg = &waE2E.Message{ImageMessage: &waE2E.ImageMessage{
				URL: proto.String(up.URL), DirectPath: proto.String(up.DirectPath),
				MediaKey: up.MediaKey, Mimetype: proto.String(mime),
				Caption:    proto.String(caption),
				FileSHA256: up.FileSHA256, FileEncSHA256: up.FileEncSHA256,
				FileLength: proto.Uint64(up.FileLength),
			}}
		}
	case whatsmeow.MediaVideo:
		msg = &waE2E.Message{VideoMessage: &waE2E.VideoMessage{
			URL: proto.String(up.URL), DirectPath: proto.String(up.DirectPath),
			MediaKey: up.MediaKey, Mimetype: proto.String(mime),
			Caption:    proto.String(caption),
			FileSHA256: up.FileSHA256, FileEncSHA256: up.FileEncSHA256,
			FileLength: proto.Uint64(up.FileLength),
		}}
	case whatsmeow.MediaAudio:
		if mime == "" {
			mime = "audio/ogg"
		}
		msg = &waE2E.Message{AudioMessage: &waE2E.AudioMessage{
			URL: proto.String(up.URL), DirectPath: proto.String(up.DirectPath),
			MediaKey: up.MediaKey, Mimetype: proto.String(mime),
			FileSHA256: up.FileSHA256, FileEncSHA256: up.FileEncSHA256,
			FileLength: proto.Uint64(up.FileLength),
			PTT:        proto.Bool(ptt),
		}}
	default:
		if mime == "" {
			mime = "application/octet-stream"
		}
		msg = &waE2E.Message{DocumentMessage: &waE2E.DocumentMessage{
			URL: proto.String(up.URL), DirectPath: proto.String(up.DirectPath),
			MediaKey: up.MediaKey, Mimetype: proto.String(mime),
			FileName:   proto.String(filepath.Base(p)),
			Caption:    proto.String(caption),
			FileSHA256: up.FileSHA256, FileEncSHA256: up.FileEncSHA256,
			FileLength: proto.Uint64(up.FileLength),
		}}
	}
	if viewOnce {
		applyViewOnce(msg)
	}
	// Buttons (buttons completion, 2026-11-08): an image / video /
	// document heads an InteractiveMessage whose Header carries
	// the uploaded media — the photo itself gets page one of
	// the buttons, in the same NativeFlow form as text sends,
	// further pages following as interactive messages (or
	// overflow caption lines when buttons_overflow == "text").
	// Audio has no interactive header form, so its actions ride
	// as a follow-up text message and the form reports "text"
	// — degraded, never dropped. A refused interactive send
	// likewise falls back to the plain media with every action
	// as a caption line, buttons_form "text". When the caller
	// asks for the LIST form (buttons_style == "list") the
	// media likewise goes out bare and the keyboard follows as
	// paginated ListMessages (≤10 rows each), buttons_form
	// "list" — a ListMessage cannot head media, so the
	// interactive header is never built for that send. The
	// TEXT form (buttons_style == "text") likewise never heads
	// media: the whole keyboard follows as copyable lines.
	flat := parseButtons(req)
	listForm := mediaTakesListForm(req.str("buttons_style"), flat)
	textForm := mediaTakesTextForm(req.str("buttons_style"), flat)
	rememberMedia := func(sent *waE2E.Message, mid types.MessageID) {
		// Cache the payload like cmdSend does — the owner's own
		// media sends are forwardable material (cmdForward).
		if b.cli.Store != nil && b.cli.Store.ID != nil {
			b.cacheMessage(string(mid), sent,
				b.cli.Store.ID.ToNonAD())
		}
	}
	// sendFollow dispatches a keyboard follow-up page and
	// caches it like the media itself.
	sendFollow := func(sent *waE2E.Message) (types.MessageID, error) {
		resp, err := b.sendMessage(ctx, chat, sent)
		if err != nil {
			return "", err
		}
		rememberMedia(sent, resp.ID)
		return resp.ID, nil
	}
	// A view-once or video-note send never takes the interactive
	// header path (bundle #10): the wrap would replace the very
	// form the caller asked for. Its buttons degrade to the
	// follow-up text lines below, like audio's. A list- or
	// text-form request never takes it either: the keyboard
	// rides the follow-up instead (see below).
	if len(flat) > 0 && mediaType != whatsmeow.MediaAudio &&
		!viewOnce && !ptv && !listForm && !textForm {
		var header *waE2E.InteractiveMessage_Header
		switch m := msg; {
		case m.ImageMessage != nil:
			header = &waE2E.InteractiveMessage_Header{
				HasMediaAttachment: proto.Bool(true),
				Media: &waE2E.InteractiveMessage_Header_ImageMessage{
					ImageMessage: m.ImageMessage}}
		case m.VideoMessage != nil:
			header = &waE2E.InteractiveMessage_Header{
				HasMediaAttachment: proto.Bool(true),
				Media: &waE2E.InteractiveMessage_Header_VideoMessage{
					VideoMessage: m.VideoMessage}}
		case m.DocumentMessage != nil:
			header = &waE2E.InteractiveMessage_Header{
				HasMediaAttachment: proto.Bool(true),
				Media: &waE2E.InteractiveMessage_Header_DocumentMessage{
					DocumentMessage: m.DocumentMessage}}
		}
		if header != nil {
			pageSize := buttonPageSize("native", req)
			overflow := buttonOverflow(req)
			var chunks [][]waButton
			if overflow != "text" {
				chunks = chunkButtons(flat, pageSize)
			}
			pages := len(chunks)
			if pages == 0 {
				pages = 1
			}
			var wrapped *waE2E.Message
			if overflow == "text" {
				native, body := splitNativeSize(
					flat, caption, pageSize)
				wrapped = interactiveMessage(
					body, native, nil, header)
			} else {
				wrapped = interactiveMessage(
					caption, chunks[0], nil, header)
			}
			if resp, err := b.sendMessage(ctx, chat, wrapped); err == nil {
				rememberMedia(wrapped, resp.ID)
				ids := []string{string(resp.ID)}
				// Continuation pages follow the media; a
				// failed page degrades its remainder to
				// text lines (the media already landed).
				for i := 1; i < len(chunks); i++ {
					page := interactiveMessage(
						continuedBody(i+1, pages),
						chunks[i], nil, nil)
					mid, ferr := sendFollow(page)
					if ferr != nil {
						rest := flat[i*pageSize:]
						if tmid, terr := sendFollow(
							b.textMessage(
								buttonLines(rest),
								nil)); terr == nil {
							ids = append(ids,
								string(tmid))
						}
						break
					}
					ids = append(ids, string(mid))
				}
				b.reply(cc, id, buttonsReply(
					ids, "interactive", pages))
				return
			}
			// Refused: plain media, actions as caption lines.
			full := caption
			if full != "" {
				full += "\n"
			}
			full += buttonLines(flat)
			switch m := msg; {
			case m.ImageMessage != nil:
				m.ImageMessage.Caption = proto.String(full)
			case m.VideoMessage != nil:
				m.VideoMessage.Caption = proto.String(full)
			case m.DocumentMessage != nil:
				m.DocumentMessage.Caption = proto.String(full)
			}
			resp, err := b.sendMessage(ctx, chat, msg)
			if err != nil {
				b.fail(cc, id, err)
				return
			}
			rememberMedia(msg, resp.ID)
			b.reply(cc, id, buttonsReply(
				[]string{string(resp.ID)}, "text", 1))
			return
		}
	}
	out := msg
	if ptv {
		out = asVideoNote(msg)
	}
	resp, err := b.sendMessage(ctx, chat, out)
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	rememberMedia(out, resp.ID)
	if listForm {
		// The media is out bare; the keyboard follows as
		// paginated ListMessages (≤10 rows each, the caption
		// as page one's description, "continued i/n" after),
		// and the reply names the list form — the interactive
		// header was never built for this send. The media
		// already landed, so a failed first list page degrades
		// the keyboard to text lines instead of failing the
		// reply into a duplicate-media retry.
		pageIDs, pages, _, err := b.sendPaginatedButtons(
			sendFollow, caption, flat, "list",
			buttonOverflow(req), buttonPageSize("list", req),
			nil)
		if err != nil && len(pageIDs) == 0 {
			ids := []string{string(resp.ID)}
			if mid, ferr := sendFollow(b.textMessage(
				buttonLines(flat), nil)); ferr == nil {
				ids = append(ids, string(mid))
			}
			b.reply(cc, id, buttonsReply(ids, "text", 1))
			return
		}
		ids := append([]string{string(resp.ID)}, pageIDs...)
		b.reply(cc, id, buttonsReply(ids, "list", pages))
		return
	}
	follow := ""
	if ptv && caption != "" {
		follow = caption
	}
	if len(flat) > 0 {
		if follow != "" {
			follow += "\n"
		}
		follow += buttonLines(flat)
	}
	if follow != "" {
		// Audio (or a special form, or the text form): the
		// media is out; its caption/actions follow as text in
		// the same command.
		followResp, err := b.sendMessage(ctx, chat,
			b.textMessage(follow, nil))
		if err != nil {
			// B1 partial success: the media already landed.
			// Failing the whole command invites the caller's
			// retry to duplicate it — reply ok with the
			// degradation named instead.
			degraded := "caption/buttons follow-up failed " +
				"after media landed: " + scrubSecrets(err.Error()) +
				"; dropped " +
				strconv.Itoa(len([]rune(follow))) + " chars"
			if len(flat) > 0 {
				out := buttonsReply(
					[]string{string(resp.ID)}, "text", 1)
				out["degraded"] = degraded
				b.reply(cc, id, out)
				return
			}
			b.reply(cc, id, map[string]any{
				"ok": true, "message_id": string(resp.ID),
				"degraded": degraded})
			return
		}
		if len(flat) > 0 {
			b.reply(cc, id, buttonsReply(
				[]string{string(resp.ID),
					string(followResp.ID)}, "text", 1))
			return
		}
	}
	b.reply(cc, id, map[string]any{"ok": true, "message_id": string(resp.ID)})
}

func (b *bridge) cmdTyping(ctx context.Context, cc *clientConn, id string, req request) {
	chat, err := parseJID(req.str("chat"))
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	secs := req.num("seconds", 3)
	if secs < 1 {
		secs = 1
	}
	if secs > 30 {
		secs = 30
	}
	media := types.ChatPresenceMediaText
	if req.str("presence") == "recording" {
		media = types.ChatPresenceMediaAudio
	}
	if err := b.cli.SendChatPresence(ctx, chat, types.ChatPresenceComposing, media); err != nil {
		b.fail(cc, id, err)
		return
	}
	go func() {
		time.Sleep(time.Duration(secs) * time.Second)
		pctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		_ = b.cli.SendChatPresence(pctx, chat, types.ChatPresencePaused, media)
	}()
	b.reply(cc, id, map[string]any{"ok": true})
}

// rememberedEntry is the wire shape of one remembered
// message — the row `history` and `search` both answer with.
func rememberedEntry(m *remembered) map[string]any {
	media := m.media
	if media == nil {
		media = []map[string]any{}
	}
	ts := m.tsMs
	if ts == 0 {
		ts = time.Now().UnixMilli()
	}
	return map[string]any{
		"id":       string(m.id),
		"incoming": m.incoming, "text": m.text, "sender": m.sender,
		"media": media, "reply_to": m.replyTo, "ts": ts,
	}
}

func (b *bridge) cmdHistory(cc *clientConn, id string, req request) {
	chat, err := parseJID(req.str("chat"))
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	limit := req.num("limit", 20)
	if limit < 1 {
		limit = 1
	}
	b.memMu.Lock()
	arr := append([]*remembered{}, b.recent[chat.String()]...)
	b.memMu.Unlock()
	if len(arr) > limit {
		arr = arr[len(arr)-limit:]
	}
	msgs := make([]map[string]any, 0, len(arr))
	for _, m := range arr {
		msgs = append(msgs, rememberedEntry(m))
	}
	b.reply(cc, id, map[string]any{"ok": true, "messages": msgs})
}

// searchRemembered filters one chat's remembered messages
// by a case-insensitive substring over the message text
// (parity bundle #11).  It returns the most recent `limit`
// matches in remembered (oldest-first) order plus the
// TOTAL number of matches found, so the caller can say
// "shown X of Y" instead of silently capping.  Pure, so
// search_test.go pins it without a client.
func searchRemembered(arr []*remembered, query string,
	limit int) ([]*remembered, int) {
	needle := strings.ToLower(strings.TrimSpace(query))
	if needle == "" || limit < 1 {
		return nil, 0
	}
	var matches []*remembered
	for _, m := range arr {
		if m == nil {
			continue
		}
		if strings.Contains(strings.ToLower(m.text), needle) {
			matches = append(matches, m)
		}
	}
	total := len(matches)
	if total > limit {
		matches = matches[total-limit:]
	}
	return matches, total
}

// cmdSearch is the in-chat half of the search-depth bundle:
// a filter over the bridge's OWN remembered messages for
// the chat.  WhatsApp exposes no server-side search to a
// linked device (whatsmeow has no search verb), so the
// remembered history — the same store `history` serves —
// is the honest reach, and the adapter's coverage line
// says so.  The query matches message TEXT (captions
// included: they ride the same field); a query with no
// words refuses in words, mirroring the Python shape rule.
func (b *bridge) cmdSearch(cc *clientConn, id string, req request) {
	chat, err := parseJID(req.str("chat"))
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	if strings.TrimSpace(req.str("query")) == "" {
		b.reply(cc, id, map[string]any{
			"ok":    false,
			"error": "a search needs the words to look for"})
		return
	}
	limit := req.num("limit", 20)
	if limit < 1 {
		limit = 1
	}
	if limit > maxKeepPerChat {
		limit = maxKeepPerChat
	}
	b.memMu.Lock()
	arr := append([]*remembered{}, b.recent[chat.String()]...)
	b.memMu.Unlock()
	matches, total := searchRemembered(arr, req.str("query"),
		limit)
	msgs := make([]map[string]any, 0, len(matches))
	for _, m := range matches {
		msgs = append(msgs, rememberedEntry(m))
	}
	b.reply(cc, id, map[string]any{
		"ok": true, "messages": msgs, "total": total})
}

func (b *bridge) cmdRead(ctx context.Context, cc *clientConn, id string, req request) {
	chat, err := parseJID(req.str("chat"))
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	b.memMu.Lock()
	arr := append([]*remembered{}, b.recent[chat.String()]...)
	b.memMu.Unlock()
	for i := len(arr) - 1; i >= 0; i-- {
		if arr[i].incoming && arr[i].id != "" {
			// best-effort, like the old bridge: the ack is what
			// the adapter checks
			_ = b.cli.MarkRead(ctx, []types.MessageID{arr[i].id},
				time.UnixMilli(arr[i].tsMs), arr[i].chatJID, arr[i].senderJID)
			break
		}
	}
	b.reply(cc, id, map[string]any{"ok": true})
}

// cmdRedownload re-runs the arrival download for one cached
// message id. The Python side calls it once, within minutes of
// the arrival, when a view-once arrival's download failed — the
// message proto is already retained in msgCache (cacheMessage,
// 2000-entry cap), so no new download primitive is involved:
// the same cli.Download + dedup + tmp+rename as the arrival
// path. It can only succeed while the CDN copy lives — a
// consumed view-once fails here exactly as it would have at
// arrival, and the failure comes back named, never faked.
// It never marks anything read: a redownload is a fetch, not a
// view, and must not consume the media server-side.
func (b *bridge) cmdRedownload(ctx context.Context, cc *clientConn, id string, req request) {
	mid := strings.TrimSpace(req.str("message_id"))
	if mid == "" {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "redownload: message_id required"})
		return
	}
	b.memMu.Lock()
	cached := b.msgCache[mid]
	b.memMu.Unlock()
	if cached == nil || cached.msg == nil {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "message not in cache: " + mid})
		return
	}
	row := b.downloadMediaOf(ctx, cached.msg, mid)
	if row == nil {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "message carries no downloadable media"})
		return
	}
	b.reply(cc, id, map[string]any{"ok": true, "media": row})
}

// cmdPresence asserts the account's global presence (§15
// always-online): whatsmeow SendPresence with available /
// unavailable. One-shot — the Python side re-sends on its
// housekeeping beat while the owner wants the account online.
func (b *bridge) cmdPresence(ctx context.Context, cc *clientConn, id string, req request) {
	state := types.PresenceAvailable
	want := "available"
	if req.str("state") == "unavailable" {
		state = types.PresenceUnavailable
		want = "unavailable"
	}
	if err := b.cli.SendPresence(ctx, state); err != nil {
		b.fail(cc, id, err)
		return
	}
	// Remember the want: onConnected re-asserts it after every
	// reconnect, so a socket flap never silently drops the
	// account's presence until some later beat notices.
	b.presenceMu.Lock()
	b.presenceWant = want
	b.presenceMu.Unlock()
	b.reply(cc, id, map[string]any{"ok": true})
}

// cmdStatusSend posts a status AS the account owner (§15
// status posting — the send half of the status family): a text
// status (an ExtendedTextMessage with a background, the shape
// the phone itself sends) or an image/video status with a
// caption, addressed to status@broadcast. whatsmeow resolves
// the audience itself — SendMessage to StatusBroadcastJID fans
// out to the account's server-side status recipients — so no
// recipient list rides the wire and nobody outside his status
// privacy list can be reached. Refusals (not logged in, a dead
// file, an upload failure) come back verbatim, never a fake
// post.
func (b *bridge) cmdStatusSend(ctx context.Context, cc *clientConn, id string, req request) {
	text := strings.TrimSpace(req.str("text"))
	path := strings.TrimSpace(req.str("path"))
	caption := req.str("caption")
	if text == "" && path == "" {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "status_send needs text or a media path"})
		return
	}
	// A per-post audience list cannot be honored on this
	// engine: whatsmeow resolves status recipients from the
	// ACCOUNT's status privacy list when it encrypts the
	// broadcast, and offers no per-post list.  Refuse rather
	// than post to a wider audience than was asked — the
	// working route is status_audience_set, which changes
	// the account list itself.
	if audience := req.strList("audience"); len(audience) > 0 {
		b.reply(cc, id, map[string]any{"ok": false, "error": "a per-post status audience can't be set on this " +
			"engine — whatsmeow posts to your account's " +
			"status privacy audience; change it with " +
			"status_audience_set instead"})
		return
	}
	var msg *waE2E.Message
	if path != "" {
		data, err := os.ReadFile(path)
		if err != nil {
			b.reply(cc, id, map[string]any{"ok": false,
				"error": "media file not found: " + path})
			return
		}
		ext := strings.ToLower(filepath.Ext(path))
		var mediaType whatsmeow.MediaType
		switch ext {
		case ".jpg", ".jpeg", ".png", ".webp":
			mediaType = whatsmeow.MediaImage
		case ".mp4", ".mov", ".gif":
			mediaType = whatsmeow.MediaVideo
		default:
			b.reply(cc, id, map[string]any{"ok": false,
				"error": "status media must be an image or a " +
					"video: " + path})
			return
		}
		up, err := b.cli.Upload(ctx, data, mediaType)
		if err != nil {
			b.fail(cc, id, err)
			return
		}
		mime := extMIME[ext]
		if caption == "" {
			caption = text
		}
		if mediaType == whatsmeow.MediaImage {
			msg = &waE2E.Message{ImageMessage: &waE2E.ImageMessage{
				URL:        proto.String(up.URL),
				DirectPath: proto.String(up.DirectPath),
				MediaKey:   up.MediaKey, Mimetype: proto.String(mime),
				Caption:       proto.String(caption),
				FileSHA256:    up.FileSHA256,
				FileEncSHA256: up.FileEncSHA256,
				FileLength:    proto.Uint64(up.FileLength),
			}}
		} else {
			msg = &waE2E.Message{VideoMessage: &waE2E.VideoMessage{
				URL:        proto.String(up.URL),
				DirectPath: proto.String(up.DirectPath),
				MediaKey:   up.MediaKey, Mimetype: proto.String(mime),
				Caption:       proto.String(caption),
				FileSHA256:    up.FileSHA256,
				FileEncSHA256: up.FileEncSHA256,
				FileLength:    proto.Uint64(up.FileLength),
			}}
		}
	} else {
		msg = &waE2E.Message{ExtendedTextMessage: &waE2E.ExtendedTextMessage{
			Text:           proto.String(text),
			BackgroundArgb: proto.Uint32(0xFF000000),
		}}
	}
	// Status mentions (/statusmention): JIDs the status
	// notifies ride contextInfo.mentionedJid, the same
	// shape a group mention takes.
	if raw, ok := req["mentions"].([]any); ok && len(raw) > 0 {
		var mentionJIDs []string
		for _, m := range raw {
			if s, ok := m.(string); ok && strings.TrimSpace(s) != "" {
				mentionJIDs = append(mentionJIDs, s)
			}
		}
		if len(mentionJIDs) > 0 {
			ci := &waE2E.ContextInfo{MentionedJID: mentionJIDs}
			switch {
			case msg.ExtendedTextMessage != nil:
				msg.ExtendedTextMessage.ContextInfo = ci
			case msg.ImageMessage != nil:
				msg.ImageMessage.ContextInfo = ci
			case msg.VideoMessage != nil:
				msg.VideoMessage.ContextInfo = ci
			}
		}
	}
	resp, err := b.sendMessage(ctx, types.StatusBroadcastJID,
		msg)
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	b.noteStatusSent(string(resp.ID))
	b.reply(cc, id, map[string]any{"ok": true,
		"message_id": string(resp.ID)})
}

// cmdGroupStatusSend posts a GROUP status (groupStatusMessageV2
// — the purple-ring status a group shows; the follow-up the
// status-view ship left out): the V2 envelope around the inner
// content, as a FutureProofMessage{ message } (WAProto field
// 103 — the same wrapper viewOnceMessageV2 uses), sent to the
// group JID. The audience IS the group: SendMessage to a group
// encrypts with the group's sender key to every member, so no
// per-person list rides the wire.
//
// TEXT ONLY on this engine, and that limit is load-bearing:
// whatsmeow's stanza typing (getTypeFromMessage /
// getMediaTypeFromMessage) does NOT descend into
// GroupStatusMessageV2, so a media group status here would go
// out as a text-typed stanza with no mediatype — a pairing no
// real client sends, silently dropped by the server. It is
// refused honestly instead, naming the Baileys surface as the
// working route. A text status types as text, which IS the
// shape a text group status goes out as.
func (b *bridge) cmdGroupStatusSend(ctx context.Context, cc *clientConn, id string, req request) {
	groupJid := strings.TrimSpace(req.str("group"))
	if groupJid == "" || !strings.HasSuffix(groupJid, "@g.us") {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "group_status_send needs a group JID (@g.us)"})
		return
	}
	text := strings.TrimSpace(req.str("text"))
	path := strings.TrimSpace(req.str("path"))
	if text == "" && path == "" {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "group_status_send needs text or a media path"})
		return
	}
	if path != "" {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "a media group status can't be sent on " +
				"this engine — whatsmeow types the stanza from " +
				"the message content and does not descend into " +
				"the group-status envelope, so an image/video " +
				"group status would go out mistyped and be " +
				"dropped; the Baileys surface posts media group " +
				"statuses only once it is upgraded to a version " +
				"carrying the group-status field — on the " +
				"pinned Baileys it refuses group statuses too"})
		return
	}
	to, err := types.ParseJID(groupJid)
	if err != nil {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "bad group JID: " + groupJid})
		return
	}
	msg := &waE2E.Message{GroupStatusMessageV2: &waE2E.FutureProofMessage{Message: &waE2E.Message{ExtendedTextMessage: &waE2E.ExtendedTextMessage{
		Text:           proto.String(text),
		BackgroundArgb: proto.Uint32(0xFF000000),
	}}}}
	resp, err := b.sendMessage(ctx, to, msg)
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	b.reply(cc, id, map[string]any{"ok": true,
		"message_id": string(resp.ID)})
}

// ── status depth: audience + viewers (parity #13) ─────────────────
// The census's two ABSENT rows for WhatsApp status: choosing
// the audience (the account's status privacy list) and seeing
// who viewed a status.  whatsmeow reads the list
// (GetStatusPrivacy) but exposes no setter, so the write goes
// out as a raw status-namespace IQ through the client's
// dangerous internals — the same wire the phone speaks, in
// the exact node shape whatsmeow's own reader parses back —
// and every write is proven by reading the list back: the
// reply carries the READ-BACK values, never the requested
// ones.  Viewers are remembered from the read receipts on
// status@broadcast (see onReceipt): WhatsApp gives a linked
// device no server-side viewer list, so status_viewers
// answers from that memory and the adapter's coverage line
// says so.

// The verbs speak the shared audience vocabulary both
// bridges and the adapter agree on — contacts / except /
// only — and the wire words (contacts / blacklist /
// whitelist) are translated here, never leaked upward.
func statusPrivacyMode(t types.StatusPrivacyType) string {
	switch t {
	case types.StatusPrivacyTypeContacts:
		return "contacts"
	case types.StatusPrivacyTypeBlacklist:
		return "except"
	case types.StatusPrivacyTypeWhitelist:
		return "only"
	}
	return ""
}

func statusPrivacyType(mode string) (types.StatusPrivacyType,
	bool) {
	switch mode {
	case "contacts":
		return types.StatusPrivacyTypeContacts, true
	case "except":
		return types.StatusPrivacyTypeBlacklist, true
	case "only":
		return types.StatusPrivacyTypeWhitelist, true
	}
	return "", false
}

// statusAudienceShapeError: the one shape rule for a set —
// contacts takes no list (it is everyone); except and only
// name the people the list applies to.  The Python adapter
// enforces the same rule with the same words.
func statusAudienceShapeError(mode string,
	jids []types.JID) string {
	if _, ok := statusPrivacyType(mode); !ok {
		return "a status audience mode is contacts, " +
			"except or only"
	}
	if mode == "contacts" && len(jids) > 0 {
		return "the contacts audience takes no list — " +
			"it is everyone"
	}
	if mode != "contacts" && len(jids) == 0 {
		return "an " + mode + " audience needs at least " +
			"one person"
	}
	return ""
}

// statusPrivacyListNode builds the wire node for one
// audience list, in the shape GetStatusPrivacy parses: a
// list node typed by mode and marked default, its people
// as user children carrying jid attributes.
func statusPrivacyListNode(mode string,
	jids []types.JID) waBinary.Node {
	protoType, _ := statusPrivacyType(mode)
	users := make([]waBinary.Node, 0, len(jids))
	for _, jid := range jids {
		users = append(users, waBinary.Node{
			Tag:   "user",
			Attrs: waBinary.Attrs{"jid": jid},
		})
	}
	return waBinary.Node{
		Tag: "list",
		Attrs: waBinary.Attrs{
			"type":    string(protoType),
			"default": "true",
		},
		Content: users,
	}
}

// statusAudienceVerdict normalizes a GetStatusPrivacy read
// into the verb reply: the account's active (default) list
// in the shared vocabulary.  list_known is false when the
// read carried no list at all — the mode then reads as the
// protocol default (contacts) and the caller is told the
// list itself is unknown rather than guessed.
func statusAudienceVerdict(
	lists []types.StatusPrivacy) map[string]any {
	for _, entry := range lists {
		if entry.IsDefault {
			return statusAudienceEntry(entry)
		}
	}
	if len(lists) > 0 {
		return statusAudienceEntry(lists[0])
	}
	return map[string]any{"ok": true, "mode": "contacts",
		"list": []string{}, "list_known": false}
}

func statusAudienceEntry(
	entry types.StatusPrivacy) map[string]any {
	jids := make([]string, 0, len(entry.List))
	for _, jid := range entry.List {
		jids = append(jids, jid.ToNonAD().String())
	}
	return map[string]any{"ok": true,
		"mode":       statusPrivacyMode(entry.Type),
		"list":       jids,
		"list_known": true}
}

// statusAudienceClient is the slice of the WhatsApp client
// the audience verbs need — whatsmeow's reader plus the
// bridge's own IQ writer — faked in tests like the
// status-view client above.
type statusAudienceClient interface {
	GetStatusPrivacy(ctx context.Context) (
		[]types.StatusPrivacy, error)
	SetStatusPrivacyList(ctx context.Context,
		list waBinary.Node) error
}

// statusPrivacyWire adapts the real whatsmeow client to the
// audience verbs: the read is whatsmeow's own; the write is
// the raw status-namespace IQ it has no public API for.
// sendIQ already fails on an error-type reply, so a nil
// error here means the server accepted the write.
type statusPrivacyWire struct {
	cli *whatsmeow.Client
}

func (w statusPrivacyWire) GetStatusPrivacy(
	ctx context.Context) ([]types.StatusPrivacy, error) {
	return w.cli.GetStatusPrivacy(ctx)
}

func (w statusPrivacyWire) SetStatusPrivacyList(
	ctx context.Context, list waBinary.Node) error {
	_, err := w.cli.DangerousInternals().SendIQ(ctx,
		whatsmeow.DangerousInfoQuery{
			Namespace: "status",
			Type:      whatsmeow.DangerousInfoQueryType("set"),
			To:        types.ServerJID,
			Content: []waBinary.Node{{
				Tag:     "privacy",
				Content: []waBinary.Node{list},
			}},
		})
	return err
}

// readStatusAudience / writeStatusAudience are the verbs'
// logic over the client seam, so tests drive them with a
// fake exactly like markStatusViewed's client.
func readStatusAudience(ctx context.Context,
	cli statusAudienceClient) map[string]any {
	lists, err := cli.GetStatusPrivacy(ctx)
	if err != nil {
		return map[string]any{"ok": false,
			"error": err.Error()}
	}
	verdict := statusAudienceVerdict(lists)
	if verdict["mode"] == "" {
		return map[string]any{"ok": false, "error": "the account's status audience came back in " +
			"a form this bridge doesn't know"}
	}
	return verdict
}

func writeStatusAudience(ctx context.Context,
	cli statusAudienceClient, mode string,
	jids []types.JID) map[string]any {
	if shapeErr := statusAudienceShapeError(mode,
		jids); shapeErr != "" {
		return map[string]any{"ok": false,
			"error": shapeErr}
	}
	node := statusPrivacyListNode(mode, jids)
	if err := cli.SetStatusPrivacyList(ctx, node); err != nil {
		return map[string]any{"ok": false,
			"error": err.Error()}
	}
	// Prove the write by reading the list back; the reply
	// carries the server's values, not the requested ones.
	verdict := readStatusAudience(ctx, cli)
	if verdict["ok"] == true {
		verdict["written"] = true
	}
	return verdict
}

func (b *bridge) cmdStatusAudience(ctx context.Context,
	cc *clientConn, id string, req request) {
	if b.cli == nil {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "whatsapp bridge not connected"})
		return
	}
	b.reply(cc, id, readStatusAudience(ctx,
		statusPrivacyWire{cli: b.cli}))
}

func (b *bridge) cmdStatusAudienceSet(ctx context.Context,
	cc *clientConn, id string, req request) {
	if b.cli == nil {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "whatsapp bridge not connected"})
		return
	}
	mode := strings.TrimSpace(req.str("mode"))
	raw := req.strList("list")
	jids := make([]types.JID, 0, len(raw))
	for _, s := range raw {
		jid, err := types.ParseJID(s)
		if err != nil ||
			jid.Server != types.DefaultUserServer {
			b.reply(cc, id, map[string]any{"ok": false,
				"error": "a status audience list holds " +
					"people, not " + s})
			return
		}
		jids = append(jids, jid.ToNonAD())
	}
	b.reply(cc, id, writeStatusAudience(ctx,
		statusPrivacyWire{cli: b.cli}, mode, jids))
}

// ── status viewers memory ─────────────────────────────────────────
// Bounded like the poll memory: the last 100 status posts
// this bridge sent, the first 100 posts it has seen views
// for, up to 1000 viewers remembered per post.

func (b *bridge) noteStatusSent(id string) {
	if id == "" {
		return
	}
	b.statusMu.Lock()
	defer b.statusMu.Unlock()
	if b.statusSent == nil {
		b.statusSent = make(map[string]bool)
	}
	if !b.statusSent[id] {
		b.statusSent[id] = true
		b.statusOrder = append(b.statusOrder, id)
	}
	for len(b.statusOrder) > 100 {
		delete(b.statusSent, b.statusOrder[0])
		b.statusOrder = b.statusOrder[1:]
	}
}

func (b *bridge) noteStatusView(id, viewer string,
	tsMs int64) {
	if id == "" || viewer == "" {
		return
	}
	b.statusMu.Lock()
	defer b.statusMu.Unlock()
	if b.statusViews == nil {
		b.statusViews = make(map[string]map[string]int64)
	}
	seen, ok := b.statusViews[id]
	if !ok {
		seen = make(map[string]int64)
		b.statusViews[id] = seen
		b.statusViewOrder = append(b.statusViewOrder, id)
	}
	if _, dup := seen[viewer]; !dup && len(seen) < 1000 {
		seen[viewer] = tsMs
	}
	for len(b.statusViewOrder) > 100 {
		oldest := b.statusViewOrder[0]
		b.statusViewOrder = b.statusViewOrder[1:]
		delete(b.statusViews, oldest)
	}
}

// statusViewers answers the verb from memory: the viewers
// seen for one post in first-seen order, and whether this
// bridge was the one that posted it.
func (b *bridge) statusViewers(id string) map[string]any {
	b.statusMu.Lock()
	defer b.statusMu.Unlock()
	rows := make([]map[string]any, 0)
	for viewer, ts := range b.statusViews[id] {
		rows = append(rows, map[string]any{
			"jid": viewer, "ts": ts})
	}
	sort.Slice(rows, func(i, j int) bool {
		return rows[i]["ts"].(int64) < rows[j]["ts"].(int64)
	})
	return map[string]any{"ok": true, "message_id": id,
		"viewers": rows, "count": len(rows),
		"posted_here": b.statusSent[id]}
}

func (b *bridge) cmdStatusViewers(cc *clientConn, id string,
	req request) {
	msgID := strings.TrimSpace(req.str("message_id"))
	if msgID == "" {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "status_viewers needs the status " +
				"post's id"})
		return
	}
	b.reply(cc, id, b.statusViewers(msgID))
}

// statusReceiptMode names what a read receipt under the
// account's privacy settings actually does when it leaves this
// client (status mining, 2026-11-07): whatsmeow's MarkRead
// silently rewrites type="read" to type="read-self" when the
// account's Read-receipts privacy is off (the pin's
// receipt.go), so the verb returns ok while the poster is
// never notified.  "read" = the poster is notified;
// "read-self" = receipts off, the view cannot register with
// the poster; "unknown" = the setting could not be read
// (GetPrivacySettings returns an empty struct when its fetch
// fails) — reported, never guessed.
func statusReceiptMode(settings types.PrivacySettings) string {
	switch settings.ReadReceipts {
	case types.PrivacySettingNone:
		return "read-self"
	case types.PrivacySettingAll:
		return "read"
	default:
		return "unknown"
	}
}

// statusViewClient is the slice of *whatsmeow.Client the
// status-view verb rides — an interface so the verb's call
// SHAPE is pinnable in tests.  (The truth pass's recording
// fake accepted any well-shaped call; the bridge layer itself
// is where the mined divergences lived.)
type statusViewClient interface {
	MarkRead(ctx context.Context, ids []types.MessageID,
		timestamp time.Time, chat, sender types.JID,
		receiptTypeExtra ...types.ReceiptType) error
	GetPrivacySettings(ctx context.Context) types.PrivacySettings
}

// posterJID resolves the poster for a status verb from the
// request (gapfix166): the adapter sends both addressing forms
// when the bridge reported the poster's other form ("from" +
// "from_alt"), and the receipt/reaction must be addressed with
// the alternate form — a status keyed under one form while the
// receipt carries the other is a silent no-op that still
// returns ok.  The alt wins when present; without it the
// primary form is used exactly as before.  A form that parses
// to an empty JID refuses: whatsmeow's ParseJID never errors,
// it returns empty for garbage ("@", "user@"), so emptiness
// is the refusal signal, not the error.
func (r request) posterJID() (types.JID, error) {
	var raw string
	if alt := strings.TrimSpace(r.str("from_alt")); alt != "" {
		raw = alt
	} else {
		raw = r.str("from")
	}
	jid, err := parseJID(raw)
	if err != nil {
		return types.JID{}, err
	}
	if jid.IsEmpty() {
		return types.JID{}, errEmptyJID
	}
	return jid, nil
}

var errEmptyJID = errors.New("empty jid")

var _ statusViewClient = (*whatsmeow.Client)(nil)

// markStatusViewed fires the read receipt for one status post
// and reports the receipt mode in force.  The receipt's
// timestamp is the READ time (now, like the phone) — plumbing
// the post's own timestamp into MarkRead made the receipt
// claim the owner viewed the post when it was posted.
func markStatusViewed(ctx context.Context, cli statusViewClient,
	sender types.JID, msgID types.MessageID) (string, error) {
	if err := cli.MarkRead(ctx, []types.MessageID{msgID},
		time.Now(), types.StatusBroadcastJID, sender); err != nil {
		return "", err
	}
	return statusReceiptMode(cli.GetPrivacySettings(ctx)), nil
}

// cmdStatusView marks one contact status as viewed by this
// account (§15 status viewing): a read receipt for the status
// post — MarkRead addressed to status@broadcast with the poster
// as sender, the same receipt the phone sends when the owner
// opens the status.  The reply carries receipt_mode: when the
// account's read receipts are off the receipt leaves as
// read-self and the poster is never notified, so an ok without
// the mode would be a silent no-op wearing a success's clothes.
// The request's ts (the post's timestamp, sent by older
// adapters) is deliberately unused — the receipt is stamped at
// read time inside markStatusViewed.
func (b *bridge) cmdStatusView(ctx context.Context, cc *clientConn, id string, req request) {
	// The target rides "message_id": the request's "id" is the
	// correlation id (the adapter's _send_cmd writes it over
	// any "id" a caller set), so reading the target from "id"
	// aimed every view at a random request id.
	msgID := strings.TrimSpace(req.str("message_id"))
	// The sender is the poster's alternate form when the
	// adapter sent one (gapfix166): the receipt must carry
	// the form WhatsApp keyed the status under.
	sender, err := req.posterJID()
	if err != nil || msgID == "" {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "status_view needs the status message id and the poster's jid"})
		return
	}
	mode, err := markStatusViewed(ctx, b.cli, sender,
		types.MessageID(msgID))
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	b.reply(cc, id, map[string]any{"ok": true,
		"receipt_mode": mode})
}

// ── chat & privacy wave (FEI gap wave F) ──────────────────────
// Owner-invoked ops on his own account.  Each maps to the
// whatsmeow verb that actually exists for it; a refusal comes
// back as the send/app-state error, verbatim.

// lastRemembered returns the newest remembered message in a
// chat (zero values when the bridge has seen none) — archive /
// mark-read app-state patches carry the last message's range
// when it's known and accept zero values when it isn't.
func (b *bridge) lastRemembered(chat types.JID) (time.Time, bool) {
	b.memMu.Lock()
	defer b.memMu.Unlock()
	arr := b.recent[chat.String()]
	if len(arr) == 0 {
		return time.Time{}, false
	}
	last := arr[len(arr)-1]
	if last.tsMs <= 0 {
		return time.Time{}, false
	}
	return time.UnixMilli(last.tsMs), true
}

// cmdChatModify applies chat-state changes — archive, pin,
// mute, mark read/unread — as whatsmeow app-state patches (the
// same patches the phone's own chat-list actions produce).
// Fields are tri-state: only the keys present are applied.
// mute_seconds: -1 = mute with no end (far future), 0 = unmute,
// >0 = mute for that many seconds.
func (b *bridge) cmdChatModify(ctx context.Context, cc *clientConn, id string, req request) {
	chat, err := parseJID(req.str("chat"))
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	var patches []appstate.PatchInfo
	if req.has("archive") {
		lastTs, _ := b.lastRemembered(chat)
		patches = append(patches, appstate.BuildArchive(
			chat, req.boolean("archive"), lastTs, nil))
	}
	if req.has("pin") {
		patches = append(patches, appstate.BuildPin(
			chat, req.boolean("pin")))
	}
	if req.has("mute_seconds") {
		secs := req.num("mute_seconds", 0)
		switch {
		case secs == 0:
			patches = append(patches, appstate.BuildMute(
				chat, false, 0))
		case secs < 0:
			end := time.Now().AddDate(10, 0, 0).Unix()
			patches = append(patches, appstate.BuildMuteAbs(
				chat, true, &end))
		default:
			patches = append(patches, appstate.BuildMute(
				chat, true, time.Duration(secs)*time.Second))
		}
	}
	if req.has("read") {
		lastTs, _ := b.lastRemembered(chat)
		patches = append(patches, appstate.BuildMarkChatAsRead(
			chat, req.boolean("read"), lastTs, nil))
	}
	if len(patches) == 0 {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "chat_modify needs at least one of: " +
				"archive, pin, mute_seconds, read"})
		return
	}
	for _, patch := range patches {
		if err := b.cli.SendAppState(ctx, patch); err != nil {
			b.fail(cc, id, err)
			return
		}
	}
	b.reply(cc, id, map[string]any{"ok": true})
}

// cmdMessageStar stars/unstars one message: an app-state patch
// whose key needs the message's author, resolved from the
// bridge's own memory like message_pin — a message it never
// saw is an honest refusal, never a guessed key.
func (b *bridge) cmdMessageStar(ctx context.Context, cc *clientConn, id string, req request) {
	chat, err := parseJID(req.str("chat"))
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	mid := strings.TrimSpace(req.str("message_id"))
	if mid == "" {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "message_star needs a message_id"})
		return
	}
	b.memMu.Lock()
	var target *remembered
	for _, rec := range b.recent[chat.String()] {
		if rec != nil && string(rec.id) == mid {
			target = rec
			break
		}
	}
	b.memMu.Unlock()
	if target == nil {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "message not in bridge memory — its author " +
				"is unknown, so its star key cannot be built"})
		return
	}
	patch := appstate.BuildStar(chat, target.senderJID,
		types.MessageID(mid), !target.incoming,
		req.boolean("star"))
	if err := b.cli.SendAppState(ctx, patch); err != nil {
		b.fail(cc, id, err)
		return
	}
	b.reply(cc, id, map[string]any{"ok": true})
}

// statusReactClient is the slice of *whatsmeow.Client the
// status-react verb rides (see statusViewClient for why).
type statusReactClient interface {
	BuildReaction(chat, sender types.JID, id types.MessageID,
		reaction string) *waE2E.Message
	SendMessage(ctx context.Context, to types.JID,
		message *waE2E.Message,
		extra ...whatsmeow.SendRequestExtra,
	) (whatsmeow.SendResponse, error)
}

var _ statusReactClient = (*whatsmeow.Client)(nil)

// sendStatusReaction delivers one status reaction to its
// poster.  The reaction's KEY points at the status post
// (BuildReaction over status@broadcast + poster + post id),
// but the SEND goes to the poster 1:1 — the peer shape the
// real protocol uses for status reactions.  A send ADDRESSED
// to status@broadcast is a broadcast: whatsmeow fans it out
// to the account's OWN status-privacy audience
// (getStatusBroadcastRecipients — the people allowed to see
// MY statuses), the poster may not even be in it, and
// SendRequestExtra offers no audience override (status
// mining, 2026-11-07).  The poster's client surfaces the
// peer-delivered reaction on their status, where status
// reactions and replies live.
func sendStatusReaction(ctx context.Context, cli statusReactClient,
	poster types.JID, msgID types.MessageID, emoji string) error {
	msg := cli.BuildReaction(types.StatusBroadcastJID, poster,
		msgID, emoji)
	_, err := sendVia(ctx, cli, poster, msg)
	return err
}

// cmdStatusReact reacts to one contact status post as the
// owner (the status_react toggle's verb): a reaction keyed on
// the post, delivered to the poster — see sendStatusReaction
// for why the destination is the poster and not the
// broadcast.
func (b *bridge) cmdStatusReact(ctx context.Context, cc *clientConn, id string, req request) {
	// Target in "message_id", never "id" (the correlation id —
	// see cmdStatusView).
	msgID := strings.TrimSpace(req.str("message_id"))
	// The poster is the alternate form when the adapter sent
	// one (gapfix166): the reaction key must carry the form
	// WhatsApp keyed the status under.
	poster, err := req.posterJID()
	emoji := strings.TrimSpace(req.str("emoji"))
	if err != nil || msgID == "" || emoji == "" {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "status_react needs the status message id, " +
				"the poster's jid and an emoji"})
		return
	}
	if err := sendStatusReaction(ctx, b.cli, poster,
		types.MessageID(msgID), emoji); err != nil {
		b.fail(cc, id, err)
		return
	}
	b.reply(cc, id, map[string]any{"ok": true})
}

// suppliedReactKey resolves a caller-supplied full message key
// into the (chat, sender, id) BuildReaction needs (gapfix166).
// The key is the one WhatsApp assigned the message, passed
// through by the adapter from the inbound event — it wins over
// bridge memory, so a message the bridge has not seen in this
// process lifetime still reacts.  The participant is the sender
// for group keys; a DM key carries none, so the sender is the
// chat itself — unless the key is the account's own message
// (fromMe), where the sender is the account (self).  ok is
// false when the key is absent or malformed.
func suppliedReactKey(key map[string]any, self types.JID) (
	types.JID, types.JID, types.MessageID, bool) {
	remote, _ := key["remoteJid"].(string)
	// whatsmeow's ParseJID never errors — it returns empty
	// for garbage — so emptiness is the refusal signal.
	chat, err := parseJID(remote)
	if err != nil || chat.IsEmpty() {
		return types.JID{}, types.JID{}, "", false
	}
	mid, _ := key["id"].(string)
	mid = strings.TrimSpace(mid)
	if mid == "" {
		return types.JID{}, types.JID{}, "", false
	}
	var sender types.JID
	if p, _ := key["participant"].(string); strings.TrimSpace(p) != "" {
		sender, err = parseJID(p)
		if err != nil || sender.IsEmpty() {
			return types.JID{}, types.JID{}, "", false
		}
	} else if fromMe, _ := key["fromMe"].(bool); fromMe {
		sender = self
	} else {
		sender = chat
	}
	return chat, sender, types.MessageID(mid), true
}

// cmdReact reacts to one CHAT message as the owner (parity G1):
// whatsmeow BuildReaction against the message's key — chat +
// author + id.  The author comes from the bridge's own memory
// (the whole-message cache, then the chat's remembered ring —
// the same sources message_star reads); a message it never saw
// is an honest refusal, never a guessed key.  An empty emoji
// REMOVES the owner's reaction — the shape the phone itself
// sends.  DM and group targets both ride it, and the author
// may be addressed by phone JID or by LID: BuildMessageKey
// folds either form into the right key.
func (b *bridge) cmdReact(ctx context.Context, cc *clientConn, id string, req request) {
	chat, err := parseJID(req.str("chat"))
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	mid := strings.TrimSpace(req.str("message_id"))
	if mid == "" {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "react needs a message_id"})
		return
	}
	emoji := strings.TrimSpace(req.str("emoji"))
	// A caller-supplied full key wins over bridge memory
	// (gapfix166): the adapter passes the key the inbound
	// event carried, so a message this process never saw
	// still reacts instead of refusing honestly.
	if keyMap, ok := req["key"].(map[string]any); ok {
		self := types.EmptyJID
		if b.cli.Store.ID != nil {
			self = b.cli.Store.ID.ToNonAD()
		}
		keyChat, keySender, keyID, ok := suppliedReactKey(
			keyMap, self)
		if !ok {
			b.reply(cc, id, map[string]any{"ok": false,
				"error": "react key needs remoteJid and id"})
			return
		}
		msg := b.cli.BuildReaction(keyChat, keySender, keyID,
			emoji)
		if _, err := b.sendMessage(ctx, keyChat, msg); err != nil {
			b.fail(cc, id, err)
			return
		}
		b.reply(cc, id, map[string]any{"ok": true})
		return
	}
	sender := b.cachedSender(mid)
	if sender.IsEmpty() {
		b.memMu.Lock()
		for _, rec := range b.recent[chat.String()] {
			if rec != nil && string(rec.id) == mid {
				sender = rec.senderJID
				break
			}
		}
		b.memMu.Unlock()
	}
	if sender.IsEmpty() {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "message not in bridge memory — its author " +
				"is unknown, so its reaction key cannot be built"})
		return
	}
	msg := b.cli.BuildReaction(chat, sender,
		types.MessageID(mid), emoji)
	if _, err := b.sendMessage(ctx, chat, msg); err != nil {
		b.fail(cc, id, err)
		return
	}
	b.reply(cc, id, map[string]any{"ok": true})
}

// cmdForward forwards one message to another chat as the owner
// (parity G1).  WhatsApp has no forward RPC: a forward is the
// original message re-sent with its context marked forwarded
// (isForwarded + a forwarding score one past the original's) —
// the shape the phone itself sends.  The ORIGINAL payload must
// come from the bridge's own message memory (incoming messages
// are cached whole; this bridge's own sends are cached as they
// land) — a message it never saw is an honest refusal, never a
// retyped copy.  The quote linkage is stripped: a forward is
// not a reply.  Media rides its original upload — the keys
// travel with the message, as they do in the phone's forwards.
func (b *bridge) cmdForward(ctx context.Context, cc *clientConn, id string, req request) {
	if _, err := parseJID(req.str("chat")); err != nil {
		b.fail(cc, id, err)
		return
	}
	dest, err := parseJID(req.str("dest"))
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	mid := strings.TrimSpace(req.str("message_id"))
	if mid == "" {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "forward needs a message_id"})
		return
	}
	b.memMu.Lock()
	cached := b.msgCache[mid]
	b.memMu.Unlock()
	if cached == nil || cached.msg == nil {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "message not in bridge memory — forwarding " +
				"needs the original message, and this bridge " +
				"never saw it"})
		return
	}
	msg, ferr := forwardCopy(cached.msg)
	if ferr != "" {
		b.reply(cc, id, map[string]any{"ok": false, "error": ferr})
		return
	}
	resp, err := b.sendMessage(ctx, dest, msg)
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	b.reply(cc, id, map[string]any{"ok": true,
		"message_id": string(resp.ID)})
}

// forwardCopy clones one cached message into its forward form.
// The second return is the honest refusal for shapes that have
// no forward: view-once wraps (forwarding one would break the
// promise the format makes) and non-content kinds (reactions,
// protocol, calls, polls, interactive forms).
func forwardCopy(src *waE2E.Message) (*waE2E.Message, string) {
	if src.GetViewOnceMessage() != nil ||
		src.GetViewOnceMessageV2() != nil ||
		src.GetViewOnceMessageV2Extension() != nil {
		return nil, "view-once messages can't be forwarded — " +
			"that is the promise the format makes"
	}
	inner := src
	if dsm := src.GetDeviceSentMessage(); dsm != nil &&
		dsm.GetMessage() != nil {
		inner = dsm.GetMessage()
	} else if eph := src.GetEphemeralMessage(); eph != nil &&
		eph.GetMessage() != nil {
		inner = eph.GetMessage()
	}
	out, ok := proto.Clone(inner).(*waE2E.Message)
	if !ok || out == nil {
		return nil, "the cached message could not be copied"
	}
	mark := func(ci *waE2E.ContextInfo) *waE2E.ContextInfo {
		if ci == nil {
			ci = &waE2E.ContextInfo{}
		}
		ci.IsForwarded = proto.Bool(true)
		ci.ForwardingScore = proto.Uint32(
			ci.GetForwardingScore() + 1)
		// a forward is not a reply, and the source chat's
		// disappearing-message state is not the destination's
		ci.StanzaID = nil
		ci.Participant = nil
		ci.QuotedMessage = nil
		ci.RemoteJID = nil
		ci.Expiration = nil
		ci.EphemeralSettingTimestamp = nil
		ci.EphemeralSharedSecret = nil
		ci.DisappearingMode = nil
		return ci
	}
	switch {
	case out.Conversation != nil:
		text := out.GetConversation()
		out.Conversation = nil
		out.ExtendedTextMessage = &waE2E.ExtendedTextMessage{
			Text: proto.String(text), ContextInfo: mark(nil)}
	case out.ExtendedTextMessage != nil:
		out.ExtendedTextMessage.ContextInfo = mark(
			out.ExtendedTextMessage.ContextInfo)
	case out.ImageMessage != nil:
		out.ImageMessage.ContextInfo = mark(
			out.ImageMessage.ContextInfo)
	case out.VideoMessage != nil:
		out.VideoMessage.ContextInfo = mark(
			out.VideoMessage.ContextInfo)
	case out.AudioMessage != nil:
		out.AudioMessage.ContextInfo = mark(
			out.AudioMessage.ContextInfo)
	case out.DocumentMessage != nil:
		out.DocumentMessage.ContextInfo = mark(
			out.DocumentMessage.ContextInfo)
	case out.StickerMessage != nil:
		out.StickerMessage.ContextInfo = mark(
			out.StickerMessage.ContextInfo)
	default:
		return nil, "this message kind has no forward shape " +
			"(reactions, calls, polls and interactive forms " +
			"can't be forwarded)"
	}
	return out, ""
}

// cmdRejectCall rejects one ringing call (the anticall toggle's
// verb): whatsmeow RejectCall against the offer's id + caller.
func (b *bridge) cmdRejectCall(ctx context.Context, cc *clientConn, id string, req request) {
	// The call id rides "call_id": "id" is the request
	// correlation id (see cmdStatusView).
	callID := strings.TrimSpace(req.str("call_id"))
	from, err := parseJID(req.str("from"))
	if err != nil || callID == "" {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "reject_call needs the call id and the " +
				"caller's jid"})
		return
	}
	if err := b.cli.RejectCall(ctx, from, callID); err != nil {
		b.fail(cc, id, err)
		return
	}
	b.reply(cc, id, map[string]any{"ok": true})
}

// cmdBlocklist blocks/unblocks one user: whatsmeow's blocklist
// update, which needs the current list hash — fetched fresh
// each time so a stale hash never eats the refusal silently.
func (b *bridge) cmdBlocklist(ctx context.Context, cc *clientConn, id string, req request) {
	target, err := parseJID(req.str("jid"))
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	action := events.BlocklistChangeAction(req.str("action"))
	if action != events.BlocklistChangeActionBlock &&
		action != events.BlocklistChangeActionUnblock {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "blocklist action must be block or unblock"})
		return
	}
	bl, err := b.cli.GetBlocklist(ctx, "")
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	if _, err := b.cli.UpdateBlocklist(ctx, target, action,
		bl.DHash); err != nil {
		b.fail(cc, id, err)
		return
	}
	b.reply(cc, id, map[string]any{"ok": true})
}

// cmdChatDisappear sets a chat's disappearing-messages timer:
// whatsmeow SetDisappearingTimer (a protocol setting message);
// 0 turns it off.  Works for DMs and groups alike.
func (b *bridge) cmdChatDisappear(ctx context.Context, cc *clientConn, id string, req request) {
	chat, err := parseJID(req.str("chat"))
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	secs := req.num("seconds", -1)
	if secs < 0 {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "chat_disappear needs seconds >= 0 " +
				"(0 turns disappearing messages off)"})
		return
	}
	if err := b.cli.SetDisappearingTimer(ctx, chat,
		time.Duration(secs)*time.Second, time.Now()); err != nil {
		b.fail(cc, id, err)
		return
	}
	b.reply(cc, id, map[string]any{"ok": true})
}

// cmdCheckNumber answers the one registration question WhatsApp
// publishes (the banchecker's number signal): is this phone
// number on WhatsApp, and under which JID.  Nothing about bans
// is returned because WhatsApp publishes nothing about bans —
// the Python side says exactly that.
func (b *bridge) cmdCheckNumber(ctx context.Context, cc *clientConn, id string, req request) {
	phone := strings.TrimSpace(req.str("phone"))
	if phone == "" {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "check_number needs a phone number"})
		return
	}
	resp, err := b.cli.IsOnWhatsApp(ctx, []string{phone})
	if err != nil {
		b.fail(cc, id, err)
		return
	}
	if len(resp) == 0 {
		b.reply(cc, id, map[string]any{"ok": false,
			"error": "WhatsApp returned no answer for that number"})
		return
	}
	b.reply(cc, id, map[string]any{"ok": true,
		"exists": resp[0].IsIn, "jid": resp[0].JID.String()})
}

func (b *bridge) cmdChats(cc *clientConn, id string, req request) {
	limit := req.num("limit", 30)
	if limit < 1 {
		limit = 1
	}
	type row struct {
		id, title, kind string
		ts              int64
	}
	b.memMu.Lock()
	rows := make([]row, 0, len(b.recent))
	for jidStr, arr := range b.recent {
		if len(arr) == 0 {
			continue
		}
		jid, err := types.ParseJID(jidStr)
		if err != nil {
			continue
		}
		title := b.titles[jidStr]
		if title == "" {
			title = jid.User
		}
		rows = append(rows, row{
			id: jidStr, title: title, kind: kindOf(jid),
			ts: arr[len(arr)-1].tsMs,
		})
	}
	b.memMu.Unlock()
	sort.Slice(rows, func(i, j int) bool { return rows[i].ts > rows[j].ts })
	if len(rows) > limit {
		rows = rows[:limit]
	}
	chats := make([]map[string]any, 0, len(rows))
	for _, r := range rows {
		chats = append(chats, map[string]any{
			"id": r.id, "title": r.title, "kind": r.kind, "ts": r.ts,
		})
	}
	b.reply(cc, id, map[string]any{"ok": true, "chats": chats})
}
