#!/usr/bin/env node
/**
 * whatsapp-bridge.mjs — WhatsApp Web session holder for Devon's WhatsAppAdapter.
 *
 * What it does:
 *   1. Logs into WhatsApp via Baileys (QR code on first run, session saved to .creds/).
 *   2. Listens on 127.0.0.1:8787 and speaks a JSON-lines protocol with the Python
 *      adapter (nomorals/social/chat/whatsapp.py).
 *
 * Protocol (one JSON object per line):
 *
 *   bridge -> python
 *     {"type":"status","program":"nomorals-whatsapp-bridge/1.0.0","build":{"program":"nomorals-whatsapp-bridge/1.0.0","commit":"script","built":"script","unwrap_inbound":true},"port":<n>,"state":"open|closed","user":"<jid>","lid":"<lid>@lid"}
 *     {"type":"qr","data":"<qr string>"}
 *     {"type":"pairing_code","data":"<8-char code>"}   (when WA_PAIRING_CODE=1)
 *     {"type":"message","id":"<wa message id>","chat":{"id","kind","title"},
 *      "from":{"id","name"},"key":{"remoteJid","id","participant",
 *      "participantAlt","fromMe"},"text":"...","media":[{"path","mime","kind"}],
 *      "reply_to":"","mentioned":false,"ts":<ms>}
 *     (the "key" is the message's full original key (gapfix166):
 *      a reaction to this message carries it instead of the
 *      bridge rebuilding it from memory.  A status_post carries
 *      "from":{"id","name","alt"} — the poster's alternate form
 *      when Baileys reports one — and status_view / status_react
 *      take an optional "from_alt" that wins as the receipt /
 *      reaction participant when present.)
 *     (a reply also carries "quoted_text" and "quoted_media":
 *      the quoted message's own text and media, downloaded at
 *      inbound — a reply quotes its target inside its own
 *      contextInfo, and those bytes are only reachable now.)
 *     {"type":"receipt","chat":"<jid>","ids":["<msg>",...],"kind":"delivered|read"}
 *     {"id":"<req>","ok":true|false,"error":"", ...extra}
 *      (send/send_media replies add "message_id": the real WA message id)
 *
 *   python -> bridge
 *     {"id":"<req>","cmd":"send","chat":"<jid>","text":"...","reply_to":"",
 *      "buttons":[[["label","command"],…],…] (optional; sent as an
 *      InteractiveMessage/NativeFlow quick_reply set — the legacy
 *      ButtonsMessage no longer renders on current clients —
 *      paginated at WhatsApp's 3-button cap, or as ListMessages
 *      paginated at the 10-row cap with "buttons_style":"list",
 *      or whole-keyboard text lines with "buttons_style":"text";
 *      "buttons_overflow":"paginate|text" and
 *      "buttons_page_size":n tune the paging; the reply's
 *      "buttons_form"/"buttons_pages"/"message_ids" name what
 *      went out)}
 *     {"id":"<req>","cmd":"send_media","chat":"<jid>","path":"...","caption":"...","ptt":false,
 *      "view_once":false,"ptv":false}  (view_once: one-look photo/video;
 *      ptv: round video note — parity bundle #10)
 *     {"id":"<req>","cmd":"send_location","chat":"<jid>","latitude":6.5244,"longitude":3.3792,
 *      "name":"...","address":"..."} (name/address optional — the pin's label)
 *     {"id":"<req>","cmd":"send_contact","chat":"<jid>","name":"...","phone":"...","vcard":"..."}
 *     {"id":"<req>","cmd":"typing","chat":"<jid>","seconds":3,
 *      "presence":"composing|recording"}
 *     {"id":"<req>","cmd":"history","chat":"<jid>","limit":20}
 *     {"id":"<req>","cmd":"search","chat":"<jid>","query":"...","limit":20}
 *      (a case-insensitive filter over the bridge's remembered messages
 *      for the chat — Baileys has no server-side search; the reply's
 *      "total" counts every match, "messages" carries the recent page)
 *     {"id":"<req>","cmd":"read","chat":"<jid>"}
 *     {"id":"<req>","cmd":"chats","limit":30}
 *     {"id":"<req>","cmd":"status"}
 *     {"id":"<req>","cmd":"sticker_react","chat":"<jid>","message_id":"<parent id>",
 *      "key":{"remoteJid","id","fromMe","participant"?},"path":"<sticker.webp>",
 *      "association_type":11,"dedupe_key":"...","client_message_id":"..."}
 *      (wave 26, whatsapp-wave26.mjs: sticker-as-reaction; refuses
 *      in words when the pinned proto has no associatedChildMessage)
 *     {"id":"<req>","cmd":"chat_theme","chat":"<jid>","spec":{...},"wire_hex":"...",
 *      "dedupe_key":"...","client_message_id":"..."}
 *      (wave 26: ChatThemeSetting; refuses when the proto has no
 *      chatThemeSetting — vendored fork / whatsmeow seam)
 *     {"id":"<req>","cmd":"richmsg","chat":"<jid>","kind":"request_payment|...",
 *      "proto_field":"requestPaymentMessage","fields":{...},"meta":{...},
 *      "dedupe_key":"...","client_message_id":"..."}
 *      (wave 26: proto-gated rich message; labels carried untouched)
 *
 * Run:  node whatsapp-bridge.mjs [--port 8787] [--creds ./.creds] [--media ./media]
 * First run prints a QR code in the terminal — scan it with WhatsApp
 * (Settings -> Linked Devices -> Link a Device). The session persists in
 * .creds/ afterwards; guard that directory like a password.
 * Reconnects use a reason-classified policy (see RECONNECT POLICY below) with
 * jittered exponential backoff (5s -> 120s cap, retry-budget ceiling, then
 * park + notify). Terminal codes (401 logged-out, 500 bad-session, 440
 * replaced, 411 md-mismatch, 403 forbidden) stop retries and notify the
 * owner instead of retrying blindly.
 * Reconnect state persists in <creds>/reconnect-state.json so a process
 * restart does not reset the attempt ladder.
 * Alternatively set WA_PAIRING_CODE=1 + WA_PAIRING_NUMBER=<int'l digits,
 * no +> for an 8-char code you type into the phone instead of scanning.
 * Pairing codes are SERVER-CONFIRMED before they are printed
 * (Baileys 7.3.0's requestPairingCode awaits the companion_hello
 * IQ result): a code you see is a code WhatsApp accepted at
 * stage 1; a refusal prints as a refusal instead of a code that
 * never existed server-side.
 */

import net from 'node:net';
import fs from 'node:fs';
import path from 'node:path';
import {
  createDecipheriv, createHash, createHmac,
} from 'node:crypto';
import { fileURLToPath } from 'node:url';
import qrcode from 'qrcode-terminal';
import makeWASocket, {
  useMultiFileAuthState,
  DisconnectReason,
  downloadContentFromMessage,
  downloadMediaMessage,
  fetchLatestBaileysVersion,
  generateWAMessageContent,
  generateWAMessageFromContent,
  normalizeMessageContent,
  prepareWAMessageMedia,
  proto,
  jidNormalizedUser,
  getBizNodeForMessage,
} from '@whiskeysockets/baileys';
import registerGroupCommands from './whatsapp-groups.mjs';
import registerGroupAdminCommands from './whatsapp-groups-admin.mjs';
import registerWave26Commands from './whatsapp-wave26.mjs';
import registerPeacePortCommands from './whatsapp-peaceport.mjs';
import registerVoipCommands from './whatsapp-voip.mjs';
import {
  installStickerAudioPatch,
  buildSoundStickerMessage,
} from './whatsapp-sound-sticker.mjs';

// Sound stickers need StickerMessage field 26 (audioMessage),
// which Baileys 7.3.0's proto carries natively —
// installStickerAudioPatch (whatsapp-sound-sticker.mjs) probes
// that and only wire-patches older protos. Run once at startup,
// before the socket decodes anything; when field 26 is not
// live, sound sends refuse rather than going out silent (the
// send path checks the flag).
const stickerAudioPatchLive = installStickerAudioPatch(proto);
if (!stickerAudioPatchLive) {
  console.log(new Date().toISOString(), '[bridge]',
    'sound stickers: StickerMessage field 26 is not live — sound sends will refuse');
}

const here = path.dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const opt = (name, def) => {
  const i = args.indexOf(name);
  return i >= 0 && args[i + 1] ? args[i + 1] : def;
};
// Program identity (orphanfix): the supervisor verifies a bridge
// it did not spawn by what the bridge says it is — this marker,
// the account JID and the port served — never by spawn parentage.
const BRIDGE_PROGRAM = 'nomorals-whatsapp-bridge/1.0.0';
// Wave 49 handshake: the sha256 of this bridge's exact sources
// (bridge/*.mjs + package.json, `name \0 bytes \0` sorted — the
// identical digest whatsapp_bridge_rebuild.py computes), so the
// supervisor can prove the RUNNING script matches the sources on
// disk; a long-lived process from before an edit reports the old
// hash and reads stale instead of verifying forever.
const bridgeSourceHash = (() => {
  try {
    const names = fs.readdirSync(here)
      .filter((n) => n.endsWith('.mjs') || n === 'package.json')
      .sort();
    const digest = createHash('sha256');
    for (const name of names) {
      digest.update(name); digest.update('\0');
      digest.update(fs.readFileSync(path.join(here, name)));
      digest.update('\0');
    }
    return digest.digest('hex');
  } catch { return 'unknown'; }
})();
// Wave 76 handshake currency: the Baileys version ACTUALLY
// installed beside this script (its package.json, read once at
// startup — never the pin alone, so a stale node_modules reads
// as what it is), falling back to the pin in our package.json,
// and the Node runtime version.  The supervisor can therefore
// prove which library the running bridge carries.
const baileysVersion = (() => {
  for (const rel of [
    ['node_modules', '@whiskeysockets', 'baileys', 'package.json'],
    ['package.json'],
  ]) {
    try {
      const pkg = JSON.parse(
        fs.readFileSync(path.join(here, ...rel), 'utf8'));
      // Installed package: its own version.  Our package.json:
      // the pin (its version field is the bridge's, not Baileys').
      const v = rel[0] === 'node_modules'
        ? pkg.version
        : pkg.dependencies?.['@whiskeysockets/baileys'];
      if (v) return String(v);
    } catch { /* try the next source */ }
  }
  return 'unknown';
})();
export const bridgeBuildBlock = () => ({
  program: BRIDGE_PROGRAM,
  commit: 'script',
  built: 'script',
  unwrap_inbound: true,
  buttons_native: true,
  buttons_list: true,
  nav_token_filter: true,
  biz_node: true,
  interactive_verbs: true,
  peaceport_verbs: true,
  native_form: true,
  biz_pills: true,
  admin_badge: true,
  status_reaction_post: true,
  vo_album: true,
  fake_quote: true,
  source_hash: bridgeSourceHash,
  baileys_version: baileysVersion,
  node_version: process.version,
});
const PORT = parseInt(opt('--port', process.env.WA_BRIDGE_PORT || '8787'), 10);
const CREDS_DIR = path.resolve(here, opt('--creds', process.env.WA_CREDS_DIR || './.creds'));
const MEDIA_DIR = path.resolve(here, opt('--media', process.env.WA_MEDIA_DIR || './media'));
// Pairing-code login (no QR scan): set WA_PAIRING_CODE=1 and WA_PAIRING_NUMBER
// to the phone number (international format, no "+") to get an 8-char code
// printed here that you type into WhatsApp > Linked Devices > Link with code.
const PAIRING_CODE = process.env.WA_PAIRING_CODE === '1' || process.env.WA_PAIRING_CODE === 'true';
const PAIRING_NUMBER = (process.env.WA_PAIRING_NUMBER || '').replace(/[^0-9]/g, '');
fs.mkdirSync(MEDIA_DIR, { recursive: true });

const log = (...a) => console.log(new Date().toISOString(), '[bridge]', ...a);

// ── RECONNECT POLICY ────────────────────────────────────────────────────────
// Reason-classified, data-driven (strategy table — not if/else spaghetti).
// Mined from Baileys' actual enum (re-verified against 7.3.0:
// same codes, no additions — 401/403/408/411/428/440/500/503/515):
//   bridge/node_modules/@whiskeysockets/baileys/lib/Types/index.js
//   connection.update payload: lib/Socket/socket.js lines 252-262 —
//     { connection, lastDisconnect: { error: Boom, date }, qr, ... }
//     where error?.output?.statusCode is the DisconnectReason code.
//   Baileys' own keep-alive: socket.js lines 283-315 — kills a silent
//     connection after keepAliveIntervalMs(30s)+5s with code 408.
//   ws liveness: wa.ws is a WebSocketClient exposing isOpen/isClosed/isClosing
//     (lib/Socket/Client/websocket.js + .d.ts) and close().
// Semantics:
//   401 loggedOut / 500 badSession          -> terminal: session dead, re-auth required
//   440 connectionReplaced                 -> terminal: another client took the
//                                             session over; auto-reconnect would
//                                             fight it, so stop and notify
//   411 multideviceMismatch / 403 forbidden-> terminal: server refuses this client
//   428 / 408 (closed/lost/timedOut) / 515 / 503 -> retry with backoff
//   unknown / missing code                 -> conservative retry, same budget cap
const RECONNECT_BASE_S = 5;
const RECONNECT_CAP_S = 120;
const RECONNECT_MAX_ATTEMPTS = 15;   // then park and notify the owner
const RECONNECT_STATE_FILE = path.join(CREDS_DIR, 'reconnect-state.json');
const RECONNECT_RESET_WINDOW_MS = 15 * 60 * 1000; // old outages don't keep a stale ladder
const HEARTBEAT_MS = 30_000;

const ACTION = { RETRY: 'retry', STOP: 'stop' };
const POLICY_TABLE = [
  { codes: [DisconnectReason.loggedOut, DisconnectReason.badSession],
    action: ACTION.STOP, reauth: true,
    label: (c) => c === DisconnectReason.loggedOut ? 'logged-out' : 'bad-session',
    detail: 'session invalidated — delete .creds/ and re-scan/re-pair' },
  { codes: [DisconnectReason.connectionReplaced],
    action: ACTION.STOP, reauth: false,
    label: () => 'connection-replaced',
    detail: 'another client took this session over — not auto-reconnecting' },
  { codes: [DisconnectReason.multideviceMismatch, DisconnectReason.forbidden],
    action: ACTION.STOP, reauth: false,
    label: (c) => c === DisconnectReason.multideviceMismatch ? 'multidevice-mismatch' : 'forbidden',
    detail: 'server refuses this client — owner action required' },
  { codes: [DisconnectReason.connectionClosed, DisconnectReason.connectionLost,
            DisconnectReason.timedOut, DisconnectReason.restartRequired,
            DisconnectReason.unavailableService],
    action: ACTION.RETRY, reauth: false,
    label: (c) => DisconnectReason[c]?.replace(/([A-Z])/g, '-$1').toLowerCase() || `code-${c}`,
    detail: 'transient — backing off and retrying' },
];
function classifyDisconnect(code) {
  for (const entry of POLICY_TABLE) {
    if (entry.codes.includes(code)) {
      return { action: entry.action, reauth: entry.reauth,
               label: entry.label(code), detail: entry.detail };
    }
  }
  return { action: ACTION.RETRY, reauth: false,
           label: code == null ? 'unknown-no-code' : `unknown-code-${code}`,
           detail: 'unrecognized code — conservative retry under the attempt budget' };
}

// ── reconnect state (persisted so a restart keeps the ladder/context) ────────
let reconnectAttempt = 0;
let lastDisconnectCode = null;
let lastDisconnectLabel = null;
let lastDisconnectAt = 0;
let terminalReason = null;   // set when we stop retrying (owner must act)
let nextRetryAt = 0;         // ms epoch, 0 when no retry scheduled
let reconnectTimer = null;
let connecting = false;
let connState = 'closed';    // mirror of the last connection.update connection value
let lastOpenAt = 0;
// Presence (§15 always-online): the last state the presence verb
// successfully asserted, re-asserted on every (re)connect —
// Baileys' assertion does not survive its socket, and a bridge
// that only asserts when told leaves the account dark after any
// flap until the Python beat happens to run. '' = never asked.
let lastPresenceState = '';

function saveReconnectState() {
  try {
    fs.writeFileSync(RECONNECT_STATE_FILE, JSON.stringify({
      attempt: reconnectAttempt,
      lastDisconnectCode,
      lastDisconnectLabel,
      lastDisconnectAt,
      terminalReason,
      savedAt: Date.now(),
    }, null, 2));
  } catch (e) { log('reconnect-state save failed:', e.message); }
}
function loadReconnectState() {
  try {
    const raw = fs.readFileSync(RECONNECT_STATE_FILE, 'utf8');
    const s = JSON.parse(raw);
    const age = Date.now() - (s.lastDisconnectAt || 0);
    if (age > RECONNECT_RESET_WINDOW_MS) {
      log('reconnect-state: last outage is old, starting a fresh attempt ladder');
      return;
    }
    reconnectAttempt = Math.max(0, parseInt(s.attempt || '0', 10));
    lastDisconnectCode = s.lastDisconnectCode ?? null;
    lastDisconnectLabel = s.lastDisconnectLabel || null;
    lastDisconnectAt = s.lastDisconnectAt || 0;
    terminalReason = s.terminalReason || null;
    if (reconnectAttempt > 0 || terminalReason) {
      log(`reconnect-state restored: attempt=${reconnectAttempt} last=${lastDisconnectLabel} terminal=${terminalReason || 'no'}`);
    }
  } catch { /* no state file yet — fresh start */ }
}

function reconnectDelayS() {
  reconnectAttempt += 1;
  const exp = Math.min(RECONNECT_BASE_S * 2 ** (reconnectAttempt - 1), RECONNECT_CAP_S);
  return exp * (0.7 + Math.random() * 0.6); // ±~30% jitter
}

// Rich status broadcast. Additive fields only — the Python adapter
// (nomorals/social/chat/whatsapp.py, kind == "status") reads
// "user"/"state"/"lid" and ignores the rest, so this stays
// backward compatible.
function statusPayload(state) {
  const nextInS = nextRetryAt > Date.now() ? Math.round((nextRetryAt - Date.now()) / 1000) : 0;
  return {
    type: 'status',
    program: BRIDGE_PROGRAM,
    // Build identity (2026-11-12 view-once diagnostic): a script
    // has no build step, so commit/built read "script" — the
    // capability flag is the signal, and the block keeps the
    // Python surface uniform across engines.
    build: bridgeBuildBlock(),
    port: PORT,
    state,                 // open | closed | reconnecting | parked
    user: meJid,
    lid: meLid,            // "" when the account has no LID
    reconnect_attempt: reconnectAttempt,
    next_retry_in_s: nextInS,
    last_disconnect_code: lastDisconnectCode,
    last_disconnect_label: lastDisconnectLabel,
    terminal_reason: terminalReason,
  };
}
function broadcastStatus(state, extra = {}) {
  broadcast({ ...statusPayload(state), ...extra });
}

function park(reason, detail) {
  terminalReason = reason;
  nextRetryAt = 0;
  if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null; }
  connState = 'parked';
  saveReconnectState();
  log(`PARKED: ${reason}${detail ? ` — ${detail}` : ''} (owner action required)`);
  broadcastStatus('parked');
}

// Rejection-safe connect: every failure is caught, logged, persisted, and
// routed through the policy — never an unhandled rejection.
async function safeConnect() {
  if (connecting) { log('connect already in progress — skipping'); return; }
  if (terminalReason) { log('parked, not reconnecting:', terminalReason); return; }
  connecting = true;
  try {
    await connect();
  } catch (e) {
    log('connect failed:', e?.message || e);
    // Treat a hard connect failure like a transient close and schedule again.
    onConnectionClosed(null, e);
  } finally {
    connecting = false;
  }
}

function scheduleReconnect() {
  if (terminalReason) return;
  if (reconnectAttempt >= RECONNECT_MAX_ATTEMPTS) {
    park('retry-budget-exhausted',
      `stopped after ${reconnectAttempt} attempts — inspect .creds/ and network, then restart the bridge`);
    return;
  }
  const delay = reconnectDelayS();
  nextRetryAt = Date.now() + delay * 1000;
  log(`reconnecting in ${delay.toFixed(0)}s (attempt ${reconnectAttempt}/${RECONNECT_MAX_ATTEMPTS})`);
  saveReconnectState();
  broadcastStatus('reconnecting');
  if (reconnectTimer) clearTimeout(reconnectTimer);
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    safeConnect().catch((e) => {
      // belt and braces: safeConnect already catches; this is the last net
      log('unexpected reconnect rejection:', e?.message || e);
      scheduleReconnect();
    });
  }, delay * 1000);
}

