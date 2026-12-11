// Devon browser-takeover frame server (Node transport).
//
// Owns the HTTP surface for a live takeover: the page, the frame
// stream, and the owner's inputs. Frames come from CDP screencast —
// a real video stream from the browser, no polling, no per-second
// screenshots. Node is the transport ONLY: grants live in Python.
// Every request is validated against Python's control endpoint
// (loopback, secret); Node never mints or stores grants, and a
// token that fails validation serves nothing.
//
// Stdlib only: node:http + the global WebSocket client. No npm deps.
//
// Env (set by Python's TakeoverManager when it spawns this process):
//   TAKEOVER_HOST            bind host for the public surface
//   TAKEOVER_PORT            bind port (0 = ephemeral; READY reports it)
//   TAKEOVER_CONTROL_URL     Python control endpoint base URL
//   TAKEOVER_CONTROL_SECRET  shared secret for the control endpoint
//
// Lifecycle: the process prints one READY line with the bound port
// and exits when its stdin closes (the parent going away must never
// strand a stream server). It never logs tokens or takeover URLs —
// only token-hash prefixes, which Python returns with each verdict.
'use strict';

const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');

// -- config ---------------------------------------------------------------
const HOST = process.env.TAKEOVER_HOST || '127.0.0.1';
const PORT = parseInt(process.env.TAKEOVER_PORT || '0', 10);
const CONTROL_URL = (process.env.TAKEOVER_CONTROL_URL || '').replace(/\/$/, '');
const CONTROL_SECRET = process.env.TAKEOVER_CONTROL_SECRET || '';
const VALIDATE_TTL_MS = 5000; // re-validate a live stream this often
const CONTROL_TIMEOUT_MS = 3000;

if (!CONTROL_URL || !CONTROL_SECRET) {
  console.error('takeover-node: TAKEOVER_CONTROL_URL/SECRET are required');
  process.exit(2);
}

// -- security headers (same four as the Python server sent, verbatim) -----
const CSP = "default-src 'none'; script-src 'unsafe-inline'; "
  + "style-src 'unsafe-inline'; img-src 'self'; connect-src 'self'; "
  + "font-src 'none'; object-src 'none'; base-uri 'none'; "
  + "form-action 'none'; frame-ancestors 'none'";

function secureHeaders(res, contentType) {
  res.setHeader('Content-Type', contentType);
  res.setHeader('Content-Security-Policy', CSP);
  res.setHeader('X-Content-Type-Options', 'nosniff');
  res.setHeader('Referrer-Policy', 'no-referrer');
  res.setHeader('X-Frame-Options', 'DENY');
}

function log(prefix, msg) {
  console.error(`[${new Date().toISOString()}] takeover-node ${prefix}: ${msg}`);
}

// -- control client (Python owns grants) ----------------------------------
// A switch relaunches a browser profile, which takes seconds, so
// /switch passes a longer timeout; everything else uses the 3s
// default. A timeout is a null (fail closed), never a guess.
async function control(path, body, timeoutMs) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(),
                           timeoutMs || CONTROL_TIMEOUT_MS);
  try {
    const res = await fetch(CONTROL_URL + path, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Takeover-Control': CONTROL_SECRET,
      },
      body: JSON.stringify(body || {}),
      signal: ctrl.signal,
    });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null; // control unreachable: callers fail closed, never serve
  } finally {
    clearTimeout(timer);
  }
}

// -- validation -----------------------------------------------------------
// Every validation hits the control endpoint fresh: the verdict is
// cheap (loopback, in-memory dict lookup) and a cached VALID verdict
// would keep serving a token after Python killed it (hand-back,
// expiry, supersede). The 5s stream re-validation interval below
// paces the in-flight checks; nothing else needs a cache.
async function validate(token) {
  const verdict = await control('/validate', { token });
  return verdict && verdict.valid === true
    ? {
        valid: true,
        hashPrefix: String(verdict.token_hash_prefix || ''),
        tabUrl: String(verdict.tab_url || ''),
        cdpHttpUrl: String(verdict.cdp_http_url || ''),
        expiresAt: Number(verdict.expires_at || 0),
        sessionId: String(verdict.session_id || ''),
        taskLabel: String(verdict.task_label || ''),
        signalKind: String(verdict.signal_kind || ''),
        control: String(verdict.control || 'owner'),
        startedBy: String(verdict.started_by || ''),
        startUrl: String(verdict.start_url || ''),
        createdAt: Number(verdict.created_at || 0),
        proxy: String(verdict.proxy || ''),
        proxyLabel: String(verdict.proxy_label || ''),
        browser: String(verdict.browser || 'chromium'),
        browserOwner: String(verdict.browser_owner || 'owner'),
        profileId: String(verdict.profile_id || ''),
        handoverGoal: String(verdict.handover_goal || ''),
      }
    : { valid: false, hashPrefix: '', tabUrl: '', cdpHttpUrl: '', expiresAt: 0 };
}

// -- CDP client (raw WebSocket JSON-RPC; Node 22+ global WebSocket) -------
class Cdp {
  constructor(wsUrl) {
    this.wsUrl = wsUrl;
    this.ws = null;
    this.nextId = 1;
    this.pending = new Map(); // id -> {resolve, reject}
    this.handlers = new Map(); // method -> fn(params, sessionId)
    this.closed = false;
  }

  connect() {
    return new Promise((resolve, reject) => {
      const ws = new WebSocket(this.wsUrl);
      this.ws = ws;
      const onErr = (err) => {
        this.closed = true;
        reject(new Error(`cdp connect failed: ${err && err.message ? err.message : err}`));
      };
      ws.onopen = () => {
        ws.onerror = (err) => {
          this.closed = true;
          for (const { reject: rej } of this.pending.values()) rej(new Error('cdp closed'));
          this.pending.clear();
          if (this.onclose) this.onclose();
        };
        ws.onclose = () => {
          this.closed = true;
          for (const { reject: rej } of this.pending.values()) rej(new Error('cdp closed'));
          this.pending.clear();
          if (this.onclose) this.onclose();
        };
        ws.onmessage = (ev) => this._onMessage(ev.data);
        resolve();
      };
      ws.onerror = onErr;
    });
  }

  _onMessage(data) {
    let msg;
    try { msg = JSON.parse(String(data)); } catch { return; }
    if (msg.id !== undefined && this.pending.has(msg.id)) {
      const { resolve, reject } = this.pending.get(msg.id);
      this.pending.delete(msg.id);
      if (msg.error) reject(new Error(`cdp ${msg.method || ''}: ${msg.error.message || JSON.stringify(msg.error)}`));
      else resolve(msg.result || {});
      return;
    }
    if (msg.method && this.handlers.has(msg.method)) {
      try { this.handlers.get(msg.method)(msg.params || {}, msg.sessionId); } catch { /* handler errors are data */ }
    }
  }

  send(method, params) {
    if (this.closed || !this.ws || this.ws.readyState !== 1) {
      return Promise.reject(new Error('cdp not connected'));
    }
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params: params || {} }));
    });
  }

  on(method, fn) { this.handlers.set(method, fn); }

  close() {
    this.closed = true;
    try { if (this.ws) this.ws.close(); } catch { /* close is best effort */ }
  }
}

async function cdpTargets(cdpHttpUrl) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), CONTROL_TIMEOUT_MS);
  try {
    const res = await fetch(cdpHttpUrl.replace(/\/$/, '') + '/json/list', { signal: ctrl.signal });
    if (!res.ok) return [];
    const list = await res.json();
    return Array.isArray(list) ? list : [];
  } catch {
    return [];
  } finally {
    clearTimeout(timer);
  }
}

// -- sessions ---------------------------------------------------------------
const sessions = new Map(); // tokenHash -> session

function newSession(hashPrefix, verdict) {
  return {
    hashPrefix,
    tabUrl: verdict.tabUrl,
    cdpHttpUrl: verdict.cdpHttpUrl,
    expiresAt: verdict.expiresAt,
    targetId: null,
    cdp: null,
    attached: false,
    attachPromise: null,
    attachError: '',
    latestFrame: null, // Buffer
    frameWidth: 0, // CSS px of the latest frame (screencast metadata)
    frameHeight: 0,
    subscribers: new Set(), // http.ServerResponse (MJPEG)
    switching: false, // true while a tab switch re-attaches (onclose must not end the stream)
    consoleLog: [], // DevTools dock: buffered console entries, capped ~200
    networkLog: [], // DevTools dock: buffered network entries, capped ~200
    recording: false, // session replay: recording owner inputs as flow steps
    recordedSteps: [],
    downloadsDir: null, // cached from the last /downloads (file serve)
  };
}

