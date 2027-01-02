// whatsapp-peaceport.mjs — Peace-xmd bridge shapes ported to Devon.
//
// Peace-xmd (the owner's WhatsApp bot, Baileys 7.3.1) proved these
// raw protocol shapes live; Devon had none of them (audit
// 2027-01-02: no a2ui_form, no webview CTA, no button icons, no
// businessInteractionPills, no showAdminBadge, no status reaction
// sticker, no view-once album in bridge/ or nomorals/).  Ported
// shapes, Devon law applied (explicit audience, honest refusals,
// bounded state, no silent downgrade under a claim):
//
//   send_native_form   {chat, title, fields:[{label, options?,
//                       required?}], body?, footer?, button_text?}
//     interactiveMessage native_flow form_message, a2ui_form v2
//     (ChoicePicker / CompositePillWithChoicePicker / InputFields),
//     biz stanza native_flow name=form_message.  Answers return as
//     interactiveResponseMessage.nativeFlowResponseMessage
//     {name:'form_message', paramsJson}; parseFormAnswer below is
//     wired into messages.upsert and broadcast as
//     {type:'native_form_answer', session, answers, known} —
//     answers are surfaced openly, never silently harvested, and
//     an expired/unknown session still broadcasts (known:false)
//     instead of dropping the person's reply.
//   send_webview       {chat, url, label?, body?}
//     cta_url with webview_interaction + in_app_webview, https only.
//   send_icon_buttons  {chat, body, buttons:[{label, id, icon}]}
//     quick_reply buttons carrying native icon REVIEW / DEFAULT /
//     PROMOTION / DOCUMENT (unknown icons refuse, never strip).
//   send_biz_pills     {chat, number, name?, description?, pills?}
//     Business vcard + ContextInfo.businessInteractionPills
//     (proto field 78, PillType 1..12, entryPoint 2).  DM only:
//     a group/channel chat refuses in words.  When the pinned
//     proto lacks the field, the plain contact card goes out and
//     the reply says mode:'plain' — never a pills claim.
//   admin_badge        {chat, on, label?}
//     protocolMessage type 30 GROUP_MEMBER_LABEL_CHANGE with
//     MemberLabel.showAdminBadge + meta member_tag node.  Group
//     chats only.
//   status_reaction_post {emoji, path, caption?, audience,
//                       coverage?}
//     Status image/video carrying interactiveAnnotations[]
//     {polygonVertices, sticker:{emojis}} — viewers tapping flood
//     the emoji and the poster privately receives the reaction.
//     Audience is explicit (status_send law: no guessed fan-out).
//     Inbound taps arrive as statusStickerInteractionMessage /
//     reactionMessage at status@broadcast; parseStatusReaction is
//     wired into messages.upsert -> {type:'status_reaction', ...}.
//   send_vo_album      {chat, items:[{path, kind}]}
//     Native album: parent albumMessage {expectedImageCount,
//     expectedVideoCount}, each child prepared, viewOnce-flagged,
//     messageAssociation MEDIA_ALBUM=1 + parent key + index,
//     relayed in order.  2..10 items, image/video only.
//
// Exactly-once: dedupe_key cache like whatsapp-wave26.mjs.
// Pure builders/validators exported for tests; deps injected
// (getSocket, reply, log, proto, generateWAMessageFromContent,
// prepareWAMessageMedia, bizNodesFor) so importing opens no
// socket and touches no credentials.

import fs from 'node:fs';
import { randomBytes, randomUUID } from 'node:crypto';

export const PEACEPORT_VERBS = [
  'send_native_form', 'send_webview', 'send_icon_buttons',
  'send_biz_pills', 'admin_badge', 'status_reaction_post',
  'send_vo_album', 'send_native_card',
];

const clean = (s, cap) => String(s ?? '')
  .replace(/[\u0000-\u001f\u007f]/g, ' ').replace(/\s+/g, ' ')
  .trim().slice(0, cap);
const slug = (s) => clean(s, 40).toLowerCase()
  .replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '') || 'field';

// ── native form ─────────────────────────────────────────────────────

export const MAX_FORM_FIELDS = 5;
export const MAX_FORM_OPTIONS = 6;

