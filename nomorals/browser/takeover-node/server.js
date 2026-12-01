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
async function control(path, body) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), CONTROL_TIMEOUT_MS);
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
      const cdp = new Cdp(target.webSocketDebuggerUrl);
      cdp.onclose = () => {
        session.attached = false;
        session.cdp = null;
        endSubscribers(session, 'browser connection lost');
      };
      await cdp.connect();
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

function detach(session) {
  endSubscribers(session, 'session ended');
  if (session.cdp) {
    const cdp = session.cdp;
    session.cdp = null;
    session.attached = false;
    cdp.send('Page.stopScreencast', {}).catch(() => {});
    cdp.close();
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

async function doInput(session, action, body) {
  await attach(session);
  if (!session.attached || !session.cdp) throw new Error(session.attachError || 'no live browser attached');
  const cdp = session.cdp;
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
    const mapped = KEY_MAP[key];
    if (mapped) {
      await cdp.send('Input.dispatchKeyEvent', { type: 'rawKeyDown', ...mapped });
      await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', ...mapped });
    } else if (key.length === 1) {
      await cdp.send('Input.insertText', { text: key });
    } else {
      throw new Error(`unknown key ${JSON.stringify(key)}`);
    }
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
}

// -- page (same surface as the old Python page; the stream is an <img>) -----
const PAGE = `<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Devon browser takeover</title>
<style>
body{font-family:system-ui,sans-serif;margin:12px;background:#111;color:#eee}
img{width:100%;border:1px solid #444;background:#000;touch-action:none}
button{font-size:16px;padding:10px 16px;margin:6px 4px}
input{font-size:16px;padding:8px;width:70%}
.note{color:#aaa;font-size:13px}
#status{color:#ffb454;font-size:13px;min-height:1.2em}
</style></head><body>
<h3>🧑‍💻 You are controlling Devon's live browser</h3>
<p class="note">Same session, same login. Tap the live view to click.
Type below to send text to the focused field.</p>
<img id="frame" alt="live browser frame">
<p id="status">Connecting to the live view…</p>
<div>
<input id="text" placeholder="type text…" aria-label="Text to send to the browser">
<button onclick="sendType()">Send text</button>
<button onclick="sendKey('Enter')">Enter</button>
<button onclick="sendKey('Tab')">Tab</button>
</div>
<div><button onclick="done()" style="background:#2a7;color:#fff">
✅ Done, take over</button></div>
<p class="note">If this view feels cramped, copy this page's link and
open it in Chrome — it is the same live session. The link expires and
stops working once you tap Done.</p>
<script>
const base = location.pathname.replace(/\\/$/, "");
const img = document.getElementById("frame");
const statusEl = document.getElementById("status");
let failures = 0;
function setStatus(t){ statusEl.textContent = t; }
function startStream(){
  img.src = base + "/frame?t=" + Date.now();
  setStatus("Live view connected.");
}
img.addEventListener("load", () => { failures = 0; setStatus("Live view connected."); });
img.addEventListener("error", () => {
  failures += 1;
  // Is the link dead (403) or did the stream just drop? Ask the page
  // route: it answers 200 while the grant lives, 403 once it dies.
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
function done(){
  fetch(base + "/done", {method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({note: "owner tapped Done"})})
    .then(() => { document.body.innerHTML =
      "<h3>✅ Handed back — Devon is checking the wall and resuming.</h3>"; });
}
</script></body></html>
`;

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
  // /takeover/<token>[/action]
  if (parts.length < 2 || parts[0] !== 'takeover') return null;
  return { token: parts[1], action: parts[2] || '' };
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
  if (route.action === '') {
    // Eager attach: the owner just opened the page, so start the
    // screencast now — the frame is already flowing when the <img>
    // requests it.
    const session = getSession(verdict);
    attach(session).catch(() => {});
    secureHeaders(res, 'text/html; charset=utf-8');
    const body = Buffer.from(PAGE, 'utf-8');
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
    if (['click', 'type', 'key', 'scroll'].includes(route.action)) {
      if (!session.cdpHttpUrl) {
        sendJson(res, 502, { ok: false, error: 'no live browser attached for this session' });
        return;
      }
      await doInput(session, route.action, body);
      sendJson(res, 200, { ok: true, action: route.action });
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