// Single entry point for every close/failure: classify via the policy table,
// broadcast rich status, then retry | stop-and-notify.
function onConnectionClosed(code, rawError) {
  connState = 'close';
  const { action, reauth, label, detail } = classifyDisconnect(code);
  lastDisconnectCode = code ?? null;
  lastDisconnectLabel = label;
  lastDisconnectAt = Date.now();
  log(`connection closed (code ${code ?? 'n/a'} / ${label})${rawError && code == null ? `: ${rawError?.message || rawError}` : ''}`);
  if (action === ACTION.STOP) {
    broadcastStatus('closed');
    park(label + (reauth ? ' — re-auth required' : ''), detail);
    return;
  }
  broadcastStatus('closed');
  scheduleReconnect();
}

// Heartbeat: catches half-open sockets — we believe we're open but the
// underlying ws is gone and Baileys never emitted `close` (its own 30s+5s
// keep-alive covers server silence; this covers the client-side blind spot).
function heartbeat() {
  try {
    if (connState !== 'open') return;
    const wsOpen = wa?.ws?.isOpen === true;
    if (!wa || !wsOpen) {
      log(`heartbeat: state=open but ws ${!wa ? 'missing' : 'not open'} — forcing reconnect cycle`);
      connState = 'close';
      try { wa?.ws?.close?.()?.catch?.(() => {}); } catch { /* ignore */ }
      // Run the policy even if Baileys' internal close never fires.
      onConnectionClosed(DisconnectReason.connectionLost, new Error('heartbeat: half-open socket'));
    }
  } catch (e) {
    log('heartbeat error:', e?.message || e);
  }
}

// ── TCP plumbing ─────────────────────────────────────────────────────────────
const clients = new Set();
function broadcast(obj) {
  const line = JSON.stringify(obj) + '\n';
  for (const s of clients) {
    try { s.write(line); } catch { /* drop dead client */ }
  }
}
function reply(sock, id, obj) {
  try { sock.write(JSON.stringify({ id, ...obj }) + '\n'); } catch { /* ignore */ }
}

// ── message memory (ring buffer per chat; backs `history` + `chats`) ─────────
const MAX_KEEP = 200;
const recentByChat = new Map(); // jid -> [msg, ...] newest last
const chatTitles = new Map();   // jid -> title
const msgCache = new Map();     // stanzaId -> raw msg (for quoted replies)
// Poll memory (parity G3, census bundle #6): creations this
// bridge has seen — its own sends included — and every vote
// it managed to decrypt, so poll_results can tally. WhatsApp
// exposes no tally re-read; the count exists only as the sum
// of votes a participant observed. The creation's message
// secret (messageContextInfo.messageSecret) is what vote
// decryption keys off, so it is kept beside the shape.
const pollCreations = new Map(); // `${chat}|${id}` -> { question, options, secret }
const pollVotes = new Map(); // `${chat}|${id}` -> Map(voter -> [hashHex])
const pollUnreadable = new Map(); // `${chat}|${id}` -> count

// ── status depth (parity #13): audience + viewers ─────────────
// The account's status privacy list lives behind raw
// status-namespace IQs on this engine too: Baileys' privacy
// surface covers the settings categories, not the broadcast
// list.  sock.query awaits the server's result and throws on
// an error IQ — the same primitive the pairing-code flow
// uses — so reads and writes share one wire shape with the
// Go bridge, and every write is proven by reading the list
// back; the reply carries the read-back values.
// The verbs speak the shared audience vocabulary both
// bridges and the adapter agree on — contacts / except /
// only; the wire words are translated here, never leaked.
const STATUS_MODE_TO_PROTO = { contacts: 'contacts', except: 'blacklist', only: 'whitelist' };
const STATUS_PROTO_TO_MODE = { contacts: 'contacts', blacklist: 'except', whitelist: 'only' };

function findBinaryNode(node, tag) {
  if (!node || typeof node !== 'object') return null;
  if (node.tag === tag) return node;
  const kids = Array.isArray(node.content) ? node.content : [];
  for (const kid of kids) {
    const hit = findBinaryNode(kid, tag);
    if (hit) return hit;
  }
  return null;
}

// The iq result → the shared audience vocabulary.  Throws
// when the reply carries nothing readable; a reply with no
// list at all is the protocol default (contacts) with the
// list itself honestly unknown.
function parseStatusPrivacyResult(res) {
  const privacy = findBinaryNode(res, 'privacy');
  if (!privacy) {
    throw new Error('the status audience reply carried no privacy list');
  }
  const lists = (Array.isArray(privacy.content) ? privacy.content : [])
    .filter((n) => n && n.tag === 'list');
  if (!lists.length) return { mode: 'contacts', list: [], listKnown: false };
  const chosen = lists.find(
    (n) => String(n.attrs?.default) === 'true') || lists[0];
  const mode = STATUS_PROTO_TO_MODE[String(chosen.attrs?.type || '')];
  if (!mode) {
    throw new Error("the account's status audience came back in a form this bridge doesn't know");
  }
  const list = (Array.isArray(chosen.content) ? chosen.content : [])
    .filter((n) => n && n.tag === 'user' && n.attrs?.jid)
    .map((n) => jidNormalizedUser(String(n.attrs.jid)) || String(n.attrs.jid));
  return { mode, list, listKnown: true };
}

async function statusPrivacyGet(wa) {
  if (typeof wa?.query !== 'function') {
    throw new Error('this bridge build cannot query the status audience');
  }
  const res = await wa.query({
    tag: 'iq',
    attrs: { to: 's.whatsapp.net', type: 'get', xmlns: 'status' },
    content: [{ tag: 'privacy', attrs: {} }],
  });
  return parseStatusPrivacyResult(res);
}

async function statusPrivacySet(wa, mode, list) {
  if (typeof wa?.query !== 'function') {
    throw new Error('this bridge build cannot set the status audience');
  }
  await wa.query({
    tag: 'iq',
    attrs: { to: 's.whatsapp.net', type: 'set', xmlns: 'status' },
    content: [{
      tag: 'privacy', attrs: {},
      content: [{
        tag: 'list',
        attrs: { type: STATUS_MODE_TO_PROTO[mode], default: 'true' },
        content: list.map((jid) => ({ tag: 'user', attrs: { jid } })),
      }],
    }],
  });
}

// The audience shape rule, shared word for word with the
// Go bridge and the Python adapter.
function statusAudienceShapeError(mode, list) {
  if (!STATUS_MODE_TO_PROTO[mode]) {
    return 'a status audience mode is contacts, except or only';
  }
  if (mode === 'contacts' && list.length) {
    return 'the contacts audience takes no list — it is everyone';
  }
  if (mode !== 'contacts' && !list.length) {
    return 'an ' + mode + ' audience needs at least one person';
  }
  return '';
}

// Viewer memory: who has viewed the account's status posts,
// from the read receipts on status@broadcast.  WhatsApp
// gives a linked device no server-side viewer list, so this
// memory (receipts seen since this process connected) is
// the whole reach of status_viewers.  Bounded like the Go
// bridge: the last 100 posts sent, the first 100 posts with
// views, up to 1000 viewers remembered per post.
const statusViewsBy = new Map(); // message_id -> Map(viewer -> first-seen ms)
const statusViewOrder = [];
const statusSentIds = new Set();
const statusSentOrder = [];

function noteStatusSent(id) {
  if (!id || statusSentIds.has(id)) return;
  statusSentIds.add(id);
  statusSentOrder.push(id);
  while (statusSentOrder.length > 100) {
    statusSentIds.delete(statusSentOrder.shift());
  }
}

function noteStatusView(id, viewer, ts) {
  if (!id || !viewer) return;
  let seen = statusViewsBy.get(id);
  if (!seen) {
    seen = new Map();
    statusViewsBy.set(id, seen);
    statusViewOrder.push(id);
  }
  if (!seen.has(viewer) && seen.size < 1000) seen.set(viewer, ts);
  while (statusViewOrder.length > 100) {
    statusViewsBy.delete(statusViewOrder.shift());
  }
}
function remember(jid, msg) {
  let arr = recentByChat.get(jid);
  if (!arr) { arr = []; recentByChat.set(jid, arr); }
  arr.push(msg);
  if (arr.length > MAX_KEEP) arr.splice(0, arr.length - MAX_KEEP);
  if (msgCache.size > 2000) {
    for (const k of msgCache.keys()) { msgCache.delete(k); if (msgCache.size < 1500) break; }
  }
}

// ── polls (parity G3): creation/vote capture + tally ──────
const pollKeyOf = (chat, id) => `${chat}|${id}`;

function notePollCreation(chat, id, creation, secret) {
  if (!creation || !id) return;
  const options = (creation.options || [])
    .map((o) => String(o?.optionName || ''));
  if (!options.length) return;
  const key = pollKeyOf(chat, id);
  if (!pollCreations.has(key) && pollCreations.size >= 200) {
    const oldest = pollCreations.keys().next().value;
    pollCreations.delete(oldest);
    pollVotes.delete(oldest);
    pollUnreadable.delete(oldest);
  }
  pollCreations.set(key, {
    question: String(creation.name || ''), options,
    secret: secret ? Buffer.from(secret) : null,
  });
}

const optionHashHex = (name) => createHash('sha256')
  .update(String(name)).digest('hex');

// decryptPollVoteMirror — Baileys 7.3.0 does NOT decrypt
// poll votes inside messages.upsert (its decryptPollVote util
// exists for apps to call themselves), so the bridge mirrors
// its exact construction: an HMAC chain over
// (msg id ‖ creator ‖ voter ‖ "Poll Vote" ‖ 0x01), then
// AES-256-GCM with the tag as the ciphertext's last 16 bytes
// and AAD `${pollMsgId}\0${voterJid}`.
function decryptPollVoteMirror(vote, ctx) {
  const toBytes = (v) => Buffer.from(String(v));
  const key0 = createHmac('sha256', Buffer.alloc(32))
    .update(Buffer.from(ctx.pollEncKey)).digest();
  const sign = Buffer.concat([
    toBytes(ctx.pollMsgId), toBytes(ctx.pollCreatorJid),
    toBytes(ctx.voterJid), toBytes('Poll Vote'),
    new Uint8Array([1]),
  ]);
  const decKey = createHmac('sha256', key0).update(sign)
    .digest();
  const payload = Buffer.from(vote.encPayload);
  const decipher = createDecipheriv('aes-256-gcm', decKey,
    Buffer.from(vote.encIv));
  decipher.setAuthTag(payload.subarray(payload.length - 16));
  decipher.setAAD(toBytes(`${ctx.pollMsgId}\u0000${ctx.voterJid}`));
  const plain = Buffer.concat([
    decipher.update(payload.subarray(0, payload.length - 16)),
    decipher.final(),
  ]);
  return proto.Message.PollVoteMessage.decode(plain);
}

function capturePollMessage(jid, m, mm) {
  try {
    const creation = mm.pollCreationMessage
      || mm.pollCreationMessageV2 || mm.pollCreationMessageV3;
    if (creation) {
      notePollCreation(jid, m.key.id, creation,
        mm.messageContextInfo?.messageSecret);
    }
    const update = mm.pollUpdateMessage;
    if (!update) return;
    const pollId = update.pollCreationMessageKey?.id;
    if (!pollId) return;
    const key = pollKeyOf(jid, pollId);
    const state = pollCreations.get(key);
    if (!state || !state.secret) {
      pollUnreadable.set(key, (pollUnreadable.get(key) || 0) + 1);
      log(`poll vote on ${pollId} not tallied: the creation ` +
        'or its secret is not in bridge memory');
      return;
    }
    const creator = jidNormalizedUser(
      update.pollCreationMessageKey.participant
      || update.pollCreationMessageKey.remoteJid || jid);
    const voter = m.key.fromMe ? meJid
      : (m.key.participant ? jidNormalizedUser(m.key.participant) : jid);
    let decoded;
    try {
      decoded = decryptPollVoteMirror(update.vote, {
        pollCreatorJid: creator, pollMsgId: pollId,
        pollEncKey: state.secret, voterJid: voter,
      });
    } catch (e) {
      // A vote that arrived but would not decrypt is an
      // UNREADABLE vote — counted as such, exactly like the
      // Go engine counts a DecryptPollVote failure, so the
      // tally's "not counted" note can fire.  Before parity
      // #16 this fell into the outer catch and vanished.
      pollUnreadable.set(key, (pollUnreadable.get(key) || 0) + 1);
      log(`poll vote on ${pollId} not tallied: decryption ` +
        `failed: ${e.message}`);
      return;
    }
    let votes = pollVotes.get(key);
    if (!votes) { votes = new Map(); pollVotes.set(key, votes); }
    const selected = (decoded.selectedOptions || [])
      .map((h) => Buffer.from(h).toString('hex'));
    // A poll update carries the voter's WHOLE current
    // selection, so an empty one is a retraction: the phone's
    // tally drops the voter entirely, and so does this one —
    // storing the empty selection would keep them counted in
    // total_voters with no vote anywhere (parity #16).
    if (selected.length === 0) votes.delete(voter);
    else votes.set(voter, selected);
  } catch (e) {
    log(`poll capture error: ${e.message}`);
  }
}

function pollResultsPayload(chat, messageId) {
  const key = pollKeyOf(chat, messageId);
  const creation = pollCreations.get(key);
  if (!creation) return null;
  const counts = creation.options.map(() => 0);
  const votes = pollVotes.get(key) || new Map();
  for (const selected of votes.values()) {
    for (const hex of selected) {
      creation.options.forEach((name, i) => {
        if (optionHashHex(name) === hex) counts[i] += 1;
      });
    }
  }
  const out = {
    question: creation.question,
    options: creation.options.map((text, i) => (
      { text, voters: counts[i] })),
    total_voters: votes.size,
  };
  const unreadable = pollUnreadable.get(key) || 0;
  if (unreadable > 0) out.unreadable_votes = unreadable;
  return out;
}

// ── Baileys helpers ──────────────────────────────────────────────────────────
// ── label memory (parity bundle #17) ─────────────────────
// The account's label definitions and associations, as the
// app-state sync shows them (labels.edit / labels.association
// events) plus this bridge's own accepted writes.  WhatsApp
// gives a linked device no label query endpoint — the sync
// is the read, so this memory is what the labels verb
// answers from, and its coverage line says exactly that.
const labelDefs = new Map();   // id -> {id, name, color?, deleted, predefined_id?}
const labelChatAssoc = new Map();  // label id -> Map(chat jid -> bool)
const labelMsgAssoc = new Map();   // "label|chat|message" -> bool

function noteLabelEdit(label) {
  if (!label || !label.id) return;
  const id = String(label.id);
  const def = labelDefs.get(id) || { id, deleted: false };
  if (label.name !== undefined) def.name = String(label.name || '');
  if (label.color !== undefined && label.color !== null) def.color = Number(label.color);
  def.deleted = !!label.deleted;
  if (label.predefinedId !== undefined && label.predefinedId !== null && label.predefinedId !== '') {
    def.predefined_id = Number(label.predefinedId);
  }
  labelDefs.set(id, def);
}

function noteLabelAssociation(association, type) {
  if (!association || !association.labelId) return;
  const labelId = String(association.labelId);
  const chat = String(association.chatId || '');
  const labeled = type === 'add';
  if (association.type === 'label_message') {
    labelMsgAssoc.set(`${labelId}|${chat}|${String(association.messageId || '')}`, labeled);
  } else {
    if (!labelChatAssoc.has(labelId)) labelChatAssoc.set(labelId, new Map());
    labelChatAssoc.get(labelId).set(chat, labeled);
  }
}

const LABELS_COVERAGE = "labels and associations this bridge has seen in the account's app-state sync since it connected — a linked device gets no label query endpoint; the sync is the read";

function labelsPayload() {
  const defs = [...labelDefs.values()]
    .sort((a, b) => String(a.id).localeCompare(String(b.id)))
    .map((d) => {
      const row = { id: d.id, name: d.name || '', deleted: !!d.deleted };
      if (d.color !== undefined) row.color = d.color;
      if (d.predefined_id !== undefined) row.predefined_id = d.predefined_id;
      return row;
    });
  const chatLabels = {};
  for (const [labelId, chats] of labelChatAssoc) {
    const on = [...chats.entries()].filter(([, v]) => v).map(([k]) => k).sort();
    if (on.length) chatLabels[labelId] = on;
  }
  const msgLabels = [];
  for (const [key, labeled] of labelMsgAssoc) {
    if (!labeled) continue;
    const i1 = key.indexOf('|');
    const i2 = key.indexOf('|', i1 + 1);
    if (i1 < 0 || i2 < 0) continue;
    msgLabels.push({ label_id: key.slice(0, i1),
                     chat: key.slice(i1 + 1, i2),
                     message_id: key.slice(i2 + 1) });
  }
  return { ok: true, labels: defs, chat_labels: chatLabels,
           message_labels: msgLabels, coverage: LABELS_COVERAGE };
}

// The catalog product shape both catalog verbs share on
// the wire: Baileys' Product record, flattened to the
// fields a chat reply can carry (image urls as a list).
function productRow(p) {
  return {
    id: String(p?.id || ''), name: String(p?.name || ''),
    description: String(p?.description || ''),
    price: typeof p?.price === 'number' ? p.price : Number(p?.price || 0),
    currency: String(p?.currency || ''),
    retailer_id: String(p?.retailerId || ''),
    url: String(p?.url || ''), hidden: !!p?.isHidden,
    availability: String(p?.availability || ''),
    image_urls: Object.values(p?.imageUrls || {}),
  };
}

const kindOf = (jid) => (jid.endsWith('@g.us') ? 'group'
  : jid.endsWith('@newsletter') ? 'channel' : 'dm');

function textOf(m) {
  const msg = m.message || {};
  // Button/list taps re-enter as the command they carry — the
  // same contract as Telegram callback taps ("/" + data), so a
  // keyboard authored once works on both platforms.
  const btnId = msg.buttonsResponseMessage?.selectedButtonId
    || msg.templateButtonReplyMessage?.selectedId
    || msg.listResponseMessage?.singleSelectReply?.selectedRowId
    || '';
  if (btnId) return `/${String(btnId).replace(/^\//, '')}`;
  const flow = msg.interactiveResponseMessage
    ?.nativeFlowResponseMessage?.paramsJson;
  if (flow) {
    try {
      const parsed = JSON.parse(flow);
      if (parsed && parsed.id) return `/${String(parsed.id).replace(/^\//, '')}`;
    } catch { /* not a button payload — fall through to text */ }
  }
  return (
    msg.conversation ||
    msg.extendedTextMessage?.text ||
    msg.imageMessage?.caption ||
    msg.videoMessage?.caption ||
    ''
  );
}

function contextInfoOf(m) {
  const msg = m.message || {};
  return msg.extendedTextMessage?.contextInfo
    || msg.imageMessage?.contextInfo
    || msg.videoMessage?.contextInfo
    || msg.ptvMessage?.contextInfo
    || msg.audioMessage?.contextInfo
    || msg.documentMessage?.contextInfo
    || msg.stickerMessage?.contextInfo
    // Button/list taps: the response's context stanza names the
    // message that carried the buttons — the live-session
    // presentation path edits THAT message in place, so a tap
    // reports it as reply_to like a quote does (Go bridge parity).
    || msg.buttonsResponseMessage?.contextInfo
    || msg.templateButtonReplyMessage?.contextInfo
    || msg.listResponseMessage?.contextInfo
    || msg.interactiveResponseMessage?.contextInfo
    || null;
}

function replyToOf(m) {
  return contextInfoOf(m)?.stanzaId || '';
}