export function validateFormFields(fields) {
  if (!Array.isArray(fields) || !fields.length) {
    return 'send_native_form needs fields (1..5)';
  }
  if (fields.length > MAX_FORM_FIELDS) {
    return `send_native_form takes at most ${MAX_FORM_FIELDS} fields`;
  }
  for (const f of fields) {
    if (!clean(f?.label, 60)) return 'every form field needs a label';
    if (f.options != null) {
      if (!Array.isArray(f.options) || f.options.length < 2) {
        return `field "${clean(f.label, 60)}" needs at least 2 options`;
      }
      if (f.options.length > MAX_FORM_OPTIONS) {
        return `field "${clean(f.label, 60)}" takes at most `
          + `${MAX_FORM_OPTIONS} options`;
      }
      if (f.options.some((o) => !clean(o, 40))) {
        return `field "${clean(f.label, 60)}" has an empty option`;
      }
    }
  }
  return '';
}

export function buildFormPayload(title, fields,
  session = randomBytes(4).toString('hex')) {
  const id = (n) => `${n}_${session}`;
  const choice = fields.filter((f) => f.options);
  const input = fields.filter((f) => !f.options);
  const components = [];
  const steps = [];
  choice.forEach((f, i) => {
    const fid = id(slug(f.label));
    steps.push(fid);
    components.push({
      id: fid,
      component: i === 0 ? 'ChoicePicker'
        : 'CompositePillWithChoicePicker',
      variant: 'mutuallyExclusive',
      label: clean(f.label, 60),
      allow_custom_answer: false,
      button: 'Next',
      ...(i === 0 ? { default_id: slug(f.options[0]) } : {}),
      options: f.options.map((o) => ({
        id: slug(o), title: clean(o, 40),
      })),
    });
  });
  if (input.length) {
    steps.push('step_details');
    components.push({
      id: 'step_details', component: 'InputFields',
      label: 'Details', button: 'Submit',
      fields: input.map((f) => ({
        id: id(slug(f.label)), label: clean(f.label, 60),
        type: 'text', required: f.required !== false,
      })),
    });
  }
  components.unshift({ id: 'form', component: 'form', children: steps });
  return {
    session,
    payload: {
      version: '2',
      payload: { type: 'a2ui_form', data: { root: 'form', components } },
    },
  };
}

export const FORM_BIZ_NODES = [{ tag: 'biz', attrs: {}, content: [
  { tag: 'interactive', attrs: { type: 'native_flow', v: '1' }, content: [
    { tag: 'native_flow', attrs: { name: 'form_message' } }] }] }];

export function buildNativeFormContent(req, session) {
  const title = clean(req.title, 60) || 'Form';
  const { payload } = buildFormPayload(title, req.fields, session);
  return { interactiveMessage: {
    header: { title: clean(req.header, 60) || 'Devon',
      subtitle: title, hasMediaAttachment: false },
    body: { text: clean(req.body, 500)
      || `📋 *${title}*\n${req.fields.length} step`
        + `${req.fields.length > 1 ? 's' : ''} — tap below.` },
    footer: { text: clean(req.footer, 60) || 'Devon · peacethefirst' },
    nativeFlowMessage: {
      messageVersion: 1,
      messageParamsJson: JSON.stringify(payload),
      buttons: [{ name: 'form_message', buttonParamsJson:
        JSON.stringify({
          display_text: clean(req.button_text, 40) || '📋 Open form',
        }) }],
    },
  } };
}

// Bounded pending-form store: expiry + LRU eviction + answer
// dedupe.  In-memory by design (a restart forgets open forms;
// the answer still broadcasts with known:false).
export class FormSessions {
  constructor({ max = 50, ttlMs = 3600e3 } = {}) {
    this.max = max; this.ttlMs = ttlMs;
    this.map = new Map(); this.seen = new Set();
  }
  add(session, meta, now = Date.now()) {
    this.map.set(session, { ...meta, at: now });
    while (this.map.size > this.max) {
      this.map.delete(this.map.keys().next().value);
    }
  }
  get(session, now = Date.now()) {
    const m = this.map.get(session);
    if (!m) return null;
    if (now - m.at > this.ttlMs) { this.map.delete(session); return null; }
    return m;
  }
  markSeen(id) {
    if (!id || this.seen.has(id)) return false;
    this.seen.add(id);
    if (this.seen.size > 200) {
      this.seen.delete(this.seen.values().next().value);
    }
    return true;
  }
}