async function attach(session) {
  if (session.attached) return;
  if (session.attachPromise) return session.attachPromise;
  session.attachPromise = (async () => {
    try {
      if (!session.cdpHttpUrl) throw new Error('no live browser attached for this session');
      const targets = await cdpTargets(session.cdpHttpUrl);
      let target = targets.find((t) => t.type === 'page' && t.url === session.tabUrl);
      if (!target && session.targetId) {
        target = targets.find((t) => t.id === session.targetId);
      }
      if (!target) {
        const pages = targets.filter((t) => t.type === 'page');
        if (pages.length === 1) target = pages[0];
      }
      if (!target || !target.webSocketDebuggerUrl) {
        throw new Error('browser target not found (page closed or navigated away)');
      }
      session.targetId = target.id;
      // The CDP target is the live URL — the verdict's tab_url can
      // lag when the owner navigated in the vendor browser itself
      // (external tabs) or the page moved between validations.
      // The address bar reads session.tabUrl via /state, so keep
      // it honest here.
      if (target.url) session.tabUrl = target.url;
      const cdp = new Cdp(target.webSocketDebuggerUrl);
      cdp.onclose = () => {
        session.attached = false;
        session.cdp = null;
        // A tab switch closes this socket on purpose — the
        // stream stays open and the new tab re-attaches.
        if (!session.switching) endSubscribers(session, 'browser connection lost');
      };
      await cdp.connect();
      // DevTools dock: console + network, buffered (capped ~200).
      const pushConsole = (level, text) => {
        session.consoleLog.push({ ts: Date.now() / 1000, level, text: String(text).slice(0, 500) });
        if (session.consoleLog.length > 200) session.consoleLog.splice(0, session.consoleLog.length - 200);
      };
      const pushNetwork = (entry) => {
        session.networkLog.push(entry);
        if (session.networkLog.length > 200) session.networkLog.splice(0, session.networkLog.length - 200);
      };
      cdp.on('Runtime.consoleAPICalled', (p) => {
        const args = (p.args || []).map((a) => (a.value !== undefined ? String(a.value) : (a.description || a.type || ''))).join(' ');
        pushConsole(String(p.type || 'log'), args);
      });
      cdp.on('Runtime.exceptionThrown', (p) => {
        const d = (p.exceptionDetails && p.exceptionDetails.exception && p.exceptionDetails.exception.description)
          || (p.exceptionDetails && p.exceptionDetails.text) || 'exception';
        pushConsole('error', d);
      });
      cdp.on('Log.entryAdded', (p) => {
        const e = p.entry || {};
        pushConsole(String(e.level || 'info'), (e.text || '') + (e.url ? ` (${e.url})` : ''));
      });
      cdp.on('Network.responseReceived', (p) => {
        const r = p.response || {};
        pushNetwork({ ts: Date.now() / 1000, url: String(r.url || ''), status: Number(r.status || 0), type: String(r.mimeType || '') });
      });
      cdp.on('Network.loadingFailed', (p) => {
        pushNetwork({ ts: Date.now() / 1000, url: '', status: 0, type: 'failed: ' + String(p.errorText || '') });
      });
      cdp.on('Page.screencastFrame', (params) => {
        // Ack first: the browser stalls the stream until acked.
        cdp.send('Page.screencastFrameAck', { sessionId: params.sessionId }).catch(() => {});
        if (params.metadata) {
          session.frameWidth = Number(params.metadata.deviceWidth || session.frameWidth || 0);
          session.frameHeight = Number(params.metadata.deviceHeight || session.frameHeight || 0);
        }
        const jpeg = Buffer.from(params.data || '', 'base64');
        if (!jpeg.length) return;
        session.latestFrame = jpeg;
        broadcastFrame(session, jpeg);
      });
      await cdp.send('Page.enable', {});
      // DevTools domains are best-effort (a vendor browser may
      // not implement Log) — a failed enable never gates the view.
      try { await cdp.send('Runtime.enable', {}); } catch { /* hint, not a gate */ }
      try { await cdp.send('Log.enable', {}); } catch { /* hint, not a gate */ }
      try { await cdp.send('Network.enable', {}); } catch { /* hint, not a gate */ }
      try {
        const metrics = await cdp.send('Page.getLayoutMetrics', {});
        const vw = metrics.cssVisualViewport || metrics.cssContentSize || {};
        session.frameWidth = Number(vw.clientWidth || 0);
        session.frameHeight = Number(vw.clientHeight || 0);
      } catch { /* layout metrics are a hint, not a gate */ }
      await cdp.send('Page.startScreencast', {
        format: 'jpeg', quality: 75, maxWidth: 1280, maxHeight: 800, everyNthFrame: 1,
      });
      session.cdp = cdp;
      session.attached = true;
      session.attachError = '';
    } catch (err) {
      session.attachError = err && err.message ? err.message : String(err);
      session.attached = false;
      session.cdp = null;
      throw err;
    } finally {
      session.attachPromise = null;
    }
  })();
  return session.attachPromise;
}

function detachCdp(session) {
  // Stop the screencast and close the CDP socket WITHOUT ending
  // the MJPEG stream — a tab switch re-attaches on the same
  // session and the stream keeps flowing to the same <img>.
  if (session.cdp) {
    const cdp = session.cdp;
    session.cdp = null;
    session.attached = false;
    cdp.send('Page.stopScreencast', {}).catch(() => {});
    cdp.close();
  }
}

function detach(session) {
  endSubscribers(session, 'session ended');
  detachCdp(session);
}

// -- multi-tab strip ---------------------------------------------------------
// Tabs are the browser's own CDP targets (/json/list). Switching
// re-attaches the screencast to the new target on the SAME session
// (the <img> stream never reloads); new/close go through the
// browser-level CDP (/json/version's webSocketDebuggerUrl).
async function browserWsUrl(cdpHttpUrl) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), CONTROL_TIMEOUT_MS);
  try {
    const res = await fetch(cdpHttpUrl.replace(/\/$/, '') + '/json/version', { signal: ctrl.signal });
    if (!res.ok) return '';
    const info = await res.json();
    return String(info.webSocketDebuggerUrl || '');
  } catch { return ''; } finally { clearTimeout(timer); }
}

async function switchTab(session, targetId) {
  const targets = await cdpTargets(session.cdpHttpUrl);
  const target = targets.find((t) => t.id === targetId && t.type === 'page');
  if (!target) throw new Error('tab not found');
  session.switching = true;
  try {
    detachCdp(session);
    session.targetId = target.id;
    session.tabUrl = target.url || session.tabUrl;
    session.latestFrame = null;
    await attach(session);
  } finally {
    session.switching = false;
  }
  return target;
}

async function newTab(session, url) {
  const wsUrl = await browserWsUrl(session.cdpHttpUrl);
  if (!wsUrl) throw new Error('browser-level CDP unavailable (cannot open a new tab)');
  const cdp = new Cdp(wsUrl);
  await cdp.connect();
  try {
    const res = await cdp.send('Target.createTarget', { url: url || 'about:blank' });
    return String(res.targetId || '');
  } finally { cdp.close(); }
}

async function closeTab(session, targetId) {
  const wsUrl = await browserWsUrl(session.cdpHttpUrl);
  if (!wsUrl) throw new Error('browser-level CDP unavailable (cannot close a tab)');
  const cdp = new Cdp(wsUrl);
  await cdp.connect();
  try {
    await cdp.send('Target.closeTarget', { targetId });
  } finally { cdp.close(); }
}

// -- session replay (record once, replay as a named flow) --------------------
// Owner inputs recorded here become flow steps (Python's
// BrowserFlow): click_at (normalised x,y), type (value), key
// (target), navigate (target), scroll (target "dx,dy"), back.
// Forward/reload have no flow kind and are not recorded.
function recordStep(session, action, body) {
  if (!session.recording) return;
  if (action === 'click') {
    session.recordedSteps.push({
      kind: 'click_at',
      target: `${Number(body.x || 0).toFixed(4)},${Number(body.y || 0).toFixed(4)}`,
    });
  } else if (action === 'type' && body.text) {
    session.recordedSteps.push({ kind: 'type', value: String(body.text) });
  } else if (action === 'key') {
    session.recordedSteps.push({ kind: 'key', target: String(body.key || '') });
  } else if (action === 'navigate' && body.url) {
    session.recordedSteps.push({ kind: 'navigate', target: String(body.url) });
  } else if (action === 'scroll') {
    session.recordedSteps.push({
      kind: 'scroll',
      target: `${Number(body.dx || 0)},${Number(body.dy || 0)}`,
    });
  } else if (action === 'back') {
    session.recordedSteps.push({ kind: 'back', target: '' });
  }
}

function framePart(jpeg) {
  return Buffer.concat([
    Buffer.from(`--takeover-frame\r\nContent-Type: image/jpeg\r\nContent-Length: ${jpeg.length}\r\n\r\n`),
    jpeg,
    Buffer.from('\r\n'),
  ]);
}

function broadcastFrame(session, jpeg) {
  const part = framePart(jpeg);
  for (const res of [...session.subscribers]) {
    try { res.write(part); } catch { session.subscribers.delete(res); }
  }
}

function endSubscribers(session, reason) {
  for (const res of [...session.subscribers]) {
    try { res.end(); } catch { /* end is best effort */ }
    session.subscribers.delete(res);
  }
  if (reason) log(session.hashPrefix, `stream ended: ${reason}`);
}

// Wait for the first frame (or attach failure) with a deadline.
function waitForFrame(session, timeoutMs) {
  if (session.latestFrame) return Promise.resolve(true);
  if (session.attachError) return Promise.resolve(false);
  return new Promise((resolve) => {
    const deadline = Date.now() + timeoutMs;
    const tick = () => {
      if (session.latestFrame) return resolve(true);
      if (session.attachError) return resolve(false);
      if (Date.now() >= deadline) return resolve(false);
      setTimeout(tick, 100);
    };
    tick();
  });
}

