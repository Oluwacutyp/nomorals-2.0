// whatsapp-wave26.mjs — wave-26 department verbs for the Baileys rung.
//
// The wave-25 departments (stickers/themes/richmsg) emit specs; the
// Python adapter layer (nomorals/social/chat/wave26_adapters.py)
// translates them into bridge envelopes.  Three verbs did not exist
// on either bridge and land here (Go mirror: gobridge/wave26.go):
//
//   sticker_react  {chat, message_id, key:{remoteJid,id,fromMe,
//                   participant?}, path|media_ref,
//                   association_type:11, dedupe_key,
//                   client_message_id}
//     A sticker sent AS a reaction: an associatedChildMessage
//     wrapping a stickerMessage, associationType 11, parented on
//     key.  The sticker media is uploaded like any sticker send
//     (generateWAMessageContent).  If the pinned Baileys proto has
//     no associatedChildMessage field, the verb REFUSES in words —
//     a plain sticker send dressed as a reaction would be a lie.
//
//   chat_theme     {chat, spec, wire_hex, dedupe_key,
//                   client_message_id}
//     ChatThemeSetting (protocolMessage type 34).  Upstream Baileys
//     proto has no chatThemeSetting (that absence is why forks
//     exist — themes/routes.py); the verb relays only when the
//     pinned proto actually carries the field, with the spec's
//     additionalAttributes (mediatype=chat_theme).  Otherwise it
//     refuses naming the vendored-fork seam.  It never patches
//     node_modules at runtime and never restarts the process.
//
//   richmsg        {chat, kind, proto_field, fields, meta,
//                   dedupe_key, client_message_id}
//     Proto-gated rich message (requestPaymentMessage,
//     orderMessage, productMessage, templateMessage,
//     liveLocationMessage, eventMessage).  The verb constructs
//     {<proto_field>: fields} only if proto.Message carries that
//     field; field claims come from richmsg/catalog.py and are
//     unverified, so an encoder refusal surfaces verbatim instead
//     of being retried into a different shape.  Creative/test
//     labels in fields/meta are carried untouched.
//
// Exactly-once: every verb dedupes bridge-side on dedupe_key
// (bounded cache of completed replies).  A retried envelope that
// reaches the same bridge process returns the first reply without
// a second send.  client_message_id, when supplied, is the stanza
// id the relay ships under, so a retry across bridge restarts
// collapses onto one wire id where WhatsApp honors caller ids.
//
// Pure builders/validators are exported for tests; the handler
// takes its dependencies injected (socket getter, reply, log,
// proto, generateWAMessageContent, generateWAMessageFromContent)
// exactly like whatsapp-groups.mjs, so importing this module opens
// no socket and touches no credentials.

import fs from 'node:fs';

export const WAVE26_VERBS = ['sticker_react', 'chat_theme', 'richmsg'];

export const RICH_PROTO_FIELDS = {
  request_payment: 'requestPaymentMessage',
  order: 'orderMessage',
  product: 'productMessage',
  template: 'templateMessage',
  live_location: 'liveLocationMessage',
  event: 'eventMessage',
};

// ── dedupe cache (bridge-side exactly-once) ─────────────────────────

export function createDedupeCache(limit = 512) {
  const done = new Map(); // dedupe_key -> reply object (completed)
  return {
    get(key) {
      return key ? done.get(key) : undefined;
    },
    put(key, replyObj) {
      if (!key) return;
      done.set(key, replyObj);
      while (done.size > limit) {
        done.delete(done.keys().next().value);
      }
    },
    get size() { return done.size; },
  };
}

// ── validation (mirrors wave26_adapters.validate_bridge_cmd) ────────