export function parseFormAnswer(msg) {
  const inner = msg?.message?.interactiveResponseMessage
    || msg?.message?.ephemeralMessage?.message?.interactiveResponseMessage
    || msg?.message?.viewOnceMessage?.message?.interactiveResponseMessage
    || msg?.message?.viewOnceMessageV2?.message?.interactiveResponseMessage;
  const flow = inner?.nativeFlowResponseMessage;
  if (!flow || flow.name !== 'form_message') return null;
  let answers;
  try { answers = JSON.parse(flow.paramsJson || '{}'); } catch { return null; }
  if (answers && Object.keys(answers).length === 1
      && typeof answers.response === 'string') {
    try { answers = JSON.parse(answers.response); } catch { return null; }
  }
  const keys = Object.keys(answers || {});
  if (!keys.length) return null;
  const m = keys[0].match(/_([a-z0-9]{4,})$/i);
  if (!m) return null;
  const session = m[1];
  const out = {};
  for (const [k, v] of Object.entries(answers)) {
    if (!k.endsWith(`_${session}`)) continue;
    out[k.slice(0, -(session.length + 1))] =
      clean(Array.isArray(v) ? v.join(', ') : v, 300);
  }
  return Object.keys(out).length ? { session, answers: out } : null;
}

// ── webview + icon buttons ──────────────────────────────────────────

export function parseWebviewUrl(raw) {
  let url;
  try { url = new URL(String(raw || '')); } catch {
    return { error: 'send_webview needs an https url' };
  }
  if (url.protocol !== 'https:') {
    return { error: 'send_webview takes https links only' };
  }
  return { url: url.href };
}

export function buildWebviewContent(req) {
  const { url } = parseWebviewUrl(req.url);
  return { interactiveMessage: {
    header: { title: clean(req.header, 60) || 'Devon',
      subtitle: 'In-app open', hasMediaAttachment: false },
    body: { text: clean(req.body, 500)
      || `🌐 Tap to open inside WhatsApp:\n${url}` },
    footer: { text: clean(req.footer, 60) || 'Devon · peacethefirst' },
    nativeFlowMessage: {
      messageVersion: 1,
      messageParamsJson: JSON.stringify(
        { landing_page_url: url, webview_interaction: true }),
      buttons: [{ name: 'cta_url', buttonParamsJson: JSON.stringify({
        display_text: clean(req.label, 40) || 'Open site',
        url, merchant_url: url,
        webview_interaction: true, in_app_webview: true,
      }) }],
    },
  } };
}

export const BUTTON_ICONS = ['REVIEW', 'DEFAULT', 'PROMOTION', 'DOCUMENT'];

export function validateIconButtons(buttons) {
  if (!Array.isArray(buttons) || !buttons.length || buttons.length > 3) {
    return 'send_icon_buttons needs 1..3 buttons';
  }
  for (const b of buttons) {
    if (!clean(b?.label, 40) || !String(b?.id || '').trim()) {
      return 'every icon button needs a label and an id';
    }
    if (!BUTTON_ICONS.includes(b.icon)) {
      return `unknown button icon ${String(b.icon).slice(0, 40)} `
        + `(one of ${BUTTON_ICONS.join('/')})`;
    }
  }
  return '';
}

export function buildIconButtonsContent(req) {
  return { interactiveMessage: {
    header: { title: clean(req.header, 60) || 'Devon',
      subtitle: clean(req.subtitle, 60) || 'Native button icons',
      hasMediaAttachment: false },
    body: { text: clean(req.body, 500) || '🎛️ Tap one.' },
    footer: { text: clean(req.footer, 60) || 'Devon · peacethefirst' },
    nativeFlowMessage: {
      messageVersion: 1,
      buttons: req.buttons.map((b) => ({
        name: 'quick_reply',
        buttonParamsJson: JSON.stringify({
          display_text: clean(b.label, 40),
          id: String(b.id).slice(0, 256),
          icon: b.icon,
        }),
      })),
    },
  } };
}