// -- inputs (through the same CDP session) ----------------------------------
const KEY_MAP = {
  Enter: { key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 },
  Tab: { key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 },
  Escape: { key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 },
  Backspace: { key: 'Backspace', code: 'Backspace', windowsVirtualKeyCode: 8 },
  Delete: { key: 'Delete', code: 'Delete', windowsVirtualKeyCode: 46 },
  ArrowUp: { key: 'ArrowUp', code: 'ArrowUp', windowsVirtualKeyCode: 38 },
  ArrowDown: { key: 'ArrowDown', code: 'ArrowDown', windowsVirtualKeyCode: 40 },
  ArrowLeft: { key: 'ArrowLeft', code: 'ArrowLeft', windowsVirtualKeyCode: 37 },
  ArrowRight: { key: 'ArrowRight', code: 'ArrowRight', windowsVirtualKeyCode: 39 },
  Home: { key: 'Home', code: 'Home', windowsVirtualKeyCode: 36 },
  End: { key: 'End', code: 'End', windowsVirtualKeyCode: 35 },
  PageUp: { key: 'PageUp', code: 'PageUp', windowsVirtualKeyCode: 33 },
  PageDown: { key: 'PageDown', code: 'PageDown', windowsVirtualKeyCode: 34 },
};

function viewportCenter(session) {
  return {
    x: Math.max(1, Math.floor((session.frameWidth || 1280) / 2)),
    y: Math.max(1, Math.floor((session.frameHeight || 800) / 2)),
  };
}

// -- CDP with one re-attach ---------------------------------------------
// A navigation kills the flat CDP session ("Inspected target
// navigated or closed") — the renderer under the screencast is
// gone, and the next command on the dead session fails. Every
// CDP call goes through here: on a dead-session error it drops
// the stale connection, re-attaches to the live target, and tries
// once more. A second failure is real and surfaces as a 502.
async function withCdp(session, fn) {
  await attach(session);
  if (!session.attached || !session.cdp) throw new Error(session.attachError || 'no live browser attached');
  try {
    return await fn(session.cdp);
  } catch (err) {
    const msg = err && err.message ? err.message : String(err);
    if (!/navigated or closed|not connected|cdp closed|Target closed/i.test(msg)) throw err;
    if (session.cdp) { try { session.cdp.close(); } catch { /* best effort */ } }
    session.cdp = null;
    session.attached = false;
    await attach(session);
    if (!session.attached || !session.cdp) throw new Error(session.attachError || 'no live browser attached');
    return await fn(session.cdp);
  }
}

async function doInput(session, action, body) {
  return withCdp(session, async (cdp) => {
  if (action === 'click') {
    const x = Math.max(0, Math.min(1, Number(body.x || 0)));
    const y = Math.max(0, Math.min(1, Number(body.y || 0)));
    const px = Math.floor(x * (session.frameWidth || 1280));
    const py = Math.floor(y * (session.frameHeight || 800));
    await cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: px, y: py });
    await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: px, y: py, button: 'left', clickCount: 1 });
    await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: px, y: py, button: 'left', clickCount: 1 });
    return;
  }
  if (action === 'type') {
    const text = String(body.text || '');
    if (text) await cdp.send('Input.insertText', { text });
    return;
  }
  if (action === 'key') {
    const key = String(body.key || '');
    // Modifier keys (Ctrl+F opens the page's own find bar, Ctrl+R
    // reloads, ...): modifiers bitmask is alt=1, ctrl=2, meta=4,
    // shift=8. A modified single character is a key event, never
    // inserted text.
    const mods = (body.ctrl ? 2 : 0) | (body.alt ? 1 : 0)
      | (body.shift ? 8 : 0) | (body.meta ? 4 : 0);
    const mapped = KEY_MAP[key];
    if (mapped) {
      await cdp.send('Input.dispatchKeyEvent', { type: 'rawKeyDown', ...mapped, modifiers: mods });
      await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', ...mapped, modifiers: mods });
    } else if (key.length === 1 && mods) {
      const code = 'Key' + key.toUpperCase();
      await cdp.send('Input.dispatchKeyEvent', {
        type: 'rawKeyDown', key: key.toLowerCase(), code, modifiers: mods,
        windowsVirtualKeyCode: key.toUpperCase().charCodeAt(0),
      });
      await cdp.send('Input.dispatchKeyEvent', {
        type: 'keyUp', key: key.toLowerCase(), code, modifiers: mods,
        windowsVirtualKeyCode: key.toUpperCase().charCodeAt(0),
      });
    } else if (key.length === 1) {
      await cdp.send('Input.insertText', { text: key });
    } else {
      throw new Error(`unknown key ${JSON.stringify(key)}`);
    }
    return;
  }
  if (action === 'navigate') {
    const url = String(body.url || '');
    if (!/^(https?:\/\/|about:blank)/i.test(url)) {
      throw new Error('navigate needs an http(s) URL');
    }
    await cdp.send('Page.navigate', { url });
    return;
  }
  if (action === 'back' || action === 'forward') {
    await cdp.send('Runtime.evaluate', {
      expression: action === 'back' ? 'history.back()' : 'history.forward()',
      returnByValue: true,
    });
    return;
  }
  if (action === 'reload') {
    await cdp.send('Page.reload', { ignoreCache: false });
    return;
  }
  if (action === 'scroll') {
    const center = viewportCenter(session);
    await cdp.send('Input.dispatchMouseEvent', {
      type: 'mouseWheel', x: center.x, y: center.y,
      deltaX: Number(body.dx || 0), deltaY: Number(body.dy || 0),
    });
    return;
  }
  throw new Error(`unknown action ${JSON.stringify(action)}`);
  });
}

// -- one-shot reads (screenshot / page text, through the same CDP) -------
async function doShot(session) {
  return withCdp(session, async (cdp) => {
  const res = await cdp.send('Page.captureScreenshot', { format: 'png' });
  const png = Buffer.from(String(res.data || ''), 'base64');
  if (!png.length) throw new Error('empty screenshot');
  return png;
  });
}

async function doText(session) {
  return withCdp(session, async (cdp) => {
  const res = await cdp.send('Runtime.evaluate', {
    expression: 'document.body ? document.body.innerText : ""',
    returnByValue: true,
  });
  return String((res.result && res.result.value) || '');
  });
}