// The reply quote's payload: the quoted message rides INSIDE the
// reply's contextInfo.quotedMessage. The stanza id alone (all
// this bridge used to send) tells the Python side THAT a message
// was quoted, never WHAT — reply-media commands (/sticker on a
// replied photo) fell back to usage text while the photo sat in
// the quote. Download the quoted media now, the only moment its
// bytes are reachable, and carry the quoted text alongside.
async function quotedPayload(m) {
  const ctx = contextInfoOf(m);
  const quoted = ctx?.quotedMessage;
  if (!quoted) return {};
  const out = {};
  // Whose message was quoted — /fakequote attributes its
  // fabricated bubble to this participant.
  if (ctx.participant) out.quoted_participant = ctx.participant;
  // The quoted message's author: contextInfo.participant is
  // WHO was replied to — reply-target commands (getpp, mod
  // doors) read it as reply_to_sender on the Python side.
  if (ctx.participant) out.quoted_sender = String(ctx.participant);
  const qtext = textOf({ message: quoted });
  if (qtext) out.quoted_text = qtext;
  const kind = mediaKindOf({ message: quoted });
  if (kind) {
    const inner = quoted.imageMessage || quoted.videoMessage
      || quoted.ptvMessage
      || quoted.audioMessage || quoted.documentMessage
      || quoted.stickerMessage || {};
    const mime = inner.mimetype || 'application/octet-stream';
    // The quoted message's identity is its stanza id: the same
    // dedup as downloadInbound (media-cache discipline) — a
    // quote of an already-downloaded message serves its file.
    const qSound = kind === 'sticker' && !!inner.audioMessage;
    const qExt = mediaExtFor(kind, inner);
    const qName = mediaCacheName(ctx.stanzaId, qExt);
    const qHit = cachedMediaRow(qName, mime, kind, qSound);
    if (qHit) {
      out.quoted_media = [qHit];
      return out;
    }
    try {
      const dlType = { image: 'image', video: 'video', video_note: 'video', voice: 'audio',
        audio: 'audio', file: 'document', sticker: 'sticker' }[kind];
      const stream = await downloadContentFromMessage(inner, dlType);
      const chunks = [];
      for await (const chunk of stream) chunks.push(chunk);
      const buf = Buffer.concat(chunks);
      if (buf.length) {
        const name = qName || `${Date.now()}-anon${qExt}`;
        const p = path.join(MEDIA_DIR, name);
        writeMediaAtomic(p, buf);
        out.quoted_media = [{ path: p, mime, kind,
          ...(qSound ? { sound: true } : {}) }];
      } else {
        out.quoted_media = [{ path: '', mime, kind,
          ...(qSound ? { sound: true } : {}) }]; // arrived, unseen
      }
    } catch (e) {
      log('quoted media download failed:', e.message);
      out.quoted_media = [{ path: '', mime, kind,
        ...(qSound ? { sound: true } : {}) }]; // arrived, unseen
    }
  }
  return out;
}

function mentionedJidOf(m) {
  const ctx = m.message?.extendedTextMessage?.contextInfo
    || m.message?.imageMessage?.contextInfo
    || m.message?.videoMessage?.contextInfo
    || m.message?.audioMessage?.contextInfo;
  const jids = ctx?.mentionedJid || [];
  return Array.isArray(jids) ? jids : [];
}

function mediaKindOf(m) {
  const msg = m.message || {};
  if (msg.imageMessage) return 'image';
  if (msg.videoMessage) return 'video';
  // A video note arrives as ptvMessage — a VideoMessage under
  // its own key, NOT videoMessage — so without this line it
  // classified as kind '' on arrival while the send side has
  // called the same form 'video_note' since bundle #10
  // (census re-grade gap, 2026-11-09). The ptvMessage key is
  // the discriminator: an ordinary video still reads 'video'.
  if (msg.ptvMessage) return 'video_note';
  if (msg.audioMessage) return msg.audioMessage.ptt ? 'voice' : 'audio';
  if (msg.documentMessage) return 'file';
  if (msg.stickerMessage) return 'sticker';
  return '';
}

// View-once media arrives wrapped (viewOnceMessage / V2 /
// V2Extension) or, in the older shape, as a media message carrying
// viewOnce=true.  Unwrap to the inner message so text/media
// extraction sees the payload, and report the flag — the personal
// surface (§15) preserves view-once media before it vanishes, and
// it can only preserve what the bridge admits it saw.
//
// Disappearing-message chats wrap EVERY payload in
// ephemeralMessage — view-once media included.  The old unwrap
// looked only at the top level, so a view-once photo sent in an
// ephemeral chat classified viewOnce:false AND its media never
// downloaded (mediaKindOf saw no top-level media either): the
// arrival was invisible to the capture surface.  The ephemeral
// container is therefore descended first — but it only changes
// the result when it leads to a view-once shape; an ordinary
// ephemeral message returns the original object untouched, so
// no other extraction behavior moves.
function unwrapViewOnce(m) {
  const raw = m.message || {};
  let msg = raw;
  while (msg.ephemeralMessage?.message) {
    msg = msg.ephemeralMessage.message;
  }
  const inner = msg.viewOnceMessage?.message
    || msg.viewOnceMessageV2?.message
    || msg.viewOnceMessageV2Extension?.message;
  if (inner) return { msg: { ...m, message: inner }, viewOnce: true };
  const media = msg.imageMessage || msg.videoMessage;
  if (media && media.viewOnce) {
    return { msg: { ...m, message: msg }, viewOnce: true };
  }
  return { msg: m, viewOnce: false };
}

// isWithheldViewOnce names the empty envelope WhatsApp sends a
// web-class companion for a view-once since November 2026
// (Baileys #2930): the content was withheld server-side before
// it arrived, so there is nothing to download — but the arrival
// itself is real. Shapes, in order:
//   - an upsert entry with key.isViewOnce and no message field;
//   - a stub whose parameters name the unavailable fanout
//     (view_once_unavailable);
//   - a viewOnceMessage wrapper whose inner message is absent.
// A bare "Message absent from node" stub with no view-once
// marker is indistinguishable from any other absent message
// and stays dropped — it carries no evidence it was view-once.
function isWithheldViewOnce(m) {
  if (!m) return false;
  if (!m.message) {
    if (m.key?.isViewOnce) return true;
    const params = m.messageStubParameters || [];
    if (params.some((p) => String(p).includes('view_once_unavailable'))) return true;
    return false;
  }
  const msg = m.message;
  for (const w of ['viewOnceMessage', 'viewOnceMessageV2', 'viewOnceMessageV2Extension']) {
    if (msg[w] && !msg[w].message) return true;
  }
  return false;
}

const EXT_MIME = {
  '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png',
  '.webp': 'image/webp', '.gif': 'image/gif', '.mp4': 'video/mp4',
  '.mov': 'video/quicktime', '.mp3': 'audio/mpeg', '.ogg': 'audio/ogg',
  '.oga': 'audio/ogg', '.wav': 'audio/wav', '.m4a': 'audio/mp4',
  '.pdf': 'application/pdf',
};

// ── media cache identity (media-cache discipline, 2026-11-08) ──
// One media identity (a WhatsApp message id) maps to ONE cache
// filename, in this bridge exactly as in the Go bridge: the full
// sanitized id (capped at 64 chars) + the media extension.  The
// old name was "<download-time-millis>-<id fragment>", which made
// every download of the same media a new file by construction —
// the Go rung's channel sweep turned that into 11.07 GB of
// duplicate channel videos on the owner's disk.  A message whose
// identity already has a complete file is SERVED, never
// re-downloaded; concurrent triggers of one identity share a
// single in-flight download.
const mediaInflight = new Map();

function mediaCacheName(idStr, ext) {
  const clean = String(idStr || '').replace(/[^a-zA-Z0-9_-]/g, '')
    .slice(0, 64);
  return clean ? clean + ext : '';
}

function mediaExtFor(kind, inner) {
  return inner.fileName?.includes('.')
    ? '.' + inner.fileName.split('.').pop().toLowerCase()
    : ({ image: '.jpg', video: '.mp4', video_note: '.mp4', voice: '.ogg', audio: '.ogg', sticker: '.webp' }[kind] || '.bin');
}

function cachedMediaRow(name, mime, kind, sound) {
  if (!name) return null;
  const p = path.join(MEDIA_DIR, name);
  try {
    const st = fs.statSync(p);
    if (st.isFile() && st.size > 0) {
      return { path: p, mime, kind,
        ...(sound ? { sound: true } : {}) };
    }
  } catch { /* not cached — the download below is the answer */ }
  return null;
}

// Write via a sibling temp + rename: a reader (the Python side
// copying a capture into the vault) never meets a half-written
// file, and a lost race serves the winner's complete file.
function writeMediaAtomic(p, buf) {
  const tmp = p + '.part';
  fs.writeFileSync(tmp, buf);
  try {
    fs.renameSync(tmp, p);
  } catch (e) {
    try { fs.unlinkSync(tmp); } catch { /* already gone */ }
    if (!fs.existsSync(p)) throw e;
  }
}

async function downloadInbound(m) {
  // Returns {path, mime, kind} — path is "" when the media arrived
  // but its bytes could not be fetched (the payload must carry the
  // trace: media arrived, unseen; the Python side stamps pathless
  // entries media_unavailable) — or null when the message carries
  // no media at all.
  const kind = mediaKindOf(m);
  if (!kind) return null;
  const inner = m.message?.imageMessage || m.message?.videoMessage
    || m.message?.ptvMessage
    || m.message?.audioMessage || m.message?.documentMessage
    || m.message?.stickerMessage || {};
  const mime = inner.mimetype || 'application/octet-stream';
  // A sound sticker (audio nested on the StickerMessage): the
  // field-26 decode patch makes it visible here, so the row
  // reports it instead of silently treating it as silent.
  const sound = kind === 'sticker' && !!inner.audioMessage;
  const ext = mediaExtFor(kind, inner);
  const name = mediaCacheName(m.key?.id, ext);
  const hit = cachedMediaRow(name, mime, kind, sound);
  if (hit) return hit;
  if (name && mediaInflight.has(name)) return mediaInflight.get(name);
  const job = (async () => {
    try {
      const buf = await downloadMediaMessage(m, 'buffer', {});
      if (!buf || !buf.length) {
        return { path: '', mime, kind,
          ...(sound ? { sound: true } : {}) };
      }
      // No identity to dedup by: the legacy timestamped name
      // keeps the bytes reachable.  Every real WhatsApp message
      // carries an id, so this is the defensive path.
      const fname = name || `${Date.now()}-anon${ext}`;
      const p = path.join(MEDIA_DIR, fname);
      writeMediaAtomic(p, buf);
      return { path: p, mime, kind,
        ...(sound ? { sound: true } : {}) };
    } catch (e) {
      log('media download failed:', e.message);
      return { path: '', mime, kind, download_error: e.message,
        ...(sound ? { sound: true } : {}) };
    }
  })();
  if (name) {
    mediaInflight.set(name, job);
    try {
      return await job;
    } finally {
      mediaInflight.delete(name);
    }
  }
  return job;
}

// ── server-confirmed pairing codes ───────────────────────────────────
// Baileys' requestPairingCode() used to be a phantom-code
// machine (upstream issue #2737, through 6.7.24 legacy and
// 7.0.0-rc14): it built the code locally, fired the
// companion_hello IQ write-only, and returned immediately — a
// server refusal landed afterwards, observed by nobody, and
// the owner was handed a code WhatsApp never registered.
//
// Baileys 7.3.0 fixed that upstream (lib/Socket/socket.js
// requestPairingCode + sendCompanionHello): the companion_hello
// goes through query(), which awaits the server's IQ result
// and throws on an error IQ; on refusal the previous
// creds.me/pairingCode are restored and re-emitted, so an
// unregistered identity is never persisted as a login.  The
// bridge therefore calls wa.requestPairingCode() directly —
// the returned promise resolves ONLY with a code the server
// accepted at stage 1, and the caller prints/broadcasts it
// strictly after that resolution.  Platform fields are
// sanitized upstream (getPairingCodePlatform: custom browser
// names fall back to Chrome / a known OS, which WhatsApp
// requires — a custom display name earns bad-request), and
// the pairing nonce is the single zero byte WA Web sends.
// Stage 2 is unchanged: when the phone enters the code, the
// server pushes link_code_companion_reg and messages-recv
// completes it from creds alone.
// ── WhatsApp connection ──────────────────────────────────────────────────────
let wa = null;
// Wave-26 department verbs (sticker_react/chat_theme/richmsg):
// registered ONCE so the bridge-side dedupe cache persists across
// commands (exactly-once on dedupe_key within this process).
const handleWave26Command = registerWave26Commands({
  getSocket: () => wa, reply, log, proto,
  generateWAMessageContent, generateWAMessageFromContent,
});
// Lazy baileys-voip media leg (whatsapp-voip.mjs): registered once,
// imports/dials NOTHING until a call_* verb arrives AND the owner set
// NM_BRIDGE_VOIP=baileys-voip. call_reject falls back to stock
// rejectCall, so anticall never depends on the media package.
// Peace-xmd ported shapes (whatsapp-peaceport.mjs): native form,
// webview, icon buttons, biz pills, admin badge, status reaction
// post, view-once album.  Registered once so form sessions and
// the dedupe cache persist across commands.
const handlePeacePortCommand = registerPeacePortCommands({
  getSocket: () => wa, reply, log, proto,
  generateWAMessageFromContent, prepareWAMessageMedia, bizNodesFor,
});
const handleVoipCommand = registerVoipCommands({
  getSocket: () => wa, broadcast, reply, log,
});
let meJid = '';
let meLid = ''; // the account's own LID (<lid>@lid) when it has one