// ── business pills ──────────────────────────────────────────────────

export const PILL_TYPES = {
  VIEW_BUSINESS: 1, CHAT: 2, CALL: 3, CATALOG: 4, CHANNEL: 5,
  BOOK_APPOINTMENT: 6, OFFERS: 7, BESTSELLERS: 8, MENU: 9,
  ABOUT: 10, SHOP: 11, ORDER: 12,
};
export const ENTRY_POINT_CONTACT_CARD = 2;

const escVcard = (s) => String(s).replace(/\\/g, '\\\\')
  .replace(/;/g, '\\;').replace(/,/g, '\\,')
  .replace(/\r?\n/g, '\\n');
// Display fields are caller-typed: strip controls/bidi and any
// raw identity (JID, phone, long digit run) so a name cannot
// dress a stranger's number as the business or inject vcard lines.
const cleanBiz = (s) => String(s ?? '')
  .replace(/[\u0000-\u001f\u007f-\u009f\u061c\u200b\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff]/g, ' ')
  .replace(/\b\d{7,15}(?::\d+)?@(s\.whatsapp\.net|lid|g\.us)\b/g, '@member')
  .replace(/\+\d[\d\s().-]{6,}\d/g, '@member')
  .replace(/@\d{7,}\b/g, '@member').replace(/\b\d{11,15}\b/g, '@member')
  .replace(/[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]/g, ' ')
  .replace(/\s+/g, ' ').trim();
const capCp = (s, n) => [...s].slice(0, n).join('').trim();

export function buildBizCard({ number, name = 'Devon',
  description = '', pills = null } = {}) {
  const digits = String(number || '').replace(/\D/g, '');
  // E.164 shape: a leading zero is a national trunk prefix, not
  // a country code — waid/businessJid would name a non-number.
  if (!/^[1-9]\d{6,14}$/.test(digits)) {
    throw new Error('send_biz_pills needs a valid phone number');
  }
  const displayName = capCp(cleanBiz(name), 64) || 'Devon';
  if (pills != null && (!Array.isArray(pills) || !pills.length
      || pills.length > 64)) {
    throw new Error('pills must name 1..64 pill types');
  }
  const types = [...new Set(pills == null
    ? Object.values(PILL_TYPES)
    : pills.map((p) => {
      const t = typeof p === 'number'
        ? p : PILL_TYPES[String(p).toUpperCase()];
      if (!Object.values(PILL_TYPES).includes(t)) {
        throw new Error(`unknown pill: ${String(p).slice(0, 40)}`);
      }
      return t;
    }))];
  const vcard = [
    'BEGIN:VCARD', 'VERSION:3.0', 'N:;;;;',
    `FN:${escVcard(displayName)}`,
    `item1.TEL;waid=${digits}:+${digits}`, 'item1.X-ABLabel:Mobile',
    `X-WA-BIZ-NAME:${escVcard(displayName)}`,
    `X-WA-BIZ-DESCRIPTION:${escVcard(
      capCp(cleanBiz(description), 200) || displayName)}`,
    'END:VCARD',
  ].join('\n');
  return {
    displayName, vcard,
    contextInfo: { businessInteractionPills: {
      businessJid: `${digits}@s.whatsapp.net`,
      entryPoint: ENTRY_POINT_CONTACT_CARD,
      pills: types.map((pillType) => ({ pillType })),
    } },
  };
}

export function protoHasBizPills(proto) {
  try {
    return !!proto?.Message?.ContextInfo?.prototype
      && 'businessInteractionPills'
        in proto.Message.ContextInfo.prototype;
  } catch { return false; }
}

// ── admin badge ─────────────────────────────────────────────────────

