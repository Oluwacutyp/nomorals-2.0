// Fake-leg tests for the Peace-xmd ported bridge shapes.
// Run: node --test bridge/whatsapp-peaceport.test.mjs
import assert from 'node:assert';
import test from 'node:test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import registerPeacePortCommands, {
  buildFormPayload, buildNativeFormContent, parseFormAnswer,
  buildWebviewContent, parseWebviewUrl, validateIconButtons,
  buildIconButtonsContent, buildBizCard, protoHasBizPills,
  buildAdminBadge, buildReactionAnnotation, parseStatusReaction,
  isEmojiToken, validatePeacePortCmd, FormSessions,
} from './whatsapp-peaceport.mjs';

const FIELDS = [
  { label: 'Rate Devon', options: ['Great', 'Okay', 'Bad'] },
  { label: 'Improve first?', options: ['Speed', 'Games'] },
  { label: 'Your note', required: false },
];

test('form payload: a2ui components in step order', () => {
  const { session, payload } = buildFormPayload('Feedback', FIELDS, 'abcd1234');
  assert.equal(session, 'abcd1234');
  const comps = payload.payload.data.components;
  assert.equal(payload.version, '2');
  assert.equal(payload.payload.type, 'a2ui_form');
  assert.deepEqual(comps[0], {
    id: 'form', component: 'form',
    children: ['rate_devon_abcd1234', 'improve_first_abcd1234', 'step_details'],
  });
  assert.equal(comps[1].component, 'ChoicePicker');
  assert.equal(comps[1].default_id, 'great');
  assert.equal(comps[2].component, 'CompositePillWithChoicePicker');
  assert.equal(comps[3].component, 'InputFields');
  assert.equal(comps[3].fields[0].required, false);
});

test('form content carries form_message button + params', () => {
  const c = buildNativeFormContent(
    { title: 'Feedback', fields: FIELDS }, 'abcd1234');
  const nf = c.interactiveMessage.nativeFlowMessage;
  assert.equal(nf.buttons[0].name, 'form_message');
  assert.equal(JSON.parse(nf.messageParamsJson).payload.type, 'a2ui_form');
});

test('form answer parse: plain, nested response, junk refused', () => {
  const mk = (params) => ({ message: { interactiveResponseMessage: {
    nativeFlowResponseMessage: { name: 'form_message',
      paramsJson: JSON.stringify(params) } } } });
  const a = parseFormAnswer(mk({
    rate_devon_abcd1234: 'great', your_note_abcd1234: 'hi' }));
  assert.deepEqual(a, { session: 'abcd1234',
    answers: { rate_devon: 'great', your_note: 'hi' } });
  const b = parseFormAnswer(mk({ response: JSON.stringify({
    rate_devon_abcd1234: ['great', 'okay'] }) }));
  assert.equal(b.answers.rate_devon, 'great, okay');
  assert.equal(parseFormAnswer(mk({ nope: 1 })), null);
  assert.equal(parseFormAnswer({ message: {} }), null);
});

test('form sessions expire and dedupe', () => {
  const s = new FormSessions({ max: 2, ttlMs: 1000 });
  s.add('a', { title: 'A' }, 0);
  assert.equal(s.get('a', 500).title, 'A');
  assert.equal(s.get('a', 2000), null);
  assert.equal(s.markSeen('m1'), true);
  assert.equal(s.markSeen('m1'), false);
});

test('webview: https only, cta_url webview flags', () => {
  assert.ok(parseWebviewUrl('http://x.com').error);
  assert.ok(parseWebviewUrl('not a url').error);
  const c = buildWebviewContent({ url: 'https://example.com', label: 'Open' });
  const btn = JSON.parse(
    c.interactiveMessage.nativeFlowMessage.buttons[0].buttonParamsJson);
  assert.equal(btn.webview_interaction, true);
  assert.equal(btn.in_app_webview, true);
  assert.equal(c.interactiveMessage.nativeFlowMessage.buttons[0].name, 'cta_url');
});

test('icon buttons: unknown icon refuses, known rides params', () => {
  assert.match(validateIconButtons(
    [{ label: 'x', id: 'y', icon: 'STAR' }]), /unknown button icon/);
  assert.equal(validateIconButtons(
    [{ label: 'x', id: 'y', icon: 'REVIEW' }]), '');
  const c = buildIconButtonsContent({ body: 'b', buttons: [
    { label: 'Rate', id: '/rate', icon: 'REVIEW' }] });
  const btn = JSON.parse(
    c.interactiveMessage.nativeFlowMessage.buttons[0].buttonParamsJson);
  assert.equal(btn.icon, 'REVIEW');
  assert.equal(btn.id, '/rate');
});