export function validateWave26Cmd(req) {
  const errors = [];
  const cmd = String(req?.cmd || '');
  if (!WAVE26_VERBS.includes(cmd)) {
    return [`unknown wave26 verb ${cmd}`];
  }
  if (!String(req.chat || '').trim()) errors.push(`${cmd} needs chat`);
  if (cmd === 'sticker_react') {
    if (!String(req.message_id || '').trim()) {
      errors.push('sticker_react needs message_id');
    }
    if (Number(req.association_type) !== 11) {
      errors.push('sticker_react association_type must be 11');
    }
    if (!String(req.path || '').trim()
      && !String(req.media_ref || '').trim()) {
      errors.push('sticker_react needs path or media_ref');
    }
    const key = req.key || {};
    if (!String(key.remoteJid || '').trim()
      || !String(key.id || '').trim()) {
      errors.push('sticker_react key needs remoteJid and id');
    }
  }
  if (cmd === 'chat_theme') {
    const hasSpec = req.spec && typeof req.spec === 'object'
      && Object.keys(req.spec).length > 0;
    if (!hasSpec && !String(req.wire_hex || '').trim()) {
      errors.push('chat_theme needs wire_hex or spec');
    }
  }
  if (cmd === 'richmsg') {
    if (!RICH_PROTO_FIELDS[String(req.kind || '')]) {
      errors.push(`richmsg kind ${req.kind} has no proto-gated verb form`);
    }
    if (String(req.proto_field || '')
      !== RICH_PROTO_FIELDS[String(req.kind || '')]) {
      errors.push('richmsg proto_field does not match kind');
    }
    if (!req.fields || typeof req.fields !== 'object') {
      errors.push('richmsg needs fields');
    }
  }
  return errors;
}

// ── proto capability gates ──────────────────────────────────────────
// A field the pinned proto does not carry would be silently dropped
// by the encoder, so presence is checked BEFORE constructing
// anything.  Baileys 7.3.0's proto (protococktail) exposes no
// fieldsArray/fields metadata, so the gate is an encode probe: a
// known message-typed field encodes to tag+length bytes, an unknown
// one encodes to zero bytes.  Older protobufjs types that do carry
// fieldsArray are read directly.

function typeHasField(Type, fieldName) {
  if (!Type) return false;
  // Field metadata, when the type carries it, is authoritative on
  // its own — an encode function is only needed for the probe
  // below.  Requiring encode first refused every metadata-only
  // type (older protobufjs shapes, test doubles) even when its
  // fieldsArray plainly listed the field.
  const fields = Type.fieldsArray || Object.values(Type.fields || {});
  if (fields.length) {
    return fields.some((f) => f && f.name === fieldName);
  }
  if (typeof Type.encode !== 'function') return false;
  try {
    const probe = typeof Type.create === 'function'
      ? Type.create({ [fieldName]: {} })
      : { [fieldName]: {} };
    return Type.encode(probe).finish().length > 0;
  } catch {
    return false;
  }
}

export function protoMessageHasField(proto, fieldName) {
  return typeHasField(proto?.Message, fieldName);
}

export function protoProtocolMessageHasField(proto, fieldName) {
  return typeHasField(proto?.Message?.ProtocolMessage, fieldName);
}

// ── content builders (pure) ─────────────────────────────────────────

export function buildStickerReactionContent(req, stickerMessage) {
  const key = {
    remoteJid: String(req.key.remoteJid),
    id: String(req.key.id),
    fromMe: !!req.key.fromMe,
  };
  if (req.key.participant) key.participant = String(req.key.participant);
  return {
    associatedChildMessage: {
      message: { stickerMessage },
      messageAssociation: {
        associationType: 11,
        parentMessageKey: key,
      },
    },
  };
}

export function buildChatThemeContent(req) {
  const spec = req.spec || {};
  const pm = spec.protocolMessage || {};
  const cts = pm.chatThemeSetting;
  if (!cts || typeof cts !== 'object') {
    throw new Error(
      'chat_theme spec carries no protocolMessage.chatThemeSetting');
  }
  return {
    content: {
      protocolMessage: {
        type: Number(pm.type || 34),
        chatThemeSetting: cts,
      },
    },
    additionalAttributes: spec.additionalAttributes
      || { mediatype: 'chat_theme' },
  };
}

export function buildRichMessageContent(req) {
  const field = RICH_PROTO_FIELDS[String(req.kind || '')];
  if (!field) {
    throw new Error(`richmsg kind ${req.kind} has no proto-gated verb form`);
  }
  // Strip adapter-only helper keys the department spec carries for
  // humans (minor-unit mirrors); the wire fields are the claimed
  // proto names.  Labels/watermarks are NOT stripped.
  const fields = { ...(req.fields || {}) };
  delete fields.amount_minor;
  delete fields.total_minor;
  if (fields.product && typeof fields.product === 'object') {
    fields.product = { ...fields.product };
    delete fields.product.price_minor;
  }
  return { [field]: fields };
}