export function buildAdminBadge({ on = true, label = 'DEVON',
  timestamp } = {}) {
  const text = capCp(cleanBiz(label), 30);
  return {
    message: { protocolMessage: {
      type: 30, // GROUP_MEMBER_LABEL_CHANGE
      memberLabel: {
        label: text,
        labelTimestamp: Number.isFinite(timestamp) && timestamp > 0
          ? Math.floor(timestamp) : Math.floor(Date.now() / 1000),
        showAdminBadge: !!on,
      },
    } },
    options: { additionalNodes: [{
      tag: 'meta',
      attrs: { tag_reason: 'user_update', appdata: 'member_tag' },
      content: undefined,
    }] },
  };
}

// ── status reaction sticker ─────────────────────────────────────────

const EMOJI_RE = /^[\p{Extended_Pictographic}\p{Regional_Indicator}\u{1F3FB}-\u{1F3FF}️‍]+$/u;
export function isEmojiToken(token) {
  return typeof token === 'string' && token.length > 0
    && EMOJI_RE.test(token)
    && /\p{Extended_Pictographic}|\p{Regional_Indicator}/u.test(token);
}

export function buildReactionAnnotation(emoji, coverage = 1) {
  if (!isEmojiToken(String(emoji ?? ''))) return null;
  const cov = Number.isFinite(coverage) ? coverage : 1;
  const c = Math.min(1, Math.max(0.05, cov));
  const lo = (1 - c) / 2;
  const hi = 1 - lo;
  return {
    polygonVertices: [
      { x: lo, y: lo }, { x: hi, y: lo },
      { x: hi, y: hi }, { x: lo, y: hi }],
    sticker: { emojis: String(emoji) },
  };
}

const USER_JID_RE = /^\d{5,20}(:\d+)?@(s\.whatsapp\.net|lid)$/;
export function parseStatusReaction(msg) {
  if (msg?.key?.remoteJid !== 'status@broadcast') return null;
  const from = msg.key.participant || '';
  if (!USER_JID_RE.test(from)) return null;
  const inter = msg.message?.statusStickerInteractionMessage;
  if (inter?.stickerKey && inter.type === 1
      && isEmojiToken(inter.stickerKey)) {
    return { from, emoji: inter.stickerKey,
      statusId: String(inter.key?.id || '').slice(0, 128),
      kind: 'sticker' };
  }
  const react = msg.message?.reactionMessage;
  if (react?.text && isEmojiToken(react.text)) {
    return { from, emoji: react.text,
      statusId: String(react.key?.id || '').slice(0, 128),
      kind: 'reaction' };
  }
  return null;
}

// ── view-once album ─────────────────────────────────────────────────

export const ALBUM_MIN = 2;
export const ALBUM_MAX = 10;
export const MEDIA_ALBUM = 1; // proto MessageAssociation.AssociationType

export function validateAlbumItems(items) {
  if (!Array.isArray(items) || items.length < ALBUM_MIN
      || items.length > ALBUM_MAX) {
    return `send_vo_album needs ${ALBUM_MIN}..${ALBUM_MAX} items`;
  }
  for (const it of items) {
    if (!String(it?.path || '').trim()) {
      return 'every album item needs a path';
    }
    if (!['image', 'video'].includes(it.kind)) {
      return `album item kind must be image or video, not `
        + String(it.kind).slice(0, 40);
    }
  }
  return '';
}

export async function sendVoAlbum({ sock, chat, items, prepare,
  generate, readFile = (p) => fs.readFileSync(p),
  sleep = (ms) => new Promise((r) => setTimeout(r, ms)),
  spacingMs = 400 }) {
  const images = items.filter((i) => i.kind === 'image').length;
  const videos = items.length - images;
  const parent = await sock.sendMessage(chat, {
    album: { expectedImageCount: images, expectedVideoCount: videos },
  });
  const parentKey = { remoteJid: chat, id: parent.key.id,
    ...(parent.key.participant
      ? { participant: parent.key.participant } : {}) };
  const ids = [];
  for (let i = 0; i < items.length; i++) {
    const { kind, path: filePath } = items[i];
    const prepared = await prepare({ [kind]: readFile(filePath) },
      { upload: sock.waUploadToServer });
    const node = prepared[`${kind}Message`];
    if (!node) throw new Error(`Baileys did not prepare ${kind} ${i + 1}`);
    node.viewOnce = true;
    const content = { [`${kind}Message`]: node,
      messageContextInfo: { messageAssociation: {
        associationType: MEDIA_ALBUM, parentMessageKey: parentKey,
        messageIndex: i } } };
    const msg = generate(chat, content,
      { userJid: sock.user?.id });
    await sock.relayMessage(chat, msg.message,
      { messageId: msg.key.id });
    ids.push(msg.key.id);
    if (spacingMs && i < items.length - 1) await sleep(spacingMs);
  }
  return { parent_id: parent.key.id, message_ids: ids, images, videos };
}