// -- page (same surface as the old Python page; the stream is an <img>) -----
const PAGE = `<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Devon browser</title>
<style>
:root{color-scheme:dark}
body{font-family:system-ui,-apple-system,sans-serif;margin:0;background:#0d1117;color:#e6edf3}
header{display:flex;flex-wrap:wrap;gap:8px;align-items:center;padding:10px 12px;background:#161b22;border-bottom:1px solid #30363d}
header h1{font-size:17px;margin:0;font-weight:650}
.badge{font-size:13px;padding:4px 10px;border-radius:999px;font-weight:600}
.badge.owner{background:#1f6feb;color:#fff}
.badge.agent{background:#8957e5;color:#fff}
.badge.idle{background:#30363d;color:#e6edf3}
#sessionName{font-size:13px;color:#8b949e}
#route{font-size:13px;color:#8b949e}
#expiry{font-size:12px;color:#8b949e;margin-left:auto}
#needsyou{display:none;margin:0;padding:10px 12px;background:#3b2f00;border-bottom:1px solid #9e6a03;color:#ffd866;font-size:14px}
#navbar{display:flex;gap:6px;padding:8px 12px;background:#161b22;border-bottom:1px solid #30363d;align-items:center}
#navbar button{font-size:18px;padding:6px 10px;background:#21262d;color:#e6edf3;border:1px solid #30363d;border-radius:6px}
#url{flex:1;font-size:15px;padding:8px 10px;background:#0d1117;color:#e6edf3;border:1px solid #30363d;border-radius:6px;min-width:0}
#switcher{display:flex;flex-wrap:wrap;gap:6px;padding:8px 12px;background:#161b22;border-bottom:1px solid #30363d;align-items:center}
#switcher select,#switcher input{font-size:14px;padding:7px 8px;background:#0d1117;color:#e6edf3;border:1px solid #30363d;border-radius:6px;min-width:0;max-width:220px}
#switcher button{font-size:14px;padding:7px 12px;background:#1f6feb;color:#fff;border:1px solid #1f6feb;border-radius:6px}
#switcher button:disabled{opacity:.5}
#switchStatus{font-size:13px;color:#8b949e}
#framewrap{overflow:auto;background:#000}
#frame{display:block;margin:0 auto;width:100%;touch-action:none;background:#000}
#status{color:#ffb454;font-size:13px;min-height:1.2em;padding:4px 12px;margin:0}
.toolbar{display:flex;flex-wrap:wrap;gap:6px;padding:8px 12px}
.toolbar button{font-size:15px;padding:10px 14px;background:#21262d;color:#e6edf3;border:1px solid #30363d;border-radius:8px}
.toolbar button.primary{background:#238636;border-color:#238636;color:#fff}
.toolbar button.danger{background:#da3633;border-color:#da3633;color:#fff}
.toolbar input{font-size:15px;padding:10px;border:1px solid #30363d;border-radius:8px;background:#0d1117;color:#e6edf3;min-width:0}
#text{flex:2}
#goal{flex:1}
.note{color:#8b949e;font-size:13px;padding:0 12px 12px}
#pagtext{display:none;white-space:pre-wrap;background:#161b22;border:1px solid #30363d;border-radius:8px;margin:0 12px 12px;padding:10px;max-height:40vh;overflow:auto;font-size:14px}
#ownerBadge{font-size:13px;padding:4px 10px;border-radius:999px;font-weight:600;background:#30363d;color:#e6edf3}
#ownerBadge.devon{background:#8957e5;color:#fff}
#tabs{display:flex;gap:4px;padding:6px 12px 0;background:#161b22;border-bottom:1px solid #30363d;overflow-x:auto;align-items:flex-end}
#tabs .tab{font-size:13px;padding:6px 10px;background:#0d1117;color:#8b949e;border:1px solid #30363d;border-bottom:none;border-radius:6px 6px 0 0;white-space:nowrap;max-width:220px;overflow:hidden;text-overflow:ellipsis;cursor:pointer}
#tabs .tab.active{background:#21262d;color:#e6edf3;font-weight:600}
#tabs .tab .x{color:#8b949e;margin-left:6px}
#tabs .tab .x:hover{color:#f85149}
#tabs .newtab{font-size:14px;padding:6px 10px;background:transparent;color:#8b949e;border:none;cursor:pointer}
.panel{display:none;background:#161b22;border-bottom:1px solid #30363d;padding:10px 12px}
.panel h3{margin:0 0 8px;font-size:14px}
.panel .row{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:8px}
.panel button{font-size:14px;padding:7px 12px;background:#21262d;color:#e6edf3;border:1px solid #30363d;border-radius:6px}
.panel button.primary{background:#238636;border-color:#238636;color:#fff}
.panel input{font-size:14px;padding:7px 8px;background:#0d1117;color:#e6edf3;border:1px solid #30363d;border-radius:6px;min-width:0}
.panel .list{max-height:32vh;overflow:auto;font-size:13px}
.panel .list .item{padding:5px 6px;border-bottom:1px solid #21262d;word-break:break-all}
.panel .list .item a{color:#58a6ff}
.panel pre{white-space:pre-wrap;background:#0d1117;border:1px solid #30363d;border-radius:6px;padding:8px;max-height:32vh;overflow:auto;font-size:12px;margin:0}
.devtabs{display:flex;gap:4px;margin-bottom:8px}
.devtabs button.active{background:#1f6feb;border-color:#1f6feb;color:#fff}
.rec{color:#f85149;font-weight:700}
</style></head><body>
<header>
<h1>🌐 Devon Browser</h1>
<span id="ownerBadge"></span>
<span id="badge" class="badge owner">👤 You are driving</span>
<span id="sessionName"></span>
<span id="route"></span>
<span id="expiry"></span>
</header>
<p id="needsyou"></p>
<div id="navbar">
<button onclick="goNav('back')" title="Back">←</button>
<button onclick="goNav('forward')" title="Forward">→</button>
<button onclick="goNav('reload')" title="Reload">⟳</button>
<input id="url" aria-label="Address bar" placeholder="https://…">
<button onclick="goUrl()" title="Go">Go</button>
</div>
<div id="switcher">
<select id="browserSel" aria-label="Browser" onchange="onBrowserChange()"></select>
<input id="profileId" placeholder="profile id…" aria-label="Vendor profile id" style="display:none">
<select id="proxySel" aria-label="Proxy"></select>
<button id="switchBtn" onclick="applySwitch()" title="Switch browser / proxy now">🔀 Switch</button>
<span id="switchStatus"></span>
</div>
<div id="tabs"></div>
<div id="framewrap"><img id="frame" alt="live browser frame"></div>
<p id="status">Connecting to the live view…</p>
<div class="toolbar">
<button onclick="zoom(-1)" title="Zoom out">−</button>
<button onclick="zoom(0)" title="Reset zoom">100%</button>
<button onclick="zoom(1)" title="Zoom in">+</button>
<button onclick="shot()" title="Save a screenshot">📸 Screenshot</button>
<button onclick="pageText()" title="Read the page text">📝 Page text</button>
<button onclick="findInPage()" title="Find in page">🔍 Find</button>
</div>
<div class="toolbar">
<button onclick="togglePanel('downloadsPanel', loadDownloads)" title="Downloads in this session">⬇ Downloads</button>
<button onclick="togglePanel('devtoolsPanel')" title="Console, network, evaluate, elements">🛠 DevTools</button>
<button id="recBtn" onclick="toggleRecord()" title="Record what you do, save it as a replayable flow">⏺ Record</button>
<button onclick="togglePanel('flowsPanel', loadFlows)" title="Saved replay flows">▶ Flows</button>
</div>
<div id="downloadsPanel" class="panel"><h3>⬇ Downloads</h3><div class="list" id="downloadsList">—</div></div>
<div id="devtoolsPanel" class="panel"><h3>🛠 DevTools</h3>
<div class="devtabs"><button id="dtConsoleBtn" class="active" onclick="devTab('console')">Console</button><button id="dtNetworkBtn" onclick="devTab('network')">Network</button><button id="dtEvalBtn" onclick="devTab('eval')">Evaluate</button><button id="dtElementsBtn" onclick="devTab('elements')">Elements</button></div>
<div id="dtConsole"><div class="list" id="consoleList">—</div></div>
<div id="dtNetwork" style="display:none"><div class="list" id="networkList">—</div></div>
<div id="dtEval" style="display:none"><div class="row"><input id="evalExpr" placeholder="document.title" aria-label="JS to evaluate" style="flex:1"><button onclick="runEval()">Run</button></div><pre id="evalOut">—</pre></div>
<div id="dtElements" style="display:none"><pre id="elementsOut">—</pre></div>
</div>
<div id="flowsPanel" class="panel"><h3>▶ Flows — record once, replay anytime</h3>
<div class="row"><span id="recStatus">Not recording.</span><input id="flowName" placeholder="flow name…" aria-label="Flow name"><button class="primary" onclick="saveFlow()">💾 Save recording</button></div>
<div class="list" id="flowsList">—</div></div>
<div class="toolbar">
<input id="text" placeholder="type text into the focused field…" aria-label="Text to send to the browser">
<button onclick="sendType()">Send text</button>
<button onclick="sendKey('Enter')">Enter</button>
<button onclick="sendKey('Tab')">Tab</button>
</div>
<div class="toolbar">
<input id="goal" placeholder="goal for Devon (optional)…" aria-label="Goal for Devon">
<button class="primary" onclick="give()">🤖 Hand to Devon</button>
<button class="danger" onclick="done()">✅ Done — park it</button>
</div>
<div id="pagtext"></div>
<p class="note">What you type goes to the page only — never to Devon's chat, model, or logs. This link expires and stops working once you tap Done or Hand to Devon.</p>
<script>
const STATE = __STATE_JSON__;
const base = location.pathname.replace(/\/$/, "");
const img = document.getElementById("frame");
const statusEl = document.getElementById("status");
const urlEl = document.getElementById("url");
const badgeEl = document.getElementById("badge");
const expiryEl = document.getElementById("expiry");
const needsEl = document.getElementById("needsyou");
let failures = 0;
let zoomLevel = 100;
const ZOOMS = [50, 75, 100, 125, 150, 200];
const WALL_KINDS = ["cloudflare-challenge", "login", "captcha", "2fa", "wall", "challenge", "owner_takeover"];
function setStatus(t){ statusEl.textContent = t; }
function applyState(s){
  const control = s.control || "owner";
  badgeEl.className = "badge " + control;
  badgeEl.textContent = control === "owner" ? "👤 You are driving"
    : control === "agent" ? "🤖 Devon is driving" : "💤 Idle";
  // Whose browser this is — Devon's browser is never presented
  // as the user's.
  const ob = document.getElementById("ownerBadge");
  if (s.browserOwner === "devon") { ob.className = "devon"; ob.textContent = "🤖 Devon's browser"; }
  else { ob.className = ""; ob.textContent = "👤 Your browser"; }
  document.getElementById("sessionName").textContent = s.taskLabel || "";
  document.getElementById("route").textContent =
    (s.browser || "chromium") + " via " + (s.proxyLabel || s.proxy || "direct");
  if (s.tabUrl && document.activeElement !== urlEl) urlEl.value = s.tabUrl;
  if (WALL_KINDS.indexOf(s.signalKind) >= 0 && s.signalKind !== "owner_takeover") {
    const when = s.createdAt ? new Date(s.createdAt * 1000).toLocaleTimeString() : "";
    needsEl.style.display = "block";
    needsEl.textContent = "🛑 Devon needs you: " + s.signalKind
      + (when ? " (since " + when + ")" : "")
      + " — solve it here; she resumes when you hand back.";
  } else if (s.startedBy === "owner") {
    needsEl.style.display = "block";
    needsEl.textContent = "🧑‍💻 Your session — browse freely, hand it to Devon whenever you like.";
  } else {
    needsEl.style.display = "none";
  }
}
function tickExpiry(){
  if (!STATE.expiresAt) return;
  const left = Math.max(0, Math.round(STATE.expiresAt - Date.now() / 1000));
  expiryEl.textContent = "link expires in " + Math.floor(left / 60) + "m " + (left % 60) + "s";
}
applyState(STATE);
tickExpiry();
setInterval(tickExpiry, 1000);
// Keep the address bar + badge live: the page can move without
// the owner touching it (Devon driving, or a navigation inside
// the vendor browser itself). refreshState only writes the
// address bar when it is not focused, so typing is safe.
setInterval(() => { refreshState(); loadTabs(); }, 5000);
function refreshState(){
  fetch(base + "/state").then((r) => r.json()).then((s) => {
    if (s && s.ok !== false) { Object.assign(STATE, s); applyState(STATE); }
  }).catch(() => {});
}
let OPTS = null;
function onBrowserChange(){
  const sel = document.getElementById("browserSel");
  const eng = OPTS && OPTS.engines
    ? OPTS.engines.find((e) => e.name === sel.value) : null;
  const prof = document.getElementById("profileId");
  const external = eng && eng.name !== "chromium";
  prof.style.display = external ? "" : "none";
  if (eng) prof.placeholder = eng.profile_hint || "profile id…";
}
function loadOptions(){
  fetch(base + "/options").then((r) => r.json()).then((j) => {
    if (!j || j.ok === false) {
      // Run/wall grants have no switchable session: hide the row.
      document.getElementById("switcher").style.display = "none";
      return;
    }
    OPTS = j;
    const bsel = document.getElementById("browserSel");
    const cur = (j.session && j.session.browser) || "chromium";
    bsel.innerHTML = "";
    (j.engines || []).forEach((e) => {
      const o = document.createElement("option");
      o.value = e.name;
      o.textContent = e.display
        + (e.available ? "" : " (unavailable: " + (e.reason || "?") + ")");
      if (!e.available) o.disabled = true;
      if (e.name === cur) o.selected = true;
      bsel.appendChild(o);
    });
    const psel = document.getElementById("proxySel");
    const curProxy = (j.session && j.session.proxy) || "";
    const curLabel = (j.session && j.session.proxy_label) || "";
    psel.innerHTML = "";
    if (curLabel === "stored profile proxy") {
      const o = document.createElement("option");
      o.value = "__stored__";
      o.textContent = "Stored profile proxy";
      o.selected = true;
      psel.appendChild(o);
    }
    const direct = document.createElement("option");
    direct.value = "";
    direct.textContent = "Direct (no proxy)";
    if (!curProxy && curLabel !== "stored profile proxy") direct.selected = true;
    psel.appendChild(direct);
    (j.proxies || []).forEach((p) => {
      const o = document.createElement("option");
      o.value = p.ref;
      o.textContent = p.label + (p.country ? " · " + p.country : "")
        + (p.freshness ? " · " + p.freshness : "")
        + (p.latency_ms ? " · " + p.latency_ms + "ms" : "");
      if (p.ref === curProxy) o.selected = true;
      psel.appendChild(o);
    });
    const prof = document.getElementById("profileId");
    prof.value = (j.session && j.session.profile_id) || "";
    onBrowserChange();
    const last = j.last_used || {};
    if (last.browser || last.proxy) {
      document.getElementById("switchStatus").textContent =
        "Last used: " + [last.browser, last.proxy_label || last.proxy]
          .filter(Boolean).join(" via ")
        + " (a suggestion — switch any time).";
    }
  }).catch(() => {
    document.getElementById("switcher").style.display = "none";
  });
}
function applySwitch(){
  if (!OPTS) return;
  const bsel = document.getElementById("browserSel");
  const psel = document.getElementById("proxySel");
  const cur = (OPTS.session && OPTS.session.browser) || "chromium";
  const curProxy = (OPTS.session && OPTS.session.proxy) || "";
  const body = {};
  let changed = false;
  if (bsel.value && bsel.value !== cur) { body.browser = bsel.value; changed = true; }
  if (psel.value !== "__stored__" && psel.value !== curProxy) {
    body.proxy = psel.value; changed = true;
  }
  if (body.browser && body.browser !== "chromium") {
    body.profile_id = document.getElementById("profileId").value.trim();
  }
  const status = document.getElementById("switchStatus");
  if (!changed) { status.textContent = "Already on that browser and proxy."; return; }
  status.textContent = "Switching — the page will reload on the new browser…";
  document.getElementById("switchBtn").disabled = true;
  fetch(base + "/switch", {method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(body)}).then((r) => r.json()).then((j) => {
    if (j && j.ok === true && j.url) { location.href = j.url; return; }
    status.textContent = "Switch failed: " + ((j && j.error) || "unknown error")
      + " — the session is untouched.";
    document.getElementById("switchBtn").disabled = false;
  }).catch(() => {
    status.textContent = "Switch failed — the session is untouched.";
    document.getElementById("switchBtn").disabled = false;
  });
}
loadOptions();
loadTabs();
// -- multi-tab strip ---------------------------------------------------------
function loadTabs(){
  fetch(base + "/tabs").then((r) => r.json()).then((j) => {
    const strip = document.getElementById("tabs");
    if (!j || j.ok === false || !j.tabs) { strip.style.display = "none"; return; }
    strip.style.display = "";
    strip.innerHTML = "";
    j.tabs.forEach((t) => {
      const b = document.createElement("button");
      b.className = "tab" + (t.active ? " active" : "");
      b.title = t.url || t.title || "tab";
      const label = document.createElement("span");
      label.textContent = (t.title || t.url || "New tab").slice(0, 28);
      b.appendChild(label);
      const x = document.createElement("span");
      x.className = "x";
      x.textContent = "×";
      x.title = "Close tab";
      x.onclick = (e) => { e.stopPropagation(); closeTab(t.id); };
      b.appendChild(x);
      b.onclick = () => switchTab(t.id);
      strip.appendChild(b);
    });
    const n = document.createElement("button");
    n.className = "newtab";
    n.textContent = "＋";
    n.title = "New tab";
    n.onclick = newTab;
    strip.appendChild(n);
  }).catch(() => {});
}
function switchTab(id){
  fetch(base + "/tab", {method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({action: "switch", targetId: id})})
    .then(() => { loadTabs(); setTimeout(refreshState, 800); });
}
function newTab(){
  fetch(base + "/tab", {method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({action: "new", url: "about:blank"})})
    .then(() => { loadTabs(); setTimeout(refreshState, 800); });
}
function closeTab(id){
  fetch(base + "/tab", {method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({action: "close", targetId: id})})
    .then(() => { loadTabs(); setTimeout(refreshState, 800); });
}
// -- panels (downloads / DevTools / flows) -----------------------------------
function togglePanel(id, loader){
  const el = document.getElementById(id);
  const open = el.style.display === "block";
  ["downloadsPanel", "devtoolsPanel", "flowsPanel"].forEach((p) => {
    document.getElementById(p).style.display = "none";
  });
  if (!open) { el.style.display = "block"; if (loader) loader(); }
}
function loadDownloads(){
  const list = document.getElementById("downloadsList");
  fetch(base + "/downloads").then((r) => r.json()).then((j) => {
    if (!j || j.ok === false) { list.textContent = "Downloads unavailable: " + ((j && j.error) || "?"); return; }
    if (!j.downloads || !j.downloads.length) { list.textContent = "Nothing downloaded in this session yet."; return; }
    list.innerHTML = "";
    j.downloads.forEach((d) => {
      const item = document.createElement("div");
      item.className = "item";
      const a = document.createElement("a");
      a.href = base + "/download/" + encodeURIComponent(d.filename || d.name || "");
      a.textContent = d.name || d.filename || "download";
      item.appendChild(a);
      const meta = document.createElement("span");
      meta.textContent = " — " + (d.size ? Math.round(d.size / 1024) + " KB" : "") + (d.category ? " · " + d.category : "");
      item.appendChild(meta);
      list.appendChild(item);
    });
  }).catch(() => { list.textContent = "Could not load downloads."; });
}
let devTabName = "console";
let devTimer = null;
function devTab(name){
  devTabName = name;
  ["console", "network", "eval", "elements"].forEach((n) => {
    const cap = n.charAt(0).toUpperCase() + n.slice(1);
    document.getElementById("dt" + cap).style.display = n === name ? "" : "none";
    document.getElementById("dt" + cap + "Btn").className = n === name ? "active" : "";
  });
  if (name === "console") loadConsole();
  if (name === "network") loadNetwork();
  if (name === "elements") loadElements();
  if (devTimer) { clearInterval(devTimer); devTimer = null; }
  if (name === "console" || name === "network") {
    devTimer = setInterval(() => { if (devTabName === "console") loadConsole(); else loadNetwork(); }, 3000);
  }
}
function loadConsole(){
  fetch(base + "/console").then((r) => r.json()).then((j) => {
    const list = document.getElementById("consoleList");
    if (!j || j.ok === false) { list.textContent = "Console unavailable."; return; }
    if (!j.entries || !j.entries.length) { list.textContent = "Console is empty."; return; }
    list.innerHTML = "";
    j.entries.slice(-80).forEach((e) => {
      const item = document.createElement("div");
      item.className = "item";
      item.textContent = "[" + (e.level || "log") + "] " + (e.text || "");
      list.appendChild(item);
    });
  }).catch(() => {});
}
function loadNetwork(){
  fetch(base + "/network").then((r) => r.json()).then((j) => {
    const list = document.getElementById("networkList");
    if (!j || j.ok === false) { list.textContent = "Network unavailable."; return; }
    if (!j.entries || !j.entries.length) { list.textContent = "No network requests yet."; return; }
    list.innerHTML = "";
    j.entries.slice(-80).forEach((e) => {
      const item = document.createElement("div");
      item.className = "item";
      item.textContent = (e.status || "—") + " " + (e.url || e.type || "");
      list.appendChild(item);
    });
  }).catch(() => {});
}
function runEval(){
  const expr = document.getElementById("evalExpr").value;
  const out = document.getElementById("evalOut");
  if (!expr.trim()) return;
  fetch(base + "/eval", {method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({expression: expr})}).then((r) => r.json()).then((j) => {
    out.textContent = j && j.ok === true ? JSON.stringify(j.result, null, 2) : ("Error: " + ((j && j.error) || "?"));
  }).catch(() => { out.textContent = "Evaluate failed."; });
}
function loadElements(){
  const out = document.getElementById("elementsOut");
  fetch(base + "/elements").then((r) => r.json()).then((j) => {
    out.textContent = j && j.ok === true ? (j.outline || "(empty page)") : ("Error: " + ((j && j.error) || "?"));
  }).catch(() => { out.textContent = "Could not load elements."; });
}
let recTimer = null;
function toggleRecord(){
  const btn = document.getElementById("recBtn");
  fetch(base + "/record").then((r) => r.json()).then((j) => {
    const recording = j && j.recording;
    fetch(base + "/record", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({action: recording ? "stop" : "start"})}).then((r2) => r2.json()).then((j2) => {
      if (j2 && j2.ok === true) {
        if (j2.recording) {
          btn.innerHTML = "⏺ <span class='rec'>● Recording…</span>";
          document.getElementById("recStatus").textContent = "Recording — everything you do becomes a flow step.";
          recTimer = setInterval(updateRecStatus, 2000);
        } else {
          btn.textContent = "⏺ Record";
          document.getElementById("recStatus").textContent = "Recorded " + ((j2.steps && j2.steps.length) || 0) + " steps — name it and save.";
          if (recTimer) { clearInterval(recTimer); recTimer = null; }
          togglePanel("flowsPanel", loadFlows);
        }
      }
    });
  });
}
function updateRecStatus(){
  fetch(base + "/record").then((r) => r.json()).then((j) => {
    if (j && j.recording) document.getElementById("recStatus").textContent = "Recording — " + (j.steps || 0) + " steps so far.";
  }).catch(() => {});
}
function saveFlow(){
  const name = document.getElementById("flowName").value.trim();
  if (!name) { document.getElementById("recStatus").textContent = "Give the flow a name first."; return; }
  fetch(base + "/flows", {method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({action: "save", name})}).then((r) => r.json()).then((j) => {
    document.getElementById("recStatus").textContent = j && j.ok === true
      ? "Saved flow '" + j.flow + "' (" + j.steps + " steps)."
      : "Save failed: " + ((j && j.error) || "?");
    if (j && j.ok === true) { document.getElementById("flowName").value = ""; loadFlows(); }
  }).catch(() => { document.getElementById("recStatus").textContent = "Save failed."; });
}
function loadFlows(){
  const list = document.getElementById("flowsList");
  fetch(base + "/flows").then((r) => r.json()).then((j) => {
    if (!j || j.ok === false) { list.textContent = "Flows unavailable: " + ((j && j.error) || "?"); return; }
    if (!j.flows || !j.flows.length) { list.textContent = "No saved flows yet — record one first."; return; }
    list.innerHTML = "";
    j.flows.forEach((f) => {
      const item = document.createElement("div");
      item.className = "item";
      const name = document.createElement("span");
      name.textContent = f.name + " (" + f.steps + " steps)" + (f.last_run ? " — last run: " + f.last_run.status + (f.last_run.error ? " (" + f.last_run.error + ")" : "") : "");
      item.appendChild(name);
      const btn = document.createElement("button");
      btn.textContent = "▶ Replay";
      btn.style.marginLeft = "8px";
      btn.onclick = () => replayFlow(f.name);
      item.appendChild(btn);
      list.appendChild(item);
    });
  }).catch(() => { list.textContent = "Could not load flows."; });
}
function replayFlow(name){
  fetch(base + "/flows", {method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({action: "replay", name})}).then((r) => r.json()).then((j) => {
    document.getElementById("recStatus").textContent = j && j.ok === true
      ? "Replaying '" + name + "' — watch the live view."
      : "Replay failed: " + ((j && j.error) || "?");
    setTimeout(loadFlows, 3000);
  }).catch(() => {});
}
function startStream(){
  img.src = base + "/frame?t=" + Date.now();
  setStatus("Live view connected.");
}
img.addEventListener("load", () => { failures = 0; setStatus("Live view connected."); });
img.addEventListener("error", () => {
  failures += 1;
  fetch(base, {method: "GET"}).then((r) => {
    if (r.status === 403) {
      setStatus("This link has expired or was handed back — ask Devon for a new link.");
    } else if (failures < 30) {
      setStatus("Stream interrupted — reconnecting…");
      setTimeout(startStream, 2000);
    } else {
      setStatus("Stream lost — reload the page to try again.");
    }
  }).catch(() => {
    if (failures < 30) { setStatus("Stream interrupted — reconnecting…"); setTimeout(startStream, 2000); }
    else { setStatus("Stream lost — reload the page to try again."); }
  });
});
startStream();
img.addEventListener("click", (e) => {
  const r = img.getBoundingClientRect();
  const x = (e.clientX - r.left) / r.width;
  const y = (e.clientY - r.top) / r.height;
  fetch(base + "/click", {method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({x, y})});
});
img.addEventListener("wheel", (e) => {
  e.preventDefault();
  fetch(base + "/scroll", {method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({dx: e.deltaX, dy: e.deltaY})});
}, {passive: false});
function sendType(){
  const v = document.getElementById("text").value;
  if(!v) return;
  fetch(base + "/type", {method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({text: v})});
  document.getElementById("text").value = "";
}
function sendKey(k){
  fetch(base + "/key", {method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({key: k})});
}
function findInPage(){
  fetch(base + "/key", {method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({key: "f", ctrl: true})});
}
function goUrl(){
  let u = urlEl.value.trim();
  if (!u) return;
  if (!/^[a-z]+:\/\//i.test(u)) u = "https://" + u;
  fetch(base + "/navigate", {method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({url: u})}).then(() => setTimeout(refreshState, 800));
}
function goNav(action){
  fetch(base + "/" + action, {method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({})}).then(() => setTimeout(refreshState, 800));
}
function zoom(d){
  let i = ZOOMS.indexOf(zoomLevel);
  if (i < 0) i = 2;
  if (d === 0) i = 2;
  else i = Math.max(0, Math.min(ZOOMS.length - 1, i + d));
  zoomLevel = ZOOMS[i];
  img.style.width = zoomLevel + "%";
}
function shot(){
  fetch(base + "/shot").then((r) => {
    if (!r.ok) throw new Error("shot failed");
    return r.blob();
  }).then((blob) => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "devon-browser-shot.png";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  }).catch(() => setStatus("Screenshot failed — is the page still live?"));
}
function pageText(){
  const box = document.getElementById("pagtext");
  if (box.style.display === "block") { box.style.display = "none"; return; }
  fetch(base + "/text").then((r) => r.json()).then((j) => {
    box.textContent = (j && j.text) || "(no readable text on this page)";
    box.style.display = "block";
  }).catch(() => setStatus("Could not read the page text."));
}
function give(){
  const goal = document.getElementById("goal").value || "";
  fetch(base + "/give", {method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({goal})})
    .then(() => { document.body.innerHTML =
      "<h3 style='padding:24px'>🤖 Handed to Devon — she is taking over the tab now.</h3>"; });
}
function done(){
  fetch(base + "/done", {method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({note: "owner tapped Done"})})
    .then(() => { document.body.innerHTML =
      "<h3 style='padding:24px'>✅ Handed back — Devon is checking the wall and resuming.</h3>"; });
}
urlEl.addEventListener("keydown", (e) => { if (e.key === "Enter") goUrl(); });
document.getElementById("text").addEventListener("keydown", (e) => { if (e.key === "Enter") sendType(); });
</script></body></html>
`;