async function connect() {
  const { state, saveCreds } = await useMultiFileAuthState(CREDS_DIR);
  const { version } = await fetchLatestBaileysVersion().catch(() => ({ version: undefined }));
  // useMultiFileAuthState is deprecated upstream in favour of
  // useSqliteAuthState, but remains supported and is what the
  // existing .creds/ sessions are stored as — migrating the
  // auth store is a session-format change, not a version bump,
  // so the file store stays until that migration is its own
  // wave.  QR codes ride connection.update (printQRInTerminal
  // is deprecated and gone from the defaults in 7.3.0).
  wa = makeWASocket({
    auth: state,
    ...(version ? { version } : {}),
  });
  wa.ev.on('creds.update', saveCreds);

  // LID <-> phone-number mapping (Baileys lid-mapping.update
  // on LID-migrated builds; absent event on older builds is
  // harmless — the sender-alt on message keys still rides).
  // Closed shape only: the two ids, nothing else from the
  // payload.  The Python gateway attests through its
  // coordinator; this bridge never merges anyone itself.
  try {
    wa.ev.on('lid-mapping.update', (u) => {
      try {
        const lid = jidNormalizedUser(String(u?.lid || ''));
        const pn = jidNormalizedUser(String(u?.pn || ''));
        if (lid.endsWith('@lid')
            && pn.endsWith('@s.whatsapp.net')) {
          broadcast({ type: 'lid_mapping', lid, pn });
        }
      } catch { /* mapping feed never kills the socket */ }
    });
  } catch { /* older Baileys: no such event */ }

  // Pairing-code stability: Baileys rotates the qr ref roughly every
  // 20s while unregistered, and EVERY pairing-code request mints a
  // new code and kills the previous one.  Requesting on every qr
  // event therefore invalidated the code the owner was typing
  // mid-entry (WhatsApp: "Couldn't link device").  One request per
  // socket session: these flags live in this connect() closure, so a
  // reconnect (new socket) re-arms exactly one request, and 'open'
  // or 'close' clears them — never a second request while a code
  // is outstanding on this socket.  And the one request is
  // Baileys 7.3.0's server-confirmed requestPairingCode (see
  // above): nothing is printed until WhatsApp has accepted the
  // code at stage 1.
  let pairingCodeRequested = false;
  let pairingCodeIssued = false;

  wa.ev.on('connection.update', (u) => {
    const { connection, lastDisconnect, qr } = u;
    if (qr) {
      if (PAIRING_CODE && PAIRING_NUMBER) {
        // Pairing-code login: an 8-char code the owner types into the phone.
        if (!pairingCodeRequested) {
          pairingCodeRequested = true;
          wa.requestPairingCode(PAIRING_NUMBER).then(
            (code) => {
              pairingCodeIssued = true;
              log(`PAIRING CODE for +${PAIRING_NUMBER}: ${code} (type into WhatsApp > Linked Devices)`);
              broadcast({ type: 'pairing_code', data: code });
            },
            (e) => log('pairing code request failed:', e?.message || e),
          );
        }
        // else: a code is already outstanding on this socket — the
        // rotating qr ref is NOT a reason to mint a replacement.
      } else {
        log('QR received — scan with WhatsApp (Linked Devices).');
        try { qrcode.generate(qr, { small: true }); } catch { /* ignore */ }
        broadcast({ type: 'qr', data: qr });
      }
    }
    if (connection === 'open') {
      pairingCodeRequested = false;
      pairingCodeIssued = false;
      meJid = jidNormalizedUser(wa.user?.id || '');
      // Baileys exposes the account's own LID on the same user
      // object (creds.me.lid) for LID-migrated accounts — the
      // adapter needs it to recognise the self-chat, which
      // WhatsApp addresses by LID there, not by phone JID.
      meLid = wa.user?.lid ? jidNormalizedUser(wa.user.lid) : '';
      connState = 'open';
      lastOpenAt = Date.now();
      if (terminalReason) {
        // A previous park is cleared by a genuinely successful (re)connect —
        // e.g. after the owner re-scanned and restarted.
        log('connected after park — clearing terminal state:', terminalReason);
      }
      terminalReason = null;
      reconnectAttempt = 0; // healthy connection resets the backoff ladder
      nextRetryAt = 0;
      if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null; }
      saveReconnectState();
      log('connected as', meJid);
      broadcastStatus('open');
      // Presence re-assert (§15): a wanted presence outlives
      // the socket that carried it — re-send it on every open
      // so always-online survives reconnects with no Python
      // beat having to notice first. Best-effort: the beat
      // remains the backstop.
      if (lastPresenceState) {
        wa.sendPresenceUpdate(lastPresenceState).catch(
          (e) => log('presence re-assert on open failed:',
                     e?.message || e));
      }
    }
    if (connection === 'close') {
      const code = lastDisconnect?.error?.output?.statusCode;
      // A pairing WhatsApp itself ended: a code was issued on this
      // socket, the link never landed (creds unregistered — a
      // registered socket's routine 515 restart / later logout is
      // not this), and the close is terminal under the policy
      // table (STOP: 401/500/440/411/403 — the bridge parks, no
      // fresh code is coming).  Name it on its own line so the
      // supervisor can tell the owner the truth and stop showing
      // the dead code.  Transient closes (RETRY: 428/408/503 and
      // 515 restartRequired) stay silent here — the reconnect
      // issues a fresh code on the new socket, which supersedes.
      if (PAIRING_CODE && pairingCodeIssued && !state.creds.registered) {
        const verdict = classifyDisconnect(code);
        if (verdict.action === ACTION.STOP) {
          log(`PAIRING LINK FAILED: ${verdict.label} (code ${code ?? 'n/a'})`);
        }
      }
      pairingCodeRequested = false;
      pairingCodeIssued = false;
      onConnectionClosed(code, lastDisconnect?.error);
    }
  });

  // Delivery receipts: sent → delivered → read, per message stanza.
  // Only broadcast; the Python adapter tracks them per message id.
  wa.ev.on('messages.update', (updates) => {
    try {
      const byChat = new Map();
      for (const u of updates || []) {
        const status = u?.update?.status;
        if (status === undefined || status === null) continue;
        const kind = status >= 4 ? 'read' : status >= 3 ? 'delivered' : '';
        if (!kind) continue;
        const jid = jidNormalizedUser(u?.key?.remoteJid || '');
        if (!jid) continue;
        // A read on the status broadcast chat IS a status
        // view (parity #13): the update key's participant
        // is the viewer.  Remember it — the only viewer
        // record a linked device ever gets.  The owner's
        // own views are not views of their status.
        if (kind === 'read' &&
            String(u?.key?.remoteJid || '') === 'status@broadcast') {
          const viewer = jidNormalizedUser(
            u?.key?.participant || '');
          if (viewer && viewer !== meJid && u.key?.id) {
            noteStatusView(String(u.key.id), viewer, Date.now());
          }
        }
        let bucket = byChat.get(jid);
        if (!bucket) { bucket = { delivered: new Set(), read: new Set() }; byChat.set(jid, bucket); }
        const id = u.key?.id || '';
        if (id) bucket[kind].add(id);
      }
      for (const [jid, bucket] of byChat) {
        for (const kind of ['delivered', 'read']) {
          const ids = [...bucket[kind]];
          if (ids.length) broadcast({ type: 'receipt', chat: jid, ids, kind });
        }
      }
    } catch (e) {
      log('receipt handler error:', e?.message || e);
    }
  });

  // Incoming call offers (chat & privacy wave): forwarded,
  // never acted on here — rejection is the owner's anticall
  // toggle, decided on the Python side like every other
  // personal-surface act.  Baileys is a signaling observer: it
  // can see offers and reject them, nothing more.
  wa.ev.on('call', (calls) => {
    try {
      for (const c of calls || []) {
        if (!c || c.status !== 'offer') continue;
        broadcast({ type: 'call_offer', id: c.id || '',
          from: jidNormalizedUser(c.from || c.chatId || ''),
          video: !!(c.isVideo || c.video),
          group: !!(c.isGroup || c.group),
          ts: c.date ? new Date(c.date).getTime() : Date.now() });
      }
    } catch (e) {
      log('call handler error:', e?.message || e);
    }
  });

  // Labels (parity bundle #17): Baileys surfaces the
  // account's label state as app-state events — definitions
  // on labels.edit, chat/message associations on
  // labels.association.  There is no label query endpoint
  // for a linked device; the bridge records what the sync
  // shows it, and the labels verb answers from that memory.
  wa.ev.on('labels.edit', (label) => {
    try { noteLabelEdit(label); } catch (e) {
      log('labels.edit handler error:', e?.message || e);
    }
  });
  wa.ev.on('labels.association', ({ association, type }) => {
    try { noteLabelAssociation(association, type); }
    catch (e) {
      log('labels.association handler error:', e?.message || e);
    }
  });

  wa.ev.on('messages.upsert', async ({ messages, type }) => {
    for (const m of messages) {
      try {
        const jid = jidNormalizedUser(m.key.remoteJid || '');
        if (!jid) continue;
        const tsMs = Number(m.messageTimestamp || Date.now() / 1000) * 1000;
        if (isWithheldViewOnce(m)) {
          // Empty envelope (Nov 2026): WhatsApp withheld the
          // view-once content from this web-class companion
          // before it arrived (Baileys #2930). There is nothing
          // to download — but the arrival itself is real, and
          // the Python side journals it as a withheld arrival
          // so /vv can name it instead of reporting zero rows.
          // Evidentiary, not conversation: like status posts,
          // it proceeds from any upsert type.
          const actorId = m.key.participant
            ? jidNormalizedUser(m.key.participant) : jid;
          broadcast({ type: 'view_once_withheld',
            id: m.key.id || '',
            chat: { id: jid, kind: kindOf(jid) },
            from: { id: actorId, name: m.pushName || '' },
            ts: tsMs });
          continue;
        }
        if (!m.message) continue;
        // Non-'notify' upserts ('append': history sync and
        // reconnect catch-up) are NOT conversation — flooding
        // the runtime with backlog is exactly what this filter
        // exists to prevent.  But status posts ride the same
        // backlog: a status posted while the bridge was down
        // arrives ONLY as 'append', and dropping it whole left
        // the status family (viewing / saving / reacting) dead
        // for every post the live 'notify' path missed (truth
        // pass, 2026-11-07).  Status posts proceed from a
        // non-notify upsert; the status branch below handles
        // them and `continue`s.
        //
        // The owner's OWN messages ride the same backlog
        // (wave 18): a /help typed in the WhatsApp self-chat on
        // the phone syncs to this linked device as an 'append'
        // fromMe upsert, and this filter dropped it whole —
        // total silence on the owner's command seat, while the
        // Telegram surfaces answered. Fresh own messages
        // therefore proceed too, into the own_message branch
        // below: the adapter dedupes by platform id across
        // branches (exactly once), stamps anything older than
        // its stale window observed-never-answered, and
        // persist-onlys Devon's own reply echoes. The freshness
        // bound here is only the anti-flood gate for history
        // sync replaying months of own typing at pairing; the
        // adapter's stale stamp is the answering gate.
        const ownFresh = Boolean(m.key.fromMe)
          && tsMs <= Date.now() + 60_000
          && Date.now() - tsMs < 15 * 60_000;
        if (type !== 'notify' && jid !== 'status@broadcast'
            && !ownFresh) {
          continue;
        }
        const actorId = m.key.participant
          ? jidNormalizedUser(m.key.participant) : jid;
        // Protocol messages are not conversation: a REVOKE (type 0)
        // is a delete-for-everyone, a MESSAGE_EDIT (type 14) is an
        // edit.  Broadcast them as the evidentiary feeds the Python
        // adapter already carries ({type:'revoke'|'edit'}) — group
        // defense sensors and the DM antidelete surface both read
        // from these, and neither can see what the bridge drops.
        const proto = m.message?.protocolMessage;
        if (proto) {
          const targetId = proto.key?.id || '';
          if (targetId && proto.type === 0) {
            broadcast({ type: 'revoke', id: targetId,
              chat: { id: jid, kind: kindOf(jid) },
              from: { id: actorId }, ts: tsMs });
          } else if (targetId && proto.type === 14) {
            broadcast({ type: 'edit', id: targetId,
              chat: { id: jid, kind: kindOf(jid) },
              from: { id: actorId, name: m.pushName || '' },
              text: textOf({ ...m, message: proto.editedMessage || {} }),
              ts: tsMs });
          }
          continue;
        }
        // Status reaction taps (peaceport): a viewer's tap on a
        // reaction-sticker status — or a plain emoji reaction to
        // one — arrives at status@broadcast and is NOT a status
        // post; broadcasting it as one fed the saving surface an
        // empty post and dropped the tap whole.
        if (jid === 'status@broadcast' && !m.key.fromMe) {
          const tap = handlePeacePortCommand.parseStatusReaction(m);
          if (tap) {
            broadcast({ type: 'status_reaction',
              id: m.key.id || '',
              from: { id: jidNormalizedUser(tap.from),
                name: m.pushName || '' },
              emoji: tap.emoji, status_id: tap.statusId,
              kind: tap.kind, ts: tsMs });
            continue;
          }
        }
        // Native form answers (peaceport): the a2ui_form reply is
        // not conversation text — surface it as its own event
        // with the session's labels when the form is still known;
        // an expired/unknown session still broadcasts
        // (known:false), never a silent drop.
        if (!m.key.fromMe) {
          const answer = handlePeacePortCommand.parseFormAnswer(m);
          if (answer
              && handlePeacePortCommand.sessions.markSeen(m.key.id)) {
            const meta = handlePeacePortCommand.sessions
              .get(answer.session);
            broadcast({ type: 'native_form_answer',
              id: m.key.id || '',
              chat: { id: jid, kind: kindOf(jid) },
              from: { id: actorId, name: m.pushName || '' },
              session: answer.session,
              known: !!meta,
              title: meta?.title || '',
              labels: meta?.labels || {},
              answers: answer.answers, ts: tsMs });
            continue;
          }
        }
        const unwrapped = unwrapViewOnce(m);
        const mm = unwrapped.msg;
        // Poll memory (parity G3): creations teach the bridge
        // a poll's option names; votes arrive encrypted and
        // are tallied as they decrypt. The capture is a side
        // ledger — the message itself flows on untouched.
        capturePollMessage(jid, m, mm);
        // Status posts: not conversation either — they are the
        // status-saving surface's feed (§15).  The account's OWN
        // statuses are skipped (saving a man's own posts back to
        // him is noise); everyone else's ride out as status_post
        // events with their media already downloaded.
        if (jid === 'status@broadcast') {
          if (m.key.fromMe) continue;
          const media = await downloadInbound(mm);
          // The poster's alternate addressing form (gapfix166):
          // Baileys keys carry participantAlt when WhatsApp
          // mapped the author across the LID <-> phone forms —
          // the adapter needs it alongside the id, because a
          // status keyed under one form while the receipt
          // carries the other is a silent no-op.  Absent on
          // keys without an alternate form; the Go bridge
          // emits the same shape as from.alt.
          const posterAlt = m.key.participantAlt
            ? jidNormalizedUser(m.key.participantAlt) : '';
          broadcast({ type: 'status_post', id: m.key.id || '',
            from: { id: actorId, name: m.pushName || '',
              ...(posterAlt ? { alt: posterAlt } : {}) },
            text: textOf(mm), media: media ? [media] : [],
            view_once: unwrapped.viewOnce, ts: tsMs });
          continue;
        }
        // Own outgoing messages (shared-account mode): forward as
        // informational own_message events so the bot can track the
        // owner's replies (double-reply discipline, per-chat profile).
        // Never processed as inbound — the brain stays silent on them.
        if (m.key.fromMe) {
          // Parity with the Go bridge's own_message (wave 18):
          // carry the sender identity, the full message key, and
          // downloaded media. The adapter's self-chat verdict
          // keys off the sender being the chat peer when status
          // identity is missing/stale — without `from`/`key` a
          // LID self-chat on this engine was unrecognisable and
          // the owner's typing fell to persist-only silence;
          // without media, a self-chat photo arrived as an empty
          // turn. In a DM the sender is this account (meJid, or
          // the chat itself when it is the self-chat under
          // either identity); in a group it is the participant.
          const ownSenderId = m.key.participant
            ? jidNormalizedUser(m.key.participant)
            : (jid === meJid || jid === meLid ? jid : meJid);
          const ownMedia = await downloadInbound(mm);
          const ownOut = {
            type: 'own_message',
            id: m.key.id || '',
            chat: { id: jid, kind: kindOf(jid), title: chatTitles.get(jid) || '' },
            from: { id: ownSenderId, name: m.pushName || '' },
            key: m.key,
            text: textOf(mm),
            media: ownMedia ? [ownMedia] : [],
            reply_to: replyToOf(mm),
            view_once: unwrapped.viewOnce,
            ts: tsMs,
            ...(await quotedPayload(mm)),
          };
          remember(jid, { ...ownOut, incoming: false, sender: '', key: m.key });
          broadcast(ownOut);
          continue;
        }
        const senderId = actorId;
        const kind = kindOf(jid);
        let title = chatTitles.get(jid) || '';
        if (kind === 'group' && !title) {
          try {
            const meta = await wa.groupMetadata(jid);
            title = meta.subject || '';
            chatTitles.set(jid, title);
          } catch { /* ignore */ }
        }
        if (kind === 'channel' && !title) {
          // A channel post's author IS the channel — no push
          // name to fall back to. The newsletter metadata
          // carries the channel's real name; cache it like a
          // group's subject. Guarded: a Baileys build without
          // the verb leaves the title to the JID fallback.
          try {
            if (typeof wa.newsletterMetadata === 'function') {
              const meta = await wa.newsletterMetadata('jid', jid);
              title = (meta && meta.name) || '';
              if (title) chatTitles.set(jid, title);
            }
          } catch { /* ignore */ }
        }
        if (!title) title = m.pushName || senderId.split('@')[0];
        else if (kind === 'dm') chatTitles.set(jid, m.pushName || title);
        const media = await downloadInbound(mm);
        // @-mention of this account (groups): drives the brain's
        // should-speak-in-group exactly like Telegram mentions.
        const mentioned = mentionedJidOf(mm).some(
          (j) => jidNormalizedUser(String(j)) === meJid);
        // Sender alt (LID <-> PN) + shared contact card:
        // identity evidence for the gateway doors, closed
        // shapes only.  Contact phone is extracted from
        // the vCard TEL here so the raw card (emails,
        // addresses, notes) never rides the wire.
        // Exclusive alt pairing: participant alt pairs
        // with the participant sender, remoteJidAlt with
        // the DM peer — never cross-paired in groups.
        const senderAlt = m.key.participant
          ? (m.key.participantAlt
            ? jidNormalizedUser(m.key.participantAlt) : '')
          : (m.key.remoteJidAlt
            ? jidNormalizedUser(m.key.remoteJidAlt) : '');
        // mm is the WAMessage; content lives under
        // mm.message, possibly wrapped (ephemeral /
        // viewOnce / documentWithCaption).
        let inner = mm.message || {};
        for (let i = 0; i < 4; i++) {
          const next = inner.ephemeralMessage?.message
            || inner.viewOnceMessage?.message
            || inner.viewOnceMessageV2?.message
            || inner.viewOnceMessageV2Extension?.message
            || inner.documentWithCaptionMessage?.message;
          if (!next) break;
          inner = next;
        }
        const cardMsgs = inner.contactMessage
          ? [inner.contactMessage]
          : (inner.contactsArrayMessage?.contacts || []);
        const contacts = cardMsgs.slice(0, 8).map((c) => {
          const vcard = String(c.vcard || '')
            .replace(/\r\n[ \t]/g, '');
          const tels = [...vcard.matchAll(
            /TEL[^:\r\n]*:([^\r\n]+)/gi)]
            .map((t) => t[1].split(';')[0]
              .replace(/[^+\d]/g, ''))
            .filter((t) => t.replace(/\D/g, '').length
              >= 10);
          return {
            name: String(c.displayName || '').slice(0, 120),
            phone: (tels[0] || '').slice(0, 32),
          };
        }).filter((c) => c.phone);
        const contact = contacts[0] || null;
        const out = {
          type: 'message',
          id: m.key.id || '',
          chat: { id: jid, kind, title },
          from: { id: senderId, name: m.pushName || '',
            ...(senderAlt ? { alt: senderAlt } : {}) },
          ...(contacts.length ? { contacts } : {}),
          // The message's full original key (gapfix166): the
          // adapter stamps it on the delivered message so a
          // reaction to it can carry the key WhatsApp assigned
          // instead of rebuilding it from this bridge's
          // in-memory cache — a restart, an old message, or a
          // message that arrived while the bridge was down all
          // refused honestly before.  Baileys' own key object,
          // serialized as-is (remoteJid/id/participant/
          // participantAlt/fromMe).
          key: m.key,
          text: textOf(mm),
          media: media ? [media] : [],
          reply_to: replyToOf(mm),
          mentioned,
          // The full mention payload (chat & privacy wave — the
          // antitag sensor counts it; additive, the Python
          // envelope already reads a "mentions" list).
          mentions: mentionedJidOf(mm).map(String),
          view_once: unwrapped.viewOnce,
          ts: tsMs,
          ...(await quotedPayload(mm)),
        };
        if (m.key.id) {
          // Cache for quoted replies without the raw
          // vCard: contact digits are identity evidence
          // for one gateway door, not bridge memory.
          const cached = contacts.length
            ? { ...m, message: { ...inner,
                contactMessage: undefined,
                contactsArrayMessage: undefined } }
            : m;
          msgCache.set(m.key.id, cached);
        }
        const { contacts: _cards, ...remembered } = out;
        remember(jid, { ...remembered,
          from: { id: senderId, name: m.pushName || '' },
          incoming: true, sender: m.pushName || '',
          key: m.key });
        broadcast(out);
      } catch (e) {
        log('upsert handler error:', e.message);
      }
    }
  });
}

// ── command handlers ─────────────────────────────────────────────────────────
function extOf(p) {
  const i = p.lastIndexOf('.');
  return i >= 0 ? p.slice(i).toLowerCase() : '';
}

// ── authored keyboards (buttons completion, 2026-11-08) ──────────
// One keyboard contract serves text sends, media sends and edits,
// on BOTH bridges (the Go bridge builds the same shapes): rows of
// [label, command] flatten in authored order; the quick_reply form
// is an InteractiveMessage carrying a NativeFlow button set — at
// most three native buttons per message; the list form
// (buttons_style === 'list') is a ListMessage — at most ten rows
// TOTAL per message (Meta's cap, not ten per section) — whose
// rows carry the commands as row ids, taps returning through the
// same ListResponseMessage mapping as everything else. A keyboard
// wider than its form's ceiling PAGINATES (button pagination,
// 2026-12-11): several messages, each inside the ceiling, titled
// "Actions i/n", the body on page one and "continued i/n" after —
// a 44-button shop is five ListMessages (10,10,10,10,4), never
// one 44-row ListMessage. buttons_overflow === 'text' keeps the
// old shape (first page tappable, overflow as "• label — /cmd"
// body lines) and buttons_page_size pages more finely, clamped
// to the ceiling. buttons_style === 'text' degrades the WHOLE
// keyboard to copyable text lines on purpose — the evidence
// ladder's last rung. A refused first page likewise degrades the
// WHOLE keyboard to text lines, and the reply names what
// actually went out: buttons_form, buttons_pages, message_ids
// (every page) and message_id (the first) — never a silent drop.
function flattenButtons(buttons) {
  const flat = [];
  for (const row of buttons || []) {
    for (const b of row || []) {
      if (Array.isArray(b) && b.length >= 2) {
        flat.push([String(b[0]), String(b[1])]);
      }
    }
  }
  return flat;
}

// The command rides WhatsApp monospace (```/cmd```) so it is
// individually long-press-copyable, not buried in the line
// (owner order 2026-12-11).
// Internal next/back nav data (wa_page <key> <n>) is adapter
// plumbing, never user copy (wave 48): a text degradation of a
// nav page must drop the nav buttons, not print the token.
const isNavData = (id) =>
  /^\/?wa_page\s+[0-9A-Za-z_-]+\s+\d+$/.test(String(id).trim());
const buttonLines = (items) => items
  .filter(([, id]) => !isNavData(id))
  .map(([label, id]) =>
    `• ${label} — \`\`\`/${String(id).replace(/^\//, '')}\`\`\``)
  .join('\n');

// The per-message ceilings WhatsApp imposes, mirrored from
// nomorals/social/chat/button_pagination.py.
const LIST_PAGE_MAX = 10; // ListMessage rows TOTAL (Meta's cap)
const NATIVE_PAGE_MAX = 3; // NativeFlow quick_reply buttons

// The effective page size for a form: the caller's
// buttons_page_size clamped to the ceiling, absent/0/garbage
// meaning the ceiling itself.
function buttonPageSize(form, req) {
  const ceiling = form === 'list' ? LIST_PAGE_MAX : NATIVE_PAGE_MAX;
  const size = parseInt(req?.buttons_page_size, 10);
  if (!Number.isFinite(size) || size <= 0 || size > ceiling) {
    return ceiling;
  }
  return size;
}

// 'text' only when explicitly asked; else 'paginate'.
function buttonOverflow(req) {
  return req?.buttons_overflow === 'text' ? 'text' : 'paginate';
}

// The buttons_overflow === 'text' shape for either form: the
// first page (pageSize buttons) stays tappable and the rest
// fold into the body/description as "• label — /cmd" lines, so
// the send is exactly one page — the shape the Python planner
// (plan_pages) journals for text overflow, list included.
// Exported for the fake-leg tests.
export function splitTextOverflow(body, flat, pageSize) {
  const size = Math.max(1, pageSize || 1);
  const page = flat.slice(0, size);
  const rest = flat.slice(size);
  let text = body || '';
  if (rest.length) {
    text += (text ? '\n' : '') + buttonLines(rest);
  }
  return { page, body: text };
}

function chunkButtons(flat, size) {
  const pages = [];
  const step = Math.max(1, size || 1);
  for (let start = 0; start < flat.length; start += step) {
    pages.push(flat.slice(start, start + step));
  }
  return pages;
}

const pageTitle = (index, total) => `Actions ${index}/${total}`;
const continuedBody = (index, total) => `continued ${index}/${total}`;

// Stamp the pagination verdict on the primary sent message;
// the reply handler surfaces it as buttons_form /
// buttons_pages / message_ids.
function attachButtonsMeta(sent, form, pages, ids) {
  if (!sent) return sent;
  sent.buttonsForm = form;
  sent.buttonsPages = pages;
  sent.messageIds = ids;
  return sent;
}