test('biz card: pills, identity scrub, bad number refused', () => {
  const card = buildBizCard({ number: '+234 801 234 5678',
    name: 'Devon 2348012345678@s.whatsapp.net', pills: ['CHAT', 4] });
  assert.equal(card.contextInfo.businessInteractionPills.businessJid,
    '2348012345678@s.whatsapp.net');
  assert.deepEqual(
    card.contextInfo.businessInteractionPills.pills,
    [{ pillType: 2 }, { pillType: 4 }]);
  assert.ok(!card.vcard.includes('@s.whatsapp.net'));
  assert.throws(() => buildBizCard({ number: '08012345678' }),
    /valid phone/);
  assert.throws(() => buildBizCard({ number: '2348012345678',
    pills: ['NOPE'] }), /unknown pill/);
  assert.equal(protoHasBizPills(null), false);
  assert.equal(protoHasBizPills({ Message: { ContextInfo:
    class { } } }), false);
});

test('admin badge: type 30, label cap, clear stays empty', () => {
  const { message, options } = buildAdminBadge(
    { on: true, label: '👑 DEVON ✨', timestamp: 1700000000 });
  assert.equal(message.protocolMessage.type, 30);
  assert.equal(message.protocolMessage.memberLabel.showAdminBadge, true);
  assert.equal(message.protocolMessage.memberLabel.labelTimestamp, 1700000000);
  assert.equal(options.additionalNodes[0].attrs.appdata, 'member_tag');
  const cleared = buildAdminBadge({ on: false, label: '' });
  assert.equal(cleared.message.protocolMessage.memberLabel.label, '');
  assert.equal(cleared.message.protocolMessage.memberLabel.showAdminBadge, false);
});

test('status reaction annotation + inbound parse', () => {
  assert.equal(isEmojiToken('hello'), false);
  assert.equal(isEmojiToken('🔥'), true);
  const ann = buildReactionAnnotation('🔥');
  assert.equal(ann.sticker.emojis, '🔥');
  assert.deepEqual(ann.polygonVertices[0], { x: 0, y: 0 });
  assert.equal(buildReactionAnnotation('hello'), null);
  const tap = parseStatusReaction({
    key: { remoteJid: 'status@broadcast',
      participant: '2348012345678@s.whatsapp.net' },
    message: { statusStickerInteractionMessage: {
      key: { id: 'S1' }, stickerKey: '🔥', type: 1 } } });
  assert.deepEqual(tap, { from: '2348012345678@s.whatsapp.net',
    emoji: '🔥', statusId: 'S1', kind: 'sticker' });
  assert.equal(parseStatusReaction({
    key: { remoteJid: 'status@broadcast',
      participant: '123@g.us' },
    message: { statusStickerInteractionMessage: {
      stickerKey: '🔥', type: 1 } } }), null);
  assert.equal(parseStatusReaction({
    key: { remoteJid: 'status@broadcast',
      participant: '2348012345678@s.whatsapp.net' },
    message: { statusStickerInteractionMessage: {
      stickerKey: '🔥', type: 99 } } }), null);
});

test('validation names every bad shape', () => {
  assert.match(validatePeacePortCmd(
    { cmd: 'send_biz_pills', chat: '1@g.us', number: '2348012345678' })
    .join(' '), /DM-only/);
  assert.match(validatePeacePortCmd(
    { cmd: 'admin_badge', chat: '2348012345678@s.whatsapp.net' })
    .join(' '), /group chat/);
  assert.match(validatePeacePortCmd(
    { cmd: 'status_reaction_post', emoji: '🔥', path: '/x.jpg' })
    .join(' '), /explicit audience/);
  assert.match(validatePeacePortCmd(
    { cmd: 'send_vo_album', chat: '1@g.us',
      items: [{ path: '/a.jpg', kind: 'image' }] }).join(' '),
    /2\.\.10/);
  assert.deepEqual(validatePeacePortCmd(
    { cmd: 'send_webview', chat: '1@g.us',
      url: 'https://example.com' }), []);
});

function fakeBridge(proto) {
  const sent = [];
  const sock = {
    user: { id: '2348012345678@s.whatsapp.net' },
    waUploadToServer: async () => ({}),
    relayMessage: async (chat, message, opts) => {
      sent.push({ via: 'relay', chat, message, opts });
    },
    sendMessage: async (chat, content, opts) => {
      sent.push({ via: 'send', chat, content, opts });
      return { key: { id: `M${sent.length}` } };
    },
  };
  const replies = [];
  const handle = registerPeacePortCommands({
    getSocket: () => sock,
    reply: (s, id, obj) => replies.push({ id, obj }),
    log: () => {},
    proto,
    generateWAMessageFromContent: (chat, content) => ({
      key: { id: `G${sent.length}` }, message: content }),
    prepareWAMessageMedia: async (content) => {
      const kind = Object.keys(content)[0];
      return { [`${kind}Message`]: { url: 'u' } };
    },
    bizNodesFor: () => [{ tag: 'biz', attrs: {} }],
  });
  return { handle, sent, replies };
}