// -- session state for the page (from a /validate verdict) ------------------
function stateFor(verdict) {
  // NOTE: verdict here is Node's validate() output (camelCase),
  // not Python's raw verdict (snake_case) — read the camelCase keys.
  return {
    sessionId: String(verdict.sessionId || ''),
    taskLabel: String(verdict.taskLabel || ''),
    signalKind: String(verdict.signalKind || ''),
    control: String(verdict.control || 'owner'),
    startedBy: String(verdict.startedBy || ''),
    tabUrl: String(verdict.tabUrl || ''),
    startUrl: String(verdict.startUrl || ''),
    expiresAt: Number(verdict.expiresAt || 0),
    createdAt: Number(verdict.createdAt || 0),
    proxy: String(verdict.proxy || ''),
    proxyLabel: String(verdict.proxyLabel || ''),
    browser: String(verdict.browser || 'chromium'),
    browserOwner: String(verdict.browserOwner || 'owner'),
    profileId: String(verdict.profileId || ''),
    handoverGoal: String(verdict.handoverGoal || ''),
  };
}

// -- HTTP plumbing -----------------------------------------------------------
function sendJson(res, code, payload) {
  const body = Buffer.from(JSON.stringify(payload), 'utf-8');
  secureHeaders(res, 'application/json');
  res.writeHead(code, { 'Content-Length': String(body.length) });
  res.end(body);
}