// ── native card ─────────────────────────────────────────────────────
// The card surface Peace proved live 2027-01-02 (owner phone,
// playable board + wallet): rich-response message, markdown
// section on top, HTML inside an embedded screen tab, edit
// relay right after. Own bot JID only (device suffix stripped);
// no foreign proof, number, branding or external url rides it.
// HTML is self-contained and bounded; nothing in it can call
// back, so callers keep real state on commands and send the
// plain message alongside.

export const NATIVE_CARD_MAX_HTML = 64 * 1024;

export function validateNativeCard(req) {
  const html = String(req?.html || '');
  if (!html.trim()) return 'send_native_card needs html';
  if (Buffer.byteLength(html) > NATIVE_CARD_MAX_HTML) {
    return 'send_native_card html is oversize (64KB cap)';
  }
  if (/https?:\/\//i.test(html)) {
    return 'send_native_card html must be self-contained '
      + '(no external urls)';
  }
  return '';
}

export function buildNativeCardContent(req, botJid,
  responseId) {
  const jid = String(botJid || '').replace(/:\d+@/, '@');
  if (!/@(s\.whatsapp\.net|lid|bot)$/.test(jid)) {
    throw new Error('send_native_card needs own bot jid');
  }
  const t = clean(req.title, 120) || 'Devon';
  const h = Math.min(900, Math.max(200,
    Math.round(Number(req.height) || 460)));
  const unified = {
    response_id: responseId,
    sections: [{ __typename: 'GenAIUnifiedResponseSection',
      view_model: { __typename: 'GenAISingleLayoutViewModel',
        primitive: { __typename: 'GenAIMarkdownTextUXPrimitive',
          text: t } } }],
    embedded_screens: [{ title: 'Preview', content: [{
      __typename: 'FOAIDNixelButtonSheets',
      tabs: [{ id: 'tab_0', tab_header: t,
        sections: [{ __typename: 'GenAIUnifiedResponseSection',
          view_model: { __typename: 'GenAISingleLayoutViewModel',
            primitive: {
              __typename: 'GenAIaeacdsnwHtmlPrimitive',
              payload: String(req.html), trusted_sources: [],
              height: h } } }],
        step_entries: [] }],
    }] }],
  };
  return {
    messageContextInfo: {
      deviceListMetadata: {}, deviceListMetadataVersion: 2,
      botMetadata: { botResponseId: responseId,
        messageDisclaimerText: t },
    },
    botForwardedMessage: { message: { richResponseMessage: {
      messageType: 1,
      submessages: [{ messageType: 2, messageText: t }],
      unifiedResponse: {
        data: Buffer.from(JSON.stringify(unified)).toString('base64') },
      contextInfo: {
        forwardingScore: 1, isForwarded: true, forwardOrigin: 4,
        forwardedAiBotMessageInfo: { botJid: jid },
      },
    } } },
  };
}

// ── validation + handler ────────────────────────────────────────────