test('handler: form relays with form biz node, session stored', async () => {
  const { handle, sent, replies } = fakeBridge(null);
  assert.equal(await handle(null, { id: 1, cmd: 'send_native_form',
    chat: '1@g.us', title: 'Feedback', fields: FIELDS }), true);
  assert.equal(replies[0].obj.ok, true);
  assert.ok(replies[0].obj.session);
  assert.equal(sent[0].opts.additionalNodes[0].content[0]
    .content[0].attrs.name, 'form_message');
  assert.ok(handle.sessions.get(replies[0].obj.session));
  assert.equal(await handle(null, { id: 2, cmd: 'nope' }), false);
});

test('handler: biz pills plain fallback is named, never claimed', async () => {
  const { handle, replies } = fakeBridge(null);
  await handle(null, { id: 1, cmd: 'send_biz_pills',
    chat: '2348012345678@s.whatsapp.net', number: '2348012345678' });
  assert.equal(replies[0].obj.mode, 'plain');
  assert.match(replies[0].obj.note, /pills unavailable/);
});

test('handler: vo album parent + viewOnce associated children', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'voalbum-'));
  const a = path.join(dir, 'a.jpg'); fs.writeFileSync(a, 'x');
  const b = path.join(dir, 'b.mp4'); fs.writeFileSync(b, 'y');
  const { handle, sent, replies } = fakeBridge(null);
  await handle(null, { id: 1, cmd: 'send_vo_album', chat: '1@g.us',
    spacing_ms: 0,
    items: [{ path: a, kind: 'image' }, { path: b, kind: 'video' }] });
  assert.equal(replies[0].obj.ok, true);
  assert.deepEqual(sent[0].content.album,
    { expectedImageCount: 1, expectedVideoCount: 1 });
  const child = sent[1].message;
  assert.equal(child.imageMessage.viewOnce, true);
  assert.equal(child.messageContextInfo.messageAssociation
    .associationType, 1);
  assert.equal(child.messageContextInfo.messageAssociation
    .messageIndex, 0);
  assert.equal(sent[2].message.videoMessage.viewOnce, true);
});

test('handler: status reaction post carries annotation + audience', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'statusreact-'));
  const img = path.join(dir, 'card.jpg'); fs.writeFileSync(img, 'x');
  const { handle, sent, replies } = fakeBridge(null);
  await handle(null, { id: 1, cmd: 'status_reaction_post',
    emoji: '🔥', path: img, caption: 'tap',
    audience: ['2348012345678@s.whatsapp.net'] });
  assert.equal(replies[0].obj.ok, true);
  assert.equal(sent[0].chat, 'status@broadcast');
  assert.equal(sent[0].content.interactiveAnnotations[0]
    .sticker.emojis, '🔥');
  assert.deepEqual(sent[0].opts.statusJidList,
    ['2348012345678@s.whatsapp.net']);
});

test('handler: dedupe_key replays without a second send', async () => {
  const { handle, sent, replies } = fakeBridge(null);
  const req = { id: 1, cmd: 'send_webview', chat: '1@g.us',
    url: 'https://example.com', dedupe_key: 'k1' };
  await handle(null, req);
  await handle(null, { ...req, id: 2 });
  assert.equal(sent.length, 1);
  assert.equal(replies[1].obj.deduped, true);
});

test('handler: native card embedded screen, own jid, edit relay', async () => {
  const { handle, sent, replies } = fakeBridge(null);
  await handle(null, { id: 1, cmd: 'send_native_card',
    chat: '1@g.us', title: '💰 Wallet',
    html: '<!DOCTYPE html><html><body>hi</body></html>' });
  assert.equal(replies[0].obj.ok, true);
  const rich = sent[0].message.botForwardedMessage.message
    .richResponseMessage;
  assert.equal(rich.contextInfo.forwardedAiBotMessageInfo.botJid,
    '2348012345678@s.whatsapp.net');
  const unified = JSON.parse(Buffer.from(
    rich.unifiedResponse.data, 'base64').toString());
  const tab = unified.embedded_screens[0].content[0].tabs[0];
  assert.equal(tab.sections[0].view_model.primitive.__typename,
    'GenAIaeacdsnwHtmlPrimitive');
  assert.deepEqual(tab.sections[0].view_model.primitive
    .trusted_sources, []);
  assert.equal(sent[1].message.botForwardedMessage.message
    .protocolMessage.type, 14);
  const bad = await handle(null, { id: 2, cmd: 'send_native_card',
    chat: '1@g.us', title: 'x',
    html: '<img src="https://example.com/x.png">' });
  assert.equal(bad, true);
  assert.equal(replies[1].obj.ok, false);
});