function readBody(req) {
  return new Promise((resolve) => {
    const chunks = [];
    let size = 0;
    req.on('data', (c) => {
      size += c.length;
      if (size <= 1_000_000) chunks.push(c);
    });
    req.on('end', () => {
      try {
        const parsed = JSON.parse(Buffer.concat(chunks).toString('utf-8'));
        resolve(parsed && typeof parsed === 'object' ? parsed : {});
      } catch { resolve({}); }
    });
    req.on('error', () => resolve({}));
  });
}

function parseRoute(pathname) {
  const parts = pathname.split('/').filter((p) => p !== '');
  // /takeover/<token>[/action[/extra]]
  if (parts.length < 2 || parts[0] !== 'takeover') return null;
  return { token: parts[1], action: parts[2] || '', extra: parts[3] || '' };
}

async function handleGet(req, res) {
  const route = parseRoute(new URL(req.url, 'http://x').pathname);
  if (!route) { sendJson(res, 404, { ok: false, error: 'unknown route' }); return; }
  const verdict = await validate(route.token);
  if (!verdict.valid) {
    sendJson(res, 403, { ok: false, error: 'invalid/expired takeover link' });
    return;
  }
  if (route.action === 'frame') { await handleStream(req, res, route.token, verdict); return; }
  if (route.action === 'state') {
    sendJson(res, 200, stateFor(verdict));
    return;
  }
  if (route.action === 'shot') {
    const session = getSession(verdict);
    if (!session.cdpHttpUrl) {
      sendJson(res, 502, { ok: false, error: 'no live browser attached for this session' });
      return;
    }
    try {
      const png = await doShot(session);
      secureHeaders(res, 'image/png');
      res.writeHead(200, { 'Content-Length': String(png.length) });
      res.end(png);
    } catch (err) {
      sendJson(res, 502, { ok: false, error: err && err.message ? err.message : String(err) });
    }
    return;
  }
  if (route.action === 'text') {
    const session = getSession(verdict);
    if (!session.cdpHttpUrl) {
      sendJson(res, 502, { ok: false, error: 'no live browser attached for this session' });
      return;
    }
    try {
      const text = await doText(session);
      sendJson(res, 200, { ok: true, text });
    } catch (err) {
      sendJson(res, 502, { ok: false, error: err && err.message ? err.message : String(err) });
    }
    return;
  }
  if (route.action === 'options') {
    // What the switcher row may offer: engines (live availability)
    // + healthy pool proxies, from Python. A run/wall grant gets
    // {ok:false} — its tab has no switchable session behind it.
    const opts = await control('/options', { token: route.token });
    if (!opts) {
      sendJson(res, 502, { ok: false, error: 'switching is unavailable right now' });
      return;
    }
    sendJson(res, 200, opts);
    return;
  }
  if (route.action === 'tabs') {
    // Multi-tab strip: the browser's own page targets. The
    // active tab is the one this session's screencast follows.
    const session = getSession(verdict);
    if (!session.cdpHttpUrl) {
      sendJson(res, 502, { ok: false, error: 'no live browser attached for this session' });
      return;
    }
    try {
      const targets = await cdpTargets(session.cdpHttpUrl);
      const pages = targets.filter((t) => t.type === 'page');
      sendJson(res, 200, { ok: true, tabs: pages.map((t) => ({
        id: t.id, url: t.url || '', title: t.title || '',
        active: t.id === session.targetId,
      })) });
    } catch (err) {
      sendJson(res, 502, { ok: false, error: err && err.message ? err.message : String(err) });
    }
    return;
  }
  if (route.action === 'downloads') {
    // Downloads list from Python (registry, not the filesystem);
    // the dir is cached per session so /download can serve by name.
    const dl = await control('/downloads', { token: route.token });
    if (!dl) {
      sendJson(res, 502, { ok: false, error: 'downloads are unavailable right now' });
      return;
    }
    if (dl.ok === true && dl.downloads_dir) {
      getSession(verdict).downloadsDir = String(dl.downloads_dir);
    }
    sendJson(res, 200, dl);
    return;
  }
  if (route.action === 'download') {
    // Serve one download by name from the session's downloads
    // dir. Traversal guard: basename only, and the resolved path
    // must stay inside the dir (a name that escapes it is a 400,
    // never a file from elsewhere on the box).
    const session = getSession(verdict);
    if (!session.downloadsDir) {
      const dl = await control('/downloads', { token: route.token });
      if (dl && dl.ok === true && dl.downloads_dir) session.downloadsDir = String(dl.downloads_dir);
    }
    if (!session.downloadsDir) {
      sendJson(res, 502, { ok: false, error: 'downloads are unavailable right now' });
      return;
    }
    const name = path.basename(decodeURIComponent(route.extra || ''));
    if (!name || name === '.' || name === '..') {
      sendJson(res, 400, { ok: false, error: 'bad file name' });
      return;
    }
    const file = path.resolve(session.downloadsDir, name);
    if (file !== path.resolve(session.downloadsDir) && !file.startsWith(path.resolve(session.downloadsDir) + path.sep)) {
      sendJson(res, 400, { ok: false, error: 'bad file name' });
      return;
    }
    try {
      const stat = await fs.promises.stat(file);
      if (!stat.isFile()) throw new Error('not a file');
      const ext = path.extname(name).toLowerCase();
      const types = { '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif', '.pdf': 'application/pdf', '.zip': 'application/zip', '.html': 'text/html; charset=utf-8', '.txt': 'text/plain; charset=utf-8', '.json': 'application/json', '.csv': 'text/csv; charset=utf-8' };
      secureHeaders(res, types[ext] || 'application/octet-stream');
      res.writeHead(200, {
        'Content-Length': String(stat.size),
        'Content-Disposition': `attachment; filename="${name.replace(/"/g, '')}"`,
      });
      fs.createReadStream(file).pipe(res);
    } catch {
      sendJson(res, 404, { ok: false, error: 'download not found' });
    }
    return;
  }
  if (route.action === 'console') {
    // DevTools dock: buffered console entries (newest last).
    const session = getSession(verdict);
    sendJson(res, 200, { ok: true, entries: session.consoleLog });
    return;
  }
  if (route.action === 'network') {
    // DevTools dock: buffered network entries (newest last).
    const session = getSession(verdict);
    sendJson(res, 200, { ok: true, entries: session.networkLog });
    return;
  }
  if (route.action === 'elements') {
    // DevTools dock: a compact DOM outline (tag#id.class, depth
    // capped) — the full outerHTML is too heavy for a phone.
    const session = getSession(verdict);
    if (!session.cdpHttpUrl) {
      sendJson(res, 502, { ok: false, error: 'no live browser attached for this session' });
      return;
    }
    try {
      const outline = await withCdp(session, async (cdp) => {
        const res = await cdp.send('Runtime.evaluate', {
          expression: `(() => { const out = []; const walk = (el, d) => { if (out.length > 500 || d > 6) return; const id = el.id ? '#' + el.id : ''; const cls = (el.className && typeof el.className === 'string') ? '.' + el.className.trim().split(/\\s+/).join('.') : ''; out.push('  '.repeat(d) + el.tagName.toLowerCase() + id + cls); for (const c of el.children) walk(c, d + 1); }; walk(document.documentElement, 0); return out.join('\\n'); })()`,
          returnByValue: true,
        });
        return String((res.result && res.result.value) || '');
      });
      sendJson(res, 200, { ok: true, outline });
    } catch (err) {
      sendJson(res, 502, { ok: false, error: err && err.message ? err.message : String(err) });
    }
    return;
  }
  if (route.action === 'record') {
    // Session replay: recording state + step count (the client
    // polls this while recording).
    const session = getSession(verdict);
    sendJson(res, 200, { ok: true, recording: session.recording, steps: session.recordedSteps.length });
    return;
  }
  if (route.action === 'flows') {
    // Session replay: named flows from Python (list).
    const flows = await control('/flows', { token: route.token, action: 'list' });
    if (!flows) {
      sendJson(res, 502, { ok: false, error: 'flows are unavailable right now' });
      return;
    }
    sendJson(res, 200, flows);
    return;
  }
  if (route.action === '') {
    // Eager attach: the owner just opened the page, so start the
    // screencast now — the frame is already flowing when the <img>
    // requests it.
    const session = getSession(verdict);
    attach(session).catch(() => {});
    secureHeaders(res, 'text/html; charset=utf-8');
    const body = Buffer.from(
      PAGE.replace('__STATE_JSON__', JSON.stringify(stateFor(verdict))), 'utf-8');
    res.writeHead(200, { 'Content-Length': String(body.length) });
    res.end(body);
    return;
  }
  sendJson(res, 404, { ok: false, error: 'unknown route' });
}