export function validatePeacePortCmd(req) {
  const cmd = String(req?.cmd || '');
  if (!PEACEPORT_VERBS.includes(cmd)) {
    return [`unknown peaceport verb ${cmd}`];
  }
  const errors = [];
  const chat = String(req.chat || '').trim();
  if (cmd !== 'status_reaction_post' && !chat) {
    errors.push(`${cmd} needs chat`);
  }
  if (cmd === 'send_native_form') {
    const e = validateFormFields(req.fields);
    if (e) errors.push(e);
  }
  if (cmd === 'send_webview') {
    const p = parseWebviewUrl(req.url);
    if (p.error) errors.push(p.error);
  }
  if (cmd === 'send_icon_buttons') {
    const e = validateIconButtons(req.buttons);
    if (e) errors.push(e);
  }
  if (cmd === 'send_biz_pills') {
    if (chat && !/@(s\.whatsapp\.net|lid)$/.test(chat)) {
      errors.push('send_biz_pills is DM-only — pills do not '
        + 'render in groups/channels; send it to a DM chat');
    }
    try {
      buildBizCard({ number: req.number, pills: req.pills ?? null });
    } catch (e) { errors.push(e.message); }
  }
  if (cmd === 'admin_badge' && chat && !chat.endsWith('@g.us')) {
    errors.push('admin_badge needs a group chat (@g.us)');
  }
  if (cmd === 'status_reaction_post') {
    if (!isEmojiToken(String(req.emoji || ''))) {
      errors.push('status_reaction_post needs an emoji');
    }
    if (!String(req.path || '').trim()) {
      errors.push('status_reaction_post needs an image/video path '
        + '(the reaction sticker rides media, not text status)');
    }
    if (!Array.isArray(req.audience) || !req.audience.length) {
      errors.push('status_reaction_post needs an explicit audience '
        + '(status_send law: no guessed fan-out)');
    }
  }
  if (cmd === 'send_vo_album') {
    const e = validateAlbumItems(req.items);
    if (e) errors.push(e);
  }
  if (cmd === 'send_native_card') {
    const e = validateNativeCard(req);
    if (e) errors.push(e);
  }
  return errors;
}