// ── handler ─────────────────────────────────────────────────────────

export default function registerWave26Commands(deps) {
  const {
    getSocket, reply, log, proto,
    generateWAMessageContent, generateWAMessageFromContent,
  } = deps;
  const dedupe = deps.dedupe || createDedupeCache();

  async function relay(chat, content, req, extraOpts = {}) {
    const wa = getSocket();
    const waMsg = await generateWAMessageFromContent(chat, content, {});
    const messageId = String(req.client_message_id || '').trim()
      || waMsg.key.id;
    await wa.relayMessage(chat, waMsg.message, {
      messageId, ...extraOpts,
    });
    return messageId;
  }

  const handlers = {
    sticker_react: async (req) => {
      if (!protoMessageHasField(proto, 'associatedChildMessage')) {
        throw new Error(
          'this Baileys build has no associatedChildMessage proto '
          + 'field — sticker reactions are unavailable on this '
          + 'bridge (pin a proto that carries it; refusing to send '
          + 'a plain sticker dressed as a reaction)');
      }
      const wa = getSocket();
      const path = String(req.path || '').trim();
      if (path && !fs.existsSync(path)) {
        throw new Error(`sticker file not found: ${path}`);
      }
      const source = path || String(req.media_ref || '').trim();
      const stickerContent = await generateWAMessageContent(
        { sticker: { url: source } },
        { upload: wa.waUploadToServer });
      const stickerMessage = stickerContent?.stickerMessage;
      if (!stickerMessage) {
        throw new Error('Baileys did not build a sticker message');
      }
      const content = buildStickerReactionContent(req, stickerMessage);
      const messageId = await relay(String(req.chat), content, req);
      return { ok: true, message_id: messageId };
    },

    chat_theme: async (req) => {
      if (!protoProtocolMessageHasField(proto, 'chatThemeSetting')) {
        throw new Error(
          'this Baileys build has no chatThemeSetting proto field '
          + '— chat themes need the vendored/pinned Baileys fork '
          + '(themes/routes.py) or the whatsmeow route; refusing '
          + 'to relay bytes the encoder would drop');
      }
      const { content, additionalAttributes } = buildChatThemeContent(req);
      const messageId = await relay(String(req.chat), content, req, {
        additionalAttributes,
      });
      // Transport acceptance only: WhatsApp gives no applied
      // confirmation (themes department: sent-unverified).
      return { ok: true, message_id: messageId, verification: 'sent-unverified' };
    },

    richmsg: async (req) => {
      const field = RICH_PROTO_FIELDS[String(req.kind || '')];
      if (!protoMessageHasField(proto, field)) {
        throw new Error(
          `this Baileys build has no ${field} proto field — `
          + `richmsg.${req.kind} is unavailable on this bridge`);
      }
      const content = buildRichMessageContent(req);
      const messageId = await relay(String(req.chat), content, req);
      return { ok: true, message_id: messageId };
    },
  };

  // Returns true when the command was a wave-26 verb (handled or
  // refused in words), false to fall through to other registrars.
  return async function handleWave26Command(sock, req) {
    const cmd = String(req?.cmd || '');
    if (!WAVE26_VERBS.includes(cmd)) return false;
    const id = req.id;
    const dedupeKey = String(req.dedupe_key || '').trim();
    const cached = dedupe.get(dedupeKey);
    if (cached) {
      reply(sock, id, { ...cached, deduped: true });
      return true;
    }
    const errors = validateWave26Cmd(req);
    if (errors.length) {
      reply(sock, id, { ok: false, error: errors.join('; ') });
      return true;
    }
    try {
      const out = await handlers[cmd](req);
      dedupe.put(dedupeKey, out);
      reply(sock, id, out);
    } catch (e) {
      const error = String(e?.message || e);
      if (log) log('wave26', cmd, 'refused:', error);
      reply(sock, id, { ok: false, error });
    }
    return true;
  };
}