function getSession(verdict) {
  let session = sessions.get(verdict.hashPrefix);
  if (!session) {
    session = newSession(verdict.hashPrefix, verdict);
    sessions.set(verdict.hashPrefix, session);
  } else {
    // The tab may have navigated since the session was created; the
    // validate verdict carries the live tab URL.
    session.tabUrl = verdict.tabUrl || session.tabUrl;
    session.cdpHttpUrl = verdict.cdpHttpUrl || session.cdpHttpUrl;
    session.expiresAt = verdict.expiresAt || session.expiresAt;
  }
  return session;
}

async function handleStream(req, res, token, verdict) {
  const session = getSession(verdict);
  if (!session.cdpHttpUrl) {
    sendJson(res, 502, { ok: false, error: 'no frame available — no live browser attached for this session' });
    return;
  }
  try {
    await attach(session);
  } catch (err) {
    sendJson(res, 502, { ok: false, error: session.attachError || String(err) });
    return;
  }
  if (!session.attached) {
    sendJson(res, 502, { ok: false, error: session.attachError || 'no live browser attached' });
    return;
  }
  const hasFrame = await waitForFrame(session, 10000);
  if (!hasFrame) {
    sendJson(res, 502, { ok: false, error: session.attachError || 'no frame available' });
    return;
  }
  secureHeaders(res, 'multipart/x-mixed-replace; boundary=takeover-frame');
  res.writeHead(200);
  res.write(framePart(session.latestFrame));
  session.subscribers.add(res);
  log(session.hashPrefix, 'stream opened');
  const revalidate = setInterval(async () => {
    const v = await validate(token);
    if (!v.valid) {
      clearInterval(revalidate);
      session.subscribers.delete(res);
      try { res.end(); } catch { /* end is best effort */ }
      log(session.hashPrefix, 'stream ended: grant died');
    }
  }, VALIDATE_TTL_MS);
  const cleanup = () => {
    clearInterval(revalidate);
    session.subscribers.delete(res);
  };
  res.on('close', cleanup);
  res.on('error', cleanup);
}