// The <biz> binary node WhatsApp requires BESIDE an interactive /
// list message: receivers show no buttons without it — the
// protobuf alone is not enough.  Baileys 7.3.0 grew
// getBizNodeForMessage for exactly this and its sendMessage
// adds the node itself, but this bridge relays raw content
// (relayMessage adds nothing), so the node is built here from
// upstream's own helper — one definition of the shape, ours
// only adds the envelope unwrap upstream misses (an edit's
// protocolMessage.editedMessage) and the private-chat bot node
// official clients emit (groups do not carry it).
// Interactive: biz > interactive[type=native_flow v=1] >
// native_flow[v=9 name=mixed]; list: biz > list[type=product_list
// v=2] — 7.3.0's correction: receivers drop a list without the
// node, and the server does not deliver one sent with the old
// type=single_select (it can answer error 405).  A raw
// buttonsMessage is never built here (7.3.0 refuses to send
// one at all); buttons ride interactiveMessage/native_flow.
export function bizNodesFor(chat, content) {
  // Unwrap every envelope an interactive/list message can ride
  // inside (edit, view-once, ephemeral, captioned document):
  // the <biz> node is required beside the stanza whatever wrap
  // carries it, and checking only the top level silently
  // dropped it for wrapped sends (wave 68 audit).
  let inner = content;
  for (let depth = 0; depth < 6 && inner; depth++) {
    const next = inner.protocolMessage?.editedMessage
      || inner.viewOnceMessage?.message
      || inner.viewOnceMessageV2?.message
      || inner.ephemeralMessage?.message
      || inner.documentWithCaptionMessage?.message;
    if (!next) break;
    inner = next;
  }
  let biz = null;
  try {
    biz = getBizNodeForMessage(inner) || null;
  } catch { biz = null; }
  if (!biz && inner?.interactiveMessage) {
    biz = { tag: 'biz', attrs: {}, content: [{
      tag: 'interactive',
      attrs: { type: 'native_flow', v: '1' },
      content: [{ tag: 'native_flow',
                  attrs: { v: '9', name: 'mixed' } }],
    }] };
  } else if (!biz && inner?.listMessage) {
    biz = { tag: 'biz', attrs: {}, content: [{
      tag: 'list', attrs: { type: 'product_list', v: '2' },
    }] };
  }
  if (!biz) return [];
  const nodes = [biz];
  if (!String(chat).endsWith('@g.us')) {
    nodes.push({ tag: 'bot', attrs: { biz_bot: '1' } });
  }
  return nodes;
}

// Relay one generated content message (interactive/list/edit
// shapes Baileys' sendMessage does not build directly).
async function relayContent(chat, content, opts) {
  const waMsg = await generateWAMessageFromContent(
    chat, content, opts || {});
  const additionalNodes = bizNodesFor(chat, content);
  await wa.relayMessage(chat, waMsg.message, {
    messageId: waMsg.key.id,
    ...(additionalNodes.length ? { additionalNodes } : {}),
  });
  return waMsg;
}

// Send one keyboard in its requested form, paging past the
// form's ceiling. Returns {first, ids, pages, form}. A failure
// on the FIRST page throws (nothing landed; the caller degrades
// the whole keyboard to text). A failure on a later page sends
// the remaining buttons as text lines instead — earlier pages
// already landed, so failing would invite a duplicate retry.
async function sendButtonPages(chat, {
  body, flat, style, overflow, pageSize, opts,
  startIndex = 1, totalPages = null,
}) {
  if (style === 'text') {
    const text = (body || '') + (body ? '\n' : '')
      + buttonLines(flat);
    const sent = await wa.sendMessage(chat, { text }, opts || {});
    return {
      first: sent, ids: [sent?.key?.id || ''], pages: 1,
      form: 'text',
    };
  }
  const form = style === 'list' ? 'list' : 'interactive';
  if (form === 'list' && overflow === 'text') {
    const split = splitTextOverflow(body || '', flat, pageSize);
    const sent = await relayContent(chat, {
      listMessage: buildListMessage(
        split.body, split.page, pageTitle(1, 1)),
    }, opts);
    return {
      first: sent, ids: [sent?.key?.id || ''], pages: 1, form,
    };
  }
  if (form === 'interactive' && overflow === 'text') {
    const sent = await relayContent(chat, {
      interactiveMessage: buildInteractive(
        body || '', flat.slice(0, pageSize), null,
        flat.slice(pageSize)),
    }, opts);
    return {
      first: sent, ids: [sent?.key?.id || ''], pages: 1, form,
    };
  }
  const chunks = chunkButtons(flat, pageSize);
  const total = totalPages || (startIndex + chunks.length - 1);
  const ids = [];
  let first = null;
  for (let i = 0; i < chunks.length; i++) {
    const index = startIndex + i;
    const pageBody = i === 0 ? (body || '')
      : continuedBody(index, total);
    const content = form === 'list'
      ? {
        listMessage: buildListMessage(
          pageBody, chunks[i], pageTitle(index, total)),
      }
      : {
        interactiveMessage: buildInteractive(pageBody, chunks[i]),
      };
    try {
      const sent = await relayContent(
        chat, content, i === 0 ? opts : {});
      if (!first) first = sent;
      ids.push(sent?.key?.id || '');
    } catch (err) {
      // Nothing landed AND this call owns page one: throw so
      // the caller degrades the whole keyboard. A continuation
      // call (startIndex > 1) must never throw — page one
      // already landed (a media header, an edit), so its
      // remainder degrades to text lines here instead.
      if (!ids.length && startIndex <= 1) throw err;
      const rest = flat.slice(i * pageSize);
      try {
        const sent = await wa.sendMessage(
          chat, { text: buttonLines(rest) });
        ids.push(sent?.key?.id || '');
      } catch { /* landed pages stand; remainder is lost loudly in the log below */ }
      log('button page', index, 'of', total, 'failed (',
        String(err?.message || err),
        '); remainder sent as text lines');
      break;
    }
  }
  return { first, ids, pages: total, form };
}

// A media send's list-form keyboard follow-up: paginated
// ListMessages, degrading the whole keyboard to text lines if
// the first page is refused (the media already landed).
async function sendListFollowups(chat, body, flat, req) {
  try {
    return await sendButtonPages(chat, {
      body, flat, style: 'list',
      overflow: buttonOverflow(req),
      pageSize: buttonPageSize('list', req),
    });
  } catch {
    const sent = await wa.sendMessage(
      chat, { text: buttonLines(flat) });
    return {
      first: sent, ids: [sent?.key?.id || ''], pages: 1,
      form: 'text',
    };
  }
}

// The NativeFlow quick_reply message for (body, flat page). An
// optional headerMedia ({imageMessage|videoMessage|
// documentMessage}, from prepareWAMessageMedia) attaches the
// uploaded media as the interactive header — media sends.
// overflowButtons ride the body as text lines (the
// buttons_overflow === 'text' shape); a page wider than three
// likewise folds its excess into lines rather than dropping it.
export function buildInteractive(body, flat, headerMedia, overflowButtons) {
  const IM = proto.Message.InteractiveMessage;
  const native = flat.slice(0, 3);
  const overflow = [...(overflowButtons || []), ...flat.slice(3)];
  let text = body || '';
  if (overflow.length) {
    text += (text ? '\n' : '') + buttonLines(overflow);
  }
  const flowButtons = native.map(([label, id]) =>
    IM.NativeFlowMessage.NativeFlowButton.create({
      name: 'quick_reply',
      buttonParamsJson: JSON.stringify({
        id, display_text: [...label].slice(0, 25).join(''),
      }),
    }));
  const fields = {
    body: IM.Body.create({ text }),
    nativeFlowMessage: IM.NativeFlowMessage.create({
      buttons: flowButtons, messageVersion: 3,
    }),
  };
  if (headerMedia) {
    fields.header = IM.Header.create({
      hasMediaAttachment: true, ...headerMedia,
    });
  }
  return IM.create(fields);
}

// ONE page of the LIST form: a single section of at most ten
// rows (Meta's cap is 10 rows TOTAL — callers chunk first),
// row titles truncated at 24 chars (the client's row title
// budget), the body text as the list description, the page's
// "Actions i/n" title on the message and its section.
export function buildListMessage(body, flat, title) {
  const LM = proto.Message.ListMessage;
  const heading = title || pageTitle(1, 1);
  return LM.create({
    title: heading,
    description: body || '',
    buttonText: 'Choose',
    listType: LM.ListType.SINGLE_SELECT,
    sections: [{
      title: heading,
      rows: flat.map(([label, id]) => ({
        rowId: id, title: [...label].slice(0, 24).join(''),
      })),
    }],
  });
}


// ── authored interactive verbs (wave 68) ─────────────────────────
// send_list / send_buttons / send_flow existed only Python-side:
// neither bridge implemented them, so authored list/CTA/flow
// sends died "unknown cmd" live. These builders carry the
// authored shapes whole (sections + descriptions, CTA kinds,
// flow params) through relayContent, so the <biz> node rides
// exactly like a keyboard send. A refused list/buttons relay
// degrades to text lines naming buttons_form=text (that send's
// route failure); a refused flow throws — no text lookalike.
export function buildNativeFlow(body, flowButtons) {
  const IM = proto.Message.InteractiveMessage;
  return IM.create({
    body: IM.Body.create({ text: body || '' }),
    nativeFlowMessage: IM.NativeFlowMessage.create({
      buttons: flowButtons.map(([name, params]) =>
        IM.NativeFlowMessage.NativeFlowButton.create({
          name, buttonParamsJson: JSON.stringify(params),
        })),
      messageVersion: 3,
    }),
  });
}

function authoredButtonLines(buttons) {
  return (buttons || []).map((b) => {
    if (b.kind === 'url') return `• ${b.title} — ${b.url}`;
    if (b.kind === 'call') return `• ${b.title} — ${b.phone}`;
    if (b.kind === 'copy_code') {
      return `• ${b.title} — \`\`\`${b.code}\`\`\``;
    }
    return `• ${b.title} — \`\`\`/${String(b.id).replace(/^\//, '')}\`\`\``;
  }).join('\n');
}

async function cmdSendList(req) {
  const sections = Array.isArray(req.sections) ? req.sections : [];
  const rows = sections.flatMap((sec) => sec?.rows || []);
  if (!req.chat || !String(req.body || '').trim()
      || !rows.length || rows.length > 10) {
    throw new Error('send_list needs chat, body and 1..10 rows');
  }
  const LM = proto.Message.ListMessage;
  const listMessage = LM.create({
    title: String(req.title || ''),
    description: String(req.body || ''),
    buttonText: String(req.button_text || 'Choose').slice(0, 20),
    listType: LM.ListType.SINGLE_SELECT,
    sections: sections.map((sec) => ({
      title: String(sec?.title || '').slice(0, 24),
      rows: (sec?.rows || []).map((row) => ({
        rowId: String(row.id),
        title: [...String(row.title)].slice(0, 24).join(''),
        description: String(row.description || '').slice(0, 72),
      })),
    })),
  });
  try {
    const sent = await relayContent(req.chat, { listMessage }, {});
    return attachButtonsMeta(sent, 'list', 1, [sent?.key?.id || '']);
  } catch {
    const lines = rows.map((row) =>
      `• ${row.title} — \`\`\`/${String(row.id).replace(/^\//, '')}\`\`\``)
      .join('\n');
    const sent = await wa.sendMessage(
      req.chat, { text: `${req.body}\n${lines}` });
    return attachButtonsMeta(sent, 'text', 1, [sent?.key?.id || '']);
  }
}

async function cmdSendButtons(req) {
  const buttons = Array.isArray(req.buttons) ? req.buttons : [];
  if (!req.chat || !String(req.body || '').trim() || !buttons.length) {
    throw new Error('send_buttons needs chat, body and buttons');
  }
  const flow = buttons.map((b) => {
    const label = [...String(b.title)].slice(0, 25).join('');
    if (b.kind === 'url') {
      return ['cta_url', { display_text: label, url: String(b.url),
        merchant_url: String(b.url) }];
    }
    if (b.kind === 'call') {
      return ['cta_call', { display_text: label,
        phone_number: String(b.phone) }];
    }
    if (b.kind === 'copy_code') {
      return ['cta_copy', { display_text: label,
        copy_code: String(b.code) }];
    }
    return ['quick_reply', { display_text: label, id: String(b.id) }];
  });
  try {
    const sent = await relayContent(req.chat, {
      interactiveMessage: buildNativeFlow(req.body, flow),
    }, {});
    return attachButtonsMeta(
      sent, 'interactive', 1, [sent?.key?.id || '']);
  } catch {
    const sent = await wa.sendMessage(req.chat, {
      text: `${req.body}\n${authoredButtonLines(buttons)}`,
    });
    return attachButtonsMeta(sent, 'text', 1, [sent?.key?.id || '']);
  }
}

async function cmdSendFlow(req) {
  if (!req.chat || !String(req.flow_id || '').trim()
      || !String(req.flow_token || '').trim()) {
    throw new Error('send_flow needs chat, flow_id and flow_token');
  }
  const sent = await relayContent(req.chat, {
    interactiveMessage: buildNativeFlow(req.body || 'Open the form', [
      ['flow', {
        flow_message_version: '3',
        flow_id: String(req.flow_id),
        flow_token: String(req.flow_token),
        flow_cta: String(req.cta || 'Open').slice(0, 20),
        flow_action: 'navigate',
        flow_action_payload: { screen: String(req.screen || '') },
      }],
    ]),
  }, {});
  return attachButtonsMeta(
    sent, 'interactive', 1, [sent?.key?.id || '']);
}

async function cmdSend(req) {
  const { chat, text, reply_to, buttons, buttons_style, mentions, fake_quote } = req;
  const opts = {};
  if (fake_quote) {
    // Fabricated quote (/fakequote): no real message exists —
    // build the quoted WAMessage Baileys derives contextInfo
    // (stanzaId + participant + quotedMessage) from. Invalid
    // shapes refuse; never degrade to a plain send.
    const participant = String(fake_quote.participant || '');
    const qtext = String(fake_quote.text || '').trim();
    const stanza = String(fake_quote.stanza_id || '');
    if (!participant.includes('@') || !qtext || qtext.length > 1000
        || !/^[A-Za-z0-9]{1,64}$/.test(stanza)) {
      throw new Error('fake_quote needs participant JID, quoted words, stanza id');
    }
    opts.quoted = {
      key: { remoteJid: chat, fromMe: false, id: stanza, participant },
      message: { conversation: qtext },
    };
  } else if (reply_to && msgCache.has(reply_to)) {
    opts.quoted = msgCache.get(reply_to); // raw WAMessage -> quoted reply
  }
  // Inline buttons ride the same contract as Telegram: rows of
  // [label, command]. The LEGACY ButtonsMessage Baileys used to
  // send is dead on current WhatsApp clients for unofficial
  // senders — WhatsApp deprecated the form and clients do not
  // render it, so the message landed with no buttons and no
  // error (the owner's report, 2026-11-07). Like the Go bridge,
  // buttons now go out as an InteractiveMessage carrying a
  // NativeFlow quick_reply set — the form clients render today;
  // a tap returns as an interactive response whose params carry
  // the button id, re-entering as "/<id>" exactly like a legacy
  // button tap. Cap: 3 native buttons per message — a wider
  // keyboard paginates into further interactive messages (or,
  // buttons_overflow === 'text', degrades its overflow to text
  // action lines in the same message, the old shape). If the
  // first page's send fails, ALL actions degrade to text lines
  // and the reply names the degraded form (buttons_form) so the
  // Python side journals it — actions are never silently
  // dropped. The adapter may ask for the LIST form instead
  // (buttons_style === 'list', paginated at Meta's 10-row cap)
  // when the account's probe / degradation evidence says
  // quick_reply does not render on its client, or the TEXT form
  // (buttons_style === 'text') when list evidence failed too —
  // same commands, other shapes.
  const flat = flattenButtons(buttons);
  if (flat.length) {
    try {
      const style = buttons_style === 'list' ? 'list'
        : buttons_style === 'text' ? 'text' : 'interactive';
      const sent = await sendButtonPages(chat, {
        body: text || '', flat, style,
        overflow: buttonOverflow(req),
        pageSize: buttonPageSize(
          style === 'list' ? 'list' : 'native', req),
        opts,
      });
      return attachButtonsMeta(
        sent.first, sent.form, sent.pages, sent.ids);
    } catch {
      const lines = buttonLines(flat);
      const sent = await wa.sendMessage(
        chat, { text: (text || '') + (text ? '\n' : '') + lines },
        opts);
      return attachButtonsMeta(
        sent, 'text', 1, [sent?.key?.id || '']);
    }
  }
  // Mentions (chat & privacy wave — /tagall): Baileys takes the
  // JID list natively; the names need not appear in the text.
  const payload = { text: text || '' };
  if (Array.isArray(mentions) && mentions.length) {
    payload.mentions = mentions.map(String);
  }
  return wa.sendMessage(chat, payload, opts);
}