export default function registerPeacePortCommands(deps) {
  const {
    getSocket, reply, log, proto,
    generateWAMessageFromContent, prepareWAMessageMedia, bizNodesFor,
  } = deps;
  const sessions = deps.sessions || new FormSessions();
  const dedupe = deps.dedupe || (() => {
    const done = new Map();
    return {
      get: (k) => (k ? done.get(k) : undefined),
      put: (k, v) => {
        if (!k) return;
        done.set(k, v);
        while (done.size > 512) done.delete(done.keys().next().value);
      },
    };
  })();

  async function relay(chat, content, req, nodes) {
    const wa = getSocket();
    const waMsg = await generateWAMessageFromContent(chat, content,
      { userJid: wa.user?.id });
    const messageId = String(req.client_message_id || '').trim()
      || waMsg.key.id;
    const additionalNodes = nodes
      || (bizNodesFor ? bizNodesFor(chat, content) : []);
    await wa.relayMessage(chat, waMsg.message, {
      messageId,
      ...(additionalNodes.length ? { additionalNodes } : {}),
    });
    return messageId;
  }

  const handlers = {
    send_native_form: async (req) => {
      const chat = String(req.chat);
      const session = randomBytes(4).toString('hex');
      const content = buildNativeFormContent(req, session);
      const messageId = await relay(chat, content, req, FORM_BIZ_NODES);
      sessions.add(session, {
        chat, title: clean(req.title, 60) || 'Form',
        labels: Object.fromEntries(req.fields.map((f) => [
          slug(f.label), clean(f.label, 60)])),
      });
      return { ok: true, message_id: messageId, session };
    },

    send_webview: async (req) => {
      const messageId = await relay(String(req.chat),
        buildWebviewContent(req), req);
      return { ok: true, message_id: messageId };
    },

    send_icon_buttons: async (req) => {
      const messageId = await relay(String(req.chat),
        buildIconButtonsContent(req), req);
      return { ok: true, message_id: messageId };
    },

    send_biz_pills: async (req) => {
      const chat = String(req.chat);
      const card = buildBizCard({
        number: req.number,
        name: req.name || 'Devon',
        description: req.description || '',
        pills: req.pills ?? null,
      });
      const wa = getSocket();
      if (protoHasBizPills(proto)) {
        try {
          const messageId = await relay(chat,
            { contactMessage: card }, req, []);
          return { ok: true, message_id: messageId, mode: 'pills' };
        } catch { /* fall through to the plain card, named below */ }
      }
      const sent = await wa.sendMessage(chat, {
        contacts: { displayName: card.displayName,
          contacts: [{ vcard: card.vcard }] },
      });
      return { ok: true, message_id: sent?.key?.id || '',
        mode: 'plain',
        note: 'business pills unavailable on this connection — '
          + 'plain contact card sent' };
    },

    admin_badge: async (req) => {
      const wa = getSocket();
      const { message, options } = buildAdminBadge({
        on: req.on !== false,
        // ?? not ||: an explicit empty label clears the tag.
        label: req.label ?? 'DEVON',
      });
      await wa.relayMessage(String(req.chat), message, options);
      return { ok: true, on: req.on !== false,
        label: message.protocolMessage.memberLabel.label };
    },

    status_reaction_post: async (req) => {
      const annotation = buildReactionAnnotation(req.emoji,
        Number(req.coverage ?? 1));
      if (!annotation) throw new Error('reaction emoji not usable');
      const filePath = String(req.path);
      let buf;
      try { buf = fs.readFileSync(filePath); } catch {
        throw new Error(`status media not found: ${filePath}`);
      }
      const kind = /\.(mp4|mov|gif)$/i.test(filePath) ? 'video'
        : /\.(jpg|jpeg|png|webp)$/i.test(filePath) ? 'image' : '';
      if (!kind) {
        throw new Error('status media must be an image or a video: '
          + filePath);
      }
      const wa = getSocket();
      const sent = await wa.sendMessage('status@broadcast', {
        [kind]: buf,
        caption: String(req.caption || ''),
        interactiveAnnotations: [annotation],
      }, { statusJidList: req.audience.map(String) });
      return { ok: true, message_id: sent?.key?.id || '' };
    },

    send_native_card: async (req) => {
      const chat = String(req.chat);
      const wa = getSocket();
      const responseId = randomUUID();
      const content = buildNativeCardContent(
        req, wa.user?.id, responseId);
      const messageId = await relay(chat, content, req, []);
      // Edit refresh right after — part of the working shape;
      // failure never fails the send, the card already relayed.
      try {
        const editId = '3EB0' + randomUUID().replace(/-/g, '')
          .slice(0, 36).toUpperCase();
        await wa.relayMessage(chat, { botForwardedMessage: {
          message: { protocolMessage: {
            key: { remoteJid: chat, fromMe: true, id: messageId },
            type: 14, editedMessage: content,
          } } } }, { messageId: editId });
      } catch { /* best-effort */ }
      return { ok: true, message_id: messageId };
    },

    send_vo_album: async (req) => {
      for (const it of req.items) {
        if (!fs.existsSync(String(it.path))) {
          throw new Error(`album item not found: ${it.path}`);
        }
      }
      const out = await sendVoAlbum({
        sock: getSocket(), chat: String(req.chat), items: req.items,
        prepare: prepareWAMessageMedia,
        generate: generateWAMessageFromContent,
        spacingMs: Number.isFinite(req.spacing_ms)
          ? Math.max(0, Math.min(2000, req.spacing_ms)) : 400,
      });
      return { ok: true, ...out };
    },
  };

  const handle = async function handlePeacePortCommand(sock, req) {
    const cmd = String(req?.cmd || '');
    if (!PEACEPORT_VERBS.includes(cmd)) return false;
    const dedupeKey = String(req.dedupe_key || '').trim();
    const cached = dedupe.get(dedupeKey);
    if (cached) {
      reply(sock, req.id, { ...cached, deduped: true });
      return true;
    }
    const errors = validatePeacePortCmd(req);
    if (errors.length) {
      reply(sock, req.id, { ok: false, error: errors.join('; ') });
      return true;
    }
    try {
      const out = await handlers[cmd](req);
      dedupe.put(dedupeKey, out);
      reply(sock, req.id, out);
    } catch (e) {
      const error = String(e?.message || e);
      if (log) log('peaceport', cmd, 'refused:', error);
      reply(sock, req.id, { ok: false, error });
    }
    return true;
  };
  // Inbound seams for messages.upsert in the main bridge.
  handle.sessions = sessions;
  handle.parseFormAnswer = parseFormAnswer;
  handle.parseStatusReaction = parseStatusReaction;
  return handle;
}