async function handlePost(req, res) {
  const route = parseRoute(new URL(req.url, 'http://x').pathname);
  if (!route || !route.action) { sendJson(res, 404, { ok: false, error: 'unknown route' }); return; }
  const verdict = await validate(route.token);
  if (!verdict.valid) {
    sendJson(res, 403, { ok: false, error: 'invalid/expired takeover link' });
    return;
  }
  const body = await readBody(req);
  const session = getSession(verdict);
  try {
    if (route.action === 'done') {
      const done = await control('/done', { token: route.token, note: String(body.note || '') });
      detach(session);
      sessions.delete(verdict.hashPrefix);
      if (!done || done.ok !== true) {
        sendJson(res, 502, { ok: false, error: 'hand-back failed' });
        return;
      }
      sendJson(res, 200, { ok: true, action: 'done' });
      return;
    }
    if (['click', 'type', 'key', 'scroll', 'navigate', 'back', 'forward', 'reload'].includes(route.action)) {
      if (!session.cdpHttpUrl) {
        sendJson(res, 502, { ok: false, error: 'no live browser attached for this session' });
        return;
      }
      await doInput(session, route.action, body);
      // Session replay: a successful input is a flow step when
      // recording is on (forward/reload have no flow kind and
      // recordStep ignores them).
      recordStep(session, route.action, body);
      sendJson(res, 200, { ok: true, action: route.action });
      return;
    }
    if (route.action === 'give') {
      // Hand the tab to Devon: Python records the goal and closes
      // the grant; the watcher starts her on the tab.
      const handed = await control('/handover', { token: route.token, goal: String(body.goal || '') });
      detach(session);
      sessions.delete(verdict.hashPrefix);
      if (!handed || handed.ok !== true) {
        sendJson(res, 502, { ok: false, error: 'hand-over failed' });
        return;
      }
      sendJson(res, 200, { ok: true, action: 'give' });
      return;
    }
    if (route.action === 'tab') {
      // Multi-tab strip: switch / new / close. Switching
      // re-attaches the screencast to the new target on the same
      // session; closing the viewed tab moves the view to the
      // first remaining page tab.
      if (!session.cdpHttpUrl) {
        sendJson(res, 502, { ok: false, error: 'no live browser attached for this session' });
        return;
      }
      try {
        const act = String(body.action || '');
        if (act === 'switch') {
          const target = await switchTab(session, String(body.targetId || ''));
          sendJson(res, 200, { ok: true, action: 'switch', url: target.url || '' });
        } else if (act === 'new') {
          const targetId = await newTab(session, String(body.url || 'about:blank'));
          const target = await switchTab(session, targetId);
          sendJson(res, 200, { ok: true, action: 'new', url: target.url || '' });
        } else if (act === 'close') {
          const closingViewed = String(body.targetId || '') === session.targetId;
          await closeTab(session, String(body.targetId || ''));
          if (closingViewed) {
            const targets = await cdpTargets(session.cdpHttpUrl);
            const pages = targets.filter((t) => t.type === 'page');
            if (pages.length) await switchTab(session, pages[0].id);
            else { detachCdp(session); session.tabUrl = 'about:blank'; }
          }
          sendJson(res, 200, { ok: true, action: 'close' });
        } else {
          sendJson(res, 400, { ok: false, error: `unknown tab action ${JSON.stringify(act)}` });
        }
      } catch (err) {
        sendJson(res, 502, { ok: false, error: err && err.message ? err.message : String(err) });
      }
      return;
    }
    if (route.action === 'record') {
      // Session replay: start/stop recording owner inputs as
      // flow steps. Start clears the draft; stop returns it.
      const act = String(body.action || '');
      if (act === 'start') {
        session.recording = true;
        session.recordedSteps = [];
        sendJson(res, 200, { ok: true, recording: true, steps: 0 });
      } else if (act === 'stop') {
        session.recording = false;
        sendJson(res, 200, { ok: true, recording: false, steps: session.recordedSteps });
      } else {
        sendJson(res, 400, { ok: false, error: `unknown record action ${JSON.stringify(act)}` });
      }
      return;
    }
    if (route.action === 'flows') {
      // Session replay: save a recorded draft as a named flow,
      // or replay one (Python drives it on the live tab).
      const act = String(body.action || '');
      const payload = { token: route.token, action: act, name: String(body.name || '') };
      if (act === 'save') payload.steps = session.recordedSteps;
      const out = await control('/flows', payload);
      if (!out) {
        sendJson(res, 502, { ok: false, error: 'flows are unavailable right now' });
        return;
      }
      if (out.ok === true && act === 'save') session.recordedSteps = [];
      sendJson(res, 200, out);
      return;
    }
    if (route.action === 'eval') {
      // DevTools dock: evaluate JS in the page, return the value
      // (or the exception, honestly — never a faked result).
      if (!session.cdpHttpUrl) {
        sendJson(res, 502, { ok: false, error: 'no live browser attached for this session' });
        return;
      }
      try {
        const out = await withCdp(session, async (cdp) => {
          const res = await cdp.send('Runtime.evaluate', {
            expression: String(body.expression || ''),
            returnByValue: true,
          });
          if (res.exceptionDetails) {
            const d = res.exceptionDetails;
            const msg = (d.exception && d.exception.description) || d.text || 'evaluation failed';
            throw new Error(String(msg).slice(0, 500));
          }
          const v = res.result && res.result.value;
          return v === undefined ? null : v;
        });
        sendJson(res, 200, { ok: true, result: out });
      } catch (err) {
        sendJson(res, 200, { ok: false, error: err && err.message ? err.message : String(err) });
      }
      return;
    }
    if (route.action === 'switch') {
      // One-tap browser/proxy switch: Python relaunches the
      // session's tab on the new choice and returns the NEW grant
      // URL. The old grant dies with the relaunch, so this Node
      // session is detached and the page redirects to the new
      // link. 60s timeout — a profile relaunch takes seconds.
      const switched = await control('/switch', {
        token: route.token,
        browser: String(body.browser || ''),
        proxy: body.proxy === undefined ? null : String(body.proxy),
        profile_id: String(body.profile_id || ''),
      }, 60000);
      if (!switched || switched.ok !== true || !switched.url) {
        sendJson(res, 502, { ok: false,
          error: (switched && switched.error) || 'switch failed' });
        return;
      }
      detach(session);
      sessions.delete(verdict.hashPrefix);
      sendJson(res, 200, { ok: true, action: 'switch',
                           url: String(switched.url) });
      return;
    }
    sendJson(res, 400, { ok: false, error: `unknown action ${JSON.stringify(route.action)}` });
  } catch (err) {
    sendJson(res, 502, { ok: false, error: err && err.message ? err.message : String(err) });
  }
}

// -- server ------------------------------------------------------------------
const server = http.createServer((req, res) => {
  const pathname = new URL(req.url || '/', 'http://x').pathname;
  if (pathname === '/health') {
    sendJson(res, 200, { ok: true });
    return;
  }
  const method = req.method || 'GET';
  if (method === 'GET') handleGet(req, res).catch(() => {
    try { sendJson(res, 502, { ok: false, error: 'handler failed' }); } catch { /* best effort */ }
  });
  else if (method === 'POST') handlePost(req, res).catch(() => {
    try { sendJson(res, 502, { ok: false, error: 'handler failed' }); } catch { /* best effort */ }
  });
  else sendJson(res, 404, { ok: false, error: 'unknown route' });
});

server.on('error', (err) => {
  console.error(`takeover-node: listen failed: ${err && err.message ? err.message : err}`);
  process.exit(1);
});

server.listen(PORT, HOST, () => {
  const addr = server.address();
  console.log(`READY ${JSON.stringify({ host: addr.address, port: addr.port })}`);
});

// The parent going away must never strand a stream server: stdin is a
// pipe Python holds open; its end means the parent is gone.
process.stdin.resume();
process.stdin.on('end', () => process.exit(0));
process.on('SIGTERM', () => {
  for (const session of sessions.values()) detach(session);
  server.close(() => process.exit(0));
  setTimeout(() => process.exit(0), 2000).unref();
});