async function cmdSendMedia(req) {
  const { chat, path: p, caption, ptt, buttons, buttons_style, view_once, ptv, media_kind, audio_path, audio_seconds } = req;
  if (!p || !fs.existsSync(p)) throw new Error(`media file not found: ${p}`);
  const ext = extOf(p);
  const mime = EXT_MIME[ext];
  const name = path.basename(p);
  const cap = caption || '';
  // Special forms (parity bundle #10): view_once sends a photo/
  // video the recipient can open once (Baileys wraps the media
  // in its viewOnceMessage form); ptv sends a video as a ROUND
  // video note (Baileys builds the ptvMessage form). Validated
  // against the media type up front — a form the media cannot
  // carry is an honest refusal, never a silent plain send.
  const viewOnce = !!view_once;
  const asNote = !!ptv;
  // Buttons (buttons completion, 2026-11-08): an image / video /
  // document heads an InteractiveMessage whose Header carries
  // the uploaded media (prepareWAMessageMedia does the upload) —
  // the photo itself gets page one of the buttons, same
  // NativeFlow form as text sends, further pages following as
  // interactive messages. Audio has no interactive header form,
  // so its actions ride as a follow-up text message and the
  // form reports 'text'. A refused interactive send falls back
  // to the plain media with every action as a caption line.
  // Either way the sent message's buttonsForm/buttonsPages/
  // messageIds name what went out. The LIST form
  // (buttons_style === 'list') cannot head media — a
  // ListMessage has no media header — so the media goes out
  // bare and the keyboard follows as paginated ListMessages
  // (≤10 rows each), buttonsForm 'list'; the TEXT form
  // (buttons_style === 'text') likewise never heads media: the
  // whole keyboard rides as copyable caption/follow-up lines.
  const flat = flattenButtons(buttons);
  const listForm = buttons_style === 'list' && flat.length > 0;
  const textForm = buttons_style === 'text' && flat.length > 0;
  const overflowMode = buttonOverflow(req);
  const nativePageSize = buttonPageSize('native', req);
  const nativeChunks = chunkButtons(flat, nativePageSize);
  // Page one of a header keyboard (overflow lines folded in
  // when buttons_overflow === 'text').
  const headerKeyboard = () => (overflowMode === 'text'
    ? [flat.slice(0, nativePageSize), flat.slice(nativePageSize)]
    : [nativeChunks[0] || [], []]);
  // B1 partial success: once the media has landed, a failed
  // caption/buttons follow-up degrades the verdict — it never
  // throws into an ok:false for a delivered media, which would
  // invite the caller's retry to duplicate it. The degradation
  // rides the reply as `degraded`, named, never silent.
  // Mirror of core.logging_setup.scrub_secrets: bridge error
  // text may carry token-bearing URLs; `degraded` leaves the
  // bridge in the reply, so scrub at construction.
  const scrubSecrets = (text) => String(text ?? '')
    .replace(/bot(\d+):[A-Za-z0-9_-]{20,}/g, 'bot$1:***')
    .replace(/\b(bearer|basic)\s+[A-Za-z0-9._\-+/=]{8,}/gi,
      '[REDACTED_AUTH]')
    .replace(/\b(sk|hf|pk|ghp|gho|ghs|github_pat)_[A-Za-z0-9_-]{12,}\b/g,
      '[REDACTED_KEY]')
    .replace(/\b(api[_-]?key|apikey|access[_-]?token|refresh[_-]?token|token|secret|password|passwd|client[_-]?secret)\b\s*[:=]\s*\S{6,}/gi,
      '$1=[REDACTED]');
  const degradedFollow = (sent, form, err, pages = 1,
                          detail = '') => {
    if (sent) {
      sent.degraded = 'caption/buttons follow-up failed after '
        + `media landed: ${scrubSecrets(err?.message || err)}${detail}`;
    }
    // Report the INTENDED page count, never a hardcoded 1:
    // a failed continuation/list follow-up underreported the
    // keyboard as one page in the journal.
    return attachButtonsMeta(
      sent, form, pages, [sent?.key?.id || '']);
  };
  // After the header page lands, send any continuation pages
  // and stamp the verdict on the media message.
  const finishHeaderPages = async (waMsg) => {
    if (overflowMode === 'text' || nativeChunks.length <= 1) {
      return attachButtonsMeta(
        waMsg, 'interactive', 1, [waMsg?.key?.id || '']);
    }
    try {
      const rest = await sendButtonPages(chat, {
        body: continuedBody(2, nativeChunks.length),
        flat: flat.slice(nativePageSize), style: 'interactive',
        overflow: overflowMode, pageSize: nativePageSize,
        startIndex: 2, totalPages: nativeChunks.length,
      });
      return attachButtonsMeta(
        waMsg, 'interactive', nativeChunks.length,
        [waMsg?.key?.id || '', ...rest.ids]);
    } catch (err) {
      return degradedFollow(
        waMsg, 'interactive', err, nativeChunks.length,
        `; ${nativeChunks.length - 1} continuation page(s) `
        + 'unconfirmed');
    }
  };
  // The list-form follow-up, stamped on the media message.
  const followWithList = async (sent, body) => {
    try {
      const r = await sendListFollowups(chat, body, flat, req);
      return attachButtonsMeta(
        sent, r.form, r.pages, [sent?.key?.id || '', ...r.ids]);
    } catch (err) {
      const pages = buttonOverflow(req) === 'text' ? 1
        : Math.max(1, chunkButtons(
          flat, buttonPageSize('list', req)).length);
      return degradedFollow(
        sent, 'list', err, pages,
        `; ${flat.length} button(s) in ${pages} list `
        + 'page(s) unconfirmed');
    }
  };
  // A text-lines follow-up, stamped on the media message.
  const followWithText = async (sent, body) => {
    try {
      const follow = await wa.sendMessage(chat, { text: body });
      return attachButtonsMeta(
        sent, 'text', 1,
        [sent?.key?.id || '', follow?.key?.id || '']);
    } catch (err) {
      return degradedFollow(
        sent, 'text', err, 1,
        `; dropped ${body.length} chars`);
    }
  };
  const isImage = ['.jpg', '.jpeg', '.png', '.webp'].includes(ext);
  const isVideo = ['.mp4', '.mov', '.gif'].includes(ext);
  const isAudio = ['.mp3', '.ogg', '.oga', '.wav', '.m4a'].includes(ext);
  if (viewOnce && !isImage && !isVideo) {
    throw new Error('view-once applies to photos and videos only');
  }
  if (asNote && !isVideo) {
    throw new Error('a video note (ptv) needs a video file');
  }
  // Sound stickers: a .webp sent as kind sticker with an audio
  // file rides as a real StickerMessage with the audio nested on
  // field 26 (see whatsapp-sound-sticker.mjs). This rung's FIRST
  // StickerMessage send — silent stickers here still go out as
  // images, as they always have; that gap is not this change's.
  // Validated up front like every other special form: a sound
  // send that cannot be built is refused, never sent silent.
  const audioPath = String(audio_path || '').trim();
  if (audioPath) {
    if (!stickerAudioPatchLive) {
      throw new Error('sound stickers are unavailable on this bridge — StickerMessage field 26 (audioMessage) is not live in this Baileys proto');
    }
    if (media_kind !== 'sticker') {
      throw new Error('sound audio only rides on a sticker');
    }
    if (ext !== '.webp') {
      throw new Error('a sound sticker needs a WebP sticker to ride on');
    }
    if (!fs.existsSync(audioPath)) {
      throw new Error(`sound audio file not found: ${audioPath}`);
    }
    if (extOf(audioPath) !== '.ogg') {
      throw new Error('sound audio must be OGG Opus (.ogg)');
    }
    if (viewOnce) {
      throw new Error('a sound sticker cannot be sent view-once');
    }
    const stickerMessage = await buildSoundStickerMessage({
      generateWAMessageContent, upload: wa.waUploadToServer,
      stickerPath: p, audioPath,
      seconds: Number(audio_seconds) || 0,
    });
    const waMsg = await generateWAMessageFromContent(
      chat, { stickerMessage }, {});
    await wa.relayMessage(chat, waMsg.message, {
      messageId: waMsg.key.id,
    });
    if (flat.length) {
      if (listForm) return followWithList(waMsg, '');
      return followWithText(waMsg, buttonLines(flat));
    }
    return waMsg;
  }
  // A view-once or video-note send never takes the interactive
  // header path: the wrap would replace the very form the
  // caller asked for. Its buttons degrade to follow-up text
  // lines below, like audio's.
  if (flat.length && (isImage || isVideo) && !viewOnce && !asNote) {
    if (listForm) {
      // The media goes out bare; the keyboard follows as
      // paginated ListMessages (the caption as page one's
      // description).
      const sent = isImage
        ? await wa.sendMessage(chat, { image: { url: p }, caption: cap, mimetype: mime })
        : await wa.sendMessage(chat, { video: { url: p }, caption: cap, mimetype: mime });
      return followWithList(sent, cap);
    }
    if (textForm) {
      // The whole keyboard as copyable caption lines.
      const full = cap + (cap ? '\n' : '') + buttonLines(flat);
      const sent = isImage
        ? await wa.sendMessage(chat, { image: { url: p }, caption: full, mimetype: mime })
        : await wa.sendMessage(chat, { video: { url: p }, caption: full, mimetype: mime });
      return attachButtonsMeta(
        sent, 'text', 1, [sent?.key?.id || '']);
    }
    try {
      const mediaKey = isImage ? 'image' : 'video';
      const prepared = await prepareWAMessageMedia(
        { [mediaKey]: { url: p } },
        { upload: wa.waUploadToServer });
      const headerMedia = isImage
        ? { imageMessage: prepared.imageMessage }
        : { videoMessage: prepared.videoMessage };
      const [page, overflow] = headerKeyboard();
      const waMsg = await relayContent(chat, {
        interactiveMessage: buildInteractive(
          cap, page, headerMedia, overflow),
      }, {});
      return finishHeaderPages(waMsg);
    } catch {
      const full = cap + (cap ? '\n' : '') + buttonLines(flat);
      const sent = isImage
        ? await wa.sendMessage(chat, { image: { url: p }, caption: full, mimetype: mime })
        : await wa.sendMessage(chat, { video: { url: p }, caption: full, mimetype: mime });
      return attachButtonsMeta(
        sent, 'text', 1, [sent?.key?.id || '']);
    }
  }
  if (flat.length && !isAudio) {
    // Documents: the same header form, fileName riding along.
    if (listForm) {
      const sent = await wa.sendMessage(chat, { document: { url: p }, mimetype: mime || 'application/octet-stream', fileName: name, caption: cap });
      return followWithList(sent, cap);
    }
    if (textForm) {
      const full = cap + (cap ? '\n' : '') + buttonLines(flat);
      const sent = await wa.sendMessage(chat, { document: { url: p }, mimetype: mime || 'application/octet-stream', fileName: name, caption: full });
      return attachButtonsMeta(
        sent, 'text', 1, [sent?.key?.id || '']);
    }
    try {
      const prepared = await prepareWAMessageMedia(
        { document: { url: p }, mimetype: mime || 'application/octet-stream', fileName: name },
        { upload: wa.waUploadToServer });
      const [page, overflow] = headerKeyboard();
      const waMsg = await relayContent(chat, {
        interactiveMessage: buildInteractive(
          cap, page, { documentMessage: prepared.documentMessage },
          overflow),
      }, {});
      return finishHeaderPages(waMsg);
    } catch {
      const full = cap + (cap ? '\n' : '') + buttonLines(flat);
      const sent = await wa.sendMessage(chat, { document: { url: p }, mimetype: mime || 'application/octet-stream', fileName: name, caption: full });
      return attachButtonsMeta(
        sent, 'text', 1, [sent?.key?.id || '']);
    }
  }
  if (isImage) {
    const content = { image: { url: p }, caption: cap, mimetype: mime };
    if (viewOnce) content.viewOnce = true;
    const sent = await wa.sendMessage(chat, content);
    if (flat.length && sent) {
      // View-once media goes out bare; a list keyboard still
      // follows as paginated ListMessages, anything else as
      // text lines.
      if (listForm) return followWithList(sent, cap);
      return followWithText(sent, buttonLines(flat));
    }
    return sent;
  }
  if (isVideo) {
    const content = { video: { url: p }, mimetype: mime };
    if (asNote) {
      // The round form: Baileys turns ptv into a ptvMessage.
      // No client renders a caption on a video note, so the
      // caption follows as its own text message — degraded,
      // never dropped.
      content.ptv = true;
    } else {
      content.caption = cap;
    }
    if (viewOnce) content.viewOnce = true;
    const sent = await wa.sendMessage(chat, content);
    const follow = [];
    if (asNote && cap) follow.push(cap);
    if (flat.length) follow.push(buttonLines(flat));
    if (listForm && flat.length && sent) {
      // View-once / video-note media goes out bare; its keyboard
      // follows as paginated ListMessages (the caption as page
      // one's description) rather than text lines.
      return followWithList(sent, cap);
    } else if (follow.length && sent) {
      if (flat.length) {
        return followWithText(sent, follow.join('\n'));
      }
      try {
        await wa.sendMessage(chat, { text: follow.join('\n') });
      } catch (err) {
        // B1: caption follow-up failed, media landed.
        sent.degraded = 'caption follow-up failed after '
          + `media landed: ${scrubSecrets(err?.message || err)}; dropped `
          + `${follow.join('\n').length} chars`;
      }
    }
    return sent;
  }
  if (isAudio) {
    const sent = await wa.sendMessage(chat, { audio: { url: p }, mimetype: mime || 'audio/ogg', ptt: !!ptt });
    if (flat.length && sent) {
      if (listForm) return followWithList(sent, cap);
      return followWithText(sent, buttonLines(flat));
    }
    return sent;
  }
  return wa.sendMessage(chat, { document: { url: p }, mimetype: mime || 'application/octet-stream', fileName: name, caption: cap });
}

// The anchor Baileys' archive / mark-read patches need: the
// chat's last message as a WAMessage (its raw cached form when
// the cache holds it, a key-only shell otherwise).  No message
// in bridge memory → null, and the caller refuses honestly —
// the same memory discipline as message_delete.
function lastMessagesFor(jid) {
  const arr = recentByChat.get(jid) || [];
  for (let i = arr.length - 1; i >= 0; i--) {
    const entry = arr[i];
    if (entry && entry.key && entry.key.id) {
      return [msgCache.get(entry.key.id) || { key: entry.key }];
    }
  }
  return null;
}

async function handleCommand(sock, req) {
  const { id, cmd } = req;
  if (!wa) return reply(sock, id, { ok: false, error: 'whatsapp not connected yet' });
  try {
    switch (cmd) {
      case 'send': {
        const sent = await cmdSend(req);
        // The real WhatsApp message id — the Python adapter keys
        // delivery receipts off it. (The reply's own "id" field is
        // just the request id echoed back.) buttons_form rides
        // along when the send carried buttons: "interactive" /
        // "list" when a tappable form landed, "text" when the
        // actions had to degrade to text lines — the adapter
        // journals a degraded form, so it is never a silent
        // drop. A paginated keyboard also reports buttons_pages
        // and message_ids (every page; message_id stays the
        // first page for compatibility).
        const out = { ok: true, message_id: sent?.key?.id || '' };
        if (sent?.buttonsForm) {
          out.buttons_form = sent.buttonsForm;
          out.buttons_pages = sent.buttonsPages || 1;
          out.message_ids = sent.messageIds?.length
            ? sent.messageIds : [out.message_id];
        }
        return reply(sock, id, out);
      }
      case 'send_media':
      case 'send_list':
      case 'send_buttons':
      case 'send_flow': {
        const sent = cmd === 'send_media'
          ? await cmdSendMedia(req)
          : cmd === 'send_list' ? await cmdSendList(req)
          : cmd === 'send_buttons' ? await cmdSendButtons(req)
          : await cmdSendFlow(req);
        const out = { ok: true, message_id: sent?.key?.id || '' };
        if (sent?.degraded) out.degraded = sent.degraded;
        if (sent?.buttonsForm) {
          out.buttons_form = sent.buttonsForm;
          out.buttons_pages = sent.buttonsPages || 1;
          out.message_ids = sent.messageIds?.length
            ? sent.messageIds : [out.message_id];
        }
        return reply(sock, id, out);
      }
      case 'typing': {
        const secs = Math.max(1, Math.min(30, parseInt(req.seconds || '3', 10)));
        // "recording" presence for voice-note replies, else regular typing.
        const presence = req.presence === 'recording' ? 'recording' : 'composing';
        await wa.sendPresenceUpdate(presence, req.chat);
        setTimeout(() => wa?.sendPresenceUpdate('paused', req.chat).catch(() => {}), secs * 1000);
        return reply(sock, id, { ok: true });
      }
      case 'history': {
        const arr = recentByChat.get(jidNormalizedUser(req.chat || '')) || [];
        const limit = Math.max(1, parseInt(req.limit || '20', 10));
        const msgs = arr.slice(-limit).map((m) => ({
          id: (m.key && m.key.id) || m.id || '',
          incoming: m.incoming !== false,
          text: m.text || '',
          sender: m.sender || (m.from && m.from.name) || '',
          media: m.media || [],
          reply_to: m.reply_to || '',
          ts: m.ts || Date.now(),
        }));
        return reply(sock, id, { ok: true, messages: msgs });
      }
      case 'search': {
        // In-chat message search (parity bundle #11): a
        // case-insensitive substring filter over this
        // bridge's OWN remembered messages for the chat —
        // the same store `history` serves, and the honest
        // reach: Baileys exposes no server-side search to
        // a linked device.  `total` counts every match;
        // `messages` carries the most recent page, in
        // history's row shape and order.
        const query = String(req.query || '').trim();
        if (!query) {
          return reply(sock, id, { ok: false,
            error: 'a search needs the words to look for' });
        }
        const arr = recentByChat.get(jidNormalizedUser(req.chat || '')) || [];
        const limit = Math.max(1, Math.min(MAX_KEEP,
          parseInt(req.limit || '20', 10)));
        const needle = query.toLowerCase();
        const hits = arr.filter((m) => String(m.text || '')
          .toLowerCase().includes(needle));
        const msgs = hits.slice(-limit).map((m) => ({
          id: (m.key && m.key.id) || m.id || '',
          incoming: m.incoming !== false,
          text: m.text || '',
          sender: m.sender || (m.from && m.from.name) || '',
          media: m.media || [],
          reply_to: m.reply_to || '',
          ts: m.ts || Date.now(),
        }));
        return reply(sock, id, { ok: true, messages: msgs,
          total: hits.length });
      }
      case 'read': {
        const jid = jidNormalizedUser(req.chat || '');
        const arr = recentByChat.get(jid) || [];
        const last = [...arr].reverse().find((m) => m.incoming !== false && m.key);
        // best-effort: receipts need the raw key; the ack is what the adapter checks
        if (last) await wa.readMessages([last.key]).catch(() => {});
        return reply(sock, id, { ok: true });
      }
      case 'presence': {
        // Account presence (§15 always-online): Baileys
        // sendPresenceUpdate with NO chat jid sets the global
        // presence ('available' holds the account online;
        // 'unavailable' releases it).  Errors surface honestly —
        // unlike 'read', a presence that didn't land must not ack.
        const state = req.state === 'unavailable' ? 'unavailable' : 'available';
        await wa.sendPresenceUpdate(state);
        // Remember the want: the connection.update 'open'
        // handler re-asserts it after every reconnect.
        lastPresenceState = state;
        return reply(sock, id, { ok: true });
      }
      case 'status_send': {
        // Post a status AS the account owner (§15 status
        // posting — the send half of the status family).
        // Baileys shape: a send to status@broadcast whose
        // fan-out is the statusJidList — without one Baileys
        // encrypts for nobody, so the audience is explicit:
        // the request's list when given, else the account's
        // own status privacy list applied to the DM
        // counterparts this bridge has seen this session
        // (parity #13 — an unreadable account list refuses
        // the post rather than guessing wider). No audience
        // at all is an honest refusal, never a post nobody
        // can see. (The Go engine needs no list: whatsmeow
        // resolves the account's server-side status
        // recipients itself.)
        const text = String(req.text || '').trim();
        const mediaPath = String(req.path || '').trim();
        if (!text && !mediaPath) {
          return reply(sock, id, { ok: false, error: 'status_send needs text or a media path' });
        }
        let audience = Array.isArray(req.audience)
          ? req.audience.map(String).filter(Boolean) : [];
        if (!audience.length) {
          // No explicit audience: follow the ACCOUNT's
          // status privacy list (parity #13) — the same
          // list the phone enforces.  contacts → every DM
          // counterpart seen this session; only → exactly
          // the list; except → the seen counterparts minus
          // the list.  If the account's list cannot be
          // read, refuse rather than guess a wider audience
          // than the owner set.
          let privacy;
          try {
            privacy = await statusPrivacyGet(wa);
          } catch (e) {
            return reply(sock, id, { ok: false, error: 'could not read your status audience setting, so the post was not sent: ' + (e?.message || e) });
          }
          const sessionContacts = [...chatTitles.keys()].filter(
            (j) => j.endsWith('@s.whatsapp.net') && j !== meJid);
          if (privacy.mode === 'only') {
            audience = privacy.list.slice();
          } else if (privacy.mode === 'except') {
            const blocked = new Set(privacy.list);
            audience = sessionContacts.filter((j) => !blocked.has(j));
          } else {
            audience = sessionContacts;
          }
        }
        if (!audience.length) {
          return reply(sock, id, { ok: false, error: 'no status audience known — this bridge has not seen any contacts this session, and none was given' });
        }
        const opts = { statusJidList: audience };
        let content;
        if (mediaPath) {
          let buf;
          try {
            buf = fs.readFileSync(mediaPath);
          } catch {
            return reply(sock, id, { ok: false, error: 'media file not found: ' + mediaPath });
          }
          const caption = String(req.caption || '') || text;
          if (['.mp4', '.mov', '.gif'].includes(extOf(mediaPath))) {
            content = { video: buf, caption };
          } else if (['.jpg', '.jpeg', '.png', '.webp'].includes(extOf(mediaPath))) {
            content = { image: buf, caption };
          } else {
            return reply(sock, id, { ok: false, error: 'status media must be an image or a video: ' + mediaPath });
          }
        } else {
          content = { text };
          opts.backgroundColor = '#000000';
          opts.font = 2;
        }
        // Status mentions (/statusmention): JIDs the status
        // notifies ride the content mentions list, which
        // Baileys puts in contextInfo.mentionedJid.
        const mentions = Array.isArray(req.mentions)
          ? req.mentions.map(String).filter(Boolean) : [];
        if (mentions.length) content.mentions = mentions;
        const sent = await wa.sendMessage('status@broadcast', content, opts);
        if (sent?.key?.id) noteStatusSent(String(sent.key.id));
        return reply(sock, id, { ok: true, message_id: sent?.key?.id || '' });
      }
      case 'group_status_send': {
        // Post a GROUP status (groupStatusMessageV2 — the
        // purple-ring status a group shows; the follow-up the
        // status-view ship left out). The shape is the one
        // the owner shared (generateWAMessageFromContent +
        // the V2 envelope, relayed to the group JID):
        // canonical Baileys has NO group-status send verb —
        // sendMessage with a groupStatusMessage content falls
        // through to media preparation and throws (verified
        // live against the old 6.7.24 pin) — so the envelope
        // is built by hand here.  7.3.0's proto carries the
        // V2 field natively, so probe (1) now passes. The V2 field is a
        // FutureProofMessage{ message } (WAProto field 103,
        // the same wrapper viewOnceMessageV2 uses), and the
        // audience IS the group: relayMessage fetches the
        // group metadata and encrypts with the group's
        // sender key, so every member is reached — no
        // statusJidList, no per-person list.
        //
        // Two runtime probes gate the send — probed, never
        // version-stringed, because a future Baileys that
        // carries the field must just work:
        // (1) the FIELD probe: the old 6.7.24 proto had
        // groupStatusMessage (V1, field 96) and
        // groupStatusMentionMessage (92) but NO
        // groupStatusMessageV2 (103) — an envelope built
        // against it encoded to ZERO bytes, a silent fake
        // send. 7.3.0 carries the field; the probe stays so
        // a proto without it still refuses in words instead
        // of fake-sending.
        // (2) the UNWRAP probe, media only: older message
        // typing did not look inside the envelope,
        // so a media group status would go out as a
        // text-typed stanza with no mediatype and be
        // silently dropped. Media is refused unless the
        // build's normalize unwraps the V2 envelope (a
        // later Baileys does). Text types as text either
        // way, so it is never blocked on this probe.
        const groupJid = String(req.group || '').trim();
        if (!groupJid.endsWith('@g.us')) {
          return reply(sock, id, { ok: false, error: 'group_status_send needs a group JID (@g.us)' });
        }
        const text = String(req.text || '').trim();
        const mediaPath = String(req.path || '').trim();
        if (!text && !mediaPath) {
          return reply(sock, id, { ok: false, error: 'group_status_send needs text or a media path' });
        }
        let v2live = false;
        try {
          const probe = generateWAMessageFromContent(
            groupJid,
            { groupStatusMessageV2: { message: { conversation: 'probe' } } },
            {});
          v2live = proto.Message.encode(probe.message).finish().length > 0;
        } catch {
          v2live = false;
        }
        if (!v2live) {
          return reply(sock, id, { ok: false, error: 'this Baileys version has no group-status shape in its protocol definitions (no groupStatusMessageV2 field) — a group status cannot be sent from this engine; the Go engine posts text group statuses, or upgrade Baileys to a version that carries the field' });
        }
        let inner;
        if (mediaPath) {
          let unwraps = false;
          try {
            const probe = normalizeMessageContent(
              { groupStatusMessageV2: { message: { conversation: 'probe' } } });
            unwraps = !!probe && probe.conversation === 'probe';
          } catch {
            unwraps = false;
          }
          if (!unwraps) {
            return reply(sock, id, { ok: false, error: 'this Baileys version cannot type a media group status — its message typing does not look inside the group-status envelope, so an image/video would go out mistyped and be dropped; text group statuses work' });
          }
          let buf;
          try {
            buf = fs.readFileSync(mediaPath);
          } catch {
            return reply(sock, id, { ok: false, error: 'media file not found: ' + mediaPath });
          }
          const caption = String(req.caption || '') || text;
          let content;
          if (['.mp4', '.mov', '.gif'].includes(extOf(mediaPath))) {
            content = { video: buf, caption };
          } else if (['.jpg', '.jpeg', '.png', '.webp'].includes(extOf(mediaPath))) {
            content = { image: buf, caption };
          } else {
            return reply(sock, id, { ok: false, error: 'status media must be an image or a video: ' + mediaPath });
          }
          inner = await generateWAMessageContent(content, { upload: wa.waUploadToServer });
        } else {
          inner = { extendedTextMessage: { text, backgroundArgb: 0xFF000000, font: 2 } };
        }
        const waMsg = generateWAMessageFromContent(
          groupJid, { groupStatusMessageV2: { message: inner } }, {});
        await wa.relayMessage(groupJid, waMsg.message, {
          messageId: waMsg.key.id,
        });
        return reply(sock, id, { ok: true, message_id: waMsg.key.id || '' });
      }
      case 'status_audience': {
        // Read the account's status privacy list (parity
        // #13) — the raw status-namespace GET, normalized
        // into the shared audience vocabulary.
        try {
          const got = await statusPrivacyGet(wa);
          return reply(sock, id, { ok: true, mode: got.mode, list: got.list, list_known: got.listKnown });
        } catch (e) {
          return reply(sock, id, { ok: false, error: String(e?.message || e) });
        }
      }
      case 'status_audience_set': {
        // Set the account's status privacy list, proven by
        // reading it back: the reply carries the server's
        // values, never the requested ones.
        const mode = String(req.mode || '').trim();
        const list = Array.isArray(req.list)
          ? req.list.map(String).map((s) => s.trim()).filter(Boolean) : [];
        const shapeErr = statusAudienceShapeError(mode, list);
        if (shapeErr) {
          return reply(sock, id, { ok: false, error: shapeErr });
        }
        for (const jid of list) {
          if (!jid.endsWith('@s.whatsapp.net')) {
            return reply(sock, id, { ok: false, error: 'a status audience list holds people, not ' + jid });
          }
        }
        try {
          await statusPrivacySet(wa, mode, list);
          const got = await statusPrivacyGet(wa);
          return reply(sock, id, { ok: true, mode: got.mode, list: got.list, list_known: got.listKnown, written: true });
        } catch (e) {
          return reply(sock, id, { ok: false, error: String(e?.message || e) });
        }
      }
      case 'status_viewers': {
        // Who has viewed one status post, from this
        // bridge's receipt memory (see noteStatusView).
        const mid = String(req.message_id || '').trim();
        if (!mid) {
          return reply(sock, id, { ok: false, error: "status_viewers needs the status post's id" });
        }
        const seen = statusViewsBy.get(mid);
        const viewers = seen
          ? [...seen.entries()].map(([jid, ts]) => ({ jid, ts }))
            .sort((a, b) => a.ts - b.ts)
          : [];
        return reply(sock, id, { ok: true, message_id: mid, viewers, count: viewers.length, posted_here: statusSentIds.has(mid) });
      }
      case 'status_view': {
        // Mark one contact status viewed (§15 status viewing):
        // the read receipt for a status post is a readMessages
        // call with the status key — status@broadcast remoteJid,
        // the poster as participant. The reply carries
        // receipt_mode: Baileys' own readMessages downgrades
        // the receipt to read-self when the account's
        // read-receipts privacy isn't 'all', so the mode is
        // read back from the account's privacy settings (the
        // socket's fetchPrivacySettings — the same read the Go
        // engine surfaces from whatsmeow) and reported, never
        // hidden behind a bare ok. A build without the fetch,
        // or a failed one, reports "unknown" — the value is
        // read, never invented.
        // The target rides req.message_id: req.id is the
        // request correlation id (the adapter's _send_cmd writes
        // it over any "id" a caller set), so reading the target
        // from req.id aimed every view at a random request id.
        const viewMid = String(req.message_id || '').trim();
        if (!viewMid || !req.from) {
          return reply(sock, id, { ok: false, error: 'status_view needs the status message id and the poster jid' });
        }
        // The receipt's participant is the poster's alternate
        // form when the adapter sent one (gapfix166): the
        // receipt must carry the form WhatsApp keyed the
        // status under, or it is a silent no-op that still
        // returns ok.  Without an alt, the poster's id as
        // before.
        const viewPoster = String(req.from_alt || req.from);
        await wa.readMessages([{ remoteJid: 'status@broadcast', id: viewMid, participant: viewPoster, fromMe: false }]);
        let receiptMode = 'unknown';
        try {
          if (typeof wa.fetchPrivacySettings === 'function') {
            const privacy = await wa.fetchPrivacySettings();
            if (privacy && typeof privacy === 'object') {
              // Three-way, matching the Go engine
              // (statusReceiptMode): 'all' -> read, 'none' ->
              // read-self, anything else -> unknown.  The old
              // mapping read any non-'all' value as receipts
              // off — a privacy value this code did not expect
              // read as "off" when it may have been "could not
              // tell".
              receiptMode = privacy.readreceipts === 'all' ? 'read'
                : privacy.readreceipts === 'none' ? 'read-self'
                : 'unknown';
            }
          }
        } catch { /* the mode stays "unknown" — read, never invented */ }
        return reply(sock, id, { ok: true, receipt_mode: receiptMode });
      }
      case 'edit': {
        // Edit one of the account's OWN messages (the Python
        // adapter's edit_message): Baileys edits by re-sending
        // with the original key.  The key comes from the bridge's
        // own message cache — a message it never saw, or one
        // that isn't the account's own, is an honest refusal.
        // WhatsApp's ~15-minute edit window is enforced
        // server-side and its refusal surfaces as the error.
        const jid = jidNormalizedUser(req.chat || '');
        const mid = String(req.message_id || '').trim();
        if (!mid) return reply(sock, id, { ok: false, error: 'edit needs a message_id' });
        const cached = msgCache.get(mid);
        if (!cached || !cached.key) {
          return reply(sock, id, { ok: false, error: 'edit target is not in bridge memory — only messages this bridge has seen can be edited' });
        }
        if (!cached.key.fromMe) {
          return reply(sock, id, { ok: false, error: 'only the account\'s own messages can be edited' });
        }
        if (Array.isArray(req.buttons)) {
          // Keyboard-carrying edit (buttons completion,
          // 2026-11-08): the buttons field is presence-
          // significant — an empty list CLEARS the keyboard (it
          // falls through to the plain text edit below: the
          // replacement body simply has no keyboard). With
          // buttons, the replacement is built exactly like a
          // send and wrapped the way Baileys' own edit branch
          // wraps it (generateWAMessageContent produces
          // protocolMessage{key, editedMessage, MESSAGE_EDIT}
          // for a text edit; the wrap is content-agnostic), then
          // relayed via generateWAMessageFromContent — the same
          // calls the plain interactive send path uses.
          const flat = flattenButtons(req.buttons);
          if (flat.length) {
            const text = String(req.text || '');
            const style = req.buttons_style === 'list' ? 'list'
              : req.buttons_style === 'text' ? 'text'
                : 'interactive';
            if (style === 'text') {
              // The whole keyboard as copyable lines in the
              // edited body.
              const full = text + (text ? '\n' : '')
                + buttonLines(flat);
              await wa.sendMessage(
                jid, { text: full, edit: cached.key });
              return reply(sock, id, {
                ok: true, message_id: mid,
                buttons_form: 'text', buttons_pages: 1,
                message_ids: [mid],
              });
            }
            // An edit replaces ONE message: page one rides the
            // edit, further pages follow as new messages — the
            // same pagination a fresh send gets. Overflow
            // === 'text' (either form, list included) keeps
            // page one tappable and folds the rest into the
            // edited body/description, one page reported.
            const overflow = buttonOverflow(req);
            const pageSize = buttonPageSize(
              style === 'list' ? 'list' : 'native', req);
            const chunks = overflow === 'text'
              ? [flat.slice(0, pageSize)]
              : chunkButtons(flat, pageSize);
            const pages = chunks.length;
            const inner = style === 'list'
              ? {
                listMessage: buildListMessage(
                  overflow === 'text'
                    ? splitTextOverflow(text, flat, pageSize).body
                    : text,
                  chunks[0], pageTitle(1, pages)),
              }
              : {
                interactiveMessage: buildInteractive(
                  text, chunks[0], null,
                  overflow === 'text'
                    ? flat.slice(pageSize) : []),
              };
            const protocolMessage = proto.Message.ProtocolMessage.create({
              key: cached.key,
              editedMessage: proto.Message.create(inner),
              timestampMs: Date.now(),
              type: proto.Message.ProtocolMessage.Type.MESSAGE_EDIT,
            });
            await relayContent(jid, { protocolMessage }, {});
            const ids = [mid];
            if (pages > 1) {
              const rest = await sendButtonPages(jid, {
                body: continuedBody(2, pages),
                flat: flat.slice(pageSize), style,
                overflow, pageSize,
                startIndex: 2, totalPages: pages,
              });
              ids.push(...rest.ids);
            }
            return reply(sock, id, {
              ok: true, message_id: mid,
              buttons_form: style, buttons_pages: pages,
              message_ids: ids,
            });
          }
        }
        await wa.sendMessage(jid, { text: String(req.text || ''), edit: cached.key });
        return reply(sock, id, { ok: true, message_id: mid });
      }
      case 'chat_modify': {
        // Chat-state ops (chat & privacy wave): Baileys
        // chatModify — archive / pin / mute / mark read-unread.
        // Tri-state like the Go bridge: only present keys apply.
        const jid = jidNormalizedUser(req.chat || '');
        let applied = 0;
        if ('archive' in req || 'read' in req) {
          const last = lastMessagesFor(jid);
          if (!last) {
            return reply(sock, id, { ok: false, error: 'no message from that chat in bridge memory to anchor the change' });
          }
          if ('archive' in req) {
            await wa.chatModify({ archive: !!req.archive, lastMessages: last }, jid);
            applied++;
          }
          if ('read' in req) {
            await wa.chatModify({ markRead: !!req.read, lastMessages: last }, jid);
            applied++;
          }
        }
        if ('pin' in req) {
          await wa.chatModify({ pin: !!req.pin }, jid);
          applied++;
        }
        if ('mute_seconds' in req) {
          const secs = Number(req.mute_seconds || 0);
          // Baileys passes the value through as the mute END
          // timestamp in seconds; null unmutes.
          const mute = secs === 0 ? null
            : Math.floor(Date.now() / 1000)
              + (secs < 0 ? 10 * 365 * 86400 : secs);
          await wa.chatModify({ mute }, jid);
          applied++;
        }
        if (!applied) {
          return reply(sock, id, { ok: false, error: 'chat_modify needs at least one of: archive, pin, mute_seconds, read' });
        }
        return reply(sock, id, { ok: true });
      }
      case 'message_star': {
        const jid = jidNormalizedUser(req.chat || '');
        const mid = String(req.message_id || '').trim();
        if (!mid) return reply(sock, id, { ok: false, error: 'message_star needs a message_id' });
        const cached = msgCache.get(mid);
        if (!cached || !cached.key) {
          return reply(sock, id, { ok: false, error: 'message not in bridge memory — its star key cannot be built' });
        }
        await wa.chatModify({
          star: {
            messages: [{ id: mid, fromMe: !!cached.key.fromMe }],
            star: !!req.star,
          },
        }, jid);
        return reply(sock, id, { ok: true });
      }
      case 'status_react': {
        // React to one contact status post as the owner (the
        // status_react toggle's verb): a reaction keyed on the
        // status message at status@broadcast. The send MUST
        // carry its audience: for a status@broadcast send,
        // Baileys' relay starts from an EMPTY participant list
        // and only options.statusJidList fills it — without it
        // the reaction is sender-key encrypted for zero devices
        // and delivered to nobody while sendMessage resolves ok
        // (status mining, 2026-11-07; the very invariant
        // status_send's comment above states). The audience is
        // the poster alone.
        // Target in req.message_id, never req.id (the request
        // correlation id — see status_view above).
        const reactMid = String(req.message_id || '').trim();
        if (!reactMid || !req.from || !req.emoji) {
          return reply(sock, id, { ok: false, error: 'status_react needs the status message id, the poster jid and an emoji' });
        }
        // The poster is the alternate form when the adapter
        // sent one (gapfix166): the reaction key — and the
        // statusJidList audience — must carry the form
        // WhatsApp keyed the status under.  Without an alt,
        // the poster's id as before.
        const poster = String(req.from_alt || req.from);
        try {
          await wa.sendMessage('status@broadcast', {
            react: {
              text: String(req.emoji),
              key: { remoteJid: 'status@broadcast', id: reactMid, participant: poster, fromMe: false },
            },
          }, { statusJidList: [poster] });
        } catch (e) {
          // No retry on a THIRD JID form: the adapter sends
          // the poster's two known forms (from + from_alt)
          // and the alt is already preferred above — a
          // refusal here returns in the bridge's own words
          // instead of being retried blind or swallowed.
          return reply(sock, id, { ok: false, error: 'status_react refused: ' + (e.message || String(e)) });
        }
        return reply(sock, id, { ok: true });
      }
      case 'react': {
        // React to one CHAT message as the owner (parity G1):
        // Baileys sendMessage with a react payload keyed on the
        // target.  A caller-supplied full key (gapfix166 — the
        // key the inbound event carried, passed through by the
        // adapter) wins over the bridge's own message cache:
        // a message this process never saw still reacts
        // instead of refusing honestly.  Without one, the key
        // comes from the cache — the same memory message_star
        // reads — so its fromMe/participant are the message's
        // real ones; a message it never saw is an honest
        // refusal, never a guessed key.  An empty emoji removes
        // the reaction.
        const jid = jidNormalizedUser(req.chat || '');
        const mid = String(req.message_id || '').trim();
        if (!mid) return reply(sock, id, { ok: false, error: 'react needs a message_id' });
        const suppliedKey = (req.key && typeof req.key === 'object') ? req.key : null;
        if (suppliedKey && String(suppliedKey.id || '').trim()
            && String(suppliedKey.remoteJid || '').trim()) {
          const keyJid = jidNormalizedUser(String(suppliedKey.remoteJid));
          const key = { remoteJid: keyJid, id: String(suppliedKey.id),
            fromMe: !!suppliedKey.fromMe };
          if (suppliedKey.participant) key.participant = String(suppliedKey.participant);
          await wa.sendMessage(keyJid, {
            react: { text: String(req.emoji || ''), key },
          });
          return reply(sock, id, { ok: true });
        }
        if (suppliedKey) {
          return reply(sock, id, { ok: false, error: 'react key needs remoteJid and id' });
        }
        const cached = msgCache.get(mid);
        if (!cached || !cached.key) {
          return reply(sock, id, { ok: false, error: 'message not in bridge memory — its reaction key cannot be built' });
        }
        await wa.sendMessage(jid, {
          react: { text: String(req.emoji || ''), key: cached.key },
        });
        return reply(sock, id, { ok: true });
      }
      case 'forward': {
        // Forward one message to another chat as the owner
        // (parity G1): Baileys' forward form re-sends the
        // original out of the bridge's own message memory —
        // the same cache message_delete reads — with the
        // forwarded mark applied (force).  A message it never
        // saw is an honest refusal, never a retyped copy.
        // View-once wraps refuse, like the Go engine: Baileys
        // would silently unwrap one, and breaking the format's
        // promise is not a forward.
        const dest = jidNormalizedUser(req.dest || '');
        const mid = String(req.message_id || '').trim();
        if (!mid) return reply(sock, id, { ok: false, error: 'forward needs a message_id' });
        if (!dest) return reply(sock, id, { ok: false, error: 'forward needs a destination chat' });
        const cached = msgCache.get(mid);
        if (!cached || !cached.key || !cached.message) {
          return reply(sock, id, { ok: false, error: 'message not in bridge memory — forwarding needs the original message, and this bridge never saw it' });
        }
        const body = cached.message || {};
        if (body.viewOnceMessage || body.viewOnceMessageV2
          || body.viewOnceMessageV2Extension) {
          return reply(sock, id, { ok: false, error: 'view-once messages can\'t be forwarded — that is the promise the format makes' });
        }
        const sent = await wa.sendMessage(dest, {
          forward: cached, force: true,
        });
        return reply(sock, id, { ok: true, message_id: sent?.key?.id || '' });
      }
      case 'reject_call': {
        // The call id rides req.call_id: req.id is the request
        // correlation id (see status_view above).
        const callId = String(req.call_id || '').trim();
        if (!callId || !req.from) {
          return reply(sock, id, { ok: false, error: 'reject_call needs the call id and the caller jid' });
        }
        await wa.rejectCall(callId, String(req.from));
        return reply(sock, id, { ok: true });
      }
      case 'blocklist': {
        const jid = jidNormalizedUser(req.jid || '');
        if (!jid) return reply(sock, id, { ok: false, error: 'blocklist needs a jid' });
        if (req.action !== 'block' && req.action !== 'unblock') {
          return reply(sock, id, { ok: false, error: 'blocklist action must be block or unblock' });
        }
        await wa.updateBlockStatus(jid, req.action);
        return reply(sock, id, { ok: true });
      }
      case 'chat_disappear': {
        // Disappearing-messages timer, both scopes.  Groups
        // ride the groupToggleEphemeral IQ.  A DM has no group
        // IQ — its timer is an EPHEMERAL_SETTING protocol
        // message, which is exactly what Baileys' sendMessage
        // builds for {disappearingMessagesInChat} on a
        // non-group chat (lib/Utils/messages.js,
        // prepareDisappearingMessageSettingContent;
        // lib/Socket/messages-send.js routes only groups to
        // the IQ shortcut and lets every other chat take the
        // message path).  Same end state as the Go bridge's
        // SetDisappearingTimer, which covers both scopes too.
        const jid = jidNormalizedUser(req.chat || '');
        const secs = Number(req.seconds);
        if (!Number.isFinite(secs) || secs < 0) {
          return reply(sock, id, { ok: false, error: 'chat_disappear needs seconds >= 0 (0 turns disappearing messages off)' });
        }
        if (jid.endsWith('@g.us')) {
          await wa.groupToggleEphemeral(jid, secs);
        } else {
          await wa.sendMessage(jid, { disappearingMessagesInChat: secs });
        }
        return reply(sock, id, { ok: true });
      }
      case 'check_number': {
        // The one registration question WhatsApp publishes
        // (banchecker's number signal).  Nothing about bans is
        // returned because WhatsApp publishes nothing about bans.
        const digits = String(req.phone || '').replace(/[^\d]/g, '');
        if (!digits) return reply(sock, id, { ok: false, error: 'check_number needs a phone number' });
        const rows = await wa.onWhatsApp(`${digits}@s.whatsapp.net`);
        const row = Array.isArray(rows) ? rows[0] : null;
        if (!row) return reply(sock, id, { ok: false, error: 'WhatsApp returned no answer for that number' });
        return reply(sock, id, { ok: true, exists: !!row.exists, jid: row.jid || '' });
      }
      case 'chats': {
        const limit = Math.max(1, parseInt(req.limit || '30', 10));
        const list = [...recentByChat.entries()]
          .map(([jid2, arr]) => ({
            id: jid2,
            title: chatTitles.get(jid2) || jid2.split('@')[0],
            kind: kindOf(jid2),
            ts: (arr[arr.length - 1] || {}).ts || 0,
          }))
          .sort((a, b) => b.ts - a.ts)
          .slice(0, limit);
        return reply(sock, id, { ok: true, chats: list });
      }
      case 'status': {
        return reply(sock, id, { ok: true, program: BRIDGE_PROGRAM, build: bridgeBuildBlock(), port: PORT, user: meJid, lid: meLid, state: wa ? 'open' : 'closed' });
      }
      // Own identity (parity G3, census bundle #5). Baileys
      // carries a first-class verb for each act; refusals
      // (rate limits included) surface verbatim, never
      // retried in a loop.
      case 'profile_get': {
        const out = { ok: true, name: pushName || '' };
        try {
          const mine = await wa.fetchStatus(meJid);
          const entry = Array.isArray(mine) ? mine[0] : mine;
          out.about = (entry && typeof entry.status === 'object')
            ? String(entry.status.status || '')
            : String(entry?.status || '');
          let photo = '';
          try {
            photo = await wa.profilePictureUrl(meJid, 'image') || '';
          } catch { photo = ''; }
          out.has_photo = !!photo;
        } catch (e) {
          out.info_error = String(e.message || e);
        }
        return reply(sock, id, out);
      }
      // One OTHER contact, live (OSINT lookup): the same
      // fetchStatus + profilePictureUrl reads the own profile
      // uses, addressed at the target JID — about, photo URL —
      // plus onWhatsApp (registered or not) and the business
      // profile when the contact is a business.  A failed
      // photo read is not a failed contact read: the about
      // stands and the photo is just absent.  Last seen is NOT
      // here: Baileys publishes no last-seen fetch — it only
      // arrives through presence subscription, which this
      // bridge does not run — so the caller says so instead
      // of faking a time.
      case 'contact_info': {
        const raw = String(req.jid || '').trim();
        if (!raw) return reply(sock, id, { ok: false, error: 'contact_info needs a jid' });
        const digits = raw.replace(/[^\d]/g, '');
        const jid = raw.includes('@') ? raw : (digits ? `${digits}@s.whatsapp.net` : '');
        if (!jid) return reply(sock, id, { ok: false, error: 'contact_info needs a JID or phone number' });
        if (jid.endsWith('@g.us')) {
          // A group JID is not a contact: onWhatsApp/fetchStatus
          // refuse it, but profilePictureUrl reads the group's
          // own picture (getpp group). Photo-only reply.
          const gout = { ok: true, jid, registered: true, group: true };
          try {
            const photo = await wa.profilePictureUrl(jid, 'image') || '';
            gout.photo_url = photo;
            gout.has_photo = !!photo;
          } catch { gout.photo_url = ''; gout.has_photo = false; }
          return reply(sock, id, gout);
        }
        let registered = null;
        try {
          const rows = await wa.onWhatsApp(jid);
          const row = Array.isArray(rows) ? rows[0] : null;
          registered = row ? !!row.exists : false;
        } catch { registered = null; }
        if (registered === false) {
          return reply(sock, id, { ok: true, jid, registered: false });
        }
        const out = { ok: true, jid, registered: registered !== null ? registered : true };
        try {
          const res = await wa.fetchStatus(jid);
          const entry = Array.isArray(res) ? res[0] : res;
          out.about = (entry && typeof entry.status === 'object')
            ? String(entry.status.status || '')
            : String(entry?.status || '');
        } catch (e) {
          out.info_error = String(e.message || e);
        }
        try {
          const photo = await wa.profilePictureUrl(jid, 'image') || '';
          out.photo_url = photo;
          out.has_photo = !!photo;
        } catch { out.photo_url = ''; out.has_photo = false; }
        try {
          if (typeof wa.getBusinessProfile === 'function') {
            const biz = await wa.getBusinessProfile(jid);
            if (biz && typeof biz === 'object') {
              const business = {};
              for (const k of ['description', 'email', 'address', 'website', 'category', 'business_hours', 'address']) {
                if (biz[k] != null && biz[k] !== '') business[k] = biz[k];
              }
              if (Array.isArray(biz.categories) && biz.categories.length) business.categories = biz.categories;
              if (Object.keys(business).length) out.business = business;
            }
          }
        } catch { /* business profile is best-effort, never a failure */ }
        return reply(sock, id, out);
      }
      case 'profile_set': {
        const field = String(req.field || '');
        try {
          if (field === 'name') {
            const name = String(req.value || '').trim();
            if (!name) return reply(sock, id, { ok: false, error: 'profile_set name needs a name' });
            await wa.updateProfileName(name);
            return reply(sock, id, { ok: true, field: 'name', name });
          }
          if (field === 'about') {
            const text = String(req.value ?? '');
            await wa.updateProfileStatus(text);
            return reply(sock, id, { ok: true, field: 'about', about: text });
          }
          if (field === 'photo') {
            if (req.remove) {
              await wa.removeProfilePicture(meJid);
              return reply(sock, id, { ok: true, field: 'photo', removed: true });
            }
            const path = String(req.path || '').trim();
            if (!path) return reply(sock, id, { ok: false, error: 'profile_set photo needs a path (or remove)' });
            const buf = fs.readFileSync(path);
            // Baileys crops/squares the picture itself
            // (generateProfilePicture); the bridge hands it
            // the raw image bytes.
            await wa.updateProfilePicture(meJid, buf);
            return reply(sock, id, { ok: true, field: 'photo' });
          }
          return reply(sock, id, { ok: false, error: 'profile_set field must be name, about or photo' });
        } catch (e) {
          return reply(sock, id, { ok: false, error: String(e.message || e) });
        }
      }
      case 'privacy_get': {
        try {
          const settings = await wa.fetchPrivacySettings(true);
          return reply(sock, id, { ok: true, settings: settings || {} });
        } catch (e) {
          return reply(sock, id, { ok: false, error: String(e.message || e) });
        }
      }
      case 'privacy_set': {
        // Baileys exports one updater per category for the
        // classic categories only — a category with no
        // updater answers unsupported on this rung, never a
        // fake success (defense/stickers land here).
        const updaters = {
          lastseen: 'updateLastSeenPrivacy',
          online: 'updateOnlinePrivacy',
          profile: 'updateProfilePicturePrivacy',
          status: 'updateStatusPrivacy',
          readreceipts: 'updateReadReceiptsPrivacy',
          groupadd: 'updateGroupsAddPrivacy',
          messages: 'updateMessagesPrivacy',
          calladd: 'updateCallPrivacy',
        };
        const category = String(req.category || '').trim().toLowerCase();
        const value = String(req.value || '').trim().toLowerCase();
        const fn = updaters[category];
        if (!fn || typeof wa[fn] !== 'function') {
          return reply(sock, id, { ok: false, error: `privacy ${category || '?'} cannot be set on this bridge — Baileys has no updater for it` });
        }
        try {
          await wa[fn](value);
          const settings = await wa.fetchPrivacySettings(true).catch(() => ({}));
          return reply(sock, id, { ok: true, category, value, settings: settings || {} });
        } catch (e) {
          return reply(sock, id, { ok: false, error: String(e.message || e) });
        }
      }
      // Polls (parity G3, census bundle #6): sendMessage's
      // { poll } payload is Baileys' own creation path; the
      // creation lands in poll memory from the send result
      // too, and votes arrive via messages.upsert.
      case 'send_poll': {
        const question = String(req.question || '').trim();
        const options = Array.isArray(req.options)
          ? req.options.map((o) => String(o).trim()) : [];
        const selectable = Number(req.selectable) || 1;
        const bad = !question ? 'a poll needs a question'
          : question.length > 255 ? 'poll questions cap at 255 characters'
          : options.length < 2 || options.length > 12 ? 'a WhatsApp poll needs 2–12 options'
          : options.some((o) => !o || o.length > 100) ? 'poll options cap at 100 characters each and cannot be empty'
          : selectable < 1 || selectable > options.length ? 'the selectable count must be between 1 and the number of options'
          : '';
        if (bad) return reply(sock, id, { ok: false, error: bad });
        try {
          const sent = await wa.sendMessage(req.chat, {
            poll: { name: question, values: options, selectableCount: selectable },
          });
          const mid = sent?.key?.id || '';
          if (!mid) return reply(sock, id, { ok: false, error: 'the bridge returned no message id for the poll' });
          const creation = sent.message?.pollCreationMessage
            || sent.message?.pollCreationMessageV2
            || sent.message?.pollCreationMessageV3;
          notePollCreation(req.chat, mid, creation,
            sent.message?.messageContextInfo?.messageSecret);
          return reply(sock, id, { ok: true, message_id: mid });
        } catch (e) {
          return reply(sock, id, { ok: false, error: String(e.message || e) });
        }
      }
      // Location + contact cards (parity bundle #9):
      // sendMessage's { location } / { contacts } payloads
      // are Baileys' own forms; shape rules refuse BEFORE
      // traffic with the same words the Go engine uses.
      case 'send_location': {
        const lat = Number(req.latitude);
        const lon = Number(req.longitude);
        const bad = req.latitude === undefined || req.longitude === undefined
          || Number.isNaN(lat) || Number.isNaN(lon)
          ? 'a location pin needs numeric latitude and longitude'
          : !Number.isFinite(lat) || !Number.isFinite(lon)
          ? "a location pin's coordinates must be finite numbers"
          : lat < -90 || lat > 90 ? 'a location pin needs latitude between -90 and 90'
          : lon < -180 || lon > 180 ? 'a location pin needs longitude between -180 and 180'
          : '';
        if (bad) return reply(sock, id, { ok: false, error: bad });
        const location = { degreesLatitude: lat, degreesLongitude: lon };
        const name = String(req.name || '').trim();
        const address = String(req.address || '').trim();
        if (name) location.name = name;
        if (address) location.address = address;
        try {
          const sent = await wa.sendMessage(req.chat, { location });
          const mid = sent?.key?.id || '';
          if (!mid) return reply(sock, id, { ok: false, error: 'the bridge returned no message id for the location pin' });
          return reply(sock, id, { ok: true, message_id: mid });
        } catch (e) {
          return reply(sock, id, { ok: false, error: String(e.message || e) });
        }
      }
      case 'send_contact': {
        const name = String(req.name || '').trim();
        const vcard = String(req.vcard || '');
        const bad = !name ? 'a contact card needs a display name'
          : !vcard.trim() ? "a contact card needs a vcard — it is what the recipient's phone parses"
          : '';
        if (bad) return reply(sock, id, { ok: false, error: bad });
        try {
          const sent = await wa.sendMessage(req.chat, {
            contacts: { displayName: name, contacts: [{ vcard }] },
          });
          const mid = sent?.key?.id || '';
          if (!mid) return reply(sock, id, { ok: false, error: 'the bridge returned no message id for the contact card' });
          return reply(sock, id, { ok: true, message_id: mid });
        } catch (e) {
          return reply(sock, id, { ok: false, error: String(e.message || e) });
        }
      }
      case 'poll_results': {
        const payload = pollResultsPayload(String(req.chat || ''), String(req.message_id || ''));
        if (!payload) {
          return reply(sock, id, { ok: false, error: 'that poll is not in bridge memory — results live on polls this bridge has seen since it started' });
        }
        return reply(sock, id, { ok: true, ...payload });
      }
      // Labels (parity bundle #17): Baileys' label family —
      // addLabel rides chatModify (an app-state patch) with
      // the account's own jid as the patch address, exactly
      // the addressing the label edits themselves use; the
      // associations ride addChatLabel / addMessageLabel.
      // Shape rules refuse BEFORE traffic with the same
      // words the Go engine uses.
      case 'labels': {
        return reply(sock, id, labelsPayload());
      }
      case 'label_edit': {
        // the label's id rides as label_id: the wire's
        // bare "id" is the request's correlation id.
        const labelId = String(req.label_id || '').trim();
        const name = String(req.name || '').trim();
        const deleted = !!req.deleted;
        const hasColor = req.color !== undefined && req.color !== null;
        const color = hasColor ? Number(req.color) : 0;
        const bad = deleted && !labelId ? "deleting a label needs the label's id"
          : !deleted && !name ? 'a label needs a name'
          : hasColor && (!Number.isInteger(color) || color < 0 || color > 19)
            ? "label colors run 0 to 19 — WhatsApp's twenty label colors"
          : '';
        if (bad) return reply(sock, id, { ok: false, error: bad });
        const newId = labelId || String(Date.now());
        try {
          await wa.addLabel(meJid, { id: newId, name, color, deleted });
          noteLabelEdit({ id: newId, name, color, deleted });
          return reply(sock, id, { ok: true, label_id: newId, name, color, deleted });
        } catch (e) {
          return reply(sock, id, { ok: false, error: String(e.message || e) });
        }
      }
      case 'label_chat': {
        const chat = String(req.chat || '');
        const labelId = String(req.label_id || '').trim();
        const labeled = req.labeled === undefined ? true : !!req.labeled;
        const bad = !chat.trim() ? 'labeling needs the chat'
          : !labelId ? "labeling needs the label's id" : '';
        if (bad) return reply(sock, id, { ok: false, error: bad });
        try {
          if (labeled) await wa.addChatLabel(chat, labelId);
          else await wa.removeChatLabel(chat, labelId);
          noteLabelAssociation({ type: 'label_jid', chatId: chat, labelId },
                               labeled ? 'add' : 'remove');
          return reply(sock, id, { ok: true, chat, label_id: labelId, labeled });
        } catch (e) {
          return reply(sock, id, { ok: false, error: String(e.message || e) });
        }
      }
      case 'label_message': {
        const chat = String(req.chat || '');
        const labelId = String(req.label_id || '').trim();
        const messageId = String(req.message_id || '').trim();
        const labeled = req.labeled === undefined ? true : !!req.labeled;
        const bad = !chat.trim() ? 'labeling needs the chat'
          : !labelId ? "labeling needs the label's id"
          : !messageId ? "labeling a message needs the message's id" : '';
        if (bad) return reply(sock, id, { ok: false, error: bad });
        try {
          if (labeled) await wa.addMessageLabel(chat, messageId, labelId);
          else await wa.removeMessageLabel(chat, messageId, labelId);
          noteLabelAssociation({ type: 'label_message', chatId: chat,
                                 messageId, labelId },
                               labeled ? 'add' : 'remove');
          return reply(sock, id, { ok: true, chat, label_id: labelId,
                                   message_id: messageId, labeled });
        } catch (e) {
          return reply(sock, id, { ok: false, error: String(e.message || e) });
        }
      }
      // Product catalog (parity bundle #17): Baileys'
      // business socket carries the whole surface —
      // getCatalog / getCollections read it, productCreate /
      // productUpdate / productDelete write it.  The Go
      // engine has no equivalent (whatsmeow implements no
      // catalog API) and refuses these verbs in words.
      case 'catalog': {
        const jid = String(req.jid || '').trim() || meJid;
        const limit = Math.min(100, Math.max(1, Number(req.limit) || 10));
        const cursor = String(req.cursor || '');
        try {
          const res = await wa.getCatalog({ jid, limit,
            ...(cursor ? { cursor } : {}) });
          let collections = [];
          let collectionsError = '';
          try {
            const c = await wa.getCollections(jid);
            collections = (c?.collections || []).map((col) => ({
              id: String(col?.id || ''), name: String(col?.name || ''),
              product_ids: (col?.products || []).map(
                (p) => String(p?.id || '')),
            }));
          } catch (e) {
            collectionsError = String(e.message || e);
          }
          return reply(sock, id, {
            ok: true, jid,
            products: (res?.products || []).map(productRow),
            collections,
            ...(collectionsError
              ? { collections_error: collectionsError } : {}),
            next_cursor: res?.nextPageCursor || '',
          });
        } catch (e) {
          return reply(sock, id, { ok: false, error: String(e.message || e) });
        }
      }
      case 'catalog_product': {
        const action = String(req.action || '').trim();
        const productId = String(req.product_id || '').trim();
        const name = String(req.name || '').trim();
        const price = Number(req.price);
        const currency = String(req.currency || '').trim().toUpperCase();
        const fieldBad = !name ? 'a product needs a name'
          : req.price === undefined || req.price === null
            || Number.isNaN(price) || price < 0
            ? 'a product price must be a number, 0 or more'
          : !/^[A-Z]{3}$/.test(currency)
            ? 'a product needs its currency as a three-letter code, e.g. NGN'
          : '';
        try {
          if (action === 'delete') {
            if (!productId) return reply(sock, id, { ok: false, error: "deleting a product needs the product's id" });
            const res = await wa.productDelete([productId]);
            const deleted = Number(res?.deleted || 0);
            if (!deleted) {
              return reply(sock, id, { ok: false, error: 'WhatsApp deleted 0 products — that product is not in the catalog as the server holds it' });
            }
            return reply(sock, id, { ok: true, deleted });
          }
          if (action !== 'create' && action !== 'update') {
            return reply(sock, id, { ok: false, error: 'catalog_product action must be create, update or delete' });
          }
          if (fieldBad) return reply(sock, id, { ok: false, error: fieldBad });
          if (action === 'update' && !productId) {
            return reply(sock, id, { ok: false, error: "changing a product needs the product's id" });
          }
          const body = {
            name, description: String(req.description || ''),
            price, currency, images: [],
          };
          if (req.retailer_id) body.retailerId = String(req.retailer_id);
          if (req.url) body.url = String(req.url);
          if (action === 'create') {
            const created = await wa.productCreate(
              { ...body, originCountryCode: undefined });
            return reply(sock, id, { ok: true, product: productRow(created) });
          }
          const updated = await wa.productUpdate(productId, body);
          return reply(sock, id, { ok: true, product: productRow(updated) });
        } catch (e) {
          return reply(sock, id, { ok: false, error: String(e.message || e) });
        }
      }
      default:
        // wave 26: department verbs (sticker_react/chat_theme/
        // richmsg, whatsapp-wave26.mjs), then workstream 3:
        // group/community commands (read-only) before "unknown cmd",
        // then the mutating admin commands (owner-confirmed on the Python side).
        return (await handleVoipCommand(sock, req))
          || (await handlePeacePortCommand(sock, req))
          || (await handleWave26Command(sock, req))
          || (await registerGroupCommands({ getSocket: () => wa, reply, log })(sock, req))
          || (await registerGroupAdminCommands({ getSocket: () => wa, reply, log, getCachedMessage: (id) => msgCache.get(id) })(sock, req))
          || reply(sock, id, { ok: false, error: `unknown cmd: ${cmd}` });
    }
  } catch (e) {
    return reply(sock, id, { ok: false, error: e.message || String(e) });
  }
}

// ── TCP server ───────────────────────────────────────────────────────────────
const server = net.createServer((sock) => {
  clients.add(sock);
  // send current state immediately so a fresh client knows where we stand
  sock.write(JSON.stringify(statusPayload(connState === 'open' ? 'open' : connState === 'parked' ? 'parked' : 'closed')) + '\n');
  let buf = '';
  sock.on('data', (chunk) => {
    buf += chunk.toString('utf8');
    let idx;
    while ((idx = buf.indexOf('\n')) >= 0) {
      const line = buf.slice(0, idx).trim();
      buf = buf.slice(idx + 1);
      if (!line) continue;
      let req;
      try { req = JSON.parse(line); } catch { continue; }
      if (req && req.cmd) handleCommand(sock, req);
    }
  });
  const drop = () => clients.delete(sock);
  sock.on('close', drop);
  sock.on('error', drop);
});

// Run only as the main script: importing this module (the
// fake-leg tests construct payloads through its builders)
// must not open the TCP listener or a WhatsApp socket.
const isMainScript = process.argv[1]
  && path.resolve(process.argv[1])
    === fileURLToPath(import.meta.url);
if (isMainScript) {
  server.listen(PORT, '127.0.0.1', () => {
    log(`listening on 127.0.0.1:${PORT}; creds=${CREDS_DIR}; media=${MEDIA_DIR}`);
    loadReconnectState();
    setInterval(heartbeat, HEARTBEAT_MS);
    safeConnect();
  });
  process.on('SIGINT', () => process.exit(0));
  process.on('SIGTERM', () => process.exit(0));
}
