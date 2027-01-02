/* Devon web — API client + views.
 *
 * Talks to Devon's HTTP API (nomorals/api/server.py) only. Every endpoint
 * used here is a real route on that server; nothing is invented:
 *
 *   GET  /live         tokenless liveness probe -> {"ok": true}
 *   GET  /health       version, schema, uptime, providers, runtime beacon
 *   GET  /ready        {"ok": true} when the database answers, else 503
 *   POST /console/message {text, session_id, attachments?,
 *        reply_to?} -> {ok,
 *        chat, entry_id, seq, media?, attachments?} (owner only;
 *        attachments is up to ten photos/files/voice notes, each
 *        {name, mime, data_b64, voice?}, 20 MB each / 50 MB total,
 *        text is the caption and may be empty; the batch is atomic
 *        — one bad file refuses the whole message naming it, picks
 *        stay for removal; files can be picked, pasted from the
 *        clipboard or dragged onto the composer, all feeding the
 *        same picks with named refusals; voice notes can be
 *        recorded in-browser
 *        (MediaRecorder, preview before send) and ride alongside
 *        picked files flagged voice; reply_to is a synced
 *        transcript entry id quoting that entry — only the id is
 *        sent, the server resolves the quote snapshot from its
 *        transcript and refuses an unresolvable id in words)
 *   GET  /console/parts?session_id=... -> {ok, parts:[...], dropped}
 *        this tab's own reply cursor — concurrent tabs each receive
 *        the complete stream instead of splitting parts between them
 *   GET  /console/typing?session_id=... -> {ok, typing}
 *   GET  /console/commands?q=&limit= -> slash-command
 *        suggestions from Devon's real registry (owner only;
 *        composer autocomplete completes, never sends)
 *   GET  /console/transcript?after=&limit= -> synced owner-seat
 *        transcript (same conversation on every device), merged
 *        here by stable entry id; POST /console/transcript/import
 *        merges pre-sync local history once (deduped server-side,
 *        undelivered never imports); POST
 *        /console/transcript/clear clears it everywhere. Clearing
 *        this browser only sets a local floor sync respects.
 *   GET  /console/media?id=... -> media bytes (owner only); in proxy
 *        mode a service worker adds the Authorization header to the
 *        media element's own Range requests so audio/video stream
 *        and seek natively, else fetched as a blob with the header;
 *        never a token URL either way
 *                      (same memory/settings/commands as chat), bridged
 *                      by the API server to the bot process console;
 *                      NOT the raw model router (POST /chat).
 *   GET  /events       {events: [...]}  (EventBus snapshot)
 *   GET  /tools        {tools: [...]}   (schemas the token may call)
 *   GET  /browser/sessions {ok, scope, live, sessions[]} (owner only)
 *   GET  /pair/state   {ok, counts, accounts[], owner_stopped, toggles, ...}
 *   POST /pair/action  {action, ...}    -> {ok, action, note, state} or
 *                      {ok:false, action, error}
 *
 * Auth is a Bearer token (the owner's API token, NM_API_TOKEN). The token
 * and the API address live in this browser's localStorage only and are
 * never baked into the page. Direct: token goes browser -> Devon's API.
 * Proxy: token transits this site's Vercel edge (Authorization forwarded
 * by the rewrite) on its way to the API -- only use proxy mode on a
 * deployment you trust and control.
 *
 * Two ways to reach the API (Settings -> mode):
 *   direct — the browser calls the API address straight. Needs the API to
 *            allow this site's origin (CORS on the API side).
 *   proxy  — the browser calls this same site under /api/..., and the
 *            shipped edge middleware (middleware.js) rewrites it to the
 *            operator-set DEVON_API_ORIGIN. No CORS and no API address
 *            needed in Settings; unset origin answers an honest 503.
 */
(function () {
  "use strict";

  var LS_KEY = "devon.web.settings.v1";

  /* ── settings ─────────────────────────────────────────────── */

  function loadSettings() {
    try {
      var raw = localStorage.getItem(LS_KEY);
      if (!raw) return { apiBase: "", token: "", mode: "direct" };
      var s = JSON.parse(raw);
      return {
        apiBase: String(s.apiBase || "").replace(/\/+$/, ""),
        token: String(s.token || ""),
        mode: s.mode === "proxy" ? "proxy" : "direct",
      };
    } catch (e) {
      return { apiBase: "", token: "", mode: "direct" };
    }
  }

  function saveSettings(s) {
    try {
      localStorage.setItem(LS_KEY, JSON.stringify({
        apiBase: s.apiBase,
        token: s.token,
        mode: s.mode,
      }));
    } catch (e) { /* private mode: settings just don't persist */ }
    if (typeof postMediaToken === "function") postMediaToken();
  }

  function clearSettings() {
    try { localStorage.removeItem(LS_KEY); } catch (e) { /* ignore */ }
  }

  var settings = loadSettings();

  /* ── dom helpers ──────────────────────────────────────────── */

  function $(id) { return document.getElementById(id); }
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = text;
    return n;
  }
  function esc(s) { return String(s === undefined || s === null ? "" : s); }

  var toastTimer = null;
  function toast(msg, kind) {
    var t = $("toast");
    t.textContent = msg;
    t.className = "toast" + (kind ? " " + kind : "");
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.hidden = true; }, 6000);
  }

  function fmtTime(ts) {
    if (!ts) return "—";
    try {
      var d = new Date(typeof ts === "number" && ts < 1e12 ? ts * 1000 : ts);
      return isNaN(d.getTime()) ? esc(ts) : d.toLocaleString();
    } catch (e) { return esc(ts); }
  }
  function fmtSecs(s) {
    if (s === undefined || s === null || isNaN(s)) return "—";
    s = Math.round(s);
    if (s < 60) return s + "s";
    if (s < 3600) return Math.floor(s / 60) + "m " + (s % 60) + "s";
    return Math.floor(s / 3600) + "h " + Math.floor((s % 3600) / 60) + "m";
  }

  /* ── api client ───────────────────────────────────────────── */

  /* A rejected fetch is a network failure (unreachable host, or the
   * browser blocking a cross-origin call — CORS). An HTTP response with
   * a status is a real answer from the API. The two are told apart here
   * so the UI can say which one it is instead of guessing. */
  /* Classify an HTTP error once, generically, so every surface (conn
   * bar, Settings result, chat, status cards) says the same true thing.
   * The proxy's own 503 (proxy_not_configured) is an operator setup
   * gap, not Devon being down; an API 503 (e.g. /ready) is not. */
  function describeApiError(status, data, method, path, mode) {
    var detail = "", code = "";
    if (data) { detail = data.detail || data.error || data.title || ""; code = data.code || data.error || ""; }
    if (status === 503 && code === "proxy_not_configured") {
      return { code: code, proxyNotConfigured: true,
        message: "Vercel proxy is not configured yet (503): the site operator must set DEVON_API_ORIGIN on the Vercel project and redeploy \u2014 or switch to Direct mode in Settings. Devon herself may be fine; this site just has nowhere to forward to." };
    }
    if (detail && code && detail !== code) detail = detail + " (" + code + ")";
    return { code: code, proxyNotConfigured: false,
      message: detail || ("Devon's API answered " + status + " for " + method + " " + path) };
  }

  function api(path, opts) {
    opts = opts || {};
    var method = opts.method || "GET";
    var base;
    if (settings.mode === "proxy") {
      base = "/api";
    } else {
      if (!settings.apiBase) {
        return Promise.reject(new Error(
          "No API address saved. Open Settings and enter Devon's API address."));
      }
      base = settings.apiBase;
    }
    var headers = { "Content-Type": "application/json" };
    if (settings.token) headers["Authorization"] = "Bearer " + settings.token;
    var init = { method: method, headers: headers };
    if (opts.body !== undefined) init.body = JSON.stringify(opts.body);
    if (opts.signal) init.signal = opts.signal;
    return fetch(base + path, init).then(function (resp) {
      return resp.text().then(function (raw) {
        var data = null;
        try { data = raw ? JSON.parse(raw) : null; } catch (e) { data = null; }
        if (!resp.ok) {
          var described = describeApiError(resp.status, data, method, path, settings.mode);
          var err = new Error(described.message);
          err.status = resp.status; err.code = described.code;
          err.data = data;
          err.proxyNotConfigured = described.proxyNotConfigured; err.http = true;
          throw err;
        }
        return data;
      });
    }).catch(function (err) {
      if (err && err.name === "AbortError") throw err;
      if (err.http || err.status) throw err;
      /* fetch itself rejected: unreachable, or the browser refused a
       * cross-origin call. In direct mode that refusal is almost always
       * CORS — the API has not been told to allow this site's origin. */
      var e = new Error(
        "Could not reach Devon's API at " +
        (settings.mode === "proxy" ? "this site's /api proxy" : settings.apiBase || "(no address set)") +
        ". " +
        (settings.mode === "direct"
          ? "If she is running, this is usually CORS: her API must allow this site's address — see the README (CORS), or switch to Vercel proxy mode in Settings."
          : "If DEVON_API_ORIGIN is not set on the Vercel project yet, set it (README) and redeploy — or switch to Direct mode in Settings."));
      e.network = true;
      throw e;
    });
  }

  /* Binary twin of api(): media bytes with the same owner header.
   * The reply becomes a blob object URL for <img>/<audio>/<video> or
   * a download link — the token never rides a URL an element loads. */
  function apiBlob(path) {
    var base;
    if (settings.mode === "proxy") {
      base = "/api";
    } else {
      if (!settings.apiBase) {
        return Promise.reject(new Error(
          "No API address saved. Open Settings and enter Devon's API address."));
      }
      base = settings.apiBase;
    }
    var headers = {};
    if (settings.token) headers["Authorization"] = "Bearer " + settings.token;
    return fetch(base + path, { method: "GET", headers: headers })
      .then(function (resp) {
        if (!resp.ok) {
          return resp.text().then(function (raw) {
            var data = null;
            try { data = raw ? JSON.parse(raw) : null; } catch (e) { data = null; }
            var described = describeApiError(
              resp.status, data, "GET", path, settings.mode);
            var err = new Error(resp.status === 410
              ? "this media expired or is no longer available"
              : described.message);
            err.status = resp.status; err.code = described.code;
          err.data = data;
            throw err;
          });
        }
        return resp.blob();
      });
  }

  /* Service worker (registered at boot): caches the secret-free
   * app shell so installed Devon opens offline (audit115), and
   * streams progressive media in proxy mode -- a media element
   * cannot send an
   * Authorization header, so media-sw.js holds the token in worker
   * memory and adds it to /api/console/media requests, Range and
   * all. Direct mode is cross-origin (no worker can intercept it)
   * and keeps the whole-blob fetch. */
  var mediaWorkerReady = null;
  function postMediaToken() {
    if (!("serviceWorker" in navigator)) return;
    var msg = { type: "devon-media-token", token: settings.token || "" };
    if (navigator.serviceWorker.controller) {
      navigator.serviceWorker.controller.postMessage(msg);
    }
    navigator.serviceWorker.getRegistration("/").then(function (reg) {
      if (reg && reg.active) reg.active.postMessage(msg);
    }).catch(function () {});
  }
  function ensureMediaWorker() {
    if (!("serviceWorker" in navigator)) {
      return Promise.resolve(false);
    }
    if (mediaWorkerReady) return mediaWorkerReady;
    mediaWorkerReady = navigator.serviceWorker
      .register("/media-sw.js", { scope: "/" })
      .then(function (reg) {
        appUpdateRegistration = reg;
        postMediaToken();
        if (navigator.serviceWorker.controller) return true;
        return new Promise(function (resolve) {
          var done = false;
          function finish(v) { if (!done) { done = true; resolve(v); } }
          navigator.serviceWorker.addEventListener(
            "controllerchange", function () {
              postMediaToken(); finish(true);
            });
          setTimeout(function () {
            finish(!!navigator.serviceWorker.controller);
          }, 1500);
        });
      })
      .catch(function () { return false; });
    return mediaWorkerReady;
  }

  /* One-byte range probe: tells expired (410) and locked media
   * apart honestly before handing the element a streaming URL,
   * and proves the bridge answers ranges for this id. */
  function probeMedia(mediaId) {
    var headers = { "Range": "bytes=0-0" };
    if (settings.token) headers["Authorization"] = "Bearer " + settings.token;
    return fetch("/api/console/media?id=" + encodeURIComponent(mediaId),
      { method: "GET", headers: headers }).then(function (resp) {
        if (resp.body && resp.body.cancel) {
          resp.body.cancel().catch(function () {});
        }
        if (resp.status === 200 || resp.status === 206) return true;
        var err = new Error(resp.status === 410
          ? "this media expired or is no longer available"
          : "Devon's API answered " + resp.status + " for this media");
        err.status = resp.status;
        throw err;
      });
  }

  /* Tokenless probe: is anything answering at the address at all? */
  function probeLive() {
    return api("/live", { method: "GET" });
  }

  /* ── connection bar ───────────────────────────────────────── */

  var connState = "unknown"; /* unknown | ok | bad */
  var lastConnText = "";

  function setConn(state, text) {
    connState = state;
    lastConnText = text;
    var dot = $("conn-dot");
    dot.className = "conn-dot " + state;
    $("conn-text").textContent = text;
  }

/* offline-banner:start — pure offline-awareness logic,
 * node-tested by extraction, identical in both UIs. The
 * shell opens offline and sends queue offline, but nothing
 * said so: the connection bar kept claiming "Connected"
 * from the last probe. Only a strict false from the
 * browser shows the banner; junk never cries offline, and
 * the queued count is named only when messages wait. */
function offlineBannerPlan(online, queued) {
  if (online !== false) return {show: false, text: ""};
  var n = (typeof queued === "number" && isFinite(queued) &&
    queued > 0) ? Math.floor(queued) : 0;
  var text = "You're offline \— Devon can't be reached " +
    "right now. Drafts stay saved here, and messages you " +
    "send will queue and go automatically when the " +
    "connection returns";
  if (n === 1) text += " (1 message queued).";
  else if (n > 1) text += " (" + n + " messages queued).";
  else text += ".";
  return {show: true, text: text};
}
/* offline-banner:end */
  function refreshOfflineBanner() {
    var plan = offlineBannerPlan(
      typeof navigator !== "undefined" ?
        navigator.onLine : true,
      typeof outbox !== "undefined" && outbox ?
        outbox.length : 0);
    var bar = $("offline-banner");
    if (bar) {
      bar.hidden = !plan.show;
      bar.textContent = plan.text;
    }
    if (plan.show) {
      setConn("bad", "Offline — Devon unreachable. " +
        "Sends queue and go automatically on reconnect.");
    } else if (connState === "bad" &&
        lastConnText.indexOf("Offline") === 0) {
      testConnection(false);
    }
    return plan;
  }
  window.addEventListener("offline", refreshOfflineBanner);
/* app-update:start — pure update-awareness logic,
 * node-tested by extraction, identical in both UIs. A tab
 * or installed app left open never learned a new Devon had
 * shipped: nothing re-checked for a service-worker update
 * and the only controllerchange listener re-posted the
 * media token, so the page in memory stayed stale until a
 * manual reload nobody had a reason to do. Only a takeover
 * of a page that already had a controller is an update;
 * first install and junk never show the banner. */
function appUpdatePlan(hadController, updateReady, dismissed) {
  if (hadController !== true || updateReady !== true ||
      dismissed === true) {
    return {show: false, text: ""};
  }
  return {show: true, text: "A new version of Devon is " +
    "ready. Reload to update - your draft and queued " +
    "messages stay saved."};
}
/* app-update:end */
/* storage-persist:start — pure storage-protection
 * logic, node-tested by extraction, identical in both
 * UIs. Devon keeps the draft, the offline outbox, saved
 * and scheduled messages in this browser, but neither UI
 * ever asked the browser to protect that storage, so
 * under storage pressure the browser could silently
 * evict it and queued messages would vanish without
 * ever sending. Asking is not free - some browsers
 * prompt - so only ask when the app is installed or
 * something real is at risk, never when already
 * protected, and not again for 30 days after an ask
 * that did not grant protection. */
function storagePersistPlan(supported, already,
    installed, atRisk, lastAskedMs, nowMs) {
  if (supported !== true || already === true) {
    return {request: false};
  }
  if (installed !== true && atRisk !== true) {
    return {request: false};
  }
  var now = (typeof nowMs === "number" &&
    isFinite(nowMs) && nowMs > 0) ? nowMs : 0;
  if (typeof lastAskedMs === "number" &&
      isFinite(lastAskedMs) && lastAskedMs > 0 &&
      (!now || now - lastAskedMs < 2592000000)) {
    return {request: false};
  }
  return {request: true};
}
/* storage-persist:end */
/* media-frugality:start — pure data-saver logic,
 * node-tested by extraction, identical in both UIs.
 * Every transcript player preloaded metadata and every
 * thumbnail loaded eagerly, whatever the connection, so
 * on a metered data-saver link (or 2g) merely opening a
 * chat full of voice notes and videos fetched metadata
 * and poster frames for all of them before the user
 * asked to play anything. When the user has data saver
 * on, or the link reports slow-2g/2g, players preload
 * nothing and thumbnails load lazily; a normal, unknown
 * or junk connection keeps today's behaviour exactly. */
function mediaFrugalityPlan(saveData, effectiveType) {
  if (saveData === true ||
      effectiveType === "slow-2g" ||
      effectiveType === "2g") {
    return {preload: "none", lazyImages: true};
  }
  return {preload: "metadata", lazyImages: false};
}
/* media-frugality:end */
/* sr-announce:start — pure screen-reader announcement
 * logic, node-tested by extraction, identical in both
 * UIs. Both UIs put aria-live="polite" on the whole
 * transcript log, and every render rebuilds that log
 * from scratch, so a screen reader heard the entire
 * transcript re-announced as additions on every poll,
 * edit or reaction render, drowning the one genuinely
 * new message. The log is no longer a live region; a
 * hidden announcer speaks only genuinely new Devon
 * messages after a silent first-render baseline: never
 * history, never the user's own sends, never edits or
 * rebuilds of already-seen entries, never junk. */
function srAnnouncePlan(state, entries) {
  var ready = !!(state && state.ready === true &&
    typeof state.seq === "number" &&
    isFinite(state.seq) && state.seq >= 0);
  var seen = ready ? state.seq : 0;
  var list = Array.isArray(entries) ? entries : [];
  var maxSeq = seen;
  var fresh = [];
  list.forEach(function (e) {
    if (!e || typeof e !== "object") return;
    if (typeof e.seq !== "number" || !isFinite(e.seq) ||
        e.seq <= 0) return;
    if (e.seq > maxSeq) maxSeq = e.seq;
    if (ready && e.role === "devon" && e.seq > seen &&
        e.deleted !== true) fresh.push(e);
  });
  var text = "";
  if (fresh.length === 1) {
    var words = typeof fresh[0].text === "string" ?
      fresh[0].text.replace(/\s+/g, " ").trim() : "";
    text = words ? "Devon: " + words.slice(0, 140) :
      "Devon sent a message";
  } else if (fresh.length > 1) {
    text = fresh.length + " new messages from Devon";
  }
  return {ready: true, seq: maxSeq, text: text};
}
/* sr-announce:end */
/* poll-cadence:start — pure poll-scheduling logic,
 * node-tested by extraction, identical in both UIs.
 * Both UIs polled on a fixed 1.5s interval with no
 * in-flight guard, so on a slow link ticks piled up
 * overlapping parts/typing fetches competing for the
 * same thin connection, and the same fixed rate ran
 * while the tab was hidden and while the browser was
 * offline. Visible and online keeps 1.5s; hidden backs
 * off to 10s and offline to 30s; a tick that finds a
 * poll in flight skips instead of overlapping. Only a
 * strict hidden/offline reading backs off — junk state
 * keeps today's rate, and returning to the tab or
 * regaining the connection polls immediately. */
function pollCadencePlan(hidden, online) {
  if (online === false)
    return {delayMs: 30000, reason: "offline"};
  if (hidden === true)
    return {delayMs: 10000, reason: "hidden"};
  return {delayMs: 1500, reason: "visible"};
}
function pollTickPlan(inFlight, hidden, online) {
  var cadence = pollCadencePlan(hidden, online);
  if (inFlight === true) {
    return {run: false, delayMs: cadence.delayMs,
      reason: "inflight"};
  }
  return {run: true, delayMs: cadence.delayMs,
    reason: cadence.reason};
}
/* poll-cadence:end */
/* poll-health:start — pure poll-health logic,
 * node-tested by extraction, identical in both UIs.
 * Poll failures were swallowed (Vercel) or surfaced raw
 * per blip (console), so a dead server or revoked token
 * left the tab claiming Connected while replies never
 * arrived; the offline banner only answers the browser
 * being offline. A rejected token is named at once,
 * three consecutive failures name Devon unreachable, a
 * single blip and junk readings never cry wolf, and
 * while the browser is offline the offline banner
 * keeps ownership of the message. */
function pollHealthNext(streak, ok) {
  if (ok === true) return 0;
  var n = (typeof streak === "number" && isFinite(streak) &&
    streak > 0) ? Math.floor(streak) : 0;
  return n + 1;
}
function pollHealthPlan(streak, status, online) {
  if (online === false)
    return {show: false, kind: "offline", text: ""};
  if (status === 401 || status === 403) {
    return {show: true, kind: "auth", text: "Devon " +
      "rejected this tab's token, so replies can't " +
      "arrive - re-enter the token to fix it. This " +
      "page keeps checking meanwhile."};
  }
  var n = (typeof streak === "number" && isFinite(streak) &&
    streak > 0) ? Math.floor(streak) : 0;
  if (n >= 3) {
    return {show: true, kind: "unreachable", text:
      "Can't reach Devon right now, so replies can't " +
      "arrive. This page keeps checking and recovers " +
      "on its own; messages you send stay queued here."};
  }
  return {show: false, kind: "ok", text: ""};
}
/* poll-health:end */
  var srAnnounceState = null;
  function announceNewMessages() {
    try {
      var plan = srAnnouncePlan(srAnnounceState,
        typeof chatTranscript !== "undefined" ?
          chatTranscript : []);
      srAnnounceState = plan;
      if (!plan.text) return;
      var el = $("chat-sr-announcer");
      if (el) {
        el.textContent = "";
        el.textContent = plan.text;
      }
    } catch (e) { /* announcement is best-effort */ }
  }
  function devonMediaFrugality() {
    try {
      var c = (typeof navigator !== "undefined" &&
        navigator.connection) || null;
      return mediaFrugalityPlan(
        c ? c.saveData : undefined,
        c ? c.effectiveType : undefined);
    } catch (e) {
      return mediaFrugalityPlan(false, undefined);
    }
  }
  var STORAGE_PERSIST_ASKED_KEY =
    "devon.storage.persist.asked.v1";
  var storagePersistBusy = false;
  var storagePersistDone = false;
  function devonStorageAtRisk() {
    try {
      return !!(localStorage.getItem(
          "devon.web.draft.v1") ||
        localStorage.getItem("devon.web.outbox.v1"));
    } catch (e) { return false; }
  }
  function protectDevonStorage(atRisk) {
    if (storagePersistBusy || storagePersistDone) return;
    try {
      var store = (typeof navigator !== "undefined" &&
        navigator.storage) || null;
      if (!store || !store.persist ||
          !store.persisted) return;
      var installed = !!(
        (window.matchMedia &&
         window.matchMedia(
           "(display-mode: standalone)").matches) ||
        window.navigator.standalone === true);
      var lastAsked = 0;
      try {
        lastAsked = Number(localStorage.getItem(
          STORAGE_PERSIST_ASKED_KEY)) || 0;
      } catch (e) { lastAsked = 0; }
      storagePersistBusy = true;
      store.persisted().then(function (already) {
        var plan = storagePersistPlan(true,
          already === true, installed,
          atRisk === true, lastAsked, Date.now());
        if (!plan.request) {
          if (installed || atRisk === true) {
            storagePersistDone = true;
          }
          storagePersistBusy = false;
          return;
        }
        storagePersistDone = true;
        try {
          localStorage.setItem(
            STORAGE_PERSIST_ASKED_KEY,
            String(Date.now()));
        } catch (e) { /* ask anyway */ }
        store.persist().catch(function () {});
      }).catch(function () {
        storagePersistBusy = false;
      });
    } catch (e) { storagePersistBusy = false; }
  }
  protectDevonStorage(devonStorageAtRisk());
  var appUpdateHadController = !!(
    typeof navigator !== "undefined" &&
    "serviceWorker" in navigator &&
    navigator.serviceWorker.controller);
  var appUpdateReady = false;
  var appUpdateDismissed = false;
  var appUpdateRegistration = null;
  function refreshAppUpdateBanner() {
    var plan = appUpdatePlan(appUpdateHadController,
      appUpdateReady, appUpdateDismissed);
    var bar = $("app-update-banner");
    if (bar) {
      bar.hidden = !plan.show;
      var label = $("app-update-text");
      if (label) label.textContent = plan.text;
    }
    return plan;
  }
  function checkForAppUpdate() {
    if (appUpdateRegistration &&
        appUpdateRegistration.update) {
      appUpdateRegistration.update().catch(function () {});
    }
  }
  if (typeof navigator !== "undefined" &&
      "serviceWorker" in navigator &&
      navigator.serviceWorker.addEventListener) {
    navigator.serviceWorker.addEventListener(
      "controllerchange", function () {
        if (appUpdateHadController) {
          appUpdateReady = true;
          refreshAppUpdateBanner();
        }
      });
  }
  if (typeof document !== "undefined" &&
      document.addEventListener) {
    document.addEventListener("visibilitychange",
      function () {
        if (!document.hidden) checkForAppUpdate();
      });
  }
  if (typeof setInterval === "function") {
    setInterval(checkForAppUpdate, 3600000);
  }
  (function wireAppUpdateBanner() {
    var reload = $("app-update-reload");
    if (reload && reload.addEventListener) {
      reload.addEventListener("click", function () {
        window.location.reload();
      });
    }
    var dismiss = $("app-update-dismiss");
    if (dismiss && dismiss.addEventListener) {
      dismiss.addEventListener("click", function () {
        appUpdateDismissed = true;
        refreshAppUpdateBanner();
      });
    }
  })();

  function testConnection(showToast) {
    if (settings.mode === "direct" && !settings.apiBase) {
      setConn("bad", "No API address saved — open Settings.");
      return Promise.resolve(false);
    }
    setConn("unknown", "Checking…");
    return probeLive().then(function () {
      return api("/health").then(function (h) {
        var rt = (h && h.runtime && h.runtime.state) || "unknown";
        setConn("ok", "Connected — Devon " + (h && h.version ? "v" + h.version : "") +
          ", runtime " + rt + ", schema v" + (h && h.schema_version));
        if (showToast) toast("Connected to Devon.", "ok");
        return true;
      });
    }).catch(function (err) {
      setConn("bad", err.message);
      if (showToast) toast(err.message, "err");
      return false;
    });
  }

  /* ── routing ──────────────────────────────────────────────── */

  var VIEWS = ["chat", "status", "browser", "pair"];
  var currentView = "chat";
  var browserDeepLinkSession = "";
  var browserDeepLinkPending = false;
  var pairDeepLinkAccount = "";
  var pairDeepLinkPending = false;
  var statusDeepLinkPart = "";
  var statusDeepLinkPending = false;

  function route() {
    var wasApplying = hashHistoryApplying;
    hashHistoryApplying = true;
    try {
      routeApply();
      if (currentView === "chat" &&
          typeof growComposer === "function")
        growComposer();
    }
    finally { hashHistoryApplying = wasApplying; }
  }
  function routeApply() {
    if (typeof stopReadAloud === "function") stopReadAloud();
    if (typeof stopDictation === "function") stopDictation();
    var parsed = viewDeepLinkParse(location.hash || "");
    var settingsParsed =
      settingsDeepLinkParse(location.hash || "");
    var browserParsed =
      browserDeepLinkParse(location.hash || "");
    var pairParsed =
      pairDeepLinkParse(location.hash || "");
    var statusParsed =
      statusDeepLinkParse(location.hash || "");
    var hash = parsed.view;
    currentView = hash;
    settingsDeepLinkSection = settingsParsed.section;
    browserDeepLinkSession =
      hash === "browser" ? browserParsed.session : "";
    browserDeepLinkPending =
      !!browserDeepLinkSession;
    pairDeepLinkAccount =
      hash === "pair" ? pairParsed.account : "";
    pairDeepLinkPending = !!pairDeepLinkAccount;
    statusDeepLinkPart =
      hash === "status" ? statusParsed.part : "";
    statusDeepLinkPending = !!statusDeepLinkPart;
    if (!parsed.canonical && hash !== "chat") {
      hashHistoryWrite(
        settingsDeepLinkHash(
          statusDeepLinkHash(
            pairDeepLinkHash(
              browserDeepLinkHash(
                viewDeepLinkHash(hash),
                browserDeepLinkSession),
              pairDeepLinkAccount),
            statusDeepLinkPart),
          settingsDeepLinkSection), "replace");
    }
    if (parsed.viewDropped) {
      hashHistoryWrite("#/chat", "replace");
      toast(viewDeepLinkInvalidText(), "err");
    } else if (hash !== "chat" && parsed.extra) {
      toast(viewDeepLinkExtraText(), "err");
    }
    VIEWS.forEach(function (v) {
      var sec = $("view-" + v);
      if (sec) sec.hidden = (v !== hash);
      var link = document.querySelector('.nav-link[data-view="' + v + '"]');
      if (link) {
        link.classList.toggle("active", v === hash);
        if (v === hash) {
          link.setAttribute("aria-current", "page");
        } else {
          link.removeAttribute("aria-current");
        }
      }
    });
    unreadBaseTitle = viewDeepLinkTitle(hash);
    document.title = unreadBaseTitle;
    if (hash === "status") refreshStatus();
    if (hash === "browser") refreshBrowser();
    if (hash === "pair") refreshPair();
    refreshUnread(false);
    if (hash === "chat") {
      if (typeof panelDeepLinkApply === "function") {
        panelDeepLinkApply();
      }
    }
    if (browserParsed.browserDropped) {
      toast(browserDeepLinkInvalidText(), "err");
      settingsDeepLinkSync("replace");
    }
    if (pairParsed.pairDropped) {
      toast(pairDeepLinkInvalidText(), "err");
      settingsDeepLinkSync("replace");
    }
    if (statusParsed.statusDropped) {
      toast(statusDeepLinkInvalidText(), "err");
      settingsDeepLinkSync("replace");
    }
    if (settingsParsed.settingsDropped) {
      toast(settingsDeepLinkInvalidText(), "err");
      settingsDeepLinkSync("replace");
    }
    if (settingsDeepLinkSection) {
      openSettings(settingsDeepLinkSection);
    } else if (!$("settings-modal").hidden) {
      closeSettings();
    }
    breadcrumbRender();
  }

  /* Copy view link: origin + pathname + hash only, the
   * query string dropped, so no credential can ride
   * the link; in chat it copies the composed
   * panel/message/thread/search state too. */
  var viewLinkBtn = $("view-link");
  if (viewLinkBtn) {
    viewLinkBtn.addEventListener("click", function () {
      var url = settingsDeepLinkUrl(location.origin,
        location.pathname,
        settingsDeepLinkBaseHash(),
        settingsDeepLinkSection);
      copyTextToClipboard(url, viewLinkBtn,
        viewDeepLinkFeedback, "Copy view link");
    });
  }

  /* ── chat (real Devon via the web console bridge) ────────── */

  var CHAT_LS_KEY = "devon.web.chat.v1";
  var CHAT_TAB_KEY = "devon.web.tab.session.v1";
  var CHAT_EPOCH_KEY = "devon.web.chat.epoch";
  var CHAT_FLOOR_KEY = "devon.web.chat.floor";
  var CHAT_CURSOR_KEY = "devon.web.chat.cursor";
  var CHAT_DRAFT_KEY = "devon.web.draft.v1";
  var CHAT_TZ_KEY = "devon.web.chat.timezone";
  /* Chat timezone reported by the server on transcript
   * sync ("" = none configured, render browser-local and
   * say so). Persisted so a reload renders the same times
   * before the first sync lands. */
  var chatTimezone = "";
  var lastStampDay = "";
  var chatTranscript = []; /* [{role, text, media?, id?, seq?,
                               undelivered?}] synced + local-only */
  var chatSyncEpoch = 0;
  var chatSyncFloor = 0;
  var chatSyncCursor = 0;
  var chatSyncBusy = false;
  var chatPollCount = 0;
  var chatPollFailStreak = 0;
  var chatPollHealthShown = false;
  /* Per-TAB session id (sessionStorage): two tabs of this browser
   * must not share a reply cursor or they steal parts from each
   * other. The transcript stays in localStorage, shared as history;
   * only the cursor identity is per tab. Reloading this tab keeps
   * its sessionStorage, so its cursor survives the reload. */
  var chatSessionId = "";
  var chatPollTimer = null;
  var chatPollInFlight = 0;
  var chatPollWired = false;
  var chatWaitingSince = 0;

  function loadChatState() {
    try {
      var raw = localStorage.getItem(CHAT_LS_KEY);
      if (raw) {
        var saved = JSON.parse(raw);
        if (Array.isArray(saved.transcript)) {
          chatTranscript = saved.transcript.map(cleanChatEntry)
            .filter(Boolean).slice(-100);
        }
        /* saved.sessionId (pre per-tab builds) is deliberately not
         * reused: it was shared across tabs via localStorage, which
         * is exactly the cursor collision this fixes. */
      }
    } catch (e) { /* private mode: transcript just doesn't persist */ }
    try {
      chatTimezone = cleanTimezone(
        localStorage.getItem(CHAT_TZ_KEY) || "");
    } catch (e) { /* browser-local times then */ }
    try {
      chatSyncEpoch = parseInt(
        localStorage.getItem(CHAT_EPOCH_KEY) || "0", 10) || 0;
      chatSyncFloor = parseInt(
        localStorage.getItem(CHAT_FLOOR_KEY) || "0", 10) || 0;
      chatSyncCursor = parseInt(
        localStorage.getItem(CHAT_CURSOR_KEY) || "0", 10) || 0;
    } catch (e) { /* sync state just doesn't persist */ }
    try {
      var tab = sessionStorage.getItem(CHAT_TAB_KEY);
      if (typeof tab === "string" && /^[A-Za-z0-9_-]{1,64}$/.test(tab)) {
        chatSessionId = tab;
      }
    } catch (e) { /* fall through to minting */ }
    if (!chatSessionId) {
      chatSessionId = "web-" + Math.random().toString(36).slice(2) +
        Date.now().toString(36);
      try { sessionStorage.setItem(CHAT_TAB_KEY, chatSessionId); }
      catch (e) { /* cursor just won't survive reload */ }
    }
  }
  function saveChatState() {
    try {
      localStorage.setItem(CHAT_LS_KEY, JSON.stringify({
        transcript: chatTranscript.slice(-100),
      }));
    } catch (e) { /* ignore */ }
  }

  /* One transcript entry, rebuilt from safe fields only — the
   * same validation for local history and synced server entries:
   * media descriptor rebuilt (smuggled path/token dropped), id/seq
   * kept only in their valid shapes. Server role "you" maps to
   * this UI's "user". */
  /* reply-quote:start — pure quote logic, node-tested by
   * extraction. A quote snapshot is {id, role, text} resolved by
   * the server from its synced transcript, or {id,
   * unresolved:true} when the target could not be resolved;
   * anything else is dropped, never repaired into a plausible
   * quote. Sending carries only the entry id. */
  function cleanQuote(raw) {
    if (!raw || typeof raw !== "object" ||
        typeof raw.id !== "string" ||
        !/^[A-Za-z0-9_-]{1,128}$/.test(raw.id)) return null;
    if (raw.unresolved === true) {
      return { id: raw.id, unresolved: true };
    }
    if (raw.deleted === true) {
      return { id: raw.id, deleted: true };
    }
    var role = raw.role === "user" ? "you" : raw.role;
    if (role !== "you" && role !== "devon") return null;
    if (typeof raw.text !== "string") return null;
    var out = { id: raw.id, role: role,
      text: raw.text.slice(0, 1000).replace(/[\uD800-\uDBFF]$/, "") };
    if (raw.text.length > 1000 ||
        raw.text_truncated === true) {
      out.text_truncated = true;
    }
    if (raw.edited === true) out.edited = true;
    /* Only the random sending-device tag rides a quote
     * of an owner entry; claimed names never ride, junk
     * strips, Devon/deleted/unresolved name none. */
    if (role === "you" &&
        typeof raw.device === "string" &&
        /^[A-Za-z0-9_-]{8,64}$/.test(raw.device)) {
      out.device = raw.device;
    }
    return out;
  }
  function quoteLabel(quote, presenceRaw) {
    var q = cleanQuote(quote);
    if (!q) return "";
    if (q.unresolved) {
      return "Replying to a message that is no longer in the " +
        "synced transcript.";
    }
    if (q.deleted) {
      return "Replying to a message that was deleted.";
    }
    var who = q.role === "devon" ? "Devon" : "you";
    var deviceName = (q.device &&
        typeof deviceLabelFor === "function")
      ? deviceLabelFor(q.device, presenceRaw) : "";
    var text = q.text.length > 140
      ? q.text.slice(0, 140) + "…" : q.text;
    return "Replying to " + who +
      (deviceName
        ? " (sent on " + deviceName + ")" : "") +
      ": " + text + (q.edited ? " (edited)" : "") +
      (q.text_truncated ? " (first 1000 characters kept)" : "");
  }
  /* The pending reply quote must follow sync, not freeze at
   * tap time: editing the parent on another device changes
   * what sending will quote, so the bar and the saved draft
   * rebuild from the current entry; a deleted parent clears
   * the reply; an unresolved quote regains its words when
   * the entry arrives. A parent merely absent from this
   * browser's retained window changes nothing - it may
   * still resolve in the server's wider window. */
  function replyBarRefreshPlan(pending, entries) {
    var q = cleanQuote(pending);
    if (!q || !Array.isArray(entries)) {
      return { action: "none" };
    }
    var entry = null;
    entries.forEach(function (e) {
      if (e && e.id === q.id) entry = e;
    });
    if (!entry) return { action: "none" };
    if (entry.deleted === true) {
      return { action: "clear" };
    }
    var fresh = cleanQuote({
      id: entry.id, role: entry.role, text: entry.text,
      edited: entry.edited === true,
      text_truncated: entry.text_truncated === true,
      device: entry.sent_device });
    if (!fresh || JSON.stringify(fresh) ===
        JSON.stringify(q)) {
      return { action: "none" };
    }
    return { action: "update", quote: fresh };
  }
  function canReply(entry) {
    return !!(entry && typeof entry.id === "string" &&
      /^[A-Za-z0-9_-]{1,128}$/.test(entry.id) &&
      entry.undelivered !== true && entry.deleted !== true);
  }
  /* reply-quote:end */
/* draft:start — pure draft logic, node-tested by extraction.
 * A draft is composer text plus the pending reply quote and a
 * count of attachments that were picked (count only -- files
 * and recordings are never stored, so a restored draft says
 * they must be attached again). Anything else smuggled into
 * storage is dropped. A draft never sends itself. */
function cleanDraft(raw) {
  if (!raw || typeof raw !== "object") return null;
  var text = typeof raw.text === "string"
    ? raw.text.slice(0, 20000).replace(/[\uD800-\uDBFF]$/, "") : "";
  var quote = cleanQuote(raw.quote);
  var attach = typeof raw.attach === "number" &&
    isFinite(raw.attach)
    ? Math.max(0, Math.min(10, Math.floor(raw.attach))) : 0;
  if (!text && !quote && !attach) return null;
  var out = { text: text, attach: attach };
  if (quote) out.quote = quote;
  /* Draft ts is Date.now() milliseconds: the
   * seconds bound dropped every honest time, so
   * the legacy newest-draft seed compared two
   * missing times and always picked the console
   * key. Past the clock-skew allowance a future
   * time reads as unknown. */
  if (typeof raw.ts === "number" && isFinite(raw.ts) &&
      raw.ts > 0 && raw.ts < 4102444800000 &&
      raw.ts <= Date.now() + 300000)
    out.ts = Math.floor(raw.ts);
  if (raw.truncated === true ||
      (typeof raw.text === "string" &&
       raw.text.length > 20000)) out.truncated = true;
  return out;
}
function buildDraft(text, quote, attach, ts) {
  return cleanDraft({ text: text, quote: quote,
    attach: attach, ts: ts });
}
function parseDraft(raw) {
  if (typeof raw !== "string" || !raw) return null;
  try { return cleanDraft(JSON.parse(raw)); }
  catch (e) { return null; }
}
function draftNotice(draft) {
  var d = cleanDraft(draft);
  if (!d) return "";
  var parts = ["Draft restored from this browser - it has " +
    "not been sent."];
  if (d.quote) parts.push("Its reply quote came back too.");
  if (d.attach) parts.push(d.attach + " attachment(s) were " +
    "picked with it but files are not saved in drafts - " +
    "attach them again before sending.");
  if (d.truncated) parts.push("Only the first 20000 " +
    "characters were kept.");
  return parts.join(" ");
}
function draftSavedNote(draft) {
  var d = cleanDraft(draft);
  if (!d) return "";
  var note = "Draft saved in this browser.";
  if (d.attach) note += " Attachments are not saved - " +
    "re-attach after a reload.";
  if (d.truncated) note += " Only the first 20000 " +
    "characters are kept.";
  return note;
}
/* draft:end */
/* draftsync:start — pure draft sync
 * logic, node-tested by extraction. The
 * composer draft syncs through Devon
 * under a server revision: an edit only
 * lands on the revision it was based on,
 * so a stale device can never silently
 * overwrite a newer draft, and a synced
 * draft is only applied over a composer
 * that is empty or still showing the
 * previous synced draft untouched.
 * Divergent typing is kept here and
 * named, never clobbered. A draft never
 * sends itself, on any device. */
function cleanDraftRev(raw) {
  return typeof raw === "number" &&
    isFinite(raw) && raw >= 0 &&
    raw <= 9007199254740991 &&
    Math.floor(raw) === raw ? raw : null;
}
function cleanDraftDevice(raw) {
  /* Only the random per-browser tag rides
   * the draft, so another device can name
   * where it was written from the label
   * already synced with presence. Claimed
   * names never ride; junk strips. */
  return typeof raw === "string" &&
    /^[A-Za-z0-9_-]{8,64}$/.test(raw)
    ? raw : "";
}
function cleanDraftDeviceName(raw) {
  /* Same label grammar as presence: bounded,
   * never markup, address, URL, long digit
   * run or single long token. */
  if (typeof raw !== "string") return "";
  var label = raw.replace(/\s+/g, " ").trim();
  if (!label || label.length > 24 ||
      label.indexOf("://") !== -1 ||
      (label.length >= 20 &&
       label.indexOf(" ") === -1)) return "";
  var bad = "<>&@" + String.fromCharCode(92);
  for (var i = 0; i < bad.length; i++) {
    if (label.indexOf(bad.charAt(i)) !== -1)
      return "";
  }
  var digits = 0;
  for (var j = 0; j < label.length; j++) {
    var ch = label.charAt(j);
    digits = ch >= "0" && ch <= "9"
      ? digits + 1 : 0;
    if (digits >= 7) return "";
  }
  return label;
}
function cleanSyncedDraft(raw) {
  if (!raw || typeof raw !== "object")
    return null;
  var rev = cleanDraftRev(raw.rev);
  if (rev === null) return null;
  var device = cleanDraftDevice(raw.device);
  if (raw.draft === null ||
      raw.draft === undefined)
    return device
      ? { rev: rev, draft: null,
          device: device }
      : { rev: rev, draft: null };
  var draft = cleanDraft(raw.draft);
  if (!draft) return null;
  return device
    ? { rev: rev, draft: draft,
        device: device }
    : { rev: rev, draft: draft };
}
function draftEqual(a, b) {
  var da = a ? cleanDraft(a) : null;
  var db = b ? cleanDraft(b) : null;
  if (!da || !db) return da === db;
  if (da.text !== db.text ||
      da.attach !== db.attach ||
      !!da.truncated !== !!db.truncated)
    return false;
  var qa = da.quote || null;
  var qb = db.quote || null;
  if (!qa || !qb) return qa === qb;
  return qa.id === qb.id &&
    qa.role === qb.role &&
    qa.text === qb.text &&
    !!qa.edited === !!qb.edited &&
    !!qa.deleted === !!qb.deleted &&
    !!qa.unresolved === !!qb.unresolved;
}
function cleanDraftOps(raw) {
  /* Only the latest queued edit matters:
   * earlier keystrokes are superseded by
   * the composer state that followed. */
  if (!Array.isArray(raw)) return [];
  var out = [];
  raw.forEach(function (op) {
    if (!op || typeof op !== "object" ||
        !("draft" in op)) return;
    var baseRev = cleanDraftRev(op.base_rev);
    if (baseRev === null) return;
    var draft = op.draft === null
      ? null : cleanDraft(op.draft);
    if (op.draft !== null && !draft) return;
    var opOut = { draft: draft,
      base_rev: baseRev };
    var device = cleanDraftDevice(op.device);
    if (device) opOut.device = device;
    out = [opOut];
  });
  return out;
}
function draftOpsAfterFlush(current, sent,
                             newRev) {
  var ops = cleanDraftOps(current);
  if (!ops.length) return [];
  if (draftEqual(ops[0].draft, sent.draft) &&
      ops[0].base_rev === sent.base_rev)
    return [];
  /* Typed further while the flush was in
   * flight on this device: the newer edit
   * is based on the revision just landed. */
  var rev = cleanDraftRev(newRev);
  var rest = { draft: ops[0].draft,
    base_rev: rev === null
      ? ops[0].base_rev : rev };
  if (ops[0].device) rest.device = ops[0].device;
  return [rest];
}
function draftSeedPlan(synced, local, device) {
  var clean = cleanSyncedDraft(synced);
  var draft = local ? cleanDraft(local) : null;
  if (!clean || clean.rev !== 0 ||
      clean.draft || !draft) return [];
  var op = { draft: draft, base_rev: 0 };
  var tag = cleanDraftDevice(device);
  if (tag) op.device = tag;
  return [op];
}
function draftAdoptPlan(composer, base,
                        syncedDraft) {
  if (draftEqual(composer, syncedDraft))
    return "same";
  if (!composer ||
      (base !== undefined &&
       draftEqual(composer, base)))
    return "apply";
  return "conflict";
}
function draftSyncNotice(draft, deviceName) {
  var d = cleanDraft(draft);
  var name = cleanDraftDeviceName(deviceName);
  if (!d) return name
    ? "Draft cleared on " + name +
      " - nothing was sent."
    : "Draft cleared on your " +
      "other device - nothing was sent.";
  var parts = [name
    ? "Draft restored from " + name +
      " - it has not been sent."
    : "Draft restored from your " +
      "other device - it has not been sent."];
  if (d.quote) parts.push(
    "Its reply quote came back too.");
  if (d.attach) parts.push(d.attach +
    " attachment(s) were picked with it " +
    "but files are not saved in drafts - " +
    "attach them again before sending.");
  if (d.truncated) parts.push(
    "Only the first 20000 characters " +
    "were kept.");
  return parts.join(" ");
}
function draftConflictNote(deviceName) {
  var name = cleanDraftDeviceName(deviceName);
  return "A different draft is saved on " +
    (name || "your other device") +
    " - yours is kept " +
    "here and has not been sent. Keep " +
    "typing to make yours the synced " +
    "draft.";
}
/* draftsync:end */
/* timestamps:start — pure timestamp logic, node-tested by
 * extraction. Every entry shows the time it was recorded;
 * date dividers group the transcript by day. Times render in
 * the chat timezone the server reports (NM_OWNER_TZ /
 * NM_PULSE_TIMEZONE) when one is configured, else this
 * browser's own timezone — and the title says which. An entry
 * with no recorded time (pre-sync legacy history) is labelled
 * "Time not recorded"; a time is never invented for it.
 * Queued/undelivered stamps name the queue/attempt time, not
 * a send time; an edited entry keeps its original time and
 * says the edit time is not recorded. */
function cleanTimezone(raw) {
  if (typeof raw !== "string") return "";
  var zone = raw.trim();
  if (!zone || zone.length > 80) return "";
  var ok = "ABCDEFGHIJKLMNOPQRSTUVWXYZ" +
    "abcdefghijklmnopqrstuvwxyz0123456789_+-/";
  for (var i = 0; i < zone.length; i++) {
    if (ok.indexOf(zone[i]) < 0) return "";
  }
  try { new Intl.DateTimeFormat("en", { timeZone: zone }); }
  catch (e) { return ""; }
  return zone;
}
function stampTs(raw) {
  return (typeof raw === "number" && isFinite(raw) &&
    raw > 0 && raw < 4102444800) ? raw : 0;
}
function stampZone(tz) {
  var zone = cleanTimezone(tz);
  if (zone) return zone;
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone ||
      "local time";
  } catch (e) { return "local time"; }
}
function stampParts(ts, tz) {
  var t = stampTs(ts);
  if (!t) return null;
  var zone = cleanTimezone(tz);
  var opts = { year: "numeric", month: "2-digit",
    day: "2-digit", hour: "2-digit", minute: "2-digit",
    hourCycle: "h23" };
  if (zone) opts.timeZone = zone;
  var parts = {};
  try {
    new Intl.DateTimeFormat("en-GB", opts)
      .formatToParts(new Date(t * 1000))
      .forEach(function (p) { parts[p.type] = p.value; });
  } catch (e) { return null; }
  if (!parts.year || !parts.month || !parts.day ||
      !parts.hour || !parts.minute) return null;
  return { day: parts.year + "-" + parts.month + "-" +
      parts.day,
    time: (parts.hour === "24" ? "00" : parts.hour) + ":" +
      parts.minute,
    zone: stampZone(tz), serverZone: !!zone };
}
function stampDayLabel(day, today) {
  if (day === today) return "Today";
  var t = today ? new Date(today + "T00:00:00Z") : null;
  if (t && !isNaN(t.getTime())) {
    var y = new Date(t.getTime() - 86400000)
      .toISOString().slice(0, 10);
    if (day === y) return "Yesterday";
  }
  var d = new Date(day + "T00:00:00Z");
  if (isNaN(d.getTime())) return day;
  return new Intl.DateTimeFormat("en-GB",
    { weekday: "short", day: "numeric", month: "short",
      year: "numeric", timeZone: "UTC" }).format(d);
}
function stampDivider(prevDay, entry, tz, nowTs) {
  var p = stampParts(entry && entry.ts, tz);
  if (!p) {
    if (prevDay === "unknown") {
      return { day: "unknown", label: "" };
    }
    return { day: "unknown", label: prevDay
      ? "Time not recorded"
      : "Earlier \u2014 time not recorded" };
  }
  if (p.day === prevDay) return { day: p.day, label: "" };
  var today = stampParts(nowTs, tz);
  return { day: p.day,
    label: stampDayLabel(p.day, today ? today.day : "") };
}
function entryStamp(entry, tz, deviceName) {
  var e = entry || {};
  var sentName = (typeof deviceName === "string" &&
    deviceName.length >= 1 && deviceName.length <= 24 &&
    deviceName.indexOf("@") < 0 &&
    deviceName.indexOf("<") < 0 &&
    deviceName.indexOf(">") < 0 &&
    !e.queued && !e.undelivered && !e.sending &&
    !e.deleted)
    ? deviceName : "";
  var state = e.queued ? "Queued"
    : (e.undelivered ? "Undelivered"
      : (e.sending ? "Sending" : ""));
  var trunc = e.text_truncated === true &&
    !e.queued && !e.undelivered && !e.sending &&
    !e.deleted;
  var p = stampParts(e.ts, tz);
  if (!p) {
    return { text: (state ? state + " \u00b7 " : "") +
        "Time not recorded" +
        (trunc ? " \u00b7 first 20000 characters kept" : ""),
      title: "No time was recorded for this message, " +
        "so none is shown." +
        (trunc ? " Only the first 20000 characters are " +
          "kept in this transcript record." : "") };
  }
  var title = (state === "Queued" ? "Queued at "
      : state === "Undelivered" ? "Last tried at "
      : state === "Sending" ? "Sending since " : "Sent ") +
    p.day + " " + p.time + " (" + p.zone +
    (p.serverZone ? "" : " \u2014 this browser's timezone") +
    ").";
  if (e.edited && !e.deleted) {
    title += " Edited since; the edit time is not recorded.";
  }
  if (e.deleted) {
    title += " Deleted since; the deletion time is not " +
      "recorded.";
  }
  if (sentName) title += " Sent on " + sentName + ".";
  if (trunc) {
    title += " Only the first 20000 characters are kept " +
      "in this transcript record.";
  }
  return { text: (state ? state + " \u00b7 " : "") + p.time +
      (sentName ? " \u00b7 sent on " + sentName : "") +
      (trunc ? " \u00b7 first 20000 characters kept" : ""),
    title: title };
}
function timezoneNote(tz) {
  var zone = cleanTimezone(tz);
  return zone ? "Times in " + zone
    : "Times in this browser's timezone (" + stampZone(tz) +
      ")";
}
/* timestamps:end */
/* slash:start — pure slash-command autocomplete logic,
 * node-tested by extraction. Typing / at the start of the
 * composer offers Devon's real commands (server-provided from
 * the command registry, bounded, with descriptions); arrows
 * move, Tab/Enter/click complete into the composer and never
 * send, Esc dismisses. Once a space follows the command word
 * the suggestions close — arguments are typed freely, and an
 * unknown slash still sends exactly as typed. */
function slashNameOk(name) {
  if (typeof name !== "string" || !name.length ||
      name.length > 40) return false;
  var ok = "abcdefghijklmnopqrstuvwxyz" +
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-";
  for (var i = 0; i < name.length; i++) {
    if (ok.indexOf(name[i]) < 0) return false;
  }
  return true;
}
function slashQuery(text, caret) {
  if (typeof text !== "string") return null;
  var at = (typeof caret === "number" && isFinite(caret))
    ? Math.max(0, Math.min(text.length, Math.floor(caret)))
    : text.length;
  var start = 0;
  while (start < at && (text[start] === " " ||
      text[start] === "\t" || text[start] === "\n")) start++;
  if (text[start] !== "/" || at <= start) return null;
  var end = at;
  while (end < text.length &&
      slashNameOk(text.slice(start + 1, end + 1))) end++;
  var query = text.slice(start + 1, end);
  if (query && !slashNameOk(query)) return null;
  return { query: query.toLowerCase(), start: start, end: end };
}
function cleanSlashCommands(raw) {
  var out = [], seen = Object.create(null);
  if (!Array.isArray(raw)) return out;
  for (var i = 0; i < raw.length && out.length < 25; i++) {
    var item = raw[i];
    if (!item || typeof item !== "object") continue;
    var name = typeof item.name === "string"
      ? item.name.toLowerCase() : "";
    if (!slashNameOk(name) || seen[name]) continue;
    seen[name] = true;
    out.push({
      name: name,
      description: typeof item.description === "string"
        ? item.description.slice(0, 160) : "",
      usage: typeof item.usage === "string"
        ? item.usage.slice(0, 140) : "",
      needs_args: item.needs_args === true
    });
  }
  return out;
}
function slashComplete(text, info, name) {
  if (typeof text !== "string" || !info ||
      !slashNameOk(name)) return null;
  var suffix = text.slice(info.end);
  var sep = (!suffix || (suffix[0] !== " " &&
    suffix[0] !== "\t" && suffix[0] !== "\n")) ? " " : "";
  var head = text.slice(0, info.start) + "/" + name + sep;
  return { text: head + suffix, caret: head.length };
}
function slashMove(index, count, delta) {
  if (!(count > 0)) return -1;
  if (index < 0) return delta < 0 ? count - 1 : 0;
  return ((index + delta) % count + count) % count;
}
function slashKeyAction(key, open, count) {
  if (!open) return "";
  if (key === "Escape") return "dismiss";
  if (!(count > 0)) return "";
  if (key === "ArrowDown") return "next";
  if (key === "ArrowUp") return "prev";
  if (key === "Tab" || key === "Enter") return "complete";
  return "";
}
/* Programmatic composer writes (dictation, emoji, synced
 * draft, restored words, send/schedule clears) fire no
 * input event, so live suggestions must refresh from the
 * current text/caret or they complete with stale indices
 * and mangle the new words. Closed suggestions stay
 * closed: a write never pops them unprompted. A pick
 * re-checks the current text/caret against the info the
 * suggestions were fetched for. */
function slashInfoSame(a, b) {
  return !!a && !!b &&
    a.query === b.query && a.start === b.start &&
    a.end === b.end;
}
function slashWritePlan(open, pending) {
  return { update: open === true || pending === true };
}
function slashPickPlan(text, caret, info, name) {
  return { complete: slashNameOk(name) &&
    slashInfoSame(info, slashQuery(text, caret)) };
}
/* slash:end */

/* emoji:start — pure emoji-picker logic, node-tested by
 * extraction. Identical in both UIs. The curated catalog
 * ships in-page: no external assets and no fetch. Only
 * catalog emoji can be inserted or remembered as recent;
 * search matches names and keywords. */
var EMOJI_CATALOG = [
["😀", "grinning face", "smile happy grin"],
["😁", "beaming face", "smile grin happy teeth"],
["😂", "face with tears of joy", "laugh lol funny cry"],
["🤣", "rolling on the floor laughing", "laugh lol rofl funny"],
["😊", "smiling face with smiling eyes", "smile blush happy"],
["😍", "smiling face with heart-eyes", "love adore hearts"],
["😘", "face blowing a kiss", "kiss love"],
["😎", "smiling face with sunglasses", "cool shades"],
["🤩", "star-struck", "wow amazed star"],
["🥳", "partying face", "party celebrate birthday"],
["😏", "smirking face", "smirk sly"],
["😌", "relieved face", "calm content"],
["😴", "sleepy face", "sleep tired zzz"],
["🤔", "thinking face", "think hmm question"],
["🤨", "face with raised eyebrow", "skeptical doubt"],
["😐", "neutral face", "meh blank"],
["😑", "expressionless face", "blank meh"],
["🙄", "face with rolling eyes", "eyeroll whatever"],
["😬", "grimacing face", "awkward cringe teeth"],
["🤐", "zipper-mouth face", "secret quiet zip"],
["🤫", "shushing face", "quiet shh secret"],
["🫡", "saluting face", "salute respect yes sir"],
["🤯", "exploding head", "mind blown shock wow"],
["🥺", "pleading face", "please puppy eyes beg"],
["😢", "crying face", "cry sad tear"],
["😭", "loudly crying face", "cry sob sad tears"],
["😱", "face screaming in fear", "scream shock scared"],
["😤", "face with steam from nose", "angry huff determined"],
["😡", "enraged face", "angry mad rage"],
["🤬", "face with symbols on mouth", "swearing angry curse"],
["😈", "smiling face with horns", "devil evil mischief"],
["💀", "skull", "dead death skeleton"],
["💩", "pile of poo", "poop shit crap"],
["🤡", "clown face", "clown joke"],
["👻", "ghost", "boo halloween spirit"],
["👽", "alien", "ufo space extraterrestrial"],
["🤖", "robot", "bot machine ai"],
["🎃", "jack-o-lantern", "pumpkin halloween"],
["😺", "grinning cat", "cat smile"],
["🙈", "see-no-evil monkey", "monkey hide embarrassed"],
["🙉", "hear-no-evil monkey", "monkey ears"],
["🙊", "speak-no-evil monkey", "monkey mouth"],
["👍", "thumbs up", "like approve yes good"],
["👎", "thumbs down", "dislike no bad"],
["👏", "clapping hands", "clap applause bravo"],
["🙌", "raising hands", "celebrate praise hooray"],
["🙏", "folded hands", "please thanks pray hope"],
["🤝", "handshake", "deal agree partnership"],
["💪", "flexed biceps", "strong muscle power gym"],
["👌", "ok hand", "okay perfect fine"],
["✌️", "victory hand", "peace victory two"],
["🤞", "crossed fingers", "luck hope wish"],
["🤙", "call me hand", "call shaka hang loose"],
["👀", "eyes", "look watching see"],
["🧠", "brain", "mind think smart"],
["❤️", "red heart", "love heart"],
["🧡", "orange heart", "love heart"],
["💛", "yellow heart", "love heart"],
["💚", "green heart", "love heart"],
["💙", "blue heart", "love heart"],
["💜", "purple heart", "love heart"],
["🖤", "black heart", "love heart dark"],
["💔", "broken heart", "heartbreak sad love"],
["💯", "hundred points", "100 perfect score keep it real"],
["💥", "collision", "boom explosion bang"],
["💫", "dizzy", "star swirl sparkle"],
["💦", "sweat droplets", "water splash drops"],
["🔥", "fire", "hot flame lit"],
["✨", "sparkles", "shine magic stars"],
["⭐", "star", "favorite rating"],
["🌟", "glowing star", "shine bright"],
["⚡", "high voltage", "lightning zap electric fast"],
["☀️", "sun", "sunny weather day"],
["🌙", "crescent moon", "night sleep"],
["🌈", "rainbow", "colors pride weather"],
["❄️", "snowflake", "snow cold winter"],
["🌊", "water wave", "ocean sea surf"],
["🍎", "red apple", "fruit food"],
["🍌", "banana", "fruit food"],
["🍇", "grapes", "fruit food wine"],
["🍓", "strawberry", "fruit berry food"],
["🍕", "pizza", "food slice cheese"],
["🍔", "hamburger", "burger food"],
["🌮", "taco", "food mexican"],
["🍣", "sushi", "food japanese fish"],
["🍰", "shortcake", "cake dessert birthday sweet"],
["☕", "hot beverage", "coffee tea drink"],
["🍺", "beer mug", "beer drink alcohol cheers"],
["🥂", "clinking glasses", "cheers celebrate champagne toast"],
["⚽", "soccer ball", "football sport"],
["🏀", "basketball", "sport ball hoop"],
["🎮", "video game", "game controller gaming"],
["🎲", "game die", "dice random game"],
["🎯", "bullseye", "target goal dart"],
["🏆", "trophy", "win champion award"],
["🥇", "first place medal", "gold win champion"],
["🎉", "party popper", "celebrate party congrats tada"],
["🎊", "confetti ball", "party celebrate"],
["🎁", "wrapped gift", "present birthday gift"],
["🎂", "birthday cake", "birthday celebrate cake"],
["🎵", "musical note", "music song note"],
["🎧", "headphone", "music listen audio"],
["🎤", "microphone", "sing mic voice karaoke"],
["📸", "camera with flash", "photo picture snapshot"],
["📱", "mobile phone", "phone smartphone cell"],
["💻", "laptop", "computer work code"],
["⌨️", "keyboard", "type computer keys"],
["🖥️", "desktop computer", "monitor pc screen"],
["🔧", "wrench", "tool fix repair"],
["🔨", "hammer", "tool build fix"],
["⚙️", "gear", "settings config cog"],
["🔒", "locked", "lock secure private"],
["🔓", "unlocked", "unlock open"],
["🔑", "key", "password access unlock"],
["💡", "light bulb", "idea bright light"],
["📌", "pushpin", "pin note mark"],
["📎", "paperclip", "attach clip"],
["✂️", "scissors", "cut trim"],
["📚", "books", "read study library"],
["✏️", "pencil", "write edit draw"],
["📝", "memo", "note write document"],
["💰", "money bag", "money cash rich dollars"],
["💸", "money with wings", "money spend flying cash"],
["📈", "chart increasing", "growth stocks up graph"],
["📉", "chart decreasing", "loss stocks down graph"],
["🚀", "rocket", "launch space ship fast"],
["✈️", "airplane", "flight travel plane fly"],
["🚗", "automobile", "car drive vehicle"],
["🏠", "house", "home building"],
["🌍", "globe showing europe-africa", "earth world planet"],
["🐶", "dog face", "dog puppy pet"],
["🐱", "cat face", "cat kitten pet"],
["🦁", "lion", "animal king"],
["🐸", "frog", "animal toad"],
["🦋", "butterfly", "insect pretty"],
["🌸", "cherry blossom", "flower spring pink"],
["🌹", "rose", "flower love red"],
["🌻", "sunflower", "flower yellow"],
["🍀", "four leaf clover", "luck lucky clover"],
["✅", "check mark button", "done yes correct tick"],
["❌", "cross mark", "no wrong delete x"],
["⚠️", "warning", "alert caution danger"],
["❓", "red question mark", "question help unknown"],
["❗", "red exclamation mark", "important alert wow"],
["💤", "zzz", "sleep tired snore"],
["👋", "waving hand", "hello hi bye wave"],
["🫶", "heart hands", "love heart hands"],
["🤷", "person shrugging", "shrug dunno whatever"],
["🤦", "person facepalming", "facepalm doh embarrassed"],
["🏃", "person running", "run exercise fast"],
["🧘", "person in lotus position", "yoga meditate calm"],
["👑", "crown", "king queen royal"],
["💎", "gem stone", "diamond jewel rich"],
["🛡️", "shield", "protect security defense"],
["⚔️", "crossed swords", "battle fight war"],
["🎭", "performing arts", "theatre drama masks acting"],
["🃏", "joker", "card wild game"]
];
function emojiKnown(e) {
  if (typeof e !== "string" || !e) return false;
  for (var i = 0; i < EMOJI_CATALOG.length; i++)
    if (EMOJI_CATALOG[i][0] === e) return true;
  return false;
}
function emojiName(e) {
  for (var i = 0; i < EMOJI_CATALOG.length; i++)
    if (EMOJI_CATALOG[i][0] === e) return EMOJI_CATALOG[i][1];
  return "";
}
function cleanEmojiRecents(raw) {
  var out = [];
  if (!Array.isArray(raw)) return out;
  for (var i = 0; i < raw.length && out.length < 16; i++) {
    var e = raw[i];
    if (emojiKnown(e) && out.indexOf(e) < 0) out.push(e);
  }
  return out;
}
function emojiNextRecents(recents, e) {
  var clean = cleanEmojiRecents(recents);
  if (!emojiKnown(e)) return clean;
  var out = [e];
  for (var i = 0; i < clean.length && out.length < 16; i++)
    if (clean[i] !== e) out.push(clean[i]);
  return out;
}
function cleanEmojiOps(raw) {
  /* Pending picks queued while Devon is
   * unreachable; only catalog emoji survive,
   * a repeat pick keeps only its last place. */
  var out = [];
  if (!Array.isArray(raw)) return out;
  raw.forEach(function (op) {
    if (!op || typeof op !== "object" ||
        !emojiKnown(op.emoji)) return;
    out = out.filter(function (kept) {
      return kept.emoji !== op.emoji;
    });
    out.push({emoji: op.emoji});
  });
  return out.slice(-32);
}
function applyEmojiOps(list, ops) {
  var out = cleanEmojiRecents(list);
  cleanEmojiOps(ops).forEach(function (op) {
    out = emojiNextRecents(out, op.emoji);
  });
  return out;
}
function emojiSeedPlan(synced, local) {
  /* First sync: seed an empty synced list
   * from this browser's picks, oldest first
   * so the latest pick ends first. A synced
   * list with picks is adopted as-is — a
   * stale browser never evicts another
   * device's recent emoji. */
  if (cleanEmojiRecents(synced).length) return [];
  return cleanEmojiRecents(local).slice().reverse()
    .map(function (e) { return {emoji: e}; });
}
function emojiRecentsNoteText() {
  return "Recent emoji synced through Devon " +
    "— the same list on every device. Picks " +
    "made while Devon is unreachable stay in " +
    "this browser and sync when it answers.";
}
function emojiSearch(query, limit) {
  var cap = typeof limit === "number" && isFinite(limit)
    ? Math.max(1, Math.min(192, Math.floor(limit))) : 96;
  var q = typeof query === "string"
    ? query.toLowerCase().trim() : "";
  var terms = q ? q.split(" ").filter(function (t) {
    return t.length > 0; }) : [];
  var prefix = [], rest = [];
  for (var i = 0; i < EMOJI_CATALOG.length; i++) {
    var entry = EMOJI_CATALOG[i];
    var hay = entry[1] + " " + entry[2];
    var ok = true;
    for (var j = 0; j < terms.length; j++)
      if (hay.indexOf(terms[j]) < 0) { ok = false; break; }
    if (!ok) continue;
    var item = { e: entry[0], name: entry[1] };
    if (terms.length && entry[1].indexOf(terms[0]) === 0)
      prefix.push(item);
    else rest.push(item);
  }
  return prefix.concat(rest).slice(0, cap);
}
function emojiInsert(text, start, end, e) {
  if (typeof text !== "string" || !emojiKnown(e)) return null;
  function clamp(v) {
    if (typeof v !== "number" || !isFinite(v))
      return text.length;
    return Math.max(0, Math.min(text.length, Math.floor(v)));
  }
  var a = clamp(start), b = clamp(end);
  if (b < a) { var t = a; a = b; b = t; }
  return { text: text.slice(0, a) + e + text.slice(b),
    caret: a + e.length };
}
function emojiMove(index, count, delta) {
  if (!count || count < 1) return -1;
  if (typeof index !== "number" || index < 0)
    return delta < 0 ? count - 1 : 0;
  return ((index + delta) % count + count) % count;
}
/* emoji:end */
/* edit-delete:start — pure edit/delete logic, node-tested by
 * extraction. Only your own synced entries can be edited or
 * deleted; Devon's entries, undelivered local notes and
 * tombstones get no affordance. The server re-checks ownership
 * — these gates only decide what the UI offers. Updates replace
 * an entry by id in place (same seq/order), so a tombstone or
 * edited text arriving past a device's cursor still honours. */
function canEditEntry(entry) {
  return !!(entry && (entry.role === "you" ||
    entry.role === "user") &&
    typeof entry.id === "string" &&
    /^[A-Za-z0-9_-]{1,128}$/.test(entry.id) &&
    entry.undelivered !== true && entry.deleted !== true);
}
function canDeleteEntry(entry) { return canEditEntry(entry); }
function deletedEntryText() {
  return "This message was deleted.";
}
function applyTranscriptUpdate(entries, update) {
  if (!Array.isArray(entries) || !update ||
      typeof update.id !== "string") return entries;
  var found = false;
  var out = entries.map(function (e) {
    if (e && e.id === update.id) { found = true; return update; }
    return e;
  });
  if (!found) out.push(update);
  out.sort(function (a, b) {
    return ((a && a.seq) || 1e15) - ((b && b.seq) || 1e15);
  });
  return out;
}
/* edit-delete:end */
/* message-copy:start — pure copy logic, node-tested by
 * extraction, identical in both UIs. Copy carries the entry's
 * raw words only: never the quote block, stamp, edited/queued/
 * undelivered labels, attachment descriptors (id/mime/path),
 * or any credential. Deleted and attachment-only entries have
 * nothing to copy and say so in words instead of copying the
 * tombstone or a synthetic "[image: name]" label. */
function copyAttachments(entry) {
  var out = [], seen = Object.create(null);
  /* Clean and dedupe before cap: junk or
   * duplicate rows must never fill the ten and
   * evict the honest attachment; a junk list
   * never suppresses honest media. */
  function collect(raw) {
  raw.forEach(function (m) {
    if (out.length >= 10) return;
    if (!m || typeof m !== "object") return;
    if (typeof m.id === "string" &&
        /^[A-Za-z0-9_-]{1,128}$/.test(m.id)) {
      if (seen[m.id]) return;
      seen[m.id] = true;
    }
    var kind = ["image", "audio", "video", "document"]
      .indexOf(m.kind) >= 0 ? m.kind : "document";
    var cap = String(m.caption || "");
    var item = { kind: kind,
      name: String(m.name || "file").slice(0, 200),
      caption: cap.slice(0, 2000).replace(/[\uD800-\uDBFF]$/, "") };
    if (cap.length > 2000 ||
        (cap.length === 2000 &&
         m.caption_truncated === true)) {
      item.caption_truncated = true;
    }
    out.push(item);
  });
  }
  if (entry && Array.isArray(entry.attachments)) {
    collect(entry.attachments);
  }
  if (!out.length && entry && entry.media) {
    collect([entry.media]);
  }
  /* An edited owner entry's first caption mirrors its
   * edited words; a stale descriptor caption must not
   * resurrect edited-out words as copyable text. */
  var role = entry && entry.role === "user"
    ? "you" : entry && entry.role;
  if (entry && entry.edited === true && role === "you" &&
      out.length) {
    var text = typeof entry.text === "string"
      ? entry.text : "";
    var label = "[" + out[0].kind + ": " +
      out[0].name + "]";
    if (text === label) text = "";
    else if (text.length > label.length &&
        text.slice(text.length - label.length - 1) ===
          " " + label) {
      text = text.slice(0, text.length - label.length - 1);
    }
    out[0].caption = text.slice(0, 2000).replace(/[\uD800-\uDBFF]$/, "");
    if (text.length > 2000) {
      out[0].caption_truncated = true;
    } else {
      delete out[0].caption_truncated;
    }
  }
  return out;
}
function copySyntheticOnly(text) {
  var rest = String(text || "").trim();
  if (!rest || rest.charAt(0) !== "[") return false;
  while (rest) {
    if (rest.charAt(rest.length - 1) !== "]") return false;
    var open = rest.lastIndexOf("[");
    if (open < 0) return false;
    var inner = rest.slice(open + 1, rest.length - 1);
    var colon = inner.indexOf(": ");
    if (colon < 0) return false;
    var kind = inner.slice(0, colon);
    if (["image", "audio", "video", "document"]
        .indexOf(kind) < 0) return false;
    rest = rest.slice(0, open).trim();
  }
  return true;
}
function copyEntryText(entry) {
  if (!entry || typeof entry !== "object") {
    return { ok: false, text: "",
      note: "Nothing to copy — this entry has no text." };
  }
  if (entry.deleted === true) {
    return { ok: false, text: "",
      note: "This message was deleted — " +
        "there is no text to copy." };
  }
  var atts = copyAttachments(entry);
  var text = typeof entry.text === "string"
    ? entry.text.slice(0, 20000) : "";
  /* Local media entries may carry a synthetic
   * "caption [kind: name]" label as their text; the label is a
   * descriptor, not words, so strip it and keep the caption. */
  atts.forEach(function (a) {
    var label = "[" + a.kind + ": " + a.name + "]";
    if (text === label) text = "";
    else if (text.length > label.length &&
        text.slice(text.length - label.length - 1) ===
          " " + label) {
      text = text.slice(0, text.length - label.length - 1);
    }
  });
  if (text.trim() && !copySyntheticOnly(text)) {
    return { ok: true, text: text, note: "" };
  }
  var captions = [];
  atts.forEach(function (a) {
    if (a.caption.trim() &&
        captions.indexOf(a.caption) < 0) {
      captions.push(a.caption);
    }
  });
  if (captions.length) {
    return { ok: true,
      text: captions.join(String.fromCharCode(10)), note: "" };
  }
  if (atts.length || copySyntheticOnly(text)) {
    return { ok: false, text: "",
      note: "This message is attachment-only — " +
        "there is no text to copy." };
  }
  return { ok: false, text: "",
    note: "This message has no text to copy." };
}
function messageCopyFeedbackText(ok) {
  return ok ? "Copied"
    : "Copy failed — select the message text " +
      "and copy it manually";
}
/* message-copy:end */
/* messageshare:start — pure share logic, node-tested by
 * extraction, identical in both UIs. Sharing carries the
 * entry's raw words only, exactly what Copy carries (via
 * copyEntryText in the wiring): never the quote, stamp,
 * labels, attachment descriptors, a link, or any
 * credential. No Web Share API means no button, never a
 * dead one; a cancelled share sheet is silent, a refused
 * one names Copy as the road that still works. */
function shareSupported(nav) {
  return !!(nav && typeof nav.share === "function");
}
function shareTextPlan(text, nav) {
  if (!shareSupported(nav)) return null;
  var words = typeof text === "string" ? text : "";
  if (!words.trim()) return null;
  var plan = { text: words.slice(0, 20000) };
  if (typeof nav.canShare === "function") {
    try {
      if (!nav.canShare(plan)) return null;
    } catch (e) { return null; }
  }
  return plan;
}
function shareOutcomeName(err) {
  return err && err.name === "AbortError"
    ? "cancelled" : "failed";
}
function shareMessageText(nav, text) {
  var plan = shareTextPlan(text, nav);
  if (!plan) return Promise.resolve("unavailable");
  var attempt;
  try { attempt = nav.share(plan); }
  catch (e) {
    return Promise.resolve(shareOutcomeName(e));
  }
  return Promise.resolve(attempt).then(
    function () { return "shared"; },
    function (err) { return shareOutcomeName(err); });
}
/* messageshare:end */
/* sharein:start — pure share-in logic, node-tested by
 * extraction, identical in both UIs. The installed app
 * is a share target: another app's share sheet sends
 * title/text/url as GET params, and they land in the
 * composer for review — never auto-sent, never
 * replacing a restored draft. Only those three params
 * are read; a token or any other param is never
 * carried into the composer. The share params strip
 * off the URL so a reload cannot apply them twice or
 * leave shared words in the address bar. */
function shareInSep() {
  return String.fromCharCode(10, 10);
}
function shareInDecode(raw) {
  try {
    return decodeURIComponent(
      String(raw).replace(/\+/g, " "));
  } catch (e) { return String(raw); }
}
function shareInPlan(search) {
  if (typeof search !== "string" || !search) return null;
  var query = search.charAt(0) === "?"
    ? search.slice(1) : search;
  if (!query) return null;
  var found = {}, kept = [], seen = false;
  query.split("&").forEach(function (pair) {
    if (!pair) return;
    var eq = pair.indexOf("=");
    var key = shareInDecode(
      eq < 0 ? pair : pair.slice(0, eq));
    if (key === "title" || key === "text" ||
        key === "url") {
      seen = true;
      if (!(key in found))
        found[key] = shareInDecode(
          eq < 0 ? "" : pair.slice(eq + 1)).trim();
    } else {
      kept.push(pair);
    }
  });
  if (!seen) return null;
  var parts = [];
  ["title", "text", "url"].forEach(function (key) {
    var part = found[key] || "";
    if (!part) return;
    var joined = parts.join(shareInSep());
    if (joined && joined.indexOf(part) >= 0) return;
    if (key === "title" && found.text &&
        found.text.indexOf(part) >= 0) return;
    if (key === "title" && found.url &&
        found.url.indexOf(part) >= 0) return;
    parts.push(part);
  });
  return {
    text: parts.join(shareInSep()).slice(0, 20000),
    clean: kept.length ? "?" + kept.join("&") : ""
  };
}
function shareInMerge(existing, shared) {
  var have = typeof existing === "string" ? existing : "";
  var add = typeof shared === "string" ? shared : "";
  if (!add) return have;
  if (!have.trim()) return add.slice(0, 20000);
  if (have.indexOf(add) >= 0) return have;
  return (have + shareInSep() + add).slice(0, 20000);
}
/* sharein:end */
/* wakelock:start — pure wake-lock logic, node-tested
 * by extraction, identical in both UIs. A voice take
 * runs up to 5:00 and dictation listens until stopped,
 * longer than many phone screen timeouts: without a
 * screen wake lock the phone sleeps mid-capture and
 * the microphone work is lost. The lock is wanted
 * only while recording or dictating, only where the
 * browser supports it, and only while the page is
 * visible (the browser drops it on hide, so wiring
 * re-acquires on return). Junk never wants it. */
function wakeLockPlan(state) {
  state = state || {};
  var recording = state.recording === true;
  var dictating = state.dictating === true;
  if (!recording && !dictating)
    return { want: false, reason: "idle" };
  if (state.supported !== true)
    return { want: false, reason: "unsupported" };
  if (state.visible === false)
    return { want: false, reason: "hidden" };
  return { want: true,
    reason: recording ? "recording" : "dictating" };
}
function wakeLockAction(plan, held) {
  if (!plan || plan.want !== true)
    return held === true ? "release" : "none";
  return held === true ? "none" : "acquire";
}
/* wakelock:end */
/* installprompt:start — pure install-prompt logic,
 * node-tested by extraction, identical in both UIs.
 * Audit99 made Devon installable, but nothing captured
 * beforeinstallprompt, so installing meant hunting the
 * browser menu and the browser's offer was discarded.
 * The Install button shows only when the browser has
 * really offered installation, never inside the
 * already-installed app, never after install, and
 * never twice while a prompt is open. Junk never
 * shows it; browsers that never offer (iOS Safari)
 * show no dead button. */
function installPromptPlan(state) {
  state = state || {};
  if (state.standalone === true)
    return { show: false, reason: "standalone" };
  if (state.installed === true)
    return { show: false, reason: "installed" };
  if (state.prompting === true)
    return { show: false, reason: "prompting" };
  if (state.offered !== true)
    return { show: false, reason: "not-offered" };
  return { show: true, reason: "offered" };
}
function installOutcomePlan(outcome) {
  if (outcome === "accepted")
    return "Devon installed — find her on your " +
      "home screen or app list.";
  if (outcome === "dismissed")
    return "Devon not installed. The browser may " +
      "offer again later.";
  return "";
}
/* installprompt:end */
/* read-aloud:start — pure read-aloud logic, node-tested by
 * extraction, identical in both UIs. Only Devon's own words
 * are spoken: the raw entry text via copyEntryText (never the
 * quote, stamp, labels, attachment descriptors, or any
 * credential), with markdown stripped for the ear. Fenced
 * code is announced and skipped, never read out; deleted and
 * attachment-only entries have nothing to listen to and say
 * so in words. Long replies are chunked at sentence bounds
 * so one entry speaks as one chain, not one huge utterance
 * browsers truncate. */
function readAloudSpeechText(raw) {
  var text = String(raw || "").slice(0, 20000);
  text = text.replace(/```[\s\S]*?(```|$)/g,
    " Code block skipped. ");
  text = text.replace(/!\[([^\]]*)\]\([^)]*\)/g,
    function (m, alt) {
      return alt.trim() ? " Image: " + alt.trim() + ". "
        : " Image skipped. ";
    });
  text = text.replace(/\[([^\]]+)\]\([^)]*\)/g, "$1");
  text = text.replace(/https?:\/\/[^\s)]+/g, "link");
  text = text.replace(/`([^`]+)`/g, "$1");
  text = text.replace(/<[^>]+>/g, " ");
  text = text.replace(/&amp;/g, " and ")
    .replace(/&lt;/g, " less than ")
    .replace(/&gt;/g, " greater than ")
    .replace(/&quot;/g, '"').replace(/&#39;/g, "'");
  var lines = text.split(String.fromCharCode(10)).map(
    function (line) {
      var s = line.trim();
      if (/^(-\s*){3,}$|^(\*\s*){3,}$|^(_\s*){3,}$/.test(s)) return "";
      if (s.indexOf("|") >= 0 &&
          /^\|?[\s:|-]+$/.test(s) &&
          s.indexOf("-") >= 0) return "";
      s = s.replace(/^#{1,6}\s+/, "");
      s = s.replace(/^>\s?/, "");
      s = s.replace(/^[-*+]\s+\[[ xX]\]\s+/, "");
      s = s.replace(/^[-*+]\s+/, "");
      s = s.replace(/^\d+[.)]\s+/, "");
      s = s.replace(/\|/g, ", ");
      return s;
    });
  text = lines.join(". ");
  text = text.replace(/\*\*([^*]+)\*\*/g, "$1")
    .replace(/__([^_]+)__/g, "$1")
    .replace(/~~([^~]+)~~/g, "$1")
    .replace(/\*([^*]+)\*/g, "$1");
  text = text.replace(/\s+/g, " ")
    .replace(/\s+([,.!?;:])/g, "$1")
    .replace(/([,.!?;:])+/g, "$1")
    .replace(/,\s*,/g, ",")
    .trim();
  return text;
}
function readAloudChunks(text, maxLen) {
  var max = typeof maxLen === "number" && maxLen >= 40
    ? Math.floor(maxLen) : 240;
  var clean = String(text || "").replace(/\s+/g, " ").trim();
  if (!clean) return [];
  var sentences = clean.match(
    /[^.!?]+[.!?]+["')\]]*\s*|[^.!?]+$/g) || [clean];
  var chunks = [];
  var cur = "";
  function pushCur() {
    if (cur.trim()) chunks.push(cur.trim());
    cur = "";
  }
  sentences.forEach(function (sentence) {
    var s = sentence.trim();
    while (s.length > max) {
      var cut = s.lastIndexOf(" ", max);
      if (cut < 40) cut = max;
      if (cur) pushCur();
      chunks.push(s.slice(0, cut).trim());
      s = s.slice(cut).trim();
    }
    if (!s) return;
    if (cur && (cur.length + 1 + s.length) > max) pushCur();
    cur = cur ? cur + " " + s : s;
  });
  pushCur();
  return chunks;
}
function readAloudPlan(entry) {
  if (!entry || typeof entry !== "object" ||
      entry.role !== "devon") {
    return { ok: false, text: "", chunks: [],
      note: "Read aloud is only for Devon's messages." };
  }
  if (entry.deleted === true) {
    return { ok: false, text: "", chunks: [],
      note: "This message was deleted — " +
        "there is nothing to listen to." };
  }
  var copy = copyEntryText(entry);
  if (!copy.ok) {
    return { ok: false, text: "", chunks: [],
      note: copy.note.replace("to copy", "to listen to")
        .replace("no text", "no text") };
  }
  var speech = readAloudSpeechText(copy.text);
  if (!speech) {
    return { ok: false, text: "", chunks: [],
      note: "This message has no text to listen to." };
  }
  return { ok: true, text: speech,
    chunks: readAloudChunks(speech), note: "" };
}
function readAloudSupported(win) {
  return !!(win && win.speechSynthesis &&
    typeof win.speechSynthesis.speak === "function" &&
    typeof win.speechSynthesis.cancel === "function" &&
    typeof win.SpeechSynthesisUtterance === "function");
}
function readAloudButtonLabel(speaking, supported) {
  if (!supported) return "Listen unavailable";
  return speaking ? "Stop" : "Listen";
}
/* read-aloud:end */
/* dictation:start — pure dictation logic, node-tested by
 * extraction, identical in both UIs. SpeechRecognition
 * results are composed into the composer at the caret anchor
 * captured when dictation started: interim words show live
 * and final words replace them in place, so nothing is ever
 * duplicated or auto-sent. Unsupported browsers and denied
 * microphone permission are said in words. Words appended
 * to the box after dictation started (a clear restoring an
 * unsaved edit, a cancelled pending message put back) are
 * rebased under the anchor so the next spoken result keeps
 * them; a box changed some other way stops dictation by
 * name instead of being overwritten. Junk never stops. */
function dictationCtor(win) {
  if (!win) return null;
  var ctor = win.SpeechRecognition ||
    win.webkitSpeechRecognition || null;
  return typeof ctor === "function" ? ctor : null;
}
function dictationSupported(win) {
  return dictationCtor(win) !== null;
}
function dictationLabel(listening, supported) {
  if (!supported) return "Dictate unavailable";
  return listening ? "Stop dictating" : "Dictate";
}
function dictationClean(text) {
  return String(text || "").replace(/\s+/g, " ").trim()
    .slice(0, 20000);
}
function dictationResultText(results) {
  var finalText = "", interimText = "";
  if (!results || typeof results.length !== "number") {
    return { finalText: "", interimText: "" };
  }
  for (var i = 0; i < results.length; i++) {
    var result = results[i];
    var alt = result && result[0];
    var words = dictationClean(alt && alt.transcript);
    if (!words) continue;
    if (result.isFinal) {
      finalText = finalText ? finalText + " " + words : words;
    } else {
      interimText = interimText ?
        interimText + " " + words : words;
    }
  }
  return { finalText: dictationClean(finalText),
    interimText: dictationClean(interimText) };
}
function dictationCompose(base, start, end, finalText,
    interimText) {
  var text = String(base || "");
  var from = typeof start === "number" &&
    isFinite(start) ? Math.floor(start) : text.length;
  var to = typeof end === "number" && isFinite(end) ?
    Math.floor(end) : from;
  from = Math.max(0, Math.min(from, text.length));
  to = Math.max(from, Math.min(to, text.length));
  var spoken = dictationClean(
    [dictationClean(finalText), dictationClean(interimText)]
      .filter(function (part) { return !!part; }).join(" "));
  if (!spoken) {
    return { text: text, caret: from, spoken: "" };
  }
  var before = text.slice(0, from);
  var after = text.slice(to);
  var lead = "";
  if (before && !/\s/.test(before.charAt(before.length - 1)) &&
      !/^[,.!?;:%]/.test(spoken)) lead = " ";
  var trail = "";
  if (after && !/\s/.test(after.charAt(0)) &&
      !/\s/.test(spoken.charAt(spoken.length - 1))) {
    trail = " ";
  }
  var composed = before + lead + spoken + trail + after;
  return { text: composed,
    caret: before.length + lead.length + spoken.length,
    spoken: spoken };
}
function dictationRebasePlan(base, start, end, written,
    current) {
  var b = typeof base === "string" ? base : "";
  var s = typeof start === "number" && isFinite(start)
    ? Math.floor(start) : b.length;
  var e = typeof end === "number" && isFinite(end)
    ? Math.floor(end) : s;
  if (typeof written !== "string" ||
      typeof current !== "string" || current === written)
    return { base: b, start: s, end: e, stop: false,
      note: "" };
  if (current.length > written.length &&
      current.slice(0, written.length) === written)
    return { base: b + current.slice(written.length),
      start: s, end: e, stop: false, note: "" };
  return { base: b, start: s, end: e, stop: true,
    note: "Dictation stopped - the message box " +
      "changed while you were dictating, so your " +
      "words there are kept as they are. Tap " +
      "Dictate to add more." };
}
function dictationErrorNote(error) {
  var code = String(error || "");
  if (code === "not-allowed" ||
      code === "service-not-allowed") {
    return "Microphone permission was denied - allow it " +
      "in the browser to dictate, or type instead.";
  }
  if (code === "audio-capture") {
    return "No microphone was found on this device - " +
      "type instead.";
  }
  if (code === "no-speech") {
    return "Dictation heard no speech - tap Dictate " +
      "and try again, or type instead.";
  }
  if (code === "network") {
    return "Dictation needs a network connection in this " +
      "browser and it failed - type instead.";
  }
  if (code === "language-not-supported") {
    return "Dictation does not support this browser " +
      "language - type instead.";
  }
  if (code === "aborted") return "";
  return "Dictation failed in this browser - type instead.";
}
/* dictation:end */
/* scheduled:start — pure scheduled-send logic, node-tested by
 * extraction; identical in both UIs. Validation and labels
 * only: the server store is the truth, this never sends. */
var SCHEDULED_MAX_AHEAD_MS = 366 * 24 * 3600 * 1000;
function scheduledValidate(text, sendAtMs, nowMs, attachCount) {
  if (attachCount > 0) return { ok: false, error:
    "Scheduled send is text-only for now - remove the " +
    "attachments (or the voice recording) and schedule the " +
    "words, or Send now with them attached. Nothing was " +
    "scheduled." };
  if (!text || !String(text).trim()) return { ok: false,
    error: "Write the message first, then schedule it. " +
    "Nothing was scheduled." };
  if (String(text).length > 20000) return { ok: false,
    error: "That message is over 20000 characters - " +
    "shorten it or send it now in parts. Nothing was " +
    "scheduled." };
  if (typeof sendAtMs !== "number" || !isFinite(sendAtMs))
    return { ok: false, error:
      "Pick a date and time for the scheduled send. " +
      "Nothing was scheduled." };
  if (sendAtMs <= nowMs + 4000) return { ok: false, error:
    "That time is in the past (or too close to now) - " +
    "pick a future time, or just Send. Nothing was " +
    "scheduled." };
  if (sendAtMs > nowMs + SCHEDULED_MAX_AHEAD_MS)
    return { ok: false, error:
      "That is more than a year ahead - pick a time " +
      "within the next year. Nothing was scheduled." };
  return { ok: true, error: "" };
}
function scheduledWhenText(sendAtMs, nowMs) {
  var diff = sendAtMs - nowMs;
  if (diff <= 0) return "overdue - sends as soon as " +
    "Devon is running";
  if (diff < 60000) return "in under a minute";
  var mins = Math.round(diff / 60000);
  if (mins < 60) return "in " + mins + (mins === 1 ?
    " minute" : " minutes");
  var hours = Math.round(diff / 3600000);
  if (hours < 24) return "in " + hours + (hours === 1 ?
    " hour" : " hours");
  var days = Math.round(diff / 86400000);
  return "in " + days + (days === 1 ? " day" : " days");
}
function scheduledCleanList(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [], seen = Object.create(null);
  /* Clean whole list, sort soonest first,
   * then cap: far-future rows must never
   * evict the soonest scheduled send. */
  for (var i = 0; i < raw.length; i++) {
    var item = raw[i];
    if (!item || typeof item !== "object") continue;
    if (typeof item.id !== "string" ||
        !/^[A-Za-z0-9_-]{1,128}$/.test(item.id) ||
        /^t-[1-9]\d*$/.test(item.id) ||
        seen[item.id]) continue;
    if (typeof item.text !== "string" || !item.text.trim())
      continue;
    if (typeof item.send_at !== "number" ||
        !isFinite(item.send_at) || item.send_at <= 0 ||
        item.send_at >= 4102444800) continue;
    seen[item.id] = true;
    var clean = { id: item.id,
      text: item.text.slice(0, 20000).replace(/[\uD800-\uDBFF]$/, ""),
      send_at: item.send_at };
    if (typeof item.device === "string" &&
        /^[A-Za-z0-9_-]{8,64}$/.test(item.device)) {
      clean.device = item.device;
    }
    if (item.quote && typeof item.quote === "object" &&
        typeof item.quote.text === "string" &&
        item.quote.text.trim()) {
      clean.quote_text = item.quote.text.slice(0, 2000).replace(/[\uD800-\uDBFF]$/, "");
    }
    out.push(clean);
  }
  out.sort(function (a, b) { return a.send_at - b.send_at; });
  return out.slice(0, 50);
}
function scheduledLabel(item, nowMs, presenceRaw) {
  var words = String(item.text || "").replace(/\s+/g, " ");
  if (words.length > 80) words = words.slice(0, 80) + "...";
  var deviceName = (typeof deviceLabelFor ===
      "function")
    ? deviceLabelFor(item.device, presenceRaw) : "";
  return scheduledWhenText(item.send_at * 1000, nowMs) +
    " - " + words +
    (deviceName ? " · set on " + deviceName : "");
}
function scheduledDayStartMs(ms) {
  var d = new Date(ms);
  d.setHours(0, 0, 0, 0);
  return d.getTime();
}
function scheduledWhenBucket(sendAtMs, nowMs) {
  if (typeof sendAtMs !== "number" || !isFinite(sendAtMs) ||
      typeof nowMs !== "number" || !isFinite(nowMs)) {
    return "unknown";
  }
  if (sendAtMs <= nowMs) return "overdue";
  var today = scheduledDayStartMs(nowMs);
  var tomorrow = scheduledDayStartMs(today + 86400000);
  var dayAfter = scheduledDayStartMs(tomorrow + 86400000);
  if (sendAtMs < tomorrow) return "today";
  if (sendAtMs < dayAfter) return "tomorrow";
  if (sendAtMs < today + 7 * 86400000) return "week";
  return "later";
}
function filterScheduled(items, query, when, nowMs,
    presenceRaw) {
  var q = String(query === undefined || query === null
    ? "" : query).trim().toLowerCase().slice(0, 200);
  var want = when;
  if (want !== "overdue" && want !== "today" &&
      want !== "tomorrow" && want !== "week" &&
      want !== "later") {
    want = "all";
  }
  var shown = scheduledCleanList(items);
  var matched = shown.filter(function (item) {
    var bucket = scheduledWhenBucket(
      item.send_at * 1000, nowMs);
    if (want !== "all" && bucket !== want) return false;
    if (q) {
      var deviceName = (typeof deviceLabelFor ===
          "function")
        ? deviceLabelFor(item.device, presenceRaw) : "";
      var hay = [item.text, item.quote_text || "",
        bucket, deviceName,
        scheduledWhenText(item.send_at * 1000,
          nowMs)].join(" ").toLowerCase();
      if (hay.indexOf(q) === -1) return false;
    }
    return true;
  });
  return { items: matched, total: shown.length,
    matching: matched.length, query: q, when: want };
}
function scheduledSearchHeader(panel) {
  var p = panel || {};
  var head = "Pending scheduled messages held by Devon: " +
    (p.total || 0) + " pending — search covers their " +
    "words (and any quoted words), not Devon's memory " +
    "or full history. Reschedule +1h pushes the send " +
    "time an hour later; reschedule tomorrow 9am sets " +
    "that time.";
  if (!p.total) {
    return head + " Nothing scheduled yet — write a " +
      "message, pick a date and time, and Schedule.";
  }
  var filters = [];
  if (p.query) {
    filters.push('matching "' + p.query + '"');
  }
  if (p.when && p.when !== "all") {
    filters.push(p.when === "week" ? "this week"
      : p.when);
  }
  if (filters.length) {
    head += " Showing " + (p.matching || 0) + " " +
      filters.join(", ") + ".";
    if (!p.matching) {
      head += " No pending scheduled message matches " +
        "those filters.";
    }
  }
  return head;
}
function rescheduleScheduledAt(kind, item, nowMs) {
  var clean = scheduledCleanList([item]);
  if (!clean.length || typeof nowMs !== "number" ||
      !isFinite(nowMs)) return NaN;
  if (kind === "1h") {
    return Math.max(clean[0].send_at * 1000, nowMs) +
      3600000;
  }
  if (kind === "tomorrow") {
    var d = new Date(nowMs);
    d.setDate(d.getDate() + 1);
    d.setHours(9, 0, 0, 0);
    return d.getTime();
  }
  return NaN;
}
/* scheduled:end */
/* schedfocus:start — pure scheduled-row focus logic,
 * node-tested by extraction; identical in both UIs.
 * The list rebuilds on a timer; a focused row button
 * keeps its identity by scheduled id + action, never
 * by its words, and a gone row invents no focus. */
function scheduledFocusKey(id, action) {
  if (typeof id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(id)) return "";
  if (action !== "1h" && action !== "tomorrow" &&
      action !== "cancel") return "";
  return id + "|" + action;
}
function scheduledFocusPlan(savedKey, items) {
  if (typeof savedKey !== "string" ||
      !Array.isArray(items)) return null;
  var cut = savedKey.lastIndexOf("|");
  if (cut < 1) return null;
  var id = savedKey.slice(0, cut);
  var action = savedKey.slice(cut + 1);
  if (scheduledFocusKey(id, action) !== savedKey)
    return null;
  for (var i = 0; i < items.length; i++) {
    if (items[i] && items[i].id === id) return savedKey;
  }
  return null;
}
/* schedfocus:end */
/* markfocus:start — pure pin/saved/reminder/
 * outbox/undelivered row focus logic, node-tested
 * by extraction; identical in both UIs. The panels
 * rebuild on every sync; a focused row button keeps
 * its identity by panel + row id + action, never by
 * its words, and a gone row invents no focus on
 * another message. */
function markFocusKey(panel, id, action) {
  var actions = {
    pin: ["jump", "unpin"],
    saved: ["jump", "unsave"],
    remind: ["jump", "1h", "tomorrow", "cancel",
      "undo", "undosnooze"],
    outbox: ["retry", "cancel"],
    undelivered: ["resend", "dismiss"]
  };
  if (!actions[panel]) return "";
  if (typeof id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(id)) return "";
  if (actions[panel].indexOf(action) < 0) return "";
  return panel + "|" + id + "|" + action;
}
function markFocusPlan(savedKey, panel, ids) {
  if (typeof savedKey !== "string" ||
      !Array.isArray(ids)) return null;
  var parts = savedKey.split("|");
  if (parts.length !== 3 || parts[0] !== panel)
    return null;
  if (markFocusKey(panel, parts[1], parts[2]) !==
      savedKey) return null;
  for (var i = 0; i < ids.length; i++) {
    if (ids[i] === parts[1]) return savedKey;
  }
  return null;
}
/* markfocus:end */
/* partfloor:start — pure cleared-part logic,
 * node-tested by extraction; identical in both UIs.
 * Clear-this-browser persists a local floor; an unread
 * reply part at or below that floor must never render
 * the cleared words back into this browser. A part
 * shows only above the floor; junk seq cannot prove
 * it is new once a floor exists, and a junk floor
 * degrades to no floor. */
function partFloorShow(seq, floor) {
  var f = (typeof floor === "number" && isFinite(floor) &&
    floor > 0) ? Math.floor(floor) : 0;
  if (!f) return true;
  return typeof seq === "number" && isFinite(seq) &&
    seq > f;
}
/* partfloor:end */
/* clearlocalkeep:start — pure clear-local keep
 * logic, node-tested by extraction; identical in
 * both UIs. The confirmation promises queued,
 * undelivered and still-sending messages stay: none
 * is a synced entry yet, and an undelivered note's
 * bytes never sync, so this browser holds its only
 * resendable copy. A sending entry dropped here
 * would fail detached -- words gone, no Resend --
 * so it stays until it lands or fails in view.
 * Everything else is cleared history. */
function clearLocalKeep(entry) {
  return !!entry && typeof entry === "object" &&
    (entry.queued === true ||
     entry.undelivered === true ||
     entry.sending === true);
}
/* clearlocalkeep:end */
/* pendingcancel:start — pure pending-cancel
 * confirmation logic, node-tested by extraction;
 * identical in both UIs. Deleting one synced message
 * and both clears ask first, but Cancel queued,
 * Dismiss undelivered and Cancel scheduled fired on
 * one click: none had reached Devon (scheduled now
 * never will), there is no undo and no copy is kept,
 * and a queued/undelivered note's only resendable
 * copy lives in this browser -- Dismiss sits beside
 * Resend. Every handler confirms through this text
 * before touching outbox, transcript, sync or server
 * state, so cancelling the dialog changes nothing. */
function pendingCancelConfirmText(kind, mine) {
  var fate = "This cannot be undone and no copy " +
    "is kept.";
  var back = "Its words will go back into the " +
    "message box, after anything already written " +
    "there.";
  if (kind === "queued")
    return mine === false
      ? "Cancel that queued message on your other " +
        "device? It has not been sent and will not " +
        "be sent. " + fate
      : "Cancel this queued message? It has not " +
        "been sent and will not be sent. " + back;
  if (kind === "undelivered")
    return mine === false
      ? "Dismiss that undelivered message on your " +
        "other device? It never reached Devon. " + fate
      : "Dismiss this undelivered message? It " +
        "never reached Devon, and this browser " +
        "holds its only resendable copy. " + back;
  if (kind === "scheduled")
    return "Cancel this scheduled message? It " +
      "will not be sent. " + back;
  return "Cancel this pending message? It will " +
    "not be sent. " + fate;
}
/* pendingcancel:end */
/* pendingrestore:start — pure pending-cancel restore
 * logic, node-tested by extraction; identical in both
 * UIs. Cancelling an own queued, undelivered or
 * scheduled message returns its words to the message
 * box instead of destroying them: appended after any
 * current draft, never overwriting it. Junk words
 * change nothing; a junk draft degrades to the words
 * alone. Other-device cancels restore nothing -- those
 * words are not held here. */
function pendingRestoreText(current, words) {
  var held = typeof words === "string" ? words : "";
  var draft = typeof current === "string" ? current : "";
  if (!held.trim()) return draft;
  if (!draft.trim()) return held;
  return draft.replace(/\s+$/, "") + "\n\n" + held;
}
/* pendingrestore:end */
/* remindcancel:start — pure reminder-cancel
 * confirmation/undo logic, node-tested by
 * extraction; identical in both UIs. Cancel
 * reminder fired on one click beside the Snooze
 * buttons, with no confirmation and no undo,
 * while every sibling destructive door asks
 * first. A stray click lost the exact due time;
 * for a deleted or aged-out message the reminder
 * cannot be set again at all. Both handlers now
 * confirm through this text before touching row
 * or server state, and a restorable cancel leaves
 * an Undo door that re-sets the same entry for
 * exactly the same time. Junk never restores and
 * still asks, generically. */
function remindCancelItem(item) {
  if (!item || typeof item !== "object" ||
      typeof item.reminder_id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(item.reminder_id) ||
      typeof item.id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(item.id) ||
      typeof item.remind_at !== "number" ||
      !isFinite(item.remind_at) || item.remind_at <= 0 ||
      item.remind_at >= 4102444800)
    return null;
  return { reminder_id: item.reminder_id,
    id: item.id, remind_at: item.remind_at,
    deleted: item.deleted === true,
    unavailable: item.unavailable === true };
}
function remindCancelUndoPlan(item, nowMs) {
  var p = remindCancelItem(item);
  if (!p || typeof nowMs !== "number" ||
      !isFinite(nowMs) || p.deleted || p.unavailable)
    return { undo: null };
  var atMs = p.remind_at * 1000;
  if (atMs <= nowMs + 4000 ||
      atMs > nowMs + 366 * 24 * 3600 * 1000)
    return { undo: null };
  return { undo: { reminder_id: p.reminder_id,
    id: p.id, remind_at: p.remind_at } };
}
function remindCancelConfirmText(item, nowMs) {
  var p = remindCancelItem(item);
  if (p && p.deleted)
    return "Cancel this reminder? The message was " +
      "deleted, so this reminder cannot be set " +
      "again. This cannot be undone.";
  if (p && p.unavailable)
    return "Cancel this reminder? The message is " +
      "no longer in the synced transcript, so this " +
      "reminder cannot be set again. This cannot " +
      "be undone.";
  if (remindCancelUndoPlan(item, nowMs).undo)
    return "Cancel this reminder? Devon will not " +
      "surface that message at the set time. Undo " +
      "in this panel can set it again for exactly " +
      "the same time while that time is still ahead.";
  return "Cancel this reminder? Devon will not " +
    "surface that message, and it cannot be set " +
    "again for the same time. This cannot be " +
    "undone.";
}
/* remindcancel:end */
/* remindsnooze:start — pure reminder-snooze
 * undo logic, node-tested by extraction;
 * identical in both UIs. Snooze +1h / tomorrow
 * 9am moved a reminder on one click with no
 * undo and the original exact time kept
 * nowhere: a stray click beside Cancel lost a
 * custom due time, and tomorrow-9am on a
 * reminder set weeks out even moved it
 * earlier. A snooze now leaves an Undo door
 * that moves the same reminder back to exactly
 * its original time while that time is still
 * ahead; the reminder record exists even for a
 * deleted or aged-out message, so undo works
 * there too. No move, a past original, or junk
 * never restores. */
function remindSnoozeUndoPlan(item, newAtMs, nowMs) {
  if (!item || typeof item !== "object" ||
      typeof item.reminder_id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(item.reminder_id) ||
      typeof item.id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(item.id) ||
      typeof item.remind_at !== "number" ||
      !isFinite(item.remind_at) || item.remind_at <= 0 ||
      item.remind_at >= 4102444800 ||
      typeof newAtMs !== "number" ||
      !isFinite(newAtMs) ||
      typeof nowMs !== "number" || !isFinite(nowMs))
    return { undo: null };
  var atMs = item.remind_at * 1000;
  if (atMs <= nowMs + 4000 ||
      atMs > nowMs + 366 * 24 * 3600 * 1000 ||
      newAtMs <= nowMs + 4000 ||
      newAtMs > nowMs + 366 * 24 * 3600 * 1000 ||
      newAtMs === atMs)
    return { undo: null };
  return { undo: { reminder_id: item.reminder_id,
    id: item.id, remind_at: item.remind_at,
    snoozed_at: newAtMs / 1000 } };
}
/* remindsnooze:end */
/* schedcomposer:start — pure scheduled-composer race
 * logic, node-tested by extraction; identical in both
 * UIs. Scheduling captures the composer words but the box
 * stays editable while the request is in flight, so success
 * may clear only a composer still exactly as scheduled:
 * words typed or a quote picked in flight were never part
 * of the scheduled message and must survive as the draft.
 * Junk never clears. */
function scheduledComposerPlan(currentText, scheduledText,
    currentReplyId, scheduledReplyId) {
  function rid(v) {
    return typeof v === "string" || typeof v === "number"
      ? String(v) : "";
  }
  var same = typeof currentText === "string" &&
    typeof scheduledText === "string" &&
    currentText === scheduledText &&
    rid(currentReplyId) === rid(scheduledReplyId);
  return { clearText: same, clearReply: same,
    saveDraft: !same };
}
/* schedcomposer:end */
/* sendcomposer:start — pure send-composer race logic,
 * node-tested by extraction; identical in both UIs.
 * Sending captures the composer, but reply buttons,
 * paste/drop/attach, voice recording and (console) the
 * text box stay live while the request is in flight, so
 * success or queueing may clear only what was actually
 * sent, matched by identity: a quote picked, a file
 * pasted, a voice note finished or words typed in flight
 * were never part of the sent message and must survive
 * for the next one, saved as the draft. Junk sent-state
 * never destroys what is here now. */
function sendCapturedPlan(sent, current) {
  function obj(v) {
    return v && typeof v === "object" ? v : {};
  }
  function arr(v) { return Array.isArray(v) ? v : []; }
  var s = obj(sent), c = obj(current);
  var sentPicks = arr(s.picks);
  var keepPicks = arr(c.picks).filter(function (it) {
    return sentPicks.indexOf(it) === -1;
  });
  var clearReply = !!c.reply && c.reply === s.reply;
  var keepReply = !!c.reply && c.reply !== s.reply;
  var clearRecorded = !!c.recorded &&
    c.recorded === s.recorded;
  var keepRecorded = !!c.recorded &&
    c.recorded !== s.recorded;
  var keepText = typeof c.text === "string" && c.text !== "";
  var kept = keepReply || keepPicks.length > 0 ||
    keepRecorded || keepText;
  return { clearReply: clearReply, keepPicks: keepPicks,
    clearRecorded: clearRecorded, saveDraft: kept,
    kept: kept };
}
function sendCapturedKeptNote(plan) {
  return plan && plan.kept
    ? " Anything you added while it was sending is " +
      "still in the box for your next message, saved " +
      "as your draft."
    : "";
}
/* sendcomposer:end */
/* recorddiscard:start — pure recording-discard
 * confirmation logic, node-tested by extraction;
 * identical in both UIs. A finished voice note lives
 * only in this browser until Send, so Discard,
 * Re-record and Record voice again all ask first and
 * name that fate; junk action still asks and junk
 * numbers degrade safely. */
function recordDiscardConfirmText(action, ms, bytes) {
  var verb = action === "rerecord" ? "Re-record and replace"
    : action === "record" ? "Record a new voice note and replace"
    : "Discard";
  var secs = typeof ms === "number" && isFinite(ms) && ms > 0
    ? Math.floor(ms / 1000) : 0;
  var when = secs ? " (" + Math.floor(secs / 60) + ":" +
    (secs % 60 < 10 ? "0" : "") + (secs % 60) + ")" : "";
  var size = typeof bytes === "number" && isFinite(bytes) &&
    bytes > 0 ? ", " + Math.max(1, Math.round(bytes / 1024)) +
    " KB" : "";
  return verb + " this voice note" + when + size +
    "? It has not been sent, this browser holds the " +
    "only copy, and it cannot be undone.";
}
/* recorddiscard:end */
/* clearconfirm:start — pure clear confirmation
 * logic, node-tested by extraction; identical in
 * both UIs. Deleting one message asks first;
 * clearing everywhere (synced transcript on every
 * device, pins/saved/reactions removed, reminders
 * cancelled, irreversible) must ask too, and must
 * name that scheduled messages are NOT cancelled
 * and will still send. Clearing this browser asks
 * too: the persisted local floor hides the history
 * here with no undo, even though the synced copy
 * stays on Devon and other devices. An open unsaved
 * edit on a cleared message closes with it and its
 * words go back in the message box unsent -- that
 * fate is named in the confirmation first, like
 * deleting one message names it, not only by the
 * drop toast after confirming. A box on a queued or
 * still-sending entry survives with its entry, and
 * an untyped box restores nothing, so neither is
 * counted. An open remind chooser closes with the
 * clear and no reminder is set -- that fate, and a
 * typed custom time being lost, is named first too,
 * not learned from the chooser silently vanishing.
 * Live composer capture survives a clear the same
 * way queued/undelivered/scheduled work does: a
 * recording in progress, a finished voice note,
 * listening dictation, and words with a chosen
 * schedule time (not scheduled yet) all stay -- that
 * survival is named first too, not left to guess
 * beside a confirmation about scheduled messages.
 * A reply quote pointing at a queued, undelivered
 * or still-sending message survives with that kept
 * entry; a quote pointing at a cleared message is
 * removed, and that fate is named first too, so
 * words left in the box do not send unquoted by
 * surprise. Picked files stay attached and
 * read-aloud listening stops -- both named first. */
function clearConfirmCount(n) {
  if (typeof n !== "number" || !isFinite(n) || n <= 0)
    return 0;
  return Math.floor(n);
}
function clearUnsavedEditCount(boxes, entries) {
  var byId = {};
  (Array.isArray(entries) ? entries : [])
    .forEach(function (e) {
      if (e && typeof e.id === "string" && !byId[e.id])
        byId[e.id] = e;
    });
  var n = 0, seen = {};
  (Array.isArray(boxes) ? boxes : [])
    .forEach(function (b) {
      if (!b || typeof b.id !== "string" ||
          seen[b.id]) return;
      seen[b.id] = true;
      if (typeof b.text !== "string" ||
          typeof b.base !== "string" ||
          b.text === b.base || !b.text.trim()) return;
      var e = byId[b.id];
      var survives = !!e && e.deleted !== true &&
        e.undelivered !== true &&
        (e.queued === true || e.sending === true);
      if (!survives) n += 1;
    });
  return n;
}
function clearRemindChooserLine(chooser) {
  if (!chooser || typeof chooser !== "object" ||
      chooser.open !== true) return "";
  var line = "The open reminder chooser will close " +
    "and no reminder will be set for that message.";
  if (typeof chooser.custom === "string" &&
      chooser.custom.trim())
    line += " The custom time you entered will be lost.";
  return line;
}
function clearLiveComposerLine(capture) {
  if (!capture || typeof capture !== "object")
    return "";
  var parts = [];
  if (capture.recording === true)
    parts.push("A voice recording is in progress — " +
      "clearing does not stop or discard it; it will " +
      "still be ready to preview and send afterwards.");
  else if (capture.recorded === true)
    parts.push("A finished voice note is ready in " +
      "this browser — clearing does not discard it; " +
      "it will still be there to preview and send " +
      "afterwards.");
  if (capture.dictating === true)
    parts.push("Dictation is listening — clearing " +
      "does not stop it; words you speak will still " +
      "land in the message box afterwards.");
  if (capture.scheduleWords === true)
    parts.push("Words in the message box with a " +
      "chosen time are not scheduled yet — clearing " +
      "keeps them in the box with the chosen time " +
      "and does not schedule or cancel them; " +
      "schedule them afterwards if you still want " +
      "them to send.");
  return parts.join(" ");
}
function clearQuoteFate(quoteId, entries) {
  if (typeof quoteId !== "string" || !quoteId) return "";
  var entry = null;
  (Array.isArray(entries) ? entries : [])
    .forEach(function (e) {
      if (e && e.id === quoteId) entry = e;
    });
  if (!entry || entry.deleted === true) return "cleared";
  return (entry.queued === true ||
      entry.undelivered === true ||
      entry.sending === true) ? "kept" : "cleared";
}
function clearQuoteKept(quoteId, entries) {
  if (typeof quoteId !== "string" || !quoteId)
    return false;
  var kept = false;
  (Array.isArray(entries) ? entries : [])
    .forEach(function (e) {
      if (e && e.id === quoteId &&
          e.deleted !== true) kept = true;
    });
  return kept;
}
function clearComposerAttachLine(attach) {
  if (!attach || typeof attach !== "object") return "";
  var parts = [];
  if (attach.quote === "cleared")
    parts.push("The reply quote in the message box " +
      "will be removed — your words stay, but sending " +
      "afterwards will not quote that message.");
  else if (attach.quote === "kept")
    parts.push("The reply quote points at a message " +
      "that stays, so the quote stays too and sending " +
      "afterwards will still quote it.");
  var picks = clearConfirmCount(attach.picks);
  if (picks)
    parts.push(picks + " picked file(s) stay " +
      "attached in this browser — clearing does not " +
      "detach them.");
  if (attach.listening === true)
    parts.push("A message is being read aloud — " +
      "clearing stops the listening.");
  return parts.join(" ");
}
function clearEditRestoreLine(editCount) {
  var n = clearConfirmCount(editCount);
  if (!n) return "";
  return n + " open unsaved edit(s) cannot be " +
    "saved as an edit once this clears — the " +
    "words will be put back in the message box, " +
    "unsent, after anything already written there.";
}
function clearEverywhereConfirmText(scheduledCount,
    reminderCount, editCount, chooser, capture, attach) {
  var s = clearConfirmCount(scheduledCount);
  var r = clearConfirmCount(reminderCount);
  var lines = [
    "Clear the synced transcript on every device? " +
      "This cannot be undone.",
    "Pins, saved messages and reactions are removed" +
      (r ? ", and " + r + " reminder(s) will be " +
        "cancelled." : ", and reminders are cancelled."),
    s ? s + " scheduled message(s) will NOT be " +
        "cancelled — they will still send at their " +
        "time. Cancel them in Scheduled first if you " +
        "do not want that."
      : "Scheduled messages are not cancelled by " +
        "this — cancel any in Scheduled first if you " +
        "do not want them to send.",
    "Undelivered notes stay on the device that wrote " +
      "them, and a message still sending stays until " +
      "it lands or fails in view. Devon's memory and " +
      "session are untouched."
  ];
  var attachLine = clearComposerAttachLine(attach);
  if (attachLine) lines.splice(3, 0, attachLine);
  var editLine = clearEditRestoreLine(editCount);
  if (editLine) lines.splice(3, 0, editLine);
  var chooserLine = clearRemindChooserLine(chooser);
  if (chooserLine) lines.splice(3, 0, chooserLine);
  var liveLine = clearLiveComposerLine(capture);
  if (liveLine) lines.splice(3, 0, liveLine);
  return lines.join("\n\n");
}
function clearLocalConfirmText(messageCount,
    editCount, chooser, capture, attach) {
  var m = clearConfirmCount(messageCount);
  var lines = [
    "Clear " + (m ? m + " message(s) " : "the history ") +
      "in this browser only? This cannot be undone " +
      "here — there is no undo in this browser.",
    "The synced transcript still exists on Devon and " +
      "other devices, and new messages will appear " +
      "here. Pins, saved messages and reminders for " +
      "the cleared messages stop showing here.",
    "Queued and undelivered messages stay, and a " +
      "message still sending stays until it lands or " +
      "fails in view. Scheduled messages are not " +
      "cancelled — they will still send at their time.",
    "Devon's memory is untouched."
  ];
  var attachLine = clearComposerAttachLine(attach);
  if (attachLine) lines.splice(3, 0, attachLine);
  var editLine = clearEditRestoreLine(editCount);
  if (editLine) lines.splice(3, 0, editLine);
  var chooserLine = clearRemindChooserLine(chooser);
  if (chooserLine) lines.splice(3, 0, chooserLine);
  var liveLine = clearLiveComposerLine(capture);
  if (liveLine) lines.splice(3, 0, liveLine);
  return lines.join("\n\n");
}
function clearEverywhereDoneText(scheduledCount) {
  var s = clearConfirmCount(scheduledCount);
  if (!s) return "";
  return " " + s + " scheduled message(s) were not " +
    "cancelled and will still send at their time.";
}
/* clearconfirm:end */
/* leaveguard:start — pure leave-guard logic,
 * node-tested by extraction, identical in both
 * UIs. The composer draft is saved and restored
 * (picked files named in it), so leaving never
 * warns for that. Only what exists solely in
 * the page warns: unsaved edit-box words, a
 * recording in progress, a recorded-but-unsent
 * voice note (it cannot be "attached again"),
 * and a draft storage refused. Junk never
 * warns; a clean page leaves silently. */
function leaveGuardPlan(state) {
  var reasons = [];
  if (!state || typeof state !== "object")
    return { warn: false, reasons: reasons };
  var edits = state.unsavedEdits;
  if (typeof edits === "number" && isFinite(edits) &&
      edits >= 1 && Math.floor(edits) === edits)
    reasons.push(edits + (edits === 1
      ? " unsaved edit" : " unsaved edits"));
  if (state.recording === true)
    reasons.push("a voice recording in progress");
  if (state.recorded === true)
    reasons.push("a recorded voice note not sent yet");
  if (state.draftUnsaved === true)
    reasons.push("a draft this browser could not save");
  return { warn: reasons.length > 0, reasons: reasons };
}
/* leaveguard:end */
/* boxgrow:start — pure text-box autogrow logic,
 * node-tested by extraction, identical in both
 * UIs. The composer and edit boxes were fixed
 * at 2 rows: a long draft, pasted multi-line
 * message, dictation, restored draft or long
 * edit meant writing through a 2-line slit.
 * Grow with content to a cap, then scroll
 * inside; junk measurements never resize. */
var BOX_GROW_MIN = 48;
var BOX_GROW_MAX = 240;
function boxGrowPlan(content, min, max) {
  function clean(v) {
    return typeof v === "number" && isFinite(v) &&
      v > 0 ? v : null;
  }
  var c = clean(content), lo = clean(min),
    hi = clean(max);
  if (c === null || lo === null || hi === null ||
      hi < lo) return null;
  return {
    height: Math.ceil(Math.min(Math.max(c, lo), hi)),
    overflowY: c > hi ? "auto" : "hidden"
  };
}
/* boxgrow:end */
/* editcancel:start — pure edit-cancel logic,
 * node-tested by extraction, identical in both
 * UIs. The edit box Cancel button sat beside
 * Save edit and discarded unsaved words on one
 * click: no confirmation, no undo, words kept
 * nowhere, while every neighbouring loss door
 * names the fate first. Cancel now confirms
 * only when the box differs from its base;
 * unchanged words cancel silently as before,
 * and junk never confirms or blocks. */
function editCancelPlan(text, base) {
  if (typeof text !== "string" ||
      typeof base !== "string" || text === base)
    return { changed: false, confirm: "" };
  return {
    changed: true,
    confirm: "Discard your unsaved edit? The " +
      "words in the edit box will be lost and " +
      "the original message stays as it was."
  };
}
/* editcancel:end */
/* editfocus:start — pure edit focus-return
 * logic, node-tested by extraction, identical
 * in both UIs. Cancelling or saving an edit
 * removed the box and its Save/Cancel buttons
 * -- whichever held keyboard focus -- and
 * focus dropped to the page body, so a
 * keyboard user who edited deep in the
 * transcript tabbed from the top to get back.
 * When the edit's own controls held focus and
 * the edit ends, focus returns to that entry's
 * Edit button (before the save rebuild, so the
 * entry-focus stash carries it across); focus
 * elsewhere is never stolen and junk never
 * moves focus. */
function editFocusPlan(focused, outcome) {
  if (outcome !== "cancel" && outcome !== "save")
    return "";
  if (focused === "box" || focused === "save" ||
      focused === "cancel")
    return "edit";
  return "";
}
/* editfocus:end */
/* imekey:start — pure IME composition-key
 * logic, node-tested by extraction, identical
 * in both UIs. The composer and search keydown
 * handlers acted on every Enter, Tab, arrow and
 * Escape with no IME check, so for a user
 * composing Japanese, Chinese or Korean text
 * the Enter confirming a candidate sent the
 * half-composed message (or completed a slash
 * command), arrows moved the slash list instead
 * of the candidate window, and Escape dismissed
 * suggestions or cleared search instead of
 * cancelling the composition. A real
 * composition key -- isComposing, or the legacy
 * 229 keyCode some IMEs report -- belongs to
 * the IME and handlers stand down; ordinary
 * keys and junk never guard. */
function imeComposing(isComposing, keyCode) {
  return isComposing === true || keyCode === 229;
}
/* imekey:end */
/* charcap:start — pure character-cap counter
 * logic, node-tested by extraction, identical
 * in both UIs. Neither UI showed how close the
 * composer or an edit box was to the 20000
 * cap: pasting long text discovered it only
 * at Send/Save refusal, with no count of how
 * much to shorten by. From 18000 a live
 * counter names the count; over the cap it
 * names the exact overage. Below that it
 * stays silent; junk never shows one. */
var CHAR_CAP = 20000;
var CHAR_CAP_WARN = 18000;
function charCapNum(n) {
  return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}
function charCapPlan(text) {
  if (typeof text !== "string" ||
      text.length < CHAR_CAP_WARN)
    return { show: false, over: false, label: "" };
  var n = text.length;
  if (n > CHAR_CAP)
    return { show: true, over: true,
      label: charCapNum(n) + " / " +
        charCapNum(CHAR_CAP) + " characters \u2014 " +
        charCapNum(n - CHAR_CAP) +
        " over; shorten before sending." };
  return { show: true, over: false,
    label: charCapNum(n) + " / " +
      charCapNum(CHAR_CAP) + " characters \u2014 " +
      charCapNum(CHAR_CAP - n) + " left." };
}
/* charcap:end */
/* composer-preview:start — pure composer preview
 * logic, node-tested by extraction, identical
 * in both UIs. The composer was blind: replies
 * render richly, but a draft with bold, lists,
 * tables or a checklist showed only raw
 * punctuation until after sending. previewPlan
 * shows the panel only while the toggle is on
 * and the draft has real words; junk and blank
 * drafts never show one, and the text rides
 * through unmutated for the rich renderer. */
function previewPlan(text, on) {
  if (on !== true || typeof text !== "string" ||
      !/\S/.test(text))
    return { show: false, text: "" };
  return { show: true, text: text };
}
/* composer-preview:end */
/* format-bar:start - pure composer formatting
 * logic, node-tested by extraction, identical
 * in both UIs. Replies render bold, italic,
 * strikethrough and code and the composer can
 * preview them, but making any of it meant
 * typing raw markdown punctuation - on a phone
 * keyboard ** and ~~ are buried symbol layers.
 * formatWrapPlan wraps the selection in the
 * markers the renderer already understands,
 * unwraps when already wrapped (markers inside
 * the selection or immediately outside it), and
 * with no selection inserts the pair with the
 * cursor between them; pressing again inside
 * the empty pair removes it. Bold markers are
 * never eaten as an italic wrap, a backtick
 * selection cannot ride a code span, and junk
 * kinds, ranges or bounds plan nothing. */
function formatWrapPlan(text, start, end, kind) {
  var marks = { bold: "**", italic: "*",
    strike: "~~", code: "`" };
  if (typeof text !== "string" ||
      !Object.prototype.hasOwnProperty.call(
        marks, kind) ||
      typeof start !== "number" ||
      typeof end !== "number" ||
      Math.floor(start) !== start ||
      Math.floor(end) !== end ||
      start < 0 || end < start ||
      end > text.length)
    return null;
  var m = marks[kind], n = m.length;
  var sel = text.slice(start, end);
  if (kind === "code" && sel.indexOf("`") >= 0 &&
      !(sel.length > 2 && sel.charAt(0) === "`" &&
        sel.charAt(sel.length - 1) === "`" &&
        sel.slice(1, -1).indexOf("`") < 0))
    return null;
  function loneStar(at) {
    return kind !== "italic" ||
      (text.charAt(at - 1) !== "*" &&
       text.charAt(at + 1) !== "*");
  }
  if (start === end) {
    if (text.slice(start - n, start) === m &&
        text.slice(start, start + n) === m &&
        loneStar(start - n))
      return { text: text.slice(0, start - n) +
          text.slice(start + n),
        start: start - n, end: start - n };
    return { text: text.slice(0, start) + m + m +
        text.slice(start),
      start: start + n, end: start + n };
  }
  if (sel.length > 2 * n &&
      sel.slice(0, n) === m &&
      sel.slice(sel.length - n) === m &&
      (kind !== "italic" ||
       (sel.charAt(1) !== "*" &&
        sel.charAt(sel.length - 2) !== "*")))
    return { text: text.slice(0, start) +
        sel.slice(n, sel.length - n) +
        text.slice(end),
      start: start, end: end - 2 * n };
  if (text.slice(start - n, start) === m &&
      text.slice(end, end + n) === m &&
      loneStar(start - n) && loneStar(end))
    return { text: text.slice(0, start - n) + sel +
        text.slice(end + n),
      start: start - n, end: end - n };
  return { text: text.slice(0, start) + m + sel + m +
      text.slice(end),
    start: start + n, end: end + n };
}
/* format-bar:end */
/* swipe-reply:start — pure swipe-to-reply logic,
 * node-tested by extraction, identical in both
 * UIs. Replying meant hunting the small Reply
 * button; no touch gesture existed. A rightward
 * touch/pen swipe drags the bubble (capped) and
 * commits past the threshold; mouse drags (text
 * selection), vertical scrolls, leftward swipes
 * and junk never move or commit. */
function swipeReplyPlan(dx, dy, pointerType) {
  if ((pointerType !== "touch" &&
       pointerType !== "pen") ||
      typeof dx !== "number" ||
      typeof dy !== "number" ||
      !isFinite(dx) || !isFinite(dy) || dx <= 0 ||
      Math.abs(dy) > Math.max(24, dx * 0.6))
    return { offset: 0, commit: false };
  return { offset: Math.min(dx, 72),
    commit: dx >= 56 };
}
/* swipe-reply:end */
/* double-tap:start — pure double-tap-to-heart logic,
 * node-tested by extraction, identical in both
 * UIs. Reacting meant hunting the small emoji bar;
 * no double-tap gesture existed. Two quick nearby
 * touch/pen taps commit; single, slow, far-apart
 * and mouse taps (word selection) and junk never
 * do, and a commit consumes the pair so a third
 * tap starts fresh instead of re-toggling. */
function doubleTapPlan(prev, now, x, y, pointerType) {
  var tap = null;
  if ((pointerType === "touch" ||
       pointerType === "pen") &&
      typeof now === "number" && isFinite(now) &&
      typeof x === "number" && isFinite(x) &&
      typeof y === "number" && isFinite(y))
    tap = { t: now, x: x, y: y };
  if (!tap) return { commit: false, next: null };
  if (prev && typeof prev === "object" &&
      typeof prev.t === "number" && isFinite(prev.t) &&
      typeof prev.x === "number" && isFinite(prev.x) &&
      typeof prev.y === "number" && isFinite(prev.y) &&
      now - prev.t >= 0 && now - prev.t <= 350 &&
      Math.abs(x - prev.x) <= 40 &&
      Math.abs(y - prev.y) <= 40)
    return { commit: true, next: null };
  return { commit: false, next: tap };
}
/* double-tap:end */
/* inlinevideo:start - pure inline-video logic,
 * node-tested by extraction, identical in both
 * UIs. No video player carried playsinline, so on
 * iPhone Safari tapping Play hijacked inline chat
 * video and the video panel into the fullscreen
 * native player, losing the conversation around
 * them. markInlineVideo sets the playsInline
 * property and the playsinline attribute (older
 * iOS reads the attribute, newer the property) on
 * a real video element; junk, audio and missing
 * setters never throw and never mark. */
function markInlineVideo(player) {
  try {
    if (!player || typeof player !== "object" ||
        player.tagName !== "VIDEO") return false;
    player.playsInline = true;
    if (typeof player.setAttribute === "function") {
      player.setAttribute("playsinline", "");
    }
    return true;
  } catch (e) { return false; }
}
/* inlinevideo:end */
/* pipvideo:start - pure picture-in-picture logic,
 * node-tested by extraction, identical in both
 * UIs. Videos played inline and in the video
 * panel, but nothing offered picture-in-picture,
 * so scrolling away or reading the reply a video
 * prompted meant losing the picture, and keeping
 * it meant fullscreen, which hides the chat. The
 * plan names enter/exit only where the browser
 * can really float this video (standard API, or
 * Safari presentation mode where that is absent);
 * no PiP means no button, never a dead one. A
 * refused request is named, never thrown, and
 * never breaks playback. */
function pipPlan(player, doc) {
  if (!player || typeof player !== "object" ||
      player.tagName !== "VIDEO") return null;
  if (player.disablePictureInPicture === true) {
    return null;
  }
  if (doc && doc.pictureInPictureElement === player) {
    return {action: "exit", via: "standard",
      label: "Exit mini player"};
  }
  if (player.webkitPresentationMode ===
      "picture-in-picture") {
    return {action: "exit", via: "webkit",
      label: "Exit mini player"};
  }
  if (typeof player.requestPictureInPicture ===
        "function" &&
      (!doc || doc.pictureInPictureEnabled !== false)) {
    return {action: "enter", via: "standard",
      label: "Mini player"};
  }
  if (typeof player.webkitSetPresentationMode ===
        "function" &&
      typeof player.webkitSupportsPresentationMode ===
        "function") {
    try {
      if (player.webkitSupportsPresentationMode(
          "picture-in-picture")) {
        return {action: "enter", via: "webkit",
          label: "Mini player"};
      }
    } catch (e) { /* no PiP here */ }
  }
  return null;
}
function togglePictureInPicture(player, doc) {
  try {
    var plan = pipPlan(player, doc);
    if (!plan) return null;
    var pending = null;
    if (plan.via === "webkit") {
      player.webkitSetPresentationMode(
        plan.action === "enter" ?
          "picture-in-picture" : "inline");
    } else if (plan.action === "enter") {
      pending = player.requestPictureInPicture();
    } else if (doc &&
        typeof doc.exitPictureInPicture ===
          "function") {
      pending = doc.exitPictureInPicture();
    } else {
      return null;
    }
    if (pending && typeof pending.catch ===
        "function") {
      pending.catch(function () { /* refused */ });
    }
    return plan.action;
  } catch (e) { return null; }
}
function makePipButton(player) {
  try {
    if (typeof document === "undefined" ||
        !document.createElement) return null;
    var plan = pipPlan(player, document);
    if (!plan) return null;
    var btn = document.createElement("button");
    btn.type = "button";
    function paint() {
      var now = pipPlan(player, document);
      btn.textContent = now ? now.label :
        "Mini player";
      btn.setAttribute("aria-label",
        (now && now.action === "exit" ?
          "Exit mini player: return the video " +
          "to the chat" :
          "Mini player: float the video while " +
          "you keep reading"));
    }
    paint();
    btn.addEventListener("click", function () {
      var done = togglePictureInPicture(
        player, document);
      if (!done) {
        btn.textContent =
          "Mini player unavailable";
        setTimeout(paint, 2000);
      }
    });
    if (player.addEventListener) {
      player.addEventListener(
        "enterpictureinpicture", paint);
      player.addEventListener(
        "leavepictureinpicture", paint);
      player.addEventListener(
        "webkitpresentationmodechanged", paint);
    }
    return btn;
  } catch (e) { return null; }
}
/* pipvideo:end */
/* oneplay:start - pure one-player logic,
 * node-tested by extraction, identical in both
 * UIs. Neither UI paused other media when a player
 * started: inline voice notes, inline video, the
 * voice and video panels and the recorded-note
 * preview were all independent, so tapping Play on
 * a second voice note left the first talking over
 * it until each was hunted down and paused by hand.
 * The plan names exactly the other players that are
 * really playing; paused players, junk and the
 * target itself never count. One capture-phase
 * "play" listener per UI pauses them (play does not
 * bubble, so capture is what lets one listener
 * cover every current and future player). */
function onePlayPlan(target, players) {
  if (!target || !players ||
      typeof players.length !== "number") return [];
  var pause = [];
  for (var i = 0; i < players.length; i++) {
    var p = players[i];
    if (p && p !== target && p.paused === false &&
        typeof p.pause === "function") pause.push(p);
  }
  return pause;
}
function pauseOtherPlayers(target) {
  try {
    if (!target || typeof document === "undefined" ||
        !document.querySelectorAll) return 0;
    var pause = onePlayPlan(target,
      document.querySelectorAll("audio, video"));
    pause.forEach(function (p) {
      try { p.pause(); } catch (e) { /* stopped */ }
    });
    return pause.length;
  } catch (e) { return 0; }
}
function wireOnePlay() {
  try {
    if (typeof document === "undefined" ||
        !document.addEventListener) return false;
    document.addEventListener("play", function (ev) {
      pauseOtherPlayers(ev && ev.target);
    }, true);
    return true;
  } catch (e) { return false; }
}
/* oneplay:end */
/* mediasession:start - pure media-session logic,
 * node-tested by extraction, identical in both
 * UIs. Voice notes, audio and video played in
 * both UIs, but nothing set the Media Session,
 * so locking the phone or switching apps left
 * no title, play/pause or seek on the lock
 * screen or headset controls. The plan paints a
 * generic Audio/Video title with artist Devon --
 * never words, names or labels from the chat,
 * so nothing private reaches the lock screen --
 * plus playback state and clamped position.
 * Lock-screen actions act on the player that
 * last played; unsupported API or actions are
 * guarded and never break playback. */
function mediaSessionPlan(player) {
  if (!player || typeof player !== "object") return null;
  var tag = player.tagName;
  if (tag !== "AUDIO" && tag !== "VIDEO") return null;
  var position = null;
  var duration = player.duration;
  if (typeof duration === "number" &&
      isFinite(duration) && duration > 0) {
    var at = player.currentTime;
    if (typeof at !== "number" || !isFinite(at) || at < 0) {
      at = 0;
    }
    if (at > duration) at = duration;
    var rate = player.playbackRate;
    if (typeof rate !== "number" || !isFinite(rate) ||
        rate <= 0) {
      rate = 1;
    }
    position = {duration: duration, position: at,
      playbackRate: rate};
  }
  return {title: tag === "VIDEO" ? "Video" : "Audio",
    artist: "Devon",
    playbackState: player.paused === false ?
      "playing" : "paused",
    position: position};
}
function mediaSeekPlan(at, duration, delta) {
  if (typeof at !== "number" || !isFinite(at) ||
      typeof duration !== "number" ||
      !isFinite(duration) || duration <= 0 ||
      typeof delta !== "number" || !isFinite(delta)) {
    return null;
  }
  var next = at + delta;
  if (next < 0) next = 0;
  if (next > duration) next = duration;
  return next;
}
var mediaSessionPlayer = null;
function paintMediaSession(player) {
  try {
    if (typeof navigator === "undefined" ||
        !navigator.mediaSession) return false;
    var plan = mediaSessionPlan(player);
    if (!plan) return false;
    mediaSessionPlayer = player;
    if (typeof MediaMetadata !== "undefined") {
      navigator.mediaSession.metadata =
        new MediaMetadata({title: plan.title,
          artist: plan.artist});
    }
    navigator.mediaSession.playbackState =
      plan.playbackState;
    if (plan.position &&
        typeof navigator.mediaSession
          .setPositionState === "function") {
      try {
        navigator.mediaSession
          .setPositionState(plan.position);
      } catch (e) { /* position is best-effort */ }
    }
    return true;
  } catch (e) { return false; }
}
function clearMediaSession(player) {
  try {
    if (player && mediaSessionPlayer &&
        player !== mediaSessionPlayer) return false;
    mediaSessionPlayer = null;
    if (typeof navigator === "undefined" ||
        !navigator.mediaSession) return false;
    navigator.mediaSession.metadata = null;
    navigator.mediaSession.playbackState = "none";
    return true;
  } catch (e) { return false; }
}
function wireMediaSession() {
  try {
    if (typeof document === "undefined" ||
        !document.addEventListener ||
        typeof navigator === "undefined" ||
        !navigator.mediaSession) return false;
    ["play", "pause", "seeked", "ratechange",
     "durationchange"].forEach(function (name) {
      document.addEventListener(name, function (ev) {
        paintMediaSession(ev && ev.target);
      }, true);
    });
    document.addEventListener("ended", function (ev) {
      clearMediaSession(ev && ev.target);
    }, true);
    function act(name, fn) {
      try {
        navigator.mediaSession
          .setActionHandler(name, fn);
      } catch (e) { /* action unsupported here */ }
    }
    act("play", function () {
      if (mediaSessionPlayer) {
        try { mediaSessionPlayer.play(); }
        catch (e) { /* stopped */ }
      }
    });
    act("pause", function () {
      if (mediaSessionPlayer) {
        try { mediaSessionPlayer.pause(); }
        catch (e) { /* stopped */ }
      }
    });
    act("stop", function () {
      var player = mediaSessionPlayer;
      if (player) {
        try { player.pause(); } catch (e) { /* stopped */ }
        try { player.currentTime = 0; }
        catch (e) { /* stopped */ }
      }
      clearMediaSession(player);
    });
    function seek(delta) {
      var player = mediaSessionPlayer;
      if (!player) return;
      var next = mediaSeekPlan(player.currentTime,
        player.duration, delta);
      if (next !== null) {
        try { player.currentTime = next; }
        catch (e) { /* stopped */ }
      }
    }
    act("seekbackward", function (details) {
      var offset = details && details.seekOffset;
      seek(-(typeof offset === "number" &&
        isFinite(offset) && offset > 0 ? offset : 10));
    });
    act("seekforward", function (details) {
      var offset = details && details.seekOffset;
      seek(typeof offset === "number" &&
        isFinite(offset) && offset > 0 ? offset : 10);
    });
    act("seekto", function (details) {
      var player = mediaSessionPlayer;
      if (!player || !details) return;
      var next = mediaSeekPlan(0, player.duration,
        details.seekTime);
      if (next !== null) {
        try { player.currentTime = next; }
        catch (e) { /* stopped */ }
      }
    });
    return true;
  } catch (e) { return false; }
}
/* mediasession:end */
/* motion:start - pure reduced-motion logic,
 * node-tested by extraction, identical in both
 * UIs. Every jump in both UIs animated a smooth
 * scroll, and neither UI ever asked the operating
 * system about reduced motion, so a user who set
 * "reduce motion" still got a long animated glide
 * on every search, deep-link and panel jump. The
 * plan names "auto" (instant) only when reduced
 * motion is really asked for; junk never counts.
 * jumpBehavior reads the live media query at jump
 * time, so toggling the OS setting takes effect
 * without a reload. */
function scrollMotionPlan(reduced) {
  return reduced === true ? "auto" : "smooth";
}
function jumpBehavior() {
  var reduced = false;
  try {
    reduced = typeof window !== "undefined" &&
      !!window.matchMedia &&
      window.matchMedia(
        "(prefers-reduced-motion: reduce)").matches;
  } catch (e) { reduced = false; }
  return scrollMotionPlan(reduced);
}
/* motion:end */
/* textdir:start - pure text-direction logic,
 * node-tested by extraction, identical in both
 * UIs. Right-to-left words rendered left-to-right
 * in both UIs: Arabic, Hebrew, Urdu or Persian
 * messages, and typing them in the composer or an
 * edit box, sat on the wrong side with end
 * punctuation and numbers at the wrong end. The
 * plan names the direction of the first strong
 * character, skipping digits, emoji, punctuation
 * and other neutrals; junk and directionless text
 * name nothing and never flip a surface.
 * Framed surfaces (quote block, reply bar, media
 * caption, lightbox caption, panel and list-row
 * labels) carry an English
 * frame around the user's words, so their
 * direction comes from the words first and only
 * falls back to the frame when the words carry
 * no strong character. Rich blocks (paragraph,
 * heading, quote, list item, table cell) each
 * take the direction of their own words, so a
 * mixed-direction message renders every block on
 * its own side instead of inheriting the body's
 * single direction. Scripts beyond the BMP
 * (Adlam, Hanifi Rohingya, Old Hungarian and the
 * other astral right-to-left scripts, Deseret and
 * kin on the left) count too: the scan walks code
 * points, not UTF-16 halves, so an astral letter
 * is the first strong character it looks like
 * instead of being skipped for whatever follows. */
function textDirStrong(code) {
  if (code === 0x200F) return "rtl";
  if (code === 0x200E) return "ltr";
  if (code >= 0x0590 && code <= 0x08FF &&
      !(code >= 0x0660 && code <= 0x0669) &&
      !(code >= 0x06F0 && code <= 0x06F9) &&
      !(code >= 0x07C0 && code <= 0x07C9))
    return "rtl";
  if (code >= 0xFB1D && code <= 0xFDFF) return "rtl";
  if (code >= 0xFE70 && code <= 0xFEFC) return "rtl";
  if ((code >= 0x10840 && code <= 0x10855) ||
      (code >= 0x10860 && code <= 0x1087F) ||
      (code >= 0x10880 && code <= 0x1089F) ||
      (code >= 0x108E0 && code <= 0x108FF) ||
      (code >= 0x10900 && code <= 0x1091F) ||
      (code >= 0x10920 && code <= 0x1093F) ||
      (code >= 0x10A60 && code <= 0x10A7F) ||
      (code >= 0x10A80 && code <= 0x10A9F) ||
      (code >= 0x10B40 && code <= 0x10B5F) ||
      (code >= 0x10B60 && code <= 0x10B7F) ||
      (code >= 0x10C00 && code <= 0x10C4F) ||
      (code >= 0x10C80 && code <= 0x10CFF) ||
      (code >= 0x10D00 && code <= 0x10D8F) ||
      (code >= 0x10E80 && code <= 0x10EBF) ||
      (code >= 0x10F30 && code <= 0x10F6F) ||
      (code >= 0x10F70 && code <= 0x10FAF) ||
      (code >= 0x10FB0 && code <= 0x10FDF) ||
      (code >= 0x10FE0 && code <= 0x10FFF) ||
      (code >= 0x1E900 && code <= 0x1E95F &&
       !(code >= 0x1E950 && code <= 0x1E959)) ||
      (code >= 0x1EE00 && code <= 0x1EEFF))
    return "rtl";
  if ((code >= 0x41 && code <= 0x5A) ||
      (code >= 0x61 && code <= 0x7A) ||
      (code >= 0x00C0 && code <= 0x024F) ||
      (code >= 0x0370 && code <= 0x058F) ||
      (code >= 0x0900 && code <= 0x1FFF) ||
      (code >= 0x3040 && code <= 0x30FF) ||
      (code >= 0x3400 && code <= 0x9FFF) ||
      (code >= 0xAC00 && code <= 0xD7AF) ||
      (code >= 0xF900 && code <= 0xFAFF) ||
      (code >= 0xFF21 && code <= 0xFF5A) ||
      (code >= 0x10000 && code <= 0x100FA) ||
      (code >= 0x10300 && code <= 0x1034F) ||
      (code >= 0x10380 && code <= 0x1039F) ||
      (code >= 0x10400 && code <= 0x104AF) ||
      (code >= 0x104B0 && code <= 0x104FF) ||
      (code >= 0x10500 && code <= 0x105BF) ||
      (code >= 0x10600 && code <= 0x1077F) ||
      (code >= 0x10800 && code <= 0x1083F) ||
      (code >= 0x11800 && code <= 0x1184F) ||
      (code >= 0x18800 && code <= 0x18AFF) ||
      (code >= 0x20000 && code <= 0x2FA1F))
    return "ltr";
  return "";
}
function textDirPlan(text) {
  if (typeof text !== "string") return "";
  var n = Math.min(text.length, 4000);
  for (var i = 0; i < n;) {
    var code = text.codePointAt(i);
    var dir = textDirStrong(code);
    if (dir) return dir;
    i += code > 0xFFFF ? 2 : 1;
  }
  return "";
}
function framedDirPlan(words, frame) {
  var dir = textDirPlan(words);
  if (dir) return dir;
  return textDirPlan(frame);
}
/* textdir:end */
/* longmsg:start \u2014 pure long-message
 * collapse logic, node-tested by extraction,
 * identical in both UIs. Long messages
 * rendered in full with no collapse: a 20k
 * reply buried the transcript. Over 1500
 * characters or 24 lines a message renders
 * collapsed behind a Show more toggle naming
 * its size; short messages and junk never
 * collapse. The expanded choice is keyed by
 * entry so it survives rebuilds, and search
 * or deep-link jumps expand their target so
 * a highlighted match is never clipped. A
 * long media caption collapses the same way,
 * keyed per media under its entry so the
 * attachments of one entry toggle apart while
 * an entry jump still opens its captions. */
var LONG_MSG_CHARS = 1500;
var LONG_MSG_LINES = 24;
function longMsgNum(n) {
  return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}
function longMsgPlan(text) {
  if (typeof text !== "string")
    return { collapsible: false, chars: 0, lines: 0,
      moreLabel: "", lessLabel: "Show less" };
  var lines = text.split(String.fromCharCode(10)).length;
  var collapsible = text.length > LONG_MSG_CHARS ||
    lines > LONG_MSG_LINES;
  return { collapsible: collapsible,
    chars: text.length, lines: lines,
    moreLabel: collapsible ?
      "Show more \u2014 " + longMsgNum(text.length) +
        " characters" : "",
    lessLabel: "Show less" };
}
function longMsgKey(entry, suffix) {
  if (!entry || typeof entry !== "object") return "";
  var base = "";
  var id = entry.id;
  if (typeof id === "string" &&
      /^[A-Za-z0-9_-]{1,128}$/.test(id) &&
      id !== "__proto__" && id !== "constructor" &&
      id !== "prototype")
    base = "id:" + id;
  else if (typeof entry.seq === "number" &&
      isFinite(entry.seq) && entry.seq > 0)
    base = "seq:" + Math.floor(entry.seq);
  else {
    var cid = entry.client_id;
    if (typeof cid === "string" &&
        /^[A-Za-z0-9_-]{1,128}$/.test(cid))
      base = "client:" + cid;
  }
  if (!base || typeof suffix !== "string") return base;
  var clean = suffix.replace(/[^A-Za-z0-9_-]/g, "")
    .slice(0, 64);
  return clean ? base + ":cap:" + clean : base;
}
/* longmsg:end */
/* prefsync:start — pure preferences-sync logic,
 * node-tested by extraction, identical in both
 * UIs. Theme, text size and audio speed sync
 * through Devon as whitelisted choices only;
 * unset (null) is distinct from an explicit
 * choice of the defaults, so a browser that
 * never chose cannot overwrite another
 * device's choices on first sync. */
var PREFERENCE_THEMES = ["auto", "light", "dark"];
var PREFERENCE_TEXT_SIZES =
  ["small", "default", "large", "xlarge"];
var PREFERENCE_AUDIO_SPEEDS = [0.75, 1, 1.25, 1.5, 2];
function preferenceDefaults() {
  return {theme: "auto", text_size: "default",
    audio_speed: 1};
}
function cleanPreferencePartial(raw) {
  /* One partial update, or null: every field
   * present must be a whitelisted choice, so
   * junk or credential-shaped text never
   * queues, crosses or is echoed. */
  if (!raw || typeof raw !== "object" ||
      Array.isArray(raw)) return null;
  var out = {};
  if ("theme" in raw) {
    if (PREFERENCE_THEMES.indexOf(raw.theme) < 0)
      return null;
    out.theme = raw.theme;
  }
  if ("text_size" in raw) {
    if (PREFERENCE_TEXT_SIZES.indexOf(
        raw.text_size) < 0) return null;
    out.text_size = raw.text_size;
  }
  if ("audio_speed" in raw) {
    if (typeof raw.audio_speed !== "number" ||
        PREFERENCE_AUDIO_SPEEDS.indexOf(
          raw.audio_speed) < 0) return null;
    out.audio_speed = raw.audio_speed;
  }
  return Object.keys(out).length ? out : null;
}
function cleanPreferences(raw) {
  /* A full synced choice, or null for unset /
   * anything malformed — never a guess. */
  if (raw === null || raw === undefined)
    return null;
  var partial = cleanPreferencePartial(raw);
  if (!partial || !("theme" in partial) ||
      !("text_size" in partial) ||
      !("audio_speed" in partial)) return null;
  return partial;
}
function cleanPreferenceOps(raw) {
  /* Pending changes queued while Devon is
   * unreachable, merged last-wins per field
   * into at most one atomic update. */
  var merged = {};
  if (!Array.isArray(raw)) return [];
  raw.forEach(function (op) {
    var clean = cleanPreferencePartial(op);
    if (!clean) return;
    Object.keys(clean).forEach(function (key) {
      merged[key] = clean[key];
    });
  });
  return Object.keys(merged).length ? [merged] : [];
}
function applyPreferenceOps(base, ops) {
  var out = cleanPreferences(base) ||
    preferenceDefaults();
  cleanPreferenceOps(ops).forEach(function (op) {
    Object.keys(op).forEach(function (key) {
      out[key] = op[key];
    });
  });
  return out;
}
function preferenceOpsAfterFlush(ops, sent) {
  /* Drop only fields the flush actually
   * carried; a newer change made while the
   * request was in flight stays queued. */
  var current = cleanPreferenceOps(ops)[0] || {};
  var carried = cleanPreferencePartial(sent) || {};
  var out = {};
  Object.keys(current).forEach(function (key) {
    if (current[key] !== carried[key])
      out[key] = current[key];
  });
  return Object.keys(out).length ? [out] : [];
}
function preferenceSeedPlan(synced, local) {
  /* First sync: seed an unset synced choice
   * from this browser only when it holds a
   * non-default choice (defaults alone prove
   * no choice was made). A synced choice is
   * adopted as-is — a stale browser never
   * overwrites another device's. */
  if (cleanPreferences(synced)) return [];
  var mine = cleanPreferences(local);
  if (!mine) return [];
  var d = preferenceDefaults();
  if (mine.theme === d.theme &&
      mine.text_size === d.text_size &&
      mine.audio_speed === d.audio_speed)
    return [];
  return [mine];
}
function preferencesNoteText() {
  return "Theme, text size and audio speed " +
    "synced through Devon — the same choices " +
    "on every device. Changes made while " +
    "Devon is unreachable stay in this " +
    "browser and sync when it answers.";
}
/* prefsync:end */
/* notifysync:start — pure notification-want
 * sync logic, node-tested by extraction,
 * identical in both UIs. The want (notify me)
 * syncs through Devon; browser permission
 * never does — it is per-browser and can only
 * be granted here, from an explicit tap.
 * Unset (null) is distinct from an explicit
 * off, so a browser that never chose cannot
 * turn another device off. */
function cleanNotifyWant(raw) {
  return raw === true || raw === false
    ? raw : null;
}
function cleanNotifyOps(raw) {
  /* Pending changes queued while Devon is
   * unreachable, merged last-wins into at
   * most one update; junk never queues. */
  var merged = null;
  if (!Array.isArray(raw)) return [];
  raw.forEach(function (op) {
    if (op && typeof op === "object" &&
        (op.notify === true ||
         op.notify === false))
      merged = {notify: op.notify};
  });
  return merged ? [merged] : [];
}
function applyNotifyOps(base, ops) {
  var clean = cleanNotifyOps(ops);
  return clean.length ? clean[0].notify
    : cleanNotifyWant(base);
}
function notifyOpsAfterFlush(ops, sent) {
  /* Drop only what the flush carried; a newer
   * change made in flight stays queued. */
  var current = cleanNotifyOps(ops);
  if (!current.length || !sent ||
      current[0].notify === sent.notify)
    return [];
  return current;
}
function notifySeedPlan(synced, legacyOn) {
  /* First sync: seed an unset synced want
   * only from a browser that had it on (off
   * or absent proves no choice — a denied
   * prompt also wrote off). A synced want is
   * adopted as-is. */
  if (cleanNotifyWant(synced) !== null)
    return [];
  return legacyOn ? [{notify: true}] : [];
}
function notifySyncStatus(want, supported,
                          permission) {
  if (!supported) {
    return want
      ? "Wanted on your devices, but " +
        "browser notifications are not " +
        "supported in this browser — the " +
        "unread count and tab title still " +
        "work here. Untick to turn off " +
        "everywhere."
      : "Browser notifications are not " +
        "supported in this browser — " +
        "ticking still syncs the choice " +
        "to your other devices. The " +
        "unread count and tab title " +
        "still work.";
  }
  if (permission === "denied") {
    return want
      ? "Wanted on your devices, but " +
        "notifications are blocked for " +
        "this site in this browser — " +
        "allow them in site settings to " +
        "use this here. Untick to turn " +
        "off everywhere."
      : "Notifications are blocked for " +
        "this site in this browser — " +
        "ticking still syncs the choice " +
        "to your other devices; allow " +
        "them in site settings to use " +
        "this here.";
  }
  if (want && permission === "granted") {
    return "On — Devon notifies only " +
      "while this tab is hidden. The " +
      "choice is synced to your other " +
      "devices; each browser still " +
      "needs its own permission.";
  }
  if (want) {
    return "Wanted on your devices — " +
      "this browser has not allowed " +
      "notifications yet. Allow in " +
      "this browser to be notified " +
      "here; untick to turn off " +
      "everywhere.";
  }
  return "Off everywhere — turn on to " +
    "be notified while this tab is " +
    "hidden. The choice syncs to your " +
    "other devices; each browser " +
    "still needs its own permission.";
}
/* notifysync:end */
/* readsync:start — pure read-state sync
 * logic, node-tested by extraction,
 * identical in both UIs. The read seq (the
 * newest synced entry this owner has seen)
 * syncs through Devon as a number only, so
 * reading on one device clears the unread
 * count on every device. It only ever moves
 * forward (max-merge): a stale device can
 * never make a read message unread again.
 * Unset (null) is distinct from 0 (nothing
 * read yet is not a choice to sync). */
function cleanReadSeq(raw) {
  return typeof raw === "number" &&
    isFinite(raw) && Math.floor(raw) === raw &&
    raw >= 0 && raw <= 9007199254740991
    ? raw : null;
}
function cleanReadOps(raw) {
  /* Pending advances queued while Devon is
   * unreachable, merged to the furthest
   * read; junk never queues, and 0 (nothing
   * read) is not an advance. */
  var merged = null;
  if (!Array.isArray(raw)) return [];
  raw.forEach(function (op) {
    if (op && typeof op === "object") {
      var seq = cleanReadSeq(op.read_seq);
      if (seq !== null && seq > 0 &&
          (merged === null || seq > merged))
        merged = seq;
    }
  });
  return merged === null ? []
    : [{read_seq: merged}];
}
function applyReadOps(base, ops) {
  var clean = cleanReadOps(ops);
  var seq = cleanReadSeq(base) || 0;
  if (clean.length && clean[0].read_seq > seq)
    seq = clean[0].read_seq;
  return seq;
}
function readOpsAfterFlush(ops, sent) {
  /* Drop only what the flush carried; a
   * further advance made in flight stays
   * queued. */
  var current = cleanReadOps(ops);
  if (!current.length || !sent ||
      current[0].read_seq <=
        (cleanReadSeq(sent.read_seq) || 0))
    return [];
  return current;
}
function readSeedPlan(synced, legacy) {
  /* First sync: this browser's pre-sync
   * read seq seeds an unset synced seq, and
   * a further legacy read merges forward
   * over a lower synced seq — reading more
   * here is never lost, and a lower legacy
   * value never pulls the synced seq back. */
  var base = cleanReadSeq(synced) || 0;
  var local = cleanReadSeq(legacy) || 0;
  return local > base ? [{read_seq: local}] : [];
}
/* readsync:end */
/* theme:start — pure theme logic, node-tested by extraction,
 * identical in both UIs. The choice is auto/light/dark; auto
 * follows the operating system (prefers-color-scheme) live.
 * Anything stored that is not one of those three reads as
 * auto, never as a guessed theme. */
function themeChoice(raw) {
  return raw === "light" || raw === "dark" || raw === "auto"
    ? raw : "auto";
}
function themeResolve(choice, systemDark) {
  var c = themeChoice(choice);
  return c === "auto" ? (systemDark ? "dark" : "light") : c;
}
function themeNext(choice) {
  var c = themeChoice(choice);
  return c === "auto" ? "light" : c === "light" ? "dark" : "auto";
}
function themeLabel(choice, systemDark) {
  var c = themeChoice(choice);
  if (c === "auto") {
    return "Theme: Auto (" + themeResolve(c, systemDark) + ")";
  }
  return "Theme: " + (c === "light" ? "Light" : "Dark");
}
/* Browser chrome (mobile address bar / installed-app
 * title bar) follows the resolved theme's page
 * background, so a dark Devon never sits under a white
 * bar or a light Devon under a black one. Each UI
 * passes its own --bg pair; junk never reaches the
 * meta tag. */
function themeChromeColor(resolved, darkBg, lightBg) {
  function hex(v) {
    return typeof v === "string" &&
      /^#[0-9a-fA-F]{6}$/.test(v) ? v : null;
  }
  if (resolved === "light") {
    return hex(lightBg) || hex(darkBg) || "#f4f5f8";
  }
  return hex(darkBg) || hex(lightBg) || "#101418";
}
/* theme:end */
/* shortcuts:start — pure keyboard-shortcut logic, node-tested
 * by extraction, identical in both UIs. Only the documented
 * bindings below fire: Ctrl/Cmd+K and Ctrl/Cmd+/ work while
 * typing (that is their point); plain "?" never fires while
 * typing in an input, textarea, select or editable element;
 * nothing fires during IME composition or with Alt held.
 * Escape is reported here and layered by the DOM wiring,
 * which closes only the topmost open layer. */
var SHORTCUT_BINDINGS = [
  ["Ctrl/Cmd + K", "Focus transcript search"],
  ["Ctrl/Cmd + /  or  ?", "Show or hide this shortcuts list"],
  ["Esc", "Close the topmost open layer (this list, settings, " +
    "image viewer, emoji picker, slash suggestions, open " +
    "panel), cancel " +
    "a pending reply, or clear search"],
  ["Enter", "Send the message (in the composer)"],
  ["Shift + Enter", "New line in the composer"],
  ["Enter / Shift + Enter", "Next / previous search match " +
    "(in the search box)"],
  ["/", "Slash-command suggestions (at the start of the " +
    "composer); arrow keys move, Tab or Enter completes " +
    "without sending"],
  ["Arrow keys", "Move in the emoji grid; previous / next " +
    "image in the image viewer"]
];
function shortcutAction(ev, ctx) {
  if (!ev || typeof ev.key !== "string") return null;
  var c = ctx || {};
  if (c.composing || ev.isComposing) return null;
  if (ev.altKey) return null;
  var mod = !!(ev.ctrlKey || ev.metaKey);
  if (ev.key === "Escape" && !mod) return "escape";
  if (mod && !ev.shiftKey &&
      (ev.key === "k" || ev.key === "K")) {
    return c.overlay ? null : "search";
  }
  if (mod && (ev.key === "/" || ev.key === "?")) {
    return c.blocked ? null : "help";
  }
  if (!mod && ev.key === "?" && !c.typing && !c.overlay) {
    return "help";
  }
  return null;
}
function shortcutTypingTarget(tag, editable) {
  if (editable) return true;
  var t = String(tag || "").toUpperCase();
  return t === "INPUT" || t === "TEXTAREA" || t === "SELECT";
}
/* shortcuts:end */
/* panel-nav:start — pure panel-navigation logic, node-tested
 * by extraction, identical in both UIs. Panels stack in the
 * order they were opened; Escape closes the panel holding
 * focus, else the topmost open panel, and never yanks focus
 * out of the composer or transcript search while typing
 * outside a panel. Opening a panel moves focus into it;
 * closing the panel that held focus returns focus to its
 * toggle. Unknown or duplicate keys never enter the stack. */
var PANEL_NAV_KEYS = ["saved", "remind", "gallery", "links",
  "code", "reactions", "threads", "outbox", "undelivered",
  "edited", "quoted", "voice", "documents", "images",
  "video", "home", "attachments", "activity", "pending",
  "marks", "conversation", "content", "stats"];
var PANEL_NAV_TITLES = {saved: "Saved", remind: "Reminders",
  gallery: "Gallery", links: "Links", code: "Code",
  reactions: "Reactions", threads: "Threads",
  outbox: "Outbox", undelivered: "Undelivered",
  edited: "Edited & deleted", quoted: "Quoted",
  voice: "Voice", documents: "Documents", images: "Images",
  video: "Video", home: "Home", attachments: "Attachments",
  activity: "Activity", pending: "Pending", marks: "Marks",
  conversation: "Conversation", content: "Content",
  stats: "Stats"};
function panelNavClean(stack) {
  var out = [];
  if (!Array.isArray(stack)) return out;
  stack.forEach(function (key) {
    if (PANEL_NAV_KEYS.indexOf(key) >= 0 &&
        out.indexOf(key) < 0) out.push(key);
  });
  return out.slice(0, PANEL_NAV_KEYS.length);
}
function panelNavSync(stack, openKeys) {
  var open = panelNavClean(openKeys);
  var out = panelNavClean(stack).filter(function (key) {
    return open.indexOf(key) >= 0;
  });
  open.forEach(function (key) {
    if (out.indexOf(key) < 0) out.push(key);
  });
  return out;
}
function panelNavReconcile(stack, openKeys, focusKey) {
  var before = panelNavClean(stack);
  var after = panelNavSync(before, openKeys);
  var opened = after.filter(function (key) {
    return before.indexOf(key) < 0;
  });
  var closed = before.filter(function (key) {
    return after.indexOf(key) < 0;
  });
  var focus = null;
  if (opened.length) {
    focus = "panel:" + opened[opened.length - 1];
  } else if (focusKey && closed.indexOf(focusKey) >= 0) {
    focus = "toggle:" + focusKey;
  }
  return {stack: after, opened: opened, closed: closed,
    focus: focus};
}
function panelNavEscapeTarget(stack, ctx) {
  var s = panelNavClean(stack);
  if (!s.length) return null;
  var c = ctx || {};
  var focusKey = PANEL_NAV_KEYS.indexOf(c.focusKey) >= 0
    ? c.focusKey : null;
  if (c.typing && !focusKey) return null;
  var key = focusKey && s.indexOf(focusKey) >= 0
    ? focusKey : s[s.length - 1];
  return {key: key,
    stack: s.filter(function (k) { return k !== key; }),
    focus: "toggle:" + key};
}
function panelNavLabel(stack) {
  var s = panelNavClean(stack);
  if (!s.length) return "No panels open";
  var top = PANEL_NAV_TITLES[s[s.length - 1]];
  return s.length + (s.length === 1 ? " panel" : " panels") +
    " open — Esc closes " + top +
    (s.length === 1 ? "" : " (topmost)");
}
/* panel-nav:end */
/* panel-deeplink:start — pure panel deep-link logic,
 * node-tested by extraction, identical in both UIs.
 * The open panel stack lives in the hash as
 * #/chat/panel/<key>,<key> in open order (plain
 * #/chat when none), so a copied or bookmarked link
 * reopens the same panels. Only known panel keys
 * ever enter or leave the hash — no message words,
 * search text, descriptors or credentials — and
 * unknown, duplicate or junk segments are dropped
 * and counted, never guessed at. Panels belong to
 * the chat view only; other views carry none. */
function panelDeepLinkHash(stack) {
  var s = panelNavClean(stack);
  return s.length ? "#/chat/panel/" + s.join(",")
    : "#/chat";
}
function panelDeepLinkParse(hash) {
  var raw = typeof hash === "string" ? hash : "";
  var parts = raw.replace(/^#\/?/, "").split("/");
  var view = parts[0] || "chat";
  var panels = [];
  var dropped = 0;
  for (var i = 1; i < parts.length; i++) {
    if (parts[i] === "panel") {
      var keys = typeof parts[i + 1] === "string" &&
        parts[i + 1] ? parts[i + 1].split(",") : [];
      if (view === "chat" && !panels.length) {
        panels = panelNavClean(keys);
        dropped += keys.length - panels.length;
      } else {
        dropped++;
      }
      i++;
      continue;
    }
    if (parts[i] === "msg" ||
        parts[i] === "thread" ||
        parts[i] === "search" ||
        parts[i] === "settings" ||
        parts[i] === "session" ||
        parts[i] === "account" ||
        parts[i] === "part") { i++; continue; }
    if (parts[i]) dropped++;
  }
  return {view: view, panels: panels, dropped: dropped};
}
function panelDeepLinkSame(a, b) {
  var x = panelNavClean(a);
  var y = panelNavClean(b);
  if (x.length !== y.length) return false;
  for (var i = 0; i < x.length; i++) {
    if (x[i] !== y[i]) return false;
  }
  return true;
}
/* panel-deeplink:end */
/* msg-deeplink:start — pure message deep-link logic,
 * node-tested by extraction, identical in both UIs.
 * A synced message lives in the hash as
 * #/chat/msg/<entry-id>, composed after any open
 * panels (#/chat/panel/home/msg/<entry-id>) so panel
 * and message links never clobber each other. Only a
 * clean entry id (the same shape the transcript
 * cleaner keeps) ever enters or leaves the hash — no
 * message words, descriptors or credentials — and
 * junk, duplicate or credential-shaped segments are
 * dropped and counted, never echoed. The link only
 * jumps within the retained transcript window; an
 * older or cleared message is named as missing, not
 * invented. */
function msgDeepLinkCleanId(id) {
  return typeof id === "string" &&
    /^[A-Za-z0-9_-]{1,128}$/.test(id) ? id : "";
}
function msgDeepLinkEntryId(entry) {
  if (!entry || entry.deleted === true ||
      entry.queued === true ||
      entry.undelivered === true) return "";
  return msgDeepLinkCleanId(entry.id);
}
function msgDeepLinkHash(stack, id) {
  var base = panelDeepLinkHash(stack);
  var clean = msgDeepLinkCleanId(id);
  return clean ? base + "/msg/" + clean : base;
}
function msgDeepLinkParse(hash) {
  var raw = typeof hash === "string" ? hash : "";
  var parts = raw.replace(/^#\/?/, "").split("/");
  var view = parts[0] || "chat";
  var msg = "";
  var dropped = 0;
  var msgDropped = false;
  for (var i = 1; i < parts.length; i++) {
    if (parts[i] === "panel" ||
        parts[i] === "thread" ||
        parts[i] === "search" ||
        parts[i] === "settings" ||
        parts[i] === "session" ||
        parts[i] === "account" ||
        parts[i] === "part") { i++; continue; }
    if (parts[i] === "msg") {
      var clean = msgDeepLinkCleanId(parts[i + 1]);
      if (view === "chat" && clean && !msg) {
        msg = clean;
      } else {
        dropped++;
        msgDropped = true;
      }
      i++;
      continue;
    }
    if (parts[i]) dropped++;
  }
  return {view: view, msg: msg, dropped: dropped,
    msgDropped: msgDropped};
}
function msgDeepLinkUrl(origin, pathname, stack, id) {
  var path = typeof pathname === "string" &&
    pathname.charAt(0) === "/" ? pathname : "/";
  path = path.split("?")[0].split("#")[0] || "/";
  var prefix = typeof origin === "string" &&
    /^https?:\/\/[^\/?#]+$/.test(origin) ? origin : "";
  return prefix + path + msgDeepLinkHash(stack, id);
}
function msgDeepLinkFeedback(ok) {
  return ok ? "Link copied" :
    "Copy failed — copy the address bar link";
}
function msgDeepLinkMissingText() {
  return "That message is not in this browser's " +
    "retained transcript window yet — if it syncs " +
    "here, this link will jump to it; older or " +
    "cleared messages will not appear.";
}
function msgDeepLinkInvalidText() {
  return "That message link was not valid, so it " +
    "was dropped from the address.";
}
/* msg-deeplink:end */
/* thread-deeplink:start — pure thread deep-link
 * logic, node-tested by extraction, identical in
 * both UIs. An open reply thread lives in the hash
 * as #/chat/thread/<focus-id>, composed after any
 * open panels and message
 * (#/chat/panel/home/msg/<id>/thread/<id>) so panel,
 * message and thread links never clobber each other.
 * Only a clean focus id (the same shape the
 * transcript cleaner keeps) ever enters or leaves
 * the hash — no message words, descriptors or
 * credentials — and junk, duplicate or
 * credential-shaped segments are dropped and
 * counted, never echoed. The link only opens within
 * the retained transcript window; an older or
 * cleared focus is named as missing, not invented. */
function threadDeepLinkCleanId(id) {
  return msgDeepLinkCleanId(id);
}
function threadDeepLinkEntryId(entry) {
  if (!entry || entry.queued === true ||
      entry.undelivered === true) return "";
  return threadDeepLinkCleanId(entry.id);
}
function threadDeepLinkHash(stack, msgId, threadId) {
  var base = msgDeepLinkHash(stack, msgId);
  var clean = threadDeepLinkCleanId(threadId);
  return clean ? base + "/thread/" + clean : base;
}
function threadDeepLinkParse(hash) {
  var raw = typeof hash === "string" ? hash : "";
  var parts = raw.replace(/^#\/?/, "").split("/");
  var view = parts[0] || "chat";
  var thread = "";
  var dropped = 0;
  var threadDropped = false;
  for (var i = 1; i < parts.length; i++) {
    if (parts[i] === "panel" || parts[i] === "msg" ||
        parts[i] === "search" ||
        parts[i] === "settings" ||
        parts[i] === "session" ||
        parts[i] === "account" ||
        parts[i] === "part") {
      i++;
      continue;
    }
    if (parts[i] === "thread") {
      var clean = threadDeepLinkCleanId(parts[i + 1]);
      if (view === "chat" && clean && !thread) {
        thread = clean;
      } else {
        dropped++;
        threadDropped = true;
      }
      i++;
      continue;
    }
    if (parts[i]) dropped++;
  }
  return {view: view, thread: thread,
    dropped: dropped, threadDropped: threadDropped};
}
function threadDeepLinkUrl(origin, pathname, stack,
    msgId, threadId) {
  var path = typeof pathname === "string" &&
    pathname.charAt(0) === "/" ? pathname : "/";
  path = path.split("?")[0].split("#")[0] || "/";
  var prefix = typeof origin === "string" &&
    /^https?:\/\/[^\/?#]+$/.test(origin) ? origin : "";
  return prefix + path +
    threadDeepLinkHash(stack, msgId, threadId);
}
function threadDeepLinkFeedback(ok) {
  return ok ? "Thread link copied" :
    "Copy failed — copy the address bar link";
}
function threadDeepLinkMissingText() {
  return "That thread's message is not in this " +
    "browser's retained transcript window yet — if " +
    "it syncs here, this link will open its thread; " +
    "older or cleared messages will not appear.";
}
function threadDeepLinkInvalidText() {
  return "That thread link was not valid, so it " +
    "was dropped from the address.";
}
/* thread-deeplink:end */
/* search-deeplink:start — pure search deep-link
 * logic, node-tested by extraction, identical in
 * both UIs. The transcript search lives in the hash
 * as #/chat/search/<encoded-query> with optional
 * whitelisted filter tokens after a tilde
 * (role-you, media, saved, pinned, date-week,
 * date-custom, from-YYYY-MM-DD, to-YYYY-MM-DD),
 * composed after any open panels, message and
 * thread so no deep link clobbers another. The
 * query is the owner's own search words, encoded;
 * a credential-shaped query (token=, password:,
 * secret=, api key=, bearer= and kin) or one with
 * control characters never enters or leaves the
 * hash — it is dropped and named, never echoed.
 * Unknown filter tokens are dropped and counted.
 * The link only searches the retained transcript
 * window; it never claims older or cleared
 * messages. */
function searchDeepLinkCleanQuery(raw) {
  if (typeof raw !== "string") return "";
  var q = raw.trim().slice(0, 200);
  for (var i = 0; i < q.length; i++) {
    var c = q.charCodeAt(i);
    if (c < 32 || c === 127) return "";
  }
  if (/(token|password|passwd|secret|api[-_ ]?key|authorization|bearer|cookie|session)\s*[:=]/i
      .test(q)) return "";
  return q;
}
function searchDeepLinkCleanDay(raw) {
  if (typeof raw !== "string") return "";
  var day = raw.trim();
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return "";
  var d = new Date(day + "T00:00:00Z");
  if (isNaN(d.getTime()) ||
      d.toISOString().slice(0, 10) !== day) return "";
  return day;
}
function searchDeepLinkCleanFilters(raw) {
  var f = { role: "all", media: false, saved: false,
    pinned: false, date: "all", from: "", to: "" };
  if (!raw || typeof raw !== "object") return f;
  if (raw.role === "you" || raw.role === "devon") {
    f.role = raw.role;
  }
  f.media = raw.media === true;
  f.saved = raw.saved === true;
  f.pinned = raw.pinned === true;
  if (raw.date === "today" || raw.date === "yesterday" ||
      raw.date === "week" || raw.date === "custom") {
    f.date = raw.date;
  }
  f.from = searchDeepLinkCleanDay(raw.from);
  f.to = searchDeepLinkCleanDay(raw.to);
  if (f.from && f.to && f.from > f.to) {
    var swap = f.from; f.from = f.to; f.to = swap;
  }
  if (f.date !== "custom") { f.from = ""; f.to = ""; }
  return f;
}
function searchDeepLinkFiltersActive(raw) {
  var f = searchDeepLinkCleanFilters(raw);
  return f.role !== "all" || f.media || f.saved ||
    f.pinned || (f.date === "custom"
      ? !!(f.from || f.to) : f.date !== "all");
}
function searchDeepLinkActive(query, filters) {
  return !!searchDeepLinkCleanQuery(query) ||
    searchDeepLinkFiltersActive(filters);
}
function searchDeepLinkTokens(raw) {
  var f = searchDeepLinkCleanFilters(raw);
  var out = [];
  if (f.role !== "all") out.push("role-" + f.role);
  if (f.media) out.push("media");
  if (f.saved) out.push("saved");
  if (f.pinned) out.push("pinned");
  if (f.date === "custom") {
    if (f.from || f.to) {
      out.push("date-custom");
      if (f.from) out.push("from-" + f.from);
      if (f.to) out.push("to-" + f.to);
    }
  } else if (f.date !== "all") {
    out.push("date-" + f.date);
  }
  return out;
}
function searchDeepLinkSegment(query, filters) {
  var q = searchDeepLinkCleanQuery(query);
  var tokens = searchDeepLinkTokens(filters);
  if (!q && !tokens.length) return "";
  var enc = encodeURIComponent(q)
    .replace(/~/g, "%7E");
  return "/search/" + enc +
    (tokens.length ? "~" + tokens.join(",") : "");
}
function searchDeepLinkHash(stack, msgId, threadId,
    query, filters) {
  return threadDeepLinkHash(stack, msgId, threadId) +
    searchDeepLinkSegment(query, filters);
}
function searchDeepLinkParse(hash) {
  var raw = typeof hash === "string" ? hash : "";
  var parts = raw.replace(/^#\/?/, "").split("/");
  var view = parts[0] || "chat";
  var query = "";
  var filters = searchDeepLinkCleanFilters(null);
  var seen = false;
  var dropped = 0;
  var searchDropped = false;
  for (var i = 1; i < parts.length; i++) {
    if (parts[i] === "panel" || parts[i] === "msg" ||
        parts[i] === "thread" ||
        parts[i] === "settings" ||
        parts[i] === "session" ||
        parts[i] === "account" ||
        parts[i] === "part") { i++; continue; }
    if (parts[i] === "search") {
      var seg = typeof parts[i + 1] === "string"
        ? parts[i + 1] : "";
      if (view !== "chat" || seen || !seg) {
        dropped++;
        searchDropped = true;
        i++;
        continue;
      }
      seen = true;
      var tilde = seg.indexOf("~");
      var enc = tilde >= 0 ? seg.slice(0, tilde) : seg;
      var tokenText = tilde >= 0
        ? seg.slice(tilde + 1) : "";
      var decoded = "";
      try {
        decoded = decodeURIComponent(enc);
      } catch (e) {
        dropped++;
        searchDropped = true;
      }
      if (decoded) {
        query = searchDeepLinkCleanQuery(decoded);
        if (!query) {
          dropped++;
          searchDropped = true;
        }
      }
      var f = { role: "all", media: false,
        saved: false, pinned: false, date: "all",
        from: "", to: "" };
      if (tokenText) {
        tokenText.split(",").forEach(function (tok) {
          if (tok === "role-you" ||
              tok === "role-devon") {
            f.role = tok.slice(5);
          } else if (tok === "media" ||
              tok === "saved" || tok === "pinned") {
            f[tok] = true;
          } else if (tok === "date-today" ||
              tok === "date-yesterday" ||
              tok === "date-week" ||
              tok === "date-custom") {
            f.date = tok.slice(5);
          } else if (tok.indexOf("from-") === 0 &&
              searchDeepLinkCleanDay(tok.slice(5))) {
            f.from = tok.slice(5);
            f.date = "custom";
          } else if (tok.indexOf("to-") === 0 &&
              searchDeepLinkCleanDay(tok.slice(3))) {
            f.to = tok.slice(3);
            f.date = "custom";
          } else if (tok) {
            dropped++;
            searchDropped = true;
          }
        });
      }
      filters = searchDeepLinkCleanFilters(f);
      i++;
      continue;
    }
    if (parts[i]) dropped++;
  }
  return { view: view, query: query, filters: filters,
    active: searchDeepLinkActive(query, filters),
    dropped: dropped, searchDropped: searchDropped };
}
function searchDeepLinkSame(query, filters,
    otherQuery, otherFilters) {
  if (searchDeepLinkCleanQuery(query) !==
      searchDeepLinkCleanQuery(otherQuery)) {
    return false;
  }
  return searchDeepLinkTokens(filters).join(",") ===
    searchDeepLinkTokens(otherFilters).join(",");
}
function searchDeepLinkUrl(origin, pathname, stack,
    msgId, threadId, query, filters) {
  var path = typeof pathname === "string" &&
    pathname.charAt(0) === "/" ? pathname : "/";
  path = path.split("?")[0].split("#")[0] || "/";
  var prefix = typeof origin === "string" &&
    /^https?:\/\/[^\/?#]+$/.test(origin) ? origin : "";
  return prefix + path + searchDeepLinkHash(stack,
    msgId, threadId, query, filters);
}
function searchDeepLinkFeedback(ok, excluded) {
  if (!ok) {
    return "Copy failed — copy the address bar link";
  }
  return excluded
    ? "Search link copied without the query — " +
      "credential-shaped searches never ride a link"
    : "Search link copied";
}
function searchDeepLinkInvalidText() {
  return "Part of that search link was not valid, " +
    "so it was dropped from the address.";
}
/* search-deeplink:end */
/* view-deeplink:start — pure view deep-link logic,
 * node-tested by extraction, identical in both UIs.
 * The current view lives in the hash as #/chat,
 * #/status, #/browser or #/pair (chat composes its
 * panel/message/thread/search segments after it), so
 * a copied or bookmarked link reopens the same view.
 * Only those four names ever enter or leave the hash
 * — case is normalised, an unknown or
 * credential-shaped view is dropped and named, never
 * echoed, and extra segments on a non-chat view are
 * dropped and counted. The console UI has only the
 * chat view, so a non-chat view link there is named
 * and dropped, preserving the chat state. */
var VIEW_DEEP_LINK_VIEWS =
  ["chat", "status", "browser", "pair"];
var VIEW_DEEP_LINK_TITLES = {chat: "Chat",
  status: "Status", browser: "Browser",
  pair: "Pairing"};
function viewDeepLinkClean(raw) {
  if (typeof raw !== "string") return "";
  var view = raw.trim().toLowerCase();
  return VIEW_DEEP_LINK_VIEWS.indexOf(view) >= 0
    ? view : "";
}
function viewDeepLinkParse(hash) {
  var raw = typeof hash === "string" ? hash : "";
  if (!raw || raw === "#" || raw === "#/") {
    return {view: "chat", dropped: 0,
      viewDropped: false, extra: 0, canonical: false};
  }
  var parts = raw.replace(/^#\/?/, "").split("/");
  var first = parts[0] || "";
  var clean = viewDeepLinkClean(first);
  var view = clean || "chat";
  var viewDropped = !clean;
  var dropped = viewDropped ? 1 : 0;
  var extra = 0;
  for (var i = 1; i < parts.length; i++) {
    if (!parts[i]) continue;
    if (parts[i] === "settings") { i++; continue; }
    if (parts[i] === "session" &&
        view === "browser" && !viewDropped) {
      i++; continue;
    }
    if (parts[i] === "account" &&
        view === "pair" && !viewDropped) {
      i++; continue;
    }
    if (parts[i] === "part" &&
        view === "status" && !viewDropped) {
      i++; continue;
    }
    if (view === "chat" && !viewDropped &&
        (parts[i] === "panel" || parts[i] === "msg" ||
         parts[i] === "thread" ||
         parts[i] === "search")) { i++; continue; }
    extra++;
    dropped++;
  }
  return {view: view, dropped: dropped,
    viewDropped: viewDropped, extra: extra,
    canonical: first === view && !extra &&
      !viewDropped};
}
function viewDeepLinkHash(view) {
  return "#/" + (viewDeepLinkClean(view) || "chat");
}
function viewDeepLinkTitle(view) {
  return VIEW_DEEP_LINK_TITLES[
    viewDeepLinkClean(view) || "chat"] + " — Devon";
}
function viewDeepLinkUrl(origin, pathname, view) {
  var path = typeof pathname === "string" &&
    pathname.charAt(0) === "/" ? pathname : "/";
  path = path.split("?")[0].split("#")[0] || "/";
  var prefix = typeof origin === "string" &&
    /^https?:\/\/[^\/?#]+$/.test(origin) ? origin : "";
  return prefix + path + viewDeepLinkHash(view);
}
function viewDeepLinkFeedback(ok) {
  return ok ? "View link copied" :
    "Copy failed — copy the address bar link";
}
function viewDeepLinkInvalidText() {
  return "That view link was not valid, so it " +
    "was dropped from the address.";
}
function viewDeepLinkExtraText() {
  return "Extra parts of that view link were " +
    "dropped from the address.";
}
function viewDeepLinkConsoleText() {
  return "That view is not in this console — it " +
    "only has Chat, so the view link was dropped " +
    "from the address.";
}
/* view-deeplink:end */
/* settings-deeplink:start — pure settings deep-link
 * logic, node-tested by extraction, identical in
 * both UIs. The open Settings section lives in the
 * hash as #/<view>/settings/<section>, composed
 * after any panel/message/thread/search segments
 * in chat, so a copied or bookmarked link reopens
 * Settings on the same section (connection, token
 * or mode). Only those three section names ever
 * enter or leave the hash — never the API address,
 * never the token value, never any field content —
 * and a junk, duplicate or credential-shaped
 * section is dropped and named, never echoed. The
 * console UI has no Settings modal, so a settings
 * link there is named and dropped, preserving the
 * chat state. */
var SETTINGS_DEEP_LINK_SECTIONS =
  ["connection", "token", "mode"];
var SETTINGS_DEEP_LINK_FOCUS = {
  connection: "set-api-base", token: "set-token",
  mode: "set-mode"};
function settingsDeepLinkClean(raw) {
  if (typeof raw !== "string") return "";
  var section = raw.trim().toLowerCase();
  return SETTINGS_DEEP_LINK_SECTIONS
    .indexOf(section) >= 0 ? section : "";
}
function settingsDeepLinkParse(hash) {
  var raw = typeof hash === "string" ? hash : "";
  var parts = raw.replace(/^#\/?/, "").split("/");
  var view = (parts[0] || "chat").toLowerCase();
  var section = "";
  var dropped = 0;
  var settingsDropped = false;
  for (var i = 1; i < parts.length; i++) {
    if (parts[i] === "panel" || parts[i] === "msg" ||
        parts[i] === "thread" ||
        parts[i] === "search" ||
        parts[i] === "session" ||
        parts[i] === "account" ||
        parts[i] === "part") { i++; continue; }
    if (parts[i] === "settings") {
      var clean = settingsDeepLinkClean(parts[i + 1]);
      if (clean && !section) {
        section = clean;
      } else {
        dropped++;
        settingsDropped = true;
      }
      i++;
      continue;
    }
    if (parts[i]) dropped++;
  }
  return {view: view, section: section,
    dropped: dropped,
    settingsDropped: settingsDropped};
}
function settingsDeepLinkSegment(section) {
  var clean = settingsDeepLinkClean(section);
  return clean ? "/settings/" + clean : "";
}
function settingsDeepLinkHash(baseHash, section) {
  var base = typeof baseHash === "string" &&
    /^#\/(chat|status|browser|pair)(\/[A-Za-z0-9_,~.%/-]*)?$/
      .test(baseHash) ? baseHash : "#/chat";
  base = base.replace(/\/settings\/[^/]*/g, "");
  return base + settingsDeepLinkSegment(section);
}
function settingsDeepLinkUrl(origin, pathname,
    baseHash, section) {
  var path = typeof pathname === "string" &&
    pathname.charAt(0) === "/" ? pathname : "/";
  path = path.split("?")[0].split("#")[0] || "/";
  var prefix = typeof origin === "string" &&
    /^https?:\/\/[^\/?#]+$/.test(origin) ? origin : "";
  return prefix + path +
    settingsDeepLinkHash(baseHash, section);
}
function settingsDeepLinkFocusId(section) {
  var clean = settingsDeepLinkClean(section);
  return clean ? SETTINGS_DEEP_LINK_FOCUS[clean] : "";
}
function settingsDeepLinkFeedback(ok) {
  return ok ? "Settings link copied" :
    "Copy failed — copy the address bar link";
}
function settingsDeepLinkInvalidText() {
  return "That settings link was not valid, so it " +
    "was dropped from the address.";
}
function settingsDeepLinkConsoleText() {
  return "Settings is not in this console — it " +
    "only has Chat, so the settings link was " +
    "dropped from the address. Try /settings.";
}
/* settings-deeplink:end */
/* browser-deeplink:start — pure browser-session
 * deep-link logic, node-tested by extraction,
 * identical in both UIs. A live browser session
 * card lives in the hash as
 * #/browser/session/<display-name>, composed
 * before any settings segment, so a copied or
 * bookmarked link reopens Browser on the same
 * card while it is live. Only the session display
 * name ever rides the link — never the page URL,
 * title, tab id or any credential — and junk,
 * duplicate or credential-shaped names are dropped
 * and named, never echoed. A session that is no
 * longer live is named as missing, not invented.
 * The console UI has no Browser view, so a browser
 * link there is named and dropped, preserving the
 * chat state. */
function browserDeepLinkClean(raw) {
  if (typeof raw !== "string") return "";
  var key = raw.trim();
  if (!key || key.length > 120) return "";
  for (var i = 0; i < key.length; i++) {
    var code = key.charCodeAt(i);
    if (code <= 31 || code === 127 ||
        "/?#".indexOf(key.charAt(i)) >= 0 ||
        code === 92) return "";
  }
  if (key.indexOf("://") >= 0) return "";
  if (/(token|password|passwd|secret|api[_ -]?key|bearer|authorization|cookie)\s*[:=]/i
      .test(key)) return "";
  return key;
}
function browserDeepLinkDecode(raw) {
  if (typeof raw !== "string" || !raw ||
      raw.length > 360) return "";
  try {
    return browserDeepLinkClean(
      decodeURIComponent(raw));
  } catch (e) { return ""; }
}
function browserDeepLinkKey(sess) {
  if (!sess || typeof sess !== "object") return "";
  return browserDeepLinkClean(
    typeof sess.display === "string" && sess.display
      ? sess.display : sess.session);
}
function browserDeepLinkMatch(sessions, raw) {
  var key = browserDeepLinkClean(raw);
  if (!key || !Array.isArray(sessions)) return -1;
  var exact = -1;
  var fallback = -1;
  var fallbackCount = 0;
  for (var i = 0; i < sessions.length; i++) {
    var sess = sessions[i];
    if (!sess || typeof sess !== "object") continue;
    if (browserDeepLinkClean(sess.display) === key) {
      if (exact >= 0) return -2;
      exact = i;
    } else if (
        browserDeepLinkClean(sess.session) === key ||
        browserDeepLinkClean(sess.tab_id) === key) {
      fallback = i;
      fallbackCount++;
    }
  }
  if (exact >= 0) return exact;
  return fallbackCount === 1 ? fallback : -1;
}
function browserDeepLinkParse(hash) {
  var raw = typeof hash === "string" ? hash : "";
  var parts = raw.replace(/^#\/?/, "").split("/");
  var view = (parts[0] || "chat").toLowerCase();
  var session = "";
  var dropped = 0;
  var browserDropped = false;
  for (var i = 1; i < parts.length; i++) {
    if (parts[i] === "panel" || parts[i] === "msg" ||
        parts[i] === "thread" ||
        parts[i] === "search" ||
        parts[i] === "account" ||
        parts[i] === "part" ||
        parts[i] === "settings") { i++; continue; }
    if (parts[i] === "session") {
      var clean = browserDeepLinkDecode(parts[i + 1]);
      if (view === "browser" && clean && !session) {
        session = clean;
      } else {
        dropped++;
        browserDropped = true;
      }
      i++;
      continue;
    }
    if (parts[i]) dropped++;
  }
  return {view: view, session: session,
    dropped: dropped,
    browserDropped: browserDropped};
}
function browserDeepLinkSegment(raw) {
  var clean = browserDeepLinkClean(raw);
  return clean
    ? "/session/" + encodeURIComponent(clean) : "";
}
function browserDeepLinkHash(baseHash, raw) {
  var base = typeof baseHash === "string" &&
    /^#\/(chat|status|browser|pair)(\/[A-Za-z0-9_,~.%/-]*)?$/
      .test(baseHash) ? baseHash : "#/browser";
  base = base.replace(/\/session\/[^/]*/g, "");
  var segment = browserDeepLinkSegment(raw);
  if (!segment || base.indexOf("#/browser") !== 0) {
    return base;
  }
  var at = base.indexOf("/settings/");
  return at >= 0
    ? base.slice(0, at) + segment + base.slice(at)
    : base + segment;
}
function browserDeepLinkUrl(origin, pathname,
    baseHash, raw) {
  var path = typeof pathname === "string" &&
    pathname.charAt(0) === "/" ? pathname : "/";
  path = path.split("?")[0].split("#")[0] || "/";
  var prefix = typeof origin === "string" &&
    /^https?:\/\/[^\/?#]+$/.test(origin) ? origin : "";
  return prefix + path +
    browserDeepLinkHash(baseHash, raw);
}
function browserDeepLinkFeedback(ok) {
  return ok ? "Browser link copied" :
    "Copy failed — copy the address bar link";
}
function browserDeepLinkInvalidText() {
  return "That browser link was not valid, so it " +
    "was dropped from the address.";
}
function browserDeepLinkMissingText() {
  return "That browser session is not live right " +
    "now — the link stays in the address, and " +
    "Refresh will show it if it comes back.";
}
function browserDeepLinkConsoleText() {
  return "Browser is not in this console — it " +
    "only has Chat, so the browser link was " +
    "dropped from the address. Try /browser watch.";
}
/* browser-deeplink:end */
/* pair-deeplink:start — pure pairing-account
 * deep-link logic, node-tested by extraction,
 * identical in both UIs. A pairing account card
 * lives in the hash as
 * #/pair/account/<platform>~<label>, composed
 * before any settings segment, so a copied or
 * bookmarked link reopens Pairing on the same
 * account card. Only the platform and the
 * owner-chosen label ever ride the link — never
 * the number, identity, account id, pairing code,
 * login code or any credential — so an account
 * with no label, or a phone-shaped or
 * credential-shaped label, gets no link at all.
 * Junk, duplicate or credential-shaped segments
 * are dropped and named, never echoed; a card
 * that is gone is named missing, and two cards
 * sharing platform+label match neither. The
 * console UI has no Pairing view, so a pairing
 * link there is named and dropped, preserving
 * the chat state. */
var PAIR_DEEP_LINK_PLATFORMS =
  ["whatsapp", "telegram"];
function pairDeepLinkPlatform(raw) {
  if (typeof raw !== "string") return "";
  var platform = raw.trim().toLowerCase();
  return PAIR_DEEP_LINK_PLATFORMS
    .indexOf(platform) >= 0 ? platform : "";
}
function pairDeepLinkCleanLabel(raw) {
  if (typeof raw !== "string") return "";
  var label = raw.trim();
  if (!label || label.length > 80) return "";
  for (var i = 0; i < label.length; i++) {
    var code = label.charCodeAt(i);
    if (code <= 31 || code === 127 ||
        "/?#~".indexOf(label.charAt(i)) >= 0 ||
        code === 92) return "";
  }
  if (label.indexOf("://") >= 0) return "";
  if (/^[+0-9][0-9 .()-]{6,}$/.test(label)) {
    return "";
  }
  if (/(token|password|passwd|secret|api[_ -]?key|bearer|authorization|cookie|pairing[_ -]?code|login[_ -]?code)\s*[:=]/i
      .test(label)) return "";
  return label;
}
function pairDeepLinkKey(account) {
  if (!account || typeof account !== "object") {
    return "";
  }
  var platform =
    pairDeepLinkPlatform(account.platform);
  var label = pairDeepLinkCleanLabel(account.label);
  return platform && label
    ? platform + "~" + label : "";
}
function pairDeepLinkCleanKey(raw) {
  if (typeof raw !== "string") return "";
  var at = raw.indexOf("~");
  if (at < 0) return "";
  var platform =
    pairDeepLinkPlatform(raw.slice(0, at));
  var label =
    pairDeepLinkCleanLabel(raw.slice(at + 1));
  return platform && label
    ? platform + "~" + label : "";
}
function pairDeepLinkDecode(raw) {
  if (typeof raw !== "string" || !raw ||
      raw.length > 300) return "";
  try {
    return pairDeepLinkCleanKey(
      decodeURIComponent(raw));
  } catch (e) { return ""; }
}
function pairDeepLinkMatch(accounts, raw) {
  var key = pairDeepLinkCleanKey(raw);
  if (!key || !Array.isArray(accounts)) return -1;
  var exact = -1;
  for (var i = 0; i < accounts.length; i++) {
    if (pairDeepLinkKey(accounts[i]) === key) {
      if (exact >= 0) return -2;
      exact = i;
    }
  }
  return exact;
}
function pairDeepLinkParse(hash) {
  var raw = typeof hash === "string" ? hash : "";
  var parts = raw.replace(/^#\/?/, "").split("/");
  var view = (parts[0] || "chat").toLowerCase();
  var account = "";
  var dropped = 0;
  var pairDropped = false;
  for (var i = 1; i < parts.length; i++) {
    if (parts[i] === "panel" || parts[i] === "msg" ||
        parts[i] === "thread" ||
        parts[i] === "search" ||
        parts[i] === "session" ||
        parts[i] === "part" ||
        parts[i] === "settings") { i++; continue; }
    if (parts[i] === "account") {
      var clean = pairDeepLinkDecode(parts[i + 1]);
      if (view === "pair" && clean && !account) {
        account = clean;
      } else {
        dropped++;
        pairDropped = true;
      }
      i++;
      continue;
    }
    if (parts[i]) dropped++;
  }
  return {view: view, account: account,
    dropped: dropped, pairDropped: pairDropped};
}
function pairDeepLinkSegment(raw) {
  var clean = pairDeepLinkCleanKey(raw);
  if (!clean) return "";
  var at = clean.indexOf("~");
  return "/account/" + clean.slice(0, at) + "~" +
    encodeURIComponent(clean.slice(at + 1));
}
function pairDeepLinkHash(baseHash, raw) {
  var base = typeof baseHash === "string" &&
    /^#\/(chat|status|browser|pair)(\/[A-Za-z0-9_,~.%/-]*)?$/
      .test(baseHash) ? baseHash : "#/pair";
  base = base.replace(/\/account\/[^/]*/g, "");
  var segment = pairDeepLinkSegment(raw);
  if (!segment || base.indexOf("#/pair") !== 0) {
    return base;
  }
  var at = base.indexOf("/settings/");
  return at >= 0
    ? base.slice(0, at) + segment + base.slice(at)
    : base + segment;
}
function pairDeepLinkUrl(origin, pathname,
    baseHash, raw) {
  var path = typeof pathname === "string" &&
    pathname.charAt(0) === "/" ? pathname : "/";
  path = path.split("?")[0].split("#")[0] || "/";
  var prefix = typeof origin === "string" &&
    /^https?:\/\/[^\/?#]+$/.test(origin) ? origin : "";
  return prefix + path +
    pairDeepLinkHash(baseHash, raw);
}
function pairDeepLinkFeedback(ok) {
  return ok ? "Pairing link copied" :
    "Copy failed — copy the address bar link";
}
function pairDeepLinkInvalidText() {
  return "That pairing link was not valid, so it " +
    "was dropped from the address.";
}
function pairDeepLinkMissingText() {
  return "That pairing account is not in the " +
    "pool right now — the link stays in the " +
    "address, and Refresh will show it if it " +
    "comes back.";
}
function pairDeepLinkAmbiguousText() {
  return "More than one pairing account shares " +
    "that platform and label, so the link " +
    "highlights neither — rename one to link " +
    "it exactly.";
}
function pairDeepLinkConsoleText() {
  return "Pairing is not in this console — it " +
    "only has Chat, so the pairing link was " +
    "dropped from the address. Try /pair.";
}
/* pair-deeplink:end */
/* status-deeplink:start — pure status-section
 * deep-link logic, node-tested by extraction,
 * identical in both UIs. A Status section lives
 * in the hash as #/status/part/<section>,
 * composed before any settings segment, so a
 * copied or bookmarked link reopens Status on
 * the same section (health, database, activity,
 * tools or pages). Only the fixed section name
 * ever rides the link — never a version, process
 * id, provider, event, tool name, page address
 * or any credential. Junk, duplicate or
 * credential-shaped segments are dropped and
 * named, never echoed. The console UI has no
 * Status view, so a status link there is named
 * and dropped, preserving the chat state. */
var STATUS_DEEP_LINK_PARTS =
  ["health", "database", "activity", "tools",
   "pages"];
function statusDeepLinkClean(raw) {
  if (typeof raw !== "string") return "";
  var part = raw.trim().toLowerCase();
  return STATUS_DEEP_LINK_PARTS.indexOf(part) >= 0
    ? part : "";
}
function statusDeepLinkDecode(raw) {
  if (typeof raw !== "string" || !raw ||
      raw.length > 80) return "";
  try {
    return statusDeepLinkClean(
      decodeURIComponent(raw));
  } catch (e) { return ""; }
}
function statusDeepLinkParse(hash) {
  var raw = typeof hash === "string" ? hash : "";
  var parts = raw.replace(/^#\/?/, "").split("/");
  var view = (parts[0] || "chat").toLowerCase();
  var part = "";
  var dropped = 0;
  var statusDropped = false;
  for (var i = 1; i < parts.length; i++) {
    if (parts[i] === "panel" || parts[i] === "msg" ||
        parts[i] === "thread" ||
        parts[i] === "search" ||
        parts[i] === "session" ||
        parts[i] === "account" ||
        parts[i] === "settings") { i++; continue; }
    if (parts[i] === "part") {
      var clean = statusDeepLinkDecode(parts[i + 1]);
      if (view === "status" && clean && !part) {
        part = clean;
      } else {
        dropped++;
        statusDropped = true;
      }
      i++;
      continue;
    }
    if (parts[i]) dropped++;
  }
  return {view: view, part: part,
    dropped: dropped, statusDropped: statusDropped};
}
function statusDeepLinkSegment(raw) {
  var clean = statusDeepLinkClean(raw);
  return clean ? "/part/" + clean : "";
}
function statusDeepLinkHash(baseHash, raw) {
  var base = typeof baseHash === "string" &&
    /^#\/(chat|status|browser|pair)(\/[A-Za-z0-9_,~.%/-]*)?$/
      .test(baseHash) ? baseHash : "#/status";
  base = base.replace(/\/part\/[^/]*/g, "");
  var segment = statusDeepLinkSegment(raw);
  if (!segment || base.indexOf("#/status") !== 0) {
    return base;
  }
  var at = base.indexOf("/settings/");
  return at >= 0
    ? base.slice(0, at) + segment + base.slice(at)
    : base + segment;
}
function statusDeepLinkUrl(origin, pathname,
    baseHash, raw) {
  var path = typeof pathname === "string" &&
    pathname.charAt(0) === "/" ? pathname : "/";
  path = path.split("?")[0].split("#")[0] || "/";
  var prefix = typeof origin === "string" &&
    /^https?:\/\/[^\/?#]+$/.test(origin) ? origin : "";
  return prefix + path +
    statusDeepLinkHash(baseHash, raw);
}
function statusDeepLinkFeedback(ok) {
  return ok ? "Status link copied" :
    "Copy failed — copy the address bar link";
}
function statusDeepLinkInvalidText() {
  return "That status link was not valid, so it " +
    "was dropped from the address.";
}
function statusDeepLinkConsoleText() {
  return "Status is not in this console — it " +
    "only has Chat, so the status link was " +
    "dropped from the address.";
}
/* status-deeplink:end */
/* hash-history:start — pure hash-history
 * coherence logic, node-tested by extraction,
 * identical in both UIs. Discrete navigation
 * (opening/closing a panel, thread or Settings,
 * jumping to a message, selecting a browser
 * session, pairing account or Status section)
 * pushes a history entry, so Back and Forward
 * step through it. Transient mirroring (search
 * typing and filters, tabbing between Settings
 * fields), junk normalisation, and applying a
 * Back/Forward/pasted hash only replace the
 * current entry — applying must never push, or
 * it would truncate the Forward stack. A hash
 * that is unchanged, malformed or credential-
 * shaped is never written, and the query string
 * is always dropped, so no credential can ride
 * a history entry or a copied link. */
function hashHistoryCleanHash(raw) {
  if (typeof raw !== "string" || !raw ||
      raw.length > 4000) return "";
  if (!/^#\/(chat|status|browser|pair)(\/[A-Za-z0-9_,~.%/-]*)?$/
      .test(raw)) return "";
  if (raw.indexOf("//") >= 0 ||
      raw.charAt(raw.length - 1) === "/") return "";
  if (/(token|password|passwd|secret|api[-_]?key|authorization|bearer|cookie|session)(%3d|%3a)/i
      .test(raw)) return "";
  return raw;
}
function hashHistoryMode(raw) {
  return raw === "navigate" ? "navigate" : "replace";
}
function hashHistoryAction(current, want, mode,
    applying) {
  var cleanWant = hashHistoryCleanHash(want);
  if (!cleanWant || cleanWant === current) {
    return "none";
  }
  if (applying === true ||
      hashHistoryMode(mode) !== "navigate" ||
      !hashHistoryCleanHash(current)) {
    return "replace";
  }
  return "push";
}
function hashHistoryUrl(pathname, want) {
  var cleanWant = hashHistoryCleanHash(want);
  if (!cleanWant) return "";
  var path = typeof pathname === "string" &&
    pathname.charAt(0) === "/" ? pathname : "/";
  path = path.split("?")[0].split("#")[0] || "/";
  return path + cleanWant;
}
function hashHistoryNoteText() {
  return "Back and Forward step through views, " +
    "panels, threads, Settings and selections. " +
    "Search typing updates the current entry " +
    "instead of adding one per keystroke.";
}
/* hash-history:end */
/* breadcrumbs:start — pure breadcrumb
 * coherence logic, node-tested by extraction,
 * identical in both UIs. The composed hash is
 * the address; the breadcrumb trail is that
 * address in words — view, then each open panel
 * in stack order, then message, thread, search
 * and Settings (or the Status section, browser
 * session or pairing account, then Settings).
 * Every crumb but the last links to the hash
 * trimmed to that level, so going back up closes
 * exactly the deeper state and nothing else;
 * the last crumb is the current place, marked
 * aria-current, never a link to itself. Labels
 * come only from the same whitelists and
 * cleaners the deep links use — panel and view
 * titles, fixed section names, the session
 * display name and account label already in the
 * link. Search words, message words, ids,
 * numbers, codes and credentials never appear
 * as a label; junk segments earn no crumb. */
var BREADCRUMB_SETTINGS_TITLES = {
  connection: "Connection", token: "Token",
  mode: "Mode"};
var BREADCRUMB_PLATFORM_TITLES = {
  whatsapp: "WhatsApp", telegram: "Telegram"};
function breadcrumbTitle(raw) {
  var s = typeof raw === "string" ? raw : "";
  return s ? s.charAt(0).toUpperCase() + s.slice(1)
    : "";
}
function breadcrumbTrail(hash) {
  var raw = typeof hash === "string" ? hash : "";
  var view = viewDeepLinkParse(raw).view;
  var crumbs = [{label: VIEW_DEEP_LINK_TITLES[view],
    hash: "#/" + view, current: false}];
  var base = "#/" + view;
  if (view === "chat") {
    var panels = panelDeepLinkParse(raw).panels;
    panels.forEach(function (key, i) {
      crumbs.push({label: PANEL_NAV_TITLES[key],
        hash: panelDeepLinkHash(
          panels.slice(0, i + 1)),
        current: false});
    });
    var msg = msgDeepLinkParse(raw).msg;
    var thread = threadDeepLinkParse(raw).thread;
    if (msg) {
      crumbs.push({label: "Message",
        hash: msgDeepLinkHash(panels, msg),
        current: false});
    }
    if (thread) {
      crumbs.push({label: "Thread",
        hash: threadDeepLinkHash(panels, msg,
          thread),
        current: false});
    }
    var search = searchDeepLinkParse(raw);
    if (searchDeepLinkActive(search.query,
        search.filters)) {
      crumbs.push({label: "Search",
        hash: searchDeepLinkHash(panels, msg,
          thread, search.query, search.filters),
        current: false});
    }
    base = crumbs[crumbs.length - 1].hash;
  } else if (view === "status") {
    var part = statusDeepLinkParse(raw).part;
    if (part) {
      base = statusDeepLinkHash(base, part);
      crumbs.push({label: breadcrumbTitle(part),
        hash: base, current: false});
    }
  } else if (view === "browser") {
    var session = browserDeepLinkParse(raw).session;
    if (session) {
      base = browserDeepLinkHash(base, session);
      crumbs.push({label: session, hash: base,
        current: false});
    }
  } else if (view === "pair") {
    var account = pairDeepLinkParse(raw).account;
    if (account) {
      base = pairDeepLinkHash(base, account);
      var at = account.indexOf("~");
      var platform = at >= 0
        ? account.slice(0, at) : "";
      var label = at >= 0
        ? account.slice(at + 1) : account;
      crumbs.push({label:
        (BREADCRUMB_PLATFORM_TITLES[platform] ||
          breadcrumbTitle(platform)) + ": " + label,
        hash: base, current: false});
    }
  }
  var section = settingsDeepLinkParse(raw).section;
  if (section) {
    crumbs.push({label: "Settings: " +
      (BREADCRUMB_SETTINGS_TITLES[section] ||
        breadcrumbTitle(section)),
      hash: settingsDeepLinkHash(base, section),
      current: false});
  }
  crumbs[crumbs.length - 1].current = true;
  return crumbs;
}
function breadcrumbNoteText() {
  return "Breadcrumbs show where you are — " +
    "choose one to go back up to that level.";
}
/* breadcrumbs:end */
/* recents:start — pure recent-places
 * coherence logic, node-tested by extraction,
 * identical in both UIs. Breadcrumbs say where
 * you are and Back steps where you were, but
 * nothing listed the places you visited lately
 * to jump straight back to one. A recent place
 * is the canonical composed hash rebuilt from
 * the breadcrumb trail — never the raw address,
 * so junk and credential-shaped segments cannot
 * be stored — with the Search crumb left out:
 * search words are never persisted, and the
 * label never claims a search the link does not
 * restore. Settings on top of a search is kept
 * by rebuilding it on the pre-search base.
 * Stored entries are revalidated against this
 * same rebuild; anything forged, stale-shaped
 * or search-carrying is dropped, never echoed.
 * Most recent first, duplicates move to the
 * front, capped. The list syncs through Devon
 * as hashes only (labels rebuilt per device);
 * visits and Clear made offline queue in this
 * browser and flush when Devon answers, and a
 * first-sync seed never evicts another
 * device's recents. */
var RECENTS_CAP = 8;
function recentEntry(hash) {
  var raw = typeof hash === "string" ? hash : "";
  var trail = breadcrumbTrail(raw);
  var view = viewDeepLinkParse(raw).view;
  var search = searchDeepLinkParse(raw);
  var hasSearch = view === "chat" &&
    searchDeepLinkActive(search.query,
      search.filters);
  var section = settingsDeepLinkParse(raw).section;
  var labels = [];
  var base = trail[0].hash;
  trail.forEach(function (crumb, i) {
    if (hasSearch && crumb.label === "Search") return;
    if (section && i === trail.length - 1) return;
    labels.push(crumb.label);
    base = crumb.hash;
  });
  if (section) {
    labels.push("Settings: " +
      (BREADCRUMB_SETTINGS_TITLES[section] ||
        breadcrumbTitle(section)));
    base = settingsDeepLinkHash(base, section);
  }
  return {label: labels.join(" › "), hash: base};
}
function cleanRecents(raw) {
  var out = [];
  if (!Array.isArray(raw)) return out;
  raw.forEach(function (entry) {
    if (!entry || typeof entry !== "object" ||
        typeof entry.label !== "string" ||
        typeof entry.hash !== "string") return;
    var rebuilt = recentEntry(entry.hash);
    if (rebuilt.hash !== entry.hash ||
        rebuilt.label !== entry.label) return;
    if (out.some(function (kept) {
      return kept.hash === entry.hash;
    })) return;
    out.push({label: entry.label, hash: entry.hash});
  });
  return out.slice(0, RECENTS_CAP);
}
function nextRecents(recents, hash) {
  var entry = recentEntry(hash);
  var rest = cleanRecents(recents).filter(
    function (kept) {
      return kept.hash !== entry.hash;
    });
  return [entry].concat(rest).slice(0, RECENTS_CAP);
}
function cleanRecentHashes(raw) {
  /* The synced list crosses devices as hashes
   * only; labels are rebuilt here from the
   * breadcrumb trail, so a claimed label, search
   * words or junk can never ride along. A hash
   * whose rebuild differs is dropped. */
  var out = [];
  if (!Array.isArray(raw)) return out;
  raw.forEach(function (hash) {
    if (typeof hash !== "string") return;
    var entry = recentEntry(hash);
    if (entry.hash !== hash) return;
    if (out.some(function (kept) {
      return kept.hash === hash;
    })) return;
    out.push(entry);
  });
  return out.slice(0, RECENTS_CAP);
}
function cleanRecentOps(raw) {
  /* Pending visit/clear ops queued while Devon
   * is unreachable; revalidated like stored
   * entries. A clear forgets every earlier op;
   * a repeat visit keeps only its last place in
   * the queue. */
  var out = [];
  if (!Array.isArray(raw)) return out;
  raw.forEach(function (op) {
    if (!op || typeof op !== "object" ||
        typeof op.hash !== "string" ||
        typeof op.clear !== "boolean") return;
    if (recentEntry(op.hash).hash !== op.hash) {
      return;
    }
    if (op.clear) {
      out = [{hash: op.hash, clear: true}];
      return;
    }
    out = out.filter(function (kept) {
      return kept.clear || kept.hash !== op.hash;
    });
    out.push({hash: op.hash, clear: false});
  });
  return out.slice(-RECENTS_CAP * 2);
}
function applyRecentOps(list, ops) {
  var out = cleanRecents(list);
  cleanRecentOps(ops).forEach(function (op) {
    out = op.clear ? [recentEntry(op.hash)]
      : nextRecents(out, op.hash);
  });
  return out;
}
function recentSeedPlan(synced, local) {
  /* First sync on a browser that visited places
   * locally: seed an empty synced list oldest
   * first (so the most recent visit ends
   * first). A synced list that already has
   * places is adopted as-is — a stale browser
   * never evicts another device's recents;
   * where you are now is recorded either way. */
  if (cleanRecents(synced).length) return [];
  return cleanRecents(local).slice().reverse()
    .map(function (entry) {
      return {hash: entry.hash, clear: false};
    });
}
function recentsNoteText() {
  return "Recent places synced through Devon " +
    "— the same list on every device, search " +
    "words are never stored. Clear forgets " +
    "the others everywhere; where you are " +
    "now starts the list again. Visits made " +
    "while Devon is unreachable stay in this " +
    "browser and sync when it answers.";
}
/* recents:end */
/* placevisibility:start — pure current-place
 * visibility logic, node-tested by extraction,
 * identical in both UIs. Panels, an open thread,
 * a message, a view or a Settings section lived
 * only in one tab's address: another device
 * could see the place in Recents but never knew
 * it was where the owner currently is, or how
 * fresh that was. The current place now syncs
 * through Devon as the same canonical,
 * search-free hash recents store, plus a random
 * per-browser device tag and the time it was
 * arrived at — labels rebuild per device, so
 * claimed words never ride. Another device
 * shows it as Elsewhere with its age and an
 * Open link; nothing ever navigates by itself.
 * Your own device, the place you are already
 * in, junk and stale places show nothing.
 * Search state deliberately does not sync:
 * search words stay in this tab and are never
 * stored; Copy search link shares a search
 * only when the owner chooses. */
var PLACE_FRESH_SECONDS = 7 * 24 * 3600;
function cleanPlaceDevice(raw) {
  return typeof raw === "string" &&
    /^[A-Za-z0-9_-]{8,64}$/.test(raw) ? raw : "";
}
function cleanCurrentPlace(raw) {
  if (!raw || typeof raw !== "object") return null;
  var device = cleanPlaceDevice(raw.device);
  if (!device || typeof raw.hash !== "string") {
    return null;
  }
  var entry = recentEntry(raw.hash);
  if (entry.hash !== raw.hash) return null;
  var ts = typeof raw.ts === "number" &&
    isFinite(raw.ts) ? raw.ts : 0;
  /* Server-stamped arrival: past the clock-skew
   * allowance a future place reads unset, never
   * elsewhere-invisible yet blocking this device
   * recording a plain place. */
  if (ts <= 0 || ts >= 4102444800 ||
      ts > Date.now() / 1000 + 300) return null;
  return {hash: entry.hash, label: entry.label,
    device: device, ts: ts};
}
function deviceLabelFor(device, presenceRaw) {
  /* The chosen label already syncs with
   * presence; activity and Elsewhere bars
   * compose from it by the same random tag,
   * so no new words ride anywhere. Same
   * label grammar as presence: bounded,
   * never markup, address, URL, long digit
   * run or single long token; the freshest
   * labelled row wins. */
  var tag = cleanPlaceDevice(device);
  if (!tag || !Array.isArray(presenceRaw))
    return "";
  var best = null;
  presenceRaw.forEach(function (entry) {
    if (!entry || typeof entry !== "object")
      return;
    if (cleanPlaceDevice(entry.device) !== tag)
      return;
    if (typeof entry.label !== "string") return;
    var label = entry.label;
    [9, 10, 13].forEach(function (code) {
      label = label.split(
        String.fromCharCode(code)).join(" ");
    });
    label = label.trim();
    while (label.indexOf("  ") !== -1)
      label = label.split("  ").join(" ");
    if (!label || label.length > 24 ||
        label.indexOf("://") !== -1 ||
        (label.length >= 20 &&
         label.indexOf(" ") === -1)) return;
    var bad = "<>&@" + String.fromCharCode(92);
    for (var i = 0; i < bad.length; i++) {
      if (label.indexOf(bad.charAt(i)) !== -1)
        return;
    }
    var digits = 0;
    for (var j = 0; j < label.length; j++) {
      var ch = label.charAt(j);
      digits = ch >= "0" && ch <= "9"
        ? digits + 1 : 0;
      if (digits >= 7) return;
    }
    var ts = typeof entry.last_seen === "number" &&
      isFinite(entry.last_seen)
      ? entry.last_seen : 0;
    if (!best || ts >= best.ts)
      best = {label: label, ts: ts};
  });
  return best ? best.label : "";
}
function placeAgeText(ts, now) {
  var age = Math.max(0, now - ts);
  if (age < 60) return "just now";
  if (age < 3600) {
    return Math.floor(age / 60) + "m ago";
  }
  if (age < 86400) {
    return Math.floor(age / 3600) + "h ago";
  }
  return Math.floor(age / 86400) + "d ago";
}
function elsewherePlace(raw, ownDevice, ownHash,
    now, presenceRaw) {
  var place = cleanCurrentPlace(raw);
  if (!place) return null;
  if (place.device ===
      cleanPlaceDevice(ownDevice)) return null;
  if (place.hash ===
      recentEntry(ownHash || "").hash) return null;
  if (now - place.ts > PLACE_FRESH_SECONDS ||
      place.ts - now > 300) return null;
  return {hash: place.hash, label: place.label,
    device: place.device,
    deviceName: deviceLabelFor(place.device,
      presenceRaw),
    age: placeAgeText(place.ts, now)};
}
function placeShouldRecord(raw, ownDevice, hash) {
  /* Merely opening a plain view on this device
   * must not claim the current place away from
   * the device actually in a panel or thread.
   * A plain place records only when nothing is
   * synced yet or this device is the one that
   * was elsewhere and has come back up. */
  var entry = recentEntry(hash || "");
  if (!/^#\/(chat|status|browser|pair)$/
      .test(entry.hash)) return true;
  var place = cleanCurrentPlace(raw);
  if (!place) return true;
  return place.device ===
    cleanPlaceDevice(ownDevice);
}
function placeVisibilityNoteText() {
  return "Elsewhere is where you currently " +
    "are on another device — panels, thread, " +
    "message and view included, search words " +
    "never stored. Open it here only if you " +
    "choose; this device never jumps by " +
    "itself.";
}
function searchVisibilityNoteText() {
  return "Search stays in this tab — search " +
    "words never sync or store. Copy search " +
    "link shares it only when you choose.";
}
/* placevisibility:end */
/* presence:start — pure multi-device
 * presence logic, node-tested by extraction,
 * identical in both UIs. Current place said
 * where the owner last arrived on ONE device;
 * nothing said which devices are online now
 * or when each was last seen, and its age
 * was arrival, not heartbeat — a device
 * still open read as hours stale, a closed
 * one read as current. Presence is a random
 * per-browser tag (the current-place tag)
 * plus a whitelisted UI kind and the server
 * time of its last heartbeat. Every device
 * read as just Web or Console, so two of
 * the same kind were indistinguishable;
 * now the owner may name a device and that
 * short chosen label (bounded, never an
 * address or number) rides its beat —
 * browser, location and address never do.
 * Online means a
 * heartbeat inside the window, last seen
 * is the honest age past it, and rows older
 * than the fresh window drop. */
var PRESENCE_ONLINE_SECONDS = 90;
var PRESENCE_FRESH_SECONDS = 30 * 24 * 3600;
var PRESENCE_CAP = 12;
var DEVICE_LABEL_MAX = 24;
function cleanDeviceLabel(raw) {
  if (typeof raw !== "string") return "";
  var label = raw.replace(/\s+/g, " ").trim();
  if (!label || label.length > DEVICE_LABEL_MAX)
    return "";
  if (/[<>&@\\]/.test(label) ||
      label.indexOf("://") !== -1 ||
      /\d{7,}/.test(label) ||
      /^\S{20,}$/.test(label)) return "";
  return label;
}
function cleanPresence(raw, now) {
  var out = [];
  if (!Array.isArray(raw)) return out;
  raw.forEach(function (entry) {
    if (!entry || typeof entry !== "object") return;
    var device = cleanPlaceDevice(entry.device);
    if (!device) return;
    if (entry.ui !== "web" &&
        entry.ui !== "console") return;
    var ts = typeof entry.last_seen === "number" &&
      isFinite(entry.last_seen)
      ? entry.last_seen : 0;
    if (ts <= 0) return;
    /* Out-of-window rows drop before dedupe
     * and cap, like the server: a future row
     * must never fill the cap or replace the
     * honest row, then filter into emptiness. */
    if (typeof now === "number" && isFinite(now) &&
        (ts - now > 300 ||
         now - ts > PRESENCE_FRESH_SECONDS)) return;
    var kept = null;
    out.forEach(function (row) {
      if (row.device === device) kept = row;
    });
    var label = cleanDeviceLabel(entry.label);
    if (kept) {
      if (ts > kept.last_seen) {
        kept.last_seen = ts;
        kept.ui = entry.ui;
        if (label) kept.label = label;
      } else if (label && !kept.label) {
        kept.label = label;
      }
      return;
    }
    out.push({device: device, ui: entry.ui,
      last_seen: ts, label: label});
  });
  out.sort(function (a, b) {
    return b.last_seen - a.last_seen;
  });
  return out.slice(0, PRESENCE_CAP);
}
function presenceRows(raw, ownDevice, now) {
  var own = cleanPlaceDevice(ownDevice);
  return cleanPresence(raw, now).filter(
    function (row) {
      return now - row.last_seen <=
          PRESENCE_FRESH_SECONDS &&
        row.last_seen - now <= 300;
    }).map(function (row) {
      var online = now - row.last_seen <=
        PRESENCE_ONLINE_SECONDS;
      return {device: row.device, ui: row.ui,
        label: row.label || "",
        own: !!own && row.device === own,
        online: online,
        age: placeAgeText(row.last_seen, now),
        last_seen: row.last_seen};
    });
}
function presenceSummaryText(raw, ownDevice,
    now) {
  var rows = presenceRows(raw, ownDevice, now);
  if (!rows.length) return "";
  var parts = rows.map(function (row) {
    var kind = row.ui === "web" ? "Web"
      : "Console";
    var name = row.own
      ? "This device" + (row.label
          ? " (" + row.label + ")" : "")
      : row.label
        ? row.label + " (" + kind + ")"
        : kind;
    return name + (row.online ? " online"
      : " last seen " + row.age);
  });
  var others = rows.some(function (row) {
    return !row.own;
  });
  return parts.join(" · ") + (others ? ""
    : " — no other device seen yet");
}
function deviceActivityName(row, presenceRaw) {
  var kind = row.ui === "web" ? "Web"
    : "Console";
  var label = deviceLabelFor(row.device,
    presenceRaw);
  return label ? label + " (" + kind + ")"
    : kind;
}
function presenceNoteText() {
  return "Devices shows a random tag per " +
    "browser, which Devon page it uses and " +
    "when it last checked in — online means " +
    "a check-in in the last 90 seconds. Only " +
    "a short name you choose for a device is " +
    "stored; no browser, location or " +
    "address is stored or shown.";
}
/* presence:end */
/* ownertyping:start — pure multi-device
 * owner-typing logic, node-tested by
 * extraction, identical in both UIs.
 * Presence said which devices are online;
 * nothing said the owner is typing on
 * another device right now, so a second
 * device could start a competing draft
 * blind. Typing activity is only the
 * random per-browser tag, a whitelisted
 * UI kind and a short server expiry —
 * never composer words, length or quote.
 * It expires in seconds and is never
 * persisted, so a closed tab can never
 * read as typing for long. */
var OWNER_TYPING_CAP = 12;
function cleanOwnerTyping(raw, now) {
  var out = [];
  if (!Array.isArray(raw)) return out;
  raw.forEach(function (entry) {
    if (!entry || typeof entry !== "object") return;
    var device = cleanPlaceDevice(entry.device);
    if (!device) return;
    if (entry.ui !== "web" &&
        entry.ui !== "console") return;
    var until = typeof entry.until === "number" &&
      isFinite(entry.until) ? entry.until : 0;
    if (until <= 0) return;
    /* Expired/far-future rows drop before
     * dedupe and cap, like the server. */
    if (typeof now === "number" && isFinite(now) &&
        (until <= now || until - now > 30)) return;
    var kept = null;
    out.forEach(function (row) {
      if (row.device === device) kept = row;
    });
    if (kept) {
      if (until > kept.until) {
        kept.until = until;
        kept.ui = entry.ui;
      }
      return;
    }
    out.push({device: device, ui: entry.ui,
      until: until});
  });
  out.sort(function (a, b) {
    return b.until - a.until;
  });
  return out.slice(0, OWNER_TYPING_CAP);
}
function ownerTypingRows(raw, ownDevice, now) {
  var own = cleanPlaceDevice(ownDevice);
  return cleanOwnerTyping(raw, now).filter(
    function (row) {
      return row.until > now &&
        row.until - now <= 30 &&
        (!own || row.device !== own);
    });
}
function ownerTypingSummaryText(raw, ownDevice,
    now, presenceRaw) {
  var rows = ownerTypingRows(raw, ownDevice, now);
  if (!rows.length) return "";
  var names = rows.map(function (row) {
    return deviceActivityName(row, presenceRaw);
  });
  return "Typing on " + names.join(" and ") +
    " now";
}
function ownerTypingNoteText() {
  return "Typing shows only that the composer " +
    "on another device is active right now. " +
    "No words, length or quote ever ride, " +
    "and it expires in seconds.";
}
/* ownertyping:end */
/* ownerrecording:start — pure multi-device
 * owner-recording logic, node-tested by
 * extraction, identical in both UIs.
 * Typing said the composer on another
 * device is active; nothing said the
 * owner is recording a voice note there
 * right now, so a second device could
 * start its own recording blind and the
 * two notes would collide on send.
 * Recording activity is only the random
 * per-browser tag, a whitelisted UI kind
 * and a short server expiry — never
 * audio, duration, size or transcript.
 * It expires in seconds and is never
 * persisted, so a closed tab can never
 * read as recording for long. */
var OWNER_RECORDING_CAP = 12;
function cleanOwnerRecording(raw, now) {
  var out = [];
  if (!Array.isArray(raw)) return out;
  raw.forEach(function (entry) {
    if (!entry || typeof entry !== "object") return;
    var device = cleanPlaceDevice(entry.device);
    if (!device) return;
    if (entry.ui !== "web" &&
        entry.ui !== "console") return;
    var until = typeof entry.until === "number" &&
      isFinite(entry.until) ? entry.until : 0;
    if (until <= 0) return;
    /* Expired/far-future rows drop before
     * dedupe and cap, like the server. */
    if (typeof now === "number" && isFinite(now) &&
        (until <= now || until - now > 30)) return;
    var kept = null;
    out.forEach(function (row) {
      if (row.device === device) kept = row;
    });
    if (kept) {
      if (until > kept.until) {
        kept.until = until;
        kept.ui = entry.ui;
      }
      return;
    }
    out.push({device: device, ui: entry.ui,
      until: until});
  });
  out.sort(function (a, b) {
    return b.until - a.until;
  });
  return out.slice(0, OWNER_RECORDING_CAP);
}
function ownerRecordingRows(raw, ownDevice, now) {
  var own = cleanPlaceDevice(ownDevice);
  return cleanOwnerRecording(raw, now).filter(
    function (row) {
      return row.until > now &&
        row.until - now <= 30 &&
        (!own || row.device !== own);
    });
}
function ownerRecordingSummaryText(raw, ownDevice,
    now, presenceRaw) {
  var rows = ownerRecordingRows(raw, ownDevice,
    now);
  if (!rows.length) return "";
  var names = rows.map(function (row) {
    return deviceActivityName(row, presenceRaw);
  });
  return "Recording a voice note on " +
    names.join(" and ") + " now";
}
function ownerRecordingNoteText() {
  return "Recording shows only that a voice " +
    "note is being recorded on another " +
    "device right now. No audio, duration, " +
    "size or transcript ever ride, and it " +
    "expires in seconds.";
}
/* ownerrecording:end */
/* ownerdictating:start — pure multi-device
 * owner-dictation logic, node-tested by
 * extraction, identical in both UIs.
 * Recording said a voice note is being
 * captured on another device; nothing
 * said the owner is dictating into the
 * composer there right now, so a second
 * device could start competing dictation
 * or typing blind and the drafts would
 * collide. Dictation activity is only
 * the random per-browser tag, a
 * whitelisted UI kind and a short server
 * expiry — never words, transcript,
 * language or duration. It expires in
 * seconds and is never persisted, so a
 * closed tab can never read as dictating
 * for long. */
var OWNER_DICTATING_CAP = 12;
function cleanOwnerDictating(raw, now) {
  var out = [];
  if (!Array.isArray(raw)) return out;
  raw.forEach(function (entry) {
    if (!entry || typeof entry !== "object") return;
    var device = cleanPlaceDevice(entry.device);
    if (!device) return;
    if (entry.ui !== "web" &&
        entry.ui !== "console") return;
    var until = typeof entry.until === "number" &&
      isFinite(entry.until) ? entry.until : 0;
    if (until <= 0) return;
    /* Expired/far-future rows drop before
     * dedupe and cap, like the server. */
    if (typeof now === "number" && isFinite(now) &&
        (until <= now || until - now > 30)) return;
    var kept = null;
    out.forEach(function (row) {
      if (row.device === device) kept = row;
    });
    if (kept) {
      if (until > kept.until) {
        kept.until = until;
        kept.ui = entry.ui;
      }
      return;
    }
    out.push({device: device, ui: entry.ui,
      until: until});
  });
  out.sort(function (a, b) {
    return b.until - a.until;
  });
  return out.slice(0, OWNER_DICTATING_CAP);
}
function ownerDictatingRows(raw, ownDevice, now) {
  var own = cleanPlaceDevice(ownDevice);
  return cleanOwnerDictating(raw, now).filter(
    function (row) {
      return row.until > now &&
        row.until - now <= 30 &&
        (!own || row.device !== own);
    });
}
function ownerDictatingSummaryText(raw, ownDevice,
    now, presenceRaw) {
  var rows = ownerDictatingRows(raw, ownDevice,
    now);
  if (!rows.length) return "";
  var names = rows.map(function (row) {
    return deviceActivityName(row, presenceRaw);
  });
  return "Dictating on " +
    names.join(" and ") + " now";
}
function ownerDictatingNoteText() {
  return "Dictation shows only that speech " +
    "is being turned into composer words " +
    "on another device right now. No " +
    "words, transcript, language or " +
    "duration ever ride, and it expires " +
    "in seconds.";
}
/* ownerdictating:end */
/* favourites:start — pure pinned-places
 * coherence logic, node-tested by extraction,
 * identical in both UIs. Recents list where
 * you have been lately, but they evict past
 * eight and Clear forgets them, so a place
 * you return to daily could not be kept.
 * A favourite is the same canonical place
 * recents store — rebuilt from the breadcrumb
 * trail, never the raw address, search words
 * never persisted — pinned until unpinned.
 * Pinning past the cap is refused in words,
 * never by silently evicting a pinned place.
 * Stored entries are revalidated against the
 * same rebuild; forged, junk or
 * search-carrying entries are dropped, never
 * echoed. Most recently pinned first. The
 * list syncs through Devon as hashes only
 * (labels rebuilt per device); pins made
 * offline queue in this browser and flush
 * when Devon answers, and a first-sync merge
 * never evicts a synced pin. */
var FAVOURITES_CAP = 12;
function cleanFavourites(raw) {
  var out = [];
  if (!Array.isArray(raw)) return out;
  raw.forEach(function (entry) {
    if (!entry || typeof entry !== "object" ||
        typeof entry.label !== "string" ||
        typeof entry.hash !== "string") return;
    var rebuilt = recentEntry(entry.hash);
    if (rebuilt.hash !== entry.hash ||
        rebuilt.label !== entry.label) return;
    if (out.some(function (kept) {
      return kept.hash === entry.hash;
    })) return;
    out.push({label: entry.label, hash: entry.hash});
  });
  return out.slice(0, FAVOURITES_CAP);
}
function isFavourite(favourites, hash) {
  var entry = recentEntry(hash);
  return cleanFavourites(favourites).some(
    function (kept) {
      return kept.hash === entry.hash;
    });
}
function toggleFavourite(favourites, hash) {
  var entry = recentEntry(hash);
  var list = cleanFavourites(favourites);
  if (list.some(function (kept) {
    return kept.hash === entry.hash;
  })) {
    return {pinned: false, full: false,
      list: list.filter(function (kept) {
        return kept.hash !== entry.hash;
      })};
  }
  if (list.length >= FAVOURITES_CAP) {
    return {pinned: false, full: true, list: list};
  }
  return {pinned: true, full: false,
    list: [entry].concat(list)};
}
function cleanFavouriteHashes(raw) {
  /* The synced list crosses devices as hashes
   * only; labels are rebuilt here from the
   * breadcrumb trail, so a claimed label, search
   * words or junk can never ride along. A hash
   * whose rebuild differs is dropped. */
  var out = [];
  if (!Array.isArray(raw)) return out;
  raw.forEach(function (hash) {
    if (typeof hash !== "string") return;
    var entry = recentEntry(hash);
    if (entry.hash !== hash) return;
    if (out.some(function (kept) {
      return kept.hash === hash;
    })) return;
    out.push(entry);
  });
  return out.slice(0, FAVOURITES_CAP);
}
function cleanFavouriteOps(raw) {
  /* Pending pin/unpin ops queued while Devon is
   * unreachable; revalidated like stored
   * entries, last op per place wins. */
  var out = [];
  if (!Array.isArray(raw)) return out;
  raw.forEach(function (op) {
    if (!op || typeof op !== "object" ||
        typeof op.hash !== "string" ||
        typeof op.pinned !== "boolean") return;
    if (recentEntry(op.hash).hash !== op.hash) {
      return;
    }
    out = out.filter(function (kept) {
      return kept.hash !== op.hash;
    });
    out.push({hash: op.hash, pinned: op.pinned});
  });
  return out.slice(-FAVOURITES_CAP * 2);
}
function applyFavouriteOps(list, ops) {
  var out = cleanFavourites(list);
  cleanFavouriteOps(ops).forEach(function (op) {
    out = out.filter(function (kept) {
      return kept.hash !== op.hash;
    });
    if (op.pinned) {
      out = [recentEntry(op.hash)].concat(out);
    }
  });
  return out.slice(0, FAVOURITES_CAP);
}
function favouriteMergePlan(synced, local) {
  /* First sync on a browser that pinned places
   * locally: queue the missing ones oldest
   * first (so most-recently pinned ends first),
   * and whatever the synced cap cannot hold
   * stays in this browser, named as such —
   * never silently dropped or evicting a
   * synced pin. */
  var base = cleanFavourites(synced);
  var missing = cleanFavourites(local).filter(
    function (entry) {
      return !base.some(function (kept) {
        return kept.hash === entry.hash;
      });
    });
  var room = Math.max(0,
    FAVOURITES_CAP - base.length);
  return {
    queue: missing.slice(0, room).reverse()
      .map(function (entry) {
        return {hash: entry.hash, pinned: true};
      }),
    localOnly: missing.slice(room)};
}
function favouritesNoteText() {
  return "Pinned places synced through Devon " +
    "— the same list on every device, kept " +
    "until you unpin them, search words are " +
    "never stored. At most " +
    FAVOURITES_CAP + "; a full list refuses " +
    "new pins instead of dropping one. Pins " +
    "made while Devon is unreachable stay in " +
    "this browser and sync when it answers.";
}
/* favourites:end */
var FAVOURITES_KEY = "devon.web.favourites.v1";
var FAVOURITES_OPS_KEY =
  "devon.web.favourites.ops.v1";
var FAVOURITES_LOCAL_KEY =
  "devon.web.favourites.local.v1";
var FAVOURITES_MERGED_KEY =
  "devon.web.favourites.merged.v1";
var favouritesBase = null;
var favouritesPost = null;
var favouritesFlushing = false;
var favouritesSyncError = "";
function favouritesRead(key, fallback) {
  try {
    var raw = localStorage.getItem(key);
    return raw === null ? fallback
      : JSON.parse(raw);
  } catch (e) { return fallback; }
}
function favouritesWrite(key, value) {
  try {
    localStorage.setItem(key,
      JSON.stringify(value));
  } catch (e) { /* favourites are best-effort */ }
}
function favouritesStored() {
  return cleanFavourites(
    favouritesRead(FAVOURITES_KEY, []));
}
function favouritesLocalOnly() {
  return cleanFavourites(
    favouritesRead(FAVOURITES_LOCAL_KEY, []));
}
function favouritesOps() {
  return cleanFavouriteOps(
    favouritesRead(FAVOURITES_OPS_KEY, []));
}
function favouritesList() {
  var base = favouritesBase === null
    ? favouritesStored() : favouritesBase;
  var synced = applyFavouriteOps(
    base, favouritesOps());
  var local = favouritesLocalOnly().filter(
    function (entry) {
      return !synced.some(function (kept) {
        return kept.hash === entry.hash;
      });
    });
  return {synced: synced, local: local,
    all: synced.concat(local)};
}
function favouritesQueue(op) {
  var ops = favouritesOps().filter(
    function (kept) {
      return kept.hash !== op.hash;
    });
  ops.push(op);
  favouritesWrite(FAVOURITES_OPS_KEY, ops);
}
function favouritesToggle(hash) {
  var entry = recentEntry(hash);
  var list = favouritesList();
  if (list.local.some(function (kept) {
    return kept.hash === entry.hash;
  })) {
    favouritesWrite(FAVOURITES_LOCAL_KEY,
      favouritesLocalOnly().filter(
        function (kept) {
          return kept.hash !== entry.hash;
        }));
    favouritesRender();
    return;
  }
  var pinned = list.synced.some(
    function (kept) {
      return kept.hash === entry.hash;
    });
  if (!pinned &&
      list.all.length >= FAVOURITES_CAP) return;
  favouritesQueue(
    {hash: entry.hash, pinned: !pinned});
  syncSnapBump("favourites");
  favouritesSyncError = "";
  favouritesRender();
  favouritesFlush();
}
function favouritesFlush() {
  if (favouritesFlushing || !favouritesPost) {
    return;
  }
  var ops = favouritesOps();
  if (!ops.length) return;
  var op = ops[0];
  favouritesFlushing = true;
  var ok = false;
  favouritesPost(op).then(function (d) {
    ok = true;
    favouritesWrite(FAVOURITES_OPS_KEY,
      favouritesOps().filter(function (kept) {
        return kept.hash !== op.hash ||
          kept.pinned !== op.pinned;
      }));
    if (d && Array.isArray(d.favourites)) {
      favouritesBase =
        cleanFavouriteHashes(d.favourites);
      favouritesWrite(FAVOURITES_KEY,
        favouritesBase);
      syncSnapBump("favourites");
    }
    favouritesSyncError = "";
  }).catch(function (err) {
    if (err && err.status === 409 && op.pinned) {
      favouritesWrite(FAVOURITES_OPS_KEY,
        favouritesOps().filter(function (kept) {
          return kept.hash !== op.hash;
        }));
      var local = favouritesLocalOnly();
      if (!local.some(function (kept) {
        return kept.hash === op.hash;
      })) {
        favouritesWrite(FAVOURITES_LOCAL_KEY,
          local.concat([recentEntry(op.hash)]));
      }
      favouritesSyncError = "The synced list " +
        "is full — that pin stays in this " +
        "browser until a synced pin is removed.";
    } else {
      favouritesSyncError = "Not synced yet " +
        "— kept in this browser until Devon " +
        "is reachable.";
    }
  }).then(function () {
    favouritesFlushing = false;
    favouritesRender();
    if (ok) favouritesFlush();
  });
}
function favouritesNoteSync(rawHashes, snap) {
  if (!Array.isArray(rawHashes)) return;
  if (snap && !syncSnapSyncApplyPlan(
      syncSnapMutations, snap, "favourites").apply) {
    favouritesRender();
    favouritesFlush();
    return;
  }
  var synced = cleanFavouriteHashes(rawHashes);
  var merged = false;
  try {
    merged = localStorage.getItem(
      FAVOURITES_MERGED_KEY) === "1";
  } catch (e) { /* treat as unmerged */ }
  if (!merged) {
    var plan = favouriteMergePlan(
      synced, favouritesStored());
    plan.queue.forEach(favouritesQueue);
    if (plan.localOnly.length) {
      favouritesWrite(FAVOURITES_LOCAL_KEY,
        plan.localOnly);
    }
    try {
      localStorage.setItem(
        FAVOURITES_MERGED_KEY, "1");
    } catch (e) { /* merge may re-queue; ops dedupe */ }
  }
  favouritesBase = synced;
  favouritesWrite(FAVOURITES_KEY, synced);
  favouritesRender();
  favouritesFlush();
}
/* navfocus:start — pure nav-bar focus logic,
 * node-tested by extraction, identical in both
 * UIs. The favourites, recents, elsewhere and
 * presence bars rebuild wholesale on every
 * transcript sync and on their own flush/beat
 * settles; only the device-name input kept
 * focus, and even it lost its selection. A
 * keyboard user on a favourite link or unpin
 * button, recents Clear, the Elsewhere link or
 * Save/Clear name lost focus to the page body
 * within seconds, every sync. Every focusable
 * now carries a stable key; a render stashes
 * the focused key (and input selection) before
 * wiping and restores it only when the same
 * control still exists — junk never restores
 * and a gone control guesses nothing. */
var NAV_FOCUS_BARS = ["favourites", "recents",
  "elsewhere", "presence", "breadcrumbs"];
var NAV_FOCUS_ACTIONS = ["link", "drop", "toggle",
  "clear", "input", "save", "clear-name"];
function navFocusKey(bar, action, id) {
  if (NAV_FOCUS_BARS.indexOf(bar) < 0 ||
      NAV_FOCUS_ACTIONS.indexOf(action) < 0)
    return "";
  if (typeof id !== "string" || id.length > 300 ||
      id.indexOf("|") >= 0) return "";
  return bar + "|" + action + "|" + id;
}
function navFocusPlan(savedKey, bar, keys) {
  if (typeof savedKey !== "string" ||
      !Array.isArray(keys)) return null;
  var parts = savedKey.split("|");
  if (parts.length !== 3 || parts[0] !== bar)
    return null;
  if (navFocusKey(parts[0], parts[1], parts[2]) !==
      savedKey) return null;
  return keys.indexOf(savedKey) >= 0
    ? savedKey : null;
}
function navSelectionPlan(selStart, selEnd, len) {
  if (typeof selStart !== "number" ||
      typeof selEnd !== "number" ||
      typeof len !== "number" ||
      !isFinite(selStart) || !isFinite(selEnd) ||
      !isFinite(len) || len < 0) return null;
  var start = Math.max(0, Math.min(
    Math.floor(selStart), Math.floor(len)));
  var end = Math.max(0, Math.min(
    Math.floor(selEnd), Math.floor(len)));
  if (start > end) {
    var swap = start; start = end; end = swap;
  }
  return {start: start, end: end};
}
/* navfocus:end */
var navFocusStash = {};
function navFocusTag(el, bar, action, id) {
  var key = navFocusKey(bar, action, id);
  if (key && el && el.setAttribute)
    el.setAttribute("data-nav-focus", key);
}
function navFocusStashBar(bar, nav) {
  navFocusStash[bar] = null;
  if (typeof document === "undefined" || !nav)
    return;
  var a = document.activeElement;
  if (!a || !a.getAttribute ||
      (nav.contains && !nav.contains(a))) return;
  var key = a.getAttribute("data-nav-focus");
  if (!key) return;
  navFocusStash[bar] = {key: key,
    selStart: typeof a.selectionStart === "number"
      ? a.selectionStart : null,
    selEnd: typeof a.selectionEnd === "number"
      ? a.selectionEnd : null};
}
function navFocusRestoreBar(bar, nav) {
  var stash = navFocusStash[bar];
  navFocusStash[bar] = null;
  if (!stash || !nav || nav.hidden ||
      !nav.querySelectorAll) return;
  var els = nav.querySelectorAll("[data-nav-focus]");
  var keys = [];
  Array.prototype.forEach.call(els, function (el) {
    keys.push(el.getAttribute("data-nav-focus"));
  });
  var plan = navFocusPlan(stash.key, bar, keys);
  if (!plan) return;
  Array.prototype.forEach.call(els, function (el) {
    if (el.getAttribute("data-nav-focus") !== plan ||
        !el.focus) return;
    try { el.focus({preventScroll: true}); }
    catch (e) { el.focus(); }
    var sel = navSelectionPlan(stash.selStart,
      stash.selEnd,
      typeof el.value === "string"
        ? el.value.length : -1);
    if (sel && el.setSelectionRange) {
      try {
        el.setSelectionRange(sel.start, sel.end);
      } catch (e) { /* focus kept regardless */ }
    }
  });
}
function favouritesRender() {
  if (typeof document === "undefined" ||
      typeof location === "undefined") return;
  var nav = document.getElementById("favourites");
  if (!nav) return;
  var list = favouritesList();
  var current = recentEntry(location.hash || "");
  var pinned = list.all.some(function (entry) {
    return entry.hash === current.hash;
  });
  var full = !pinned &&
    list.all.length >= FAVOURITES_CAP;
  navFocusStashBar("favourites", nav);
  nav.textContent = "";
  var title = document.createElement("span");
  title.className = "favourite-title";
  title.textContent = "Favourites";
  title.title = favouritesNoteText();
  nav.appendChild(title);
  list.synced.forEach(function (entry) {
    favouritesEntry(nav, entry, current, false);
  });
  list.local.forEach(function (entry) {
    favouritesEntry(nav, entry, current, true);
  });
  var toggle = document.createElement("button");
  toggle.className = "favourite-toggle";
  toggle.type = "button";
  toggle.textContent = pinned ?
    "Unpin this place" : "Pin this place";
  toggle.title = favouritesNoteText();
  toggle.disabled = full;
  toggle.addEventListener("click", function () {
    favouritesToggle(location.hash || "");
  });
  navFocusTag(toggle, "favourites", "toggle", "");
  nav.appendChild(toggle);
  if (full) {
    var note = document.createElement("span");
    note.className = "favourite-full";
    note.textContent = "Full (" +
      FAVOURITES_CAP + ") — unpin one first.";
    nav.appendChild(note);
  }
  if (favouritesSyncError) {
    var err = document.createElement("span");
    err.className = "favourite-full";
    err.textContent = favouritesSyncError;
    nav.appendChild(err);
  }
  nav.hidden = false;
  navFocusRestoreBar("favourites", nav);
}
function favouritesEntry(nav, entry, current,
    localOnly) {
  var label = entry.label +
    (localOnly ? " (this browser)" : "");
  if (entry.hash === current.hash) {
    var cur = document.createElement("span");
    cur.className = "favourite-current";
    cur.setAttribute("aria-current", "page");
    cur.textContent = label;
    nav.appendChild(cur);
  } else {
    var a = document.createElement("a");
    a.className = "favourite-link";
    a.href = entry.hash;
    a.textContent = label;
    a.title = "Go to " + entry.label;
    navFocusTag(a, "favourites", "link",
      entry.hash);
    nav.appendChild(a);
  }
  var drop = document.createElement("button");
  drop.className = "favourite-drop";
  drop.type = "button";
  drop.textContent = "×";
  drop.title = "Unpin " + entry.label;
  drop.setAttribute("aria-label",
    "Unpin " + entry.label);
  drop.addEventListener("click", function () {
    favouritesToggle(entry.hash);
  });
  navFocusTag(drop, "favourites", "drop",
    entry.hash);
  nav.appendChild(drop);
}
var RECENTS_KEY = "devon.web.recents.v1";
var RECENTS_OPS_KEY = "devon.web.recents.ops.v1";
var RECENTS_MERGED_KEY =
  "devon.web.recents.merged.v1";
var recentsBase = null;
var recentsPost = null;
var recentsFlushing = false;
var recentsSyncError = "";
var recentsRecorded = "";
function recentsStored() {
  return cleanRecents(
    favouritesRead(RECENTS_KEY, []));
}
function recentsOps() {
  return cleanRecentOps(
    favouritesRead(RECENTS_OPS_KEY, []));
}
function recentsList() {
  var base = recentsBase === null
    ? recentsStored() : recentsBase;
  return applyRecentOps(base, recentsOps());
}
function recentsQueue(op) {
  var ops = op.clear ? [op]
    : recentsOps().filter(function (kept) {
        return kept.clear ||
          kept.hash !== op.hash;
      }).concat([op]);
  favouritesWrite(RECENTS_OPS_KEY, ops);
}
function recentsRecord(hash) {
  /* Record a visit only when the place changed
   * in this tab, so adopting another device's
   * list on sync never starts a flip-flop of
   * recordings between idle devices. */
  var entry = recentEntry(hash);
  if (recentsRecorded === entry.hash) return;
  recentsRecorded = entry.hash;
  var list = recentsList();
  if (list.length &&
      list[0].hash === entry.hash) return;
  recentsQueue({hash: entry.hash, clear: false});
  syncSnapBump("recents");
  recentsSyncError = "";
  recentsFlush();
}
function recentsFlush() {
  if (recentsFlushing || !recentsPost) return;
  var ops = recentsOps();
  if (!ops.length) return;
  var op = ops[0];
  recentsFlushing = true;
  var ok = false;
  recentsPost(op).then(function (d) {
    ok = true;
    favouritesWrite(RECENTS_OPS_KEY,
      recentsOps().filter(function (kept) {
        return kept.hash !== op.hash ||
          kept.clear !== op.clear;
      }));
    if (d && Array.isArray(d.recents)) {
      recentsBase = cleanRecentHashes(d.recents);
      favouritesWrite(RECENTS_KEY, recentsBase);
      syncSnapBump("recents");
    }
    recentsSyncError = "";
  }).catch(function () {
    recentsSyncError = "Not synced yet " +
      "— kept in this browser until Devon " +
      "is reachable.";
  }).then(function () {
    recentsFlushing = false;
    recentsRender();
    if (ok) recentsFlush();
  });
}
function recentsNoteSync(rawHashes, snap) {
  if (!Array.isArray(rawHashes)) return;
  if (snap && !syncSnapSyncApplyPlan(
      syncSnapMutations, snap, "recents").apply) {
    recentsRender();
    recentsFlush();
    return;
  }
  var synced = cleanRecentHashes(rawHashes);
  var merged = false;
  try {
    merged = localStorage.getItem(
      RECENTS_MERGED_KEY) === "1";
  } catch (e) { /* treat as unmerged */ }
  if (!merged) {
    recentSeedPlan(synced, recentsStored())
      .forEach(recentsQueue);
    try {
      localStorage.setItem(
        RECENTS_MERGED_KEY, "1");
    } catch (e) { /* seed may re-queue; ops dedupe */ }
  }
  recentsBase = synced;
  favouritesWrite(RECENTS_KEY, synced);
  recentsRender();
  recentsFlush();
}
function recentsRender() {
  if (typeof document === "undefined" ||
      typeof location === "undefined") return;
  var nav = document.getElementById("recents");
  if (!nav) return;
  recentsRecord(location.hash || "");
  var current = recentEntry(location.hash || "");
  var list = recentsList();
  favouritesWrite(RECENTS_KEY, list);
  navFocusStashBar("recents", nav);
  nav.textContent = "";
  var title = document.createElement("span");
  title.className = "recent-title";
  title.textContent = "Recent";
  title.title = recentsNoteText();
  nav.appendChild(title);
  list.forEach(function (entry) {
    if (entry.hash === current.hash) {
      var cur = document.createElement("span");
      cur.className = "recent-current";
      cur.setAttribute("aria-current", "page");
      cur.textContent = entry.label;
      nav.appendChild(cur);
    } else {
      var a = document.createElement("a");
      a.className = "recent-link";
      a.href = entry.hash;
      a.textContent = entry.label;
      a.title = "Go to " + entry.label;
      navFocusTag(a, "recents", "link",
        entry.hash);
      nav.appendChild(a);
    }
  });
  var clear = document.createElement("button");
  clear.className = "recent-clear";
  clear.type = "button";
  clear.textContent = "Clear";
  clear.title = recentsNoteText();
  clear.addEventListener("click", recentsClear);
  navFocusTag(clear, "recents", "clear", "");
  nav.appendChild(clear);
  if (recentsSyncError) {
    var err = document.createElement("span");
    err.className = "recent-clear";
    err.textContent = recentsSyncError;
    nav.appendChild(err);
  }
  nav.hidden = list.length < 2 && !recentsSyncError;
  navFocusRestoreBar("recents", nav);
  if (typeof placeVisibilitySync === "function") {
    placeVisibilitySync();
  }
}
function recentsClear() {
  var entry = recentEntry(
    typeof location === "undefined" ? ""
      : location.hash || "");
  recentsRecorded = entry.hash;
  recentsQueue({hash: entry.hash, clear: true});
  syncSnapBump("recents");
  recentsSyncError = "";
  recentsRender();
  recentsFlush();
}
var PLACE_DEVICE_KEY =
  "devon.web.place.device.v1";
var PLACE_OP_KEY = "devon.web.place.op.v1";
var placeDeviceId = "";
var placePost = null;
var placeFlushing = false;
var placeSynced = undefined;
var placeRecorded = "";
var placeSyncError = "";
function placeDevice() {
  if (placeDeviceId) return placeDeviceId;
  var stored = "";
  try {
    stored = localStorage.getItem(
      PLACE_DEVICE_KEY) || "";
  } catch (e) { /* mint below */ }
  if (cleanPlaceDevice(stored)) {
    placeDeviceId = stored;
    return placeDeviceId;
  }
  placeDeviceId = "d" +
    Date.now().toString(36) +
    Math.floor(Math.random() * 1e9).toString(36) +
    Math.floor(Math.random() * 1e9).toString(36);
  try {
    localStorage.setItem(PLACE_DEVICE_KEY,
      placeDeviceId);
  } catch (e) { /* tag lives for this tab */ }
  return placeDeviceId;
}
var DEVICE_LABEL_KEY =
  "devon.web.device.label.v1";
function deviceLabel() {
  try {
    return cleanDeviceLabel(localStorage.getItem(
      DEVICE_LABEL_KEY) || "");
  } catch (e) { return ""; }
}
function setDeviceLabel(label) {
  try {
    if (label) {
      localStorage.setItem(DEVICE_LABEL_KEY,
        label);
    } else {
      localStorage.removeItem(DEVICE_LABEL_KEY);
    }
  } catch (e) { /* label lives for this tab */ }
}
function placeFlush() {
  /* No flush before the first sync reporting
   * the current place: an older Devon keeps
   * the op in this browser, honestly unsynced,
   * instead of refusing it away. Latest op
   * only — where you are now is the state. */
  if (placeFlushing || !placePost ||
      placeSynced === undefined) return;
  var op = favouritesRead(PLACE_OP_KEY, null);
  if (!op || typeof op !== "object" ||
      recentEntry(op.hash || "").hash !==
        op.hash ||
      !cleanPlaceDevice(op.device)) return;
  placeFlushing = true;
  var ok = false;
  placePost(op).then(function (d) {
    ok = true;
    var kept = favouritesRead(PLACE_OP_KEY, null);
    if (kept && kept.hash === op.hash &&
        kept.device === op.device) {
      try {
        localStorage.removeItem(PLACE_OP_KEY);
      } catch (e) { /* repost is idempotent */ }
    }
    if (d && d.current_place !== undefined) {
      placeSynced = d.current_place;
      syncSnapBump("place");
    }
    placeSyncError = "";
  }).catch(function () {
    placeSyncError = "Current place not " +
      "synced yet — kept in this browser " +
      "until Devon is reachable.";
  }).then(function () {
    placeFlushing = false;
    placeRender();
    if (ok) placeFlush();
  });
}
function placeNoteSync(raw, snap) {
  if (raw === undefined) return;
  if (snap && !syncSnapSyncApplyPlan(
      syncSnapMutations, snap, "place").apply) {
    placeRender();
    placeFlush();
    return;
  }
  placeSynced = raw;
  placeRender();
  placeFlush();
}
function placeVisibilitySync() {
  if (typeof document === "undefined" ||
      typeof location === "undefined") return;
  var entry = recentEntry(location.hash || "");
  if (placeRecorded !== entry.hash) {
    placeRecorded = entry.hash;
    if (placeShouldRecord(placeSynced,
        placeDevice(), entry.hash)) {
      favouritesWrite(PLACE_OP_KEY, {
        hash: entry.hash, device: placeDevice()});
      syncSnapBump("place");
      placeSyncError = "";
    }
  }
  placeFlush();
  placeRender();
}
function placeRender() {
  if (typeof document === "undefined" ||
      typeof location === "undefined") return;
  var nav = document.getElementById("elsewhere");
  if (!nav) return;
  var other = elsewherePlace(placeSynced,
    placeDevice(), location.hash || "",
    Date.now() / 1000, presenceSynced);
  navFocusStashBar("elsewhere", nav);
  nav.textContent = "";
  if (!other && !placeSyncError) {
    nav.hidden = true;
    return;
  }
  var title = document.createElement("span");
  title.className = "recent-title";
  title.textContent = other && other.deviceName
    ? "Elsewhere on " + other.deviceName
    : "Elsewhere";
  title.title = placeVisibilityNoteText();
  nav.appendChild(title);
  if (other) {
    var a = document.createElement("a");
    a.className = "recent-link";
    a.href = other.hash;
    a.textContent = other.label + " · " +
      other.age;
    a.title = "Open " + other.label +
      " here — " + placeVisibilityNoteText();
    navFocusTag(a, "elsewhere", "link",
      other.hash);
    nav.appendChild(a);
  }
  if (placeSyncError) {
    var err = document.createElement("span");
    err.className = "recent-clear";
    err.textContent = placeSyncError;
    nav.appendChild(err);
  }
  nav.hidden = false;
  navFocusRestoreBar("elsewhere", nav);
}
var presencePost = null;
var presenceSynced = undefined;
var presenceLastBeat = 0;
var presenceBeating = false;
var presenceSyncError = "";
var presenceNameError = "";
function presenceRender() {
  if (typeof document === "undefined") return;
  var nav = document.getElementById("presence");
  if (!nav) return;
  var text = presenceSynced === undefined ? ""
    : presenceSummaryText(presenceSynced,
        placeDevice(), Date.now() / 1000);
  var prior = document.getElementById(
    "devicename");
  var typed = prior ? prior.value : null;
  navFocusStashBar("presence", nav);
  nav.textContent = "";
  if (presenceSynced === undefined &&
      !presenceSyncError) {
    nav.hidden = true;
    return;
  }
  var title = document.createElement("span");
  title.className = "recent-title";
  title.textContent = "Devices";
  title.title = presenceNoteText();
  nav.appendChild(title);
  if (text) {
    var span = document.createElement("span");
    span.textContent = text;
    span.title = presenceNoteText();
    nav.appendChild(span);
  }
  if (presenceSyncError) {
    var err = document.createElement("span");
    err.className = "recent-clear";
    err.textContent = presenceSyncError;
    nav.appendChild(err);
  }
  var input = document.createElement("input");
  input.id = "devicename";
  input.type = "text";
  input.maxLength = DEVICE_LABEL_MAX;
  input.placeholder = "Name this device";
  input.setAttribute("aria-label",
    "Name this device");
  input.value = typed !== null ? typed
    : deviceLabel();
  navFocusTag(input, "presence", "input", "");
  nav.appendChild(input);
  var save = document.createElement("button");
  save.type = "button";
  save.className = "recent-clear";
  save.textContent = "Save name";
  save.addEventListener("click", function () {
    var wanted = input.value.replace(
      /\s+/g, " ").trim();
    var clean = cleanDeviceLabel(wanted);
    if (wanted && !clean) {
      presenceNameError = "Use a short name " +
        "(up to 24 characters, no address " +
        "or long number) — nothing saved.";
      presenceRender();
      return;
    }
    presenceNameError = "";
    setDeviceLabel(clean);
    syncSnapBump("presence");
    presenceLastBeat = 0;
    presenceBeat();
    presenceRender();
  });
  navFocusTag(save, "presence", "save", "");
  nav.appendChild(save);
  if (deviceLabel()) {
    var clear = document.createElement("button");
    clear.type = "button";
    clear.className = "recent-clear";
    clear.textContent = "Clear name";
    clear.addEventListener("click", function () {
      presenceNameError = "";
      setDeviceLabel("");
      syncSnapBump("presence");
      input.value = "";
      presenceLastBeat = 0;
      presenceBeat();
      presenceRender();
    });
    navFocusTag(clear, "presence", "clear-name",
      "");
    nav.appendChild(clear);
  }
  if (presenceNameError) {
    var nameErr = document.createElement("span");
    nameErr.className = "recent-clear";
    nameErr.textContent = presenceNameError;
    nav.appendChild(nameErr);
  }
  nav.hidden = false;
  navFocusRestoreBar("presence", nav);
}
function presenceBeat() {
  /* Heartbeat piggybacks transcript sync:
   * at most one check-in per 30s from this
   * tab, only after a sync reporting
   * presence (an older Devon keeps us
   * honestly unseen instead of refusing).
   * No queue — a missed beat is just an
   * older last-seen, never a fake online. */
  if (presenceBeating || !presencePost ||
      presenceSynced === undefined) return;
  var now = Date.now() / 1000;
  if (now - presenceLastBeat < 30) return;
  presenceLastBeat = now;
  presenceBeating = true;
  presencePost({device: placeDevice(),
      label: deviceLabel()})
    .then(function (d) {
      if (d && d.presence !== undefined) {
        presenceSynced = d.presence;
        syncSnapBump("presence");
      }
      presenceSyncError = "";
    }).catch(function () {
      presenceSyncError = "This device not " +
        "checked in yet — Devon unreachable, " +
        "so other devices see an older " +
        "last-seen.";
      presenceLastBeat = 0;
    }).then(function () {
      presenceBeating = false;
      presenceRender();
    });
}
function presenceNoteSync(raw, snap) {
  if (raw === undefined) return;
  if (snap && presenceSynced !== undefined &&
      !syncSnapSyncApplyPlan(
        syncSnapMutations, snap, "presence").apply) {
    presenceRender();
    presenceBeat();
    return;
  }
  presenceSynced = raw;
  presenceRender();
  placeRender();
  ownerTypingRender();
  ownerRecordingRender();
  ownerDictatingRender();
  /* A label arriving on sync renames the
   * other-device outbox/undelivered rows and
   * the scheduled/reminder origin rows. */
  if (typeof outboxSyncRender === "function")
    outboxSyncRender();
  if (typeof undeliveredSyncRender === "function")
    undeliveredSyncRender();
  if (typeof scheduledNameRender === "function" &&
      scheduledNameRender)
    scheduledNameRender();
  if (typeof reminderNameRender === "function" &&
      reminderNameRender)
    reminderNameRender();
  if (typeof savedNameRender === "function" &&
      savedNameRender)
    savedNameRender();
  if (typeof pinNameRender === "function" &&
      pinNameRender)
    pinNameRender();
  if (typeof reactionNameRender === "function" &&
      reactionNameRender)
    reactionNameRender();
  if (typeof editedNameRender === "function" &&
      editedNameRender)
    editedNameRender();
  if (typeof draftNameRender === "function" &&
      draftNameRender)
    draftNameRender();
  if (typeof sentNameRender === "function" &&
      sentNameRender)
    sentNameRender();
  presenceBeat();
}
var ownerTypingPost = null;
var ownerTypingSynced = undefined;
var ownerTypingLastBeat = 0;
var ownerTypingLocal = false;
function ownerTypingRender() {
  if (typeof document === "undefined") return;
  var nav = document.getElementById("owner-typing");
  if (!nav) return;
  var text = ownerTypingSynced === undefined ? ""
    : ownerTypingSummaryText(ownerTypingSynced,
        placeDevice(), Date.now() / 1000,
        presenceSynced);
  nav.textContent = "";
  if (!text) {
    nav.hidden = true;
    return;
  }
  var title = document.createElement("span");
  title.className = "recent-title";
  title.textContent = "Activity";
  title.title = ownerTypingNoteText();
  nav.appendChild(title);
  var span = document.createElement("span");
  span.textContent = text;
  span.title = ownerTypingNoteText();
  nav.appendChild(span);
  nav.hidden = false;
}
function ownerTypingActivity(active) {
  /* Composer activity beats at most every
   * 4s while words are present, and stops
   * at once when cleared or sent. Only
   * after a sync reporting owner_typing
   * (an older Devon keeps us honestly
   * unseen). No queue: a missed beat just
   * expires, never a fake typing. */
  if (!ownerTypingPost ||
      ownerTypingSynced === undefined) return;
  var now = Date.now() / 1000;
  if (!active) {
    if (!ownerTypingLocal) return;
    ownerTypingLocal = false;
    ownerTypingLastBeat = 0;
    ownerTypingPost({device: placeDevice(),
      typing: false}).then(function (d) {
      if (d && d.owner_typing !== undefined) {
        ownerTypingSynced = d.owner_typing;
        syncSnapBump("typing");
      }
      ownerTypingRender();
    }).catch(function () {});
    return;
  }
  if (ownerTypingLocal &&
      now - ownerTypingLastBeat < 4) return;
  ownerTypingLocal = true;
  ownerTypingLastBeat = now;
  ownerTypingPost({device: placeDevice(),
    typing: true}).then(function (d) {
    if (d && d.owner_typing !== undefined) {
      ownerTypingSynced = d.owner_typing;
      syncSnapBump("typing");
    }
    ownerTypingRender();
  }).catch(function () {
    ownerTypingLastBeat = 0;
  });
}
function ownerTypingNoteSync(raw, snap) {
  if (raw === undefined) return;
  if (snap && ownerTypingSynced !== undefined &&
      !syncSnapSyncApplyPlan(
        syncSnapMutations, snap, "typing").apply) {
    ownerTypingRender();
    return;
  }
  ownerTypingSynced = raw;
  ownerTypingRender();
}
var ownerRecordingPost = null;
var ownerRecordingSynced = undefined;
var ownerRecordingLocal = false;
var ownerRecordingTimer = null;
function ownerRecordingRender() {
  if (typeof document === "undefined") return;
  var nav = document.getElementById(
    "owner-recording");
  if (!nav) return;
  var text = ownerRecordingSynced === undefined
    ? "" : ownerRecordingSummaryText(
        ownerRecordingSynced, placeDevice(),
        Date.now() / 1000, presenceSynced);
  nav.textContent = "";
  if (!text) {
    nav.hidden = true;
    return;
  }
  var title = document.createElement("span");
  title.className = "recent-title";
  title.textContent = "Activity";
  title.title = ownerRecordingNoteText();
  nav.appendChild(title);
  var span = document.createElement("span");
  span.textContent = text;
  span.title = ownerRecordingNoteText();
  nav.appendChild(span);
  nav.hidden = false;
}
function ownerRecordingBeat(active) {
  ownerRecordingPost({device: placeDevice(),
    recording: active}).then(function (d) {
    if (d && d.owner_recording !== undefined) {
      ownerRecordingSynced = d.owner_recording;
      syncSnapBump("recording");
    }
    ownerRecordingRender();
  }).catch(function () {});
}
function ownerRecordingActivity(active) {
  /* Recording beats at once on start and
   * every 4s while the microphone is live
   * (a note can run five minutes), and
   * stops at once on stop, discard or
   * error. Only after a sync reporting
   * owner_recording (an older Devon keeps
   * us honestly unseen). No queue: a
   * missed beat just expires, never a
   * fake recording. */
  if (!ownerRecordingPost ||
      ownerRecordingSynced === undefined) return;
  if (!active) {
    if (ownerRecordingTimer) {
      clearInterval(ownerRecordingTimer);
      ownerRecordingTimer = null;
    }
    if (!ownerRecordingLocal) return;
    ownerRecordingLocal = false;
    ownerRecordingBeat(false);
    return;
  }
  if (ownerRecordingLocal) return;
  ownerRecordingLocal = true;
  ownerRecordingBeat(true);
  ownerRecordingTimer = setInterval(
    function () {
      if (ownerRecordingLocal) {
        ownerRecordingBeat(true);
      }
    }, 4000);
}
function ownerRecordingNoteSync(raw, snap) {
  if (raw === undefined) return;
  if (snap && ownerRecordingSynced !== undefined &&
      !syncSnapSyncApplyPlan(
        syncSnapMutations, snap, "recording").apply) {
    ownerRecordingRender();
    return;
  }
  ownerRecordingSynced = raw;
  ownerRecordingRender();
}
var ownerDictatingPost = null;
var ownerDictatingSynced = undefined;
var ownerDictatingLocal = false;
var ownerDictatingTimer = null;
function ownerDictatingRender() {
  if (typeof document === "undefined") return;
  var nav = document.getElementById(
    "owner-dictating");
  if (!nav) return;
  var text = ownerDictatingSynced === undefined
    ? "" : ownerDictatingSummaryText(
        ownerDictatingSynced, placeDevice(),
        Date.now() / 1000, presenceSynced);
  nav.textContent = "";
  if (!text) {
    nav.hidden = true;
    return;
  }
  var title = document.createElement("span");
  title.className = "recent-title";
  title.textContent = "Activity";
  title.title = ownerDictatingNoteText();
  nav.appendChild(title);
  var span = document.createElement("span");
  span.textContent = text;
  span.title = ownerDictatingNoteText();
  nav.appendChild(span);
  nav.hidden = false;
}
function ownerDictatingBeat(active) {
  ownerDictatingPost({device: placeDevice(),
    dictating: active}).then(function (d) {
    if (d && d.owner_dictating !== undefined) {
      ownerDictatingSynced = d.owner_dictating;
      syncSnapBump("dictating");
    }
    ownerDictatingRender();
  }).catch(function () {});
}
function ownerDictatingActivity(active) {
  /* Dictation beats at once on
   * SpeechRecognition start and every 4s
   * while listening, and stops at once on
   * stop, end or start error. Only after
   * a sync reporting owner_dictating (an
   * older Devon keeps us honestly unseen).
   * No queue: a missed beat just expires,
   * never fake dictation. */
  if (!ownerDictatingPost ||
      ownerDictatingSynced === undefined) return;
  if (!active) {
    if (ownerDictatingTimer) {
      clearInterval(ownerDictatingTimer);
      ownerDictatingTimer = null;
    }
    if (!ownerDictatingLocal) return;
    ownerDictatingLocal = false;
    ownerDictatingBeat(false);
    return;
  }
  if (ownerDictatingLocal) return;
  ownerDictatingLocal = true;
  ownerDictatingBeat(true);
  ownerDictatingTimer = setInterval(
    function () {
      if (ownerDictatingLocal) {
        ownerDictatingBeat(true);
      }
    }, 4000);
}
function ownerDictatingNoteSync(raw, snap) {
  if (raw === undefined) return;
  if (snap && ownerDictatingSynced !== undefined &&
      !syncSnapSyncApplyPlan(
        syncSnapMutations, snap, "dictating").apply) {
    ownerDictatingRender();
    return;
  }
  ownerDictatingSynced = raw;
  ownerDictatingRender();
}
var EMOJI_RECENTS_KEY =
  "devon.web.emoji.recents.v1";
var EMOJI_RECENTS_OPS_KEY =
  "devon.web.emoji.recents.ops.v1";
var EMOJI_RECENTS_MERGED_KEY =
  "devon.web.emoji.recents.merged.v1";
var emojiRecentsBase = null;
var emojiRecentsPost = null;
var emojiRecentsFlushing = false;
var emojiRecentsSyncError = "";
function emojiRecentsLegacy() {
  /* Pre-sync picks lived under a per-UI key;
   * either may hold this browser's list. */
  var web = cleanEmojiRecents(favouritesRead(
    "devon.web.emoji.recent.v1", []));
  var consoleList = cleanEmojiRecents(
    favouritesRead(
      "devon.console.emoji.recent.v1", []));
  return cleanEmojiRecents(web.concat(consoleList));
}
function emojiRecentsStored() {
  var cached = favouritesRead(
    EMOJI_RECENTS_KEY, null);
  return Array.isArray(cached)
    ? cleanEmojiRecents(cached)
    : emojiRecentsLegacy();
}
function emojiRecentsOps() {
  return cleanEmojiOps(favouritesRead(
    EMOJI_RECENTS_OPS_KEY, []));
}
function emojiRecentsList() {
  var base = emojiRecentsBase === null
    ? emojiRecentsStored() : emojiRecentsBase;
  return applyEmojiOps(base, emojiRecentsOps());
}
function emojiRecentsQueue(op) {
  var ops = emojiRecentsOps().filter(
    function (kept) {
      return kept.emoji !== op.emoji;
    }).concat([op]).slice(-32);
  favouritesWrite(EMOJI_RECENTS_OPS_KEY, ops);
}
function emojiRecentsRender() {
  if (typeof emojiState === "undefined" ||
      typeof emojiRender !== "function") return;
  emojiState.recents = emojiRecentsList();
  if (emojiState.open) emojiRender();
}
function emojiRecentsRecord(e) {
  if (!emojiKnown(e)) return;
  if (emojiRecentsList()[0] === e &&
      !emojiRecentsOps().length) return;
  emojiRecentsQueue({emoji: e});
  syncSnapBump("emoji");
  emojiRecentsSyncError = "";
  emojiRecentsRender();
  emojiRecentsFlush();
}
function emojiRecentsFlush() {
  if (emojiRecentsFlushing ||
      !emojiRecentsPost) return;
  var ops = emojiRecentsOps();
  if (!ops.length) return;
  var op = ops[0];
  emojiRecentsFlushing = true;
  var ok = false;
  emojiRecentsPost(op).then(function (d) {
    ok = true;
    favouritesWrite(EMOJI_RECENTS_OPS_KEY,
      emojiRecentsOps().filter(function (kept) {
        return kept.emoji !== op.emoji;
      }));
    if (d && Array.isArray(d.emoji_recents)) {
      emojiRecentsBase =
        cleanEmojiRecents(d.emoji_recents);
      favouritesWrite(EMOJI_RECENTS_KEY,
        emojiRecentsBase);
      syncSnapBump("emoji");
    }
    emojiRecentsSyncError = "";
  }).catch(function () {
    emojiRecentsSyncError = "Not synced yet " +
      "— kept in this browser until Devon " +
      "is reachable.";
  }).then(function () {
    emojiRecentsFlushing = false;
    emojiRecentsRender();
    if (ok) emojiRecentsFlush();
  });
}
function emojiRecentsNoteSync(raw, snap) {
  if (!Array.isArray(raw)) return;
  if (snap && !syncSnapSyncApplyPlan(
      syncSnapMutations, snap, "emoji").apply) {
    emojiRecentsRender();
    emojiRecentsFlush();
    return;
  }
  var synced = cleanEmojiRecents(raw);
  var merged = false;
  try {
    merged = localStorage.getItem(
      EMOJI_RECENTS_MERGED_KEY) === "1";
  } catch (e) { /* treat as unmerged */ }
  if (!merged) {
    emojiSeedPlan(synced, emojiRecentsLegacy())
      .forEach(emojiRecentsQueue);
    try {
      localStorage.setItem(
        EMOJI_RECENTS_MERGED_KEY, "1");
    } catch (e) { /* seed may re-queue; ops dedupe */ }
  }
  emojiRecentsBase = synced;
  favouritesWrite(EMOJI_RECENTS_KEY, synced);
  emojiRecentsRender();
  emojiRecentsFlush();
}
var PREFERENCES_KEY =
  "devon.web.preferences.v1";
var PREFERENCES_OPS_KEY =
  "devon.web.preferences.ops.v1";
var PREFERENCES_MERGED_KEY =
  "devon.web.preferences.merged.v1";
var preferencesBase = (function () {
  var cached = favouritesRead(
    PREFERENCES_KEY, undefined);
  return cached === undefined ? undefined
    : cleanPreferences(cached);
})();
var preferencesPost = null;
var preferencesFlushing = false;
var preferencesSyncError = "";
var preferencesAppliers = [];
function preferencesLocal() {
  /* Pre-sync choices live under the legacy
   * per-choice keys shared by both UIs. */
  var theme = "auto", textSize = "default",
    speed = 1;
  try {
    theme = localStorage.getItem(
      "devon.theme.v1") || "auto";
    textSize = localStorage.getItem(
      "devon.textsize.v1") || "default";
    speed = parseFloat(localStorage.getItem(
      "devon.audiospeed.v1") || "1");
  } catch (e) { /* defaults stand */ }
  return applyPreferenceOps(null, [{
    theme: PREFERENCE_THEMES.indexOf(theme) >= 0
      ? theme : "auto",
    text_size: PREFERENCE_TEXT_SIZES.indexOf(
      textSize) >= 0 ? textSize : "default",
    audio_speed: PREFERENCE_AUDIO_SPEEDS.indexOf(
      speed) >= 0 ? speed : 1}]);
}
function preferencesWriteLocal(prefs) {
  /* Keep the legacy keys (and the boot
   * script that reads them before first
   * paint) in step with the synced choice. */
  var clean = cleanPreferences(prefs);
  if (!clean) return;
  try {
    localStorage.setItem(
      "devon.theme.v1", clean.theme);
    localStorage.setItem(
      "devon.textsize.v1", clean.text_size);
    localStorage.setItem(
      "devon.audiospeed.v1",
      String(clean.audio_speed));
  } catch (e) { /* applies for this tab */ }
}
function preferencesOps() {
  return cleanPreferenceOps(favouritesRead(
    PREFERENCES_OPS_KEY, []));
}
function preferencesCurrent() {
  var base = preferencesBase === undefined
    ? cleanPreferences(favouritesRead(
        PREFERENCES_KEY, null))
    : preferencesBase;
  if (!base)
    return applyPreferenceOps(
      preferencesLocal(), preferencesOps());
  return applyPreferenceOps(base, preferencesOps());
}
function preferencesApplyAll() {
  var current = preferencesCurrent();
  preferencesAppliers.forEach(function (fn) {
    fn(current);
  });
  return current;
}
function preferencesQueue(op) {
  var clean = cleanPreferencePartial(op);
  if (!clean) return;
  favouritesWrite(PREFERENCES_OPS_KEY,
    cleanPreferenceOps(
      preferencesOps().concat([clean])));
}
function preferencesRecord(op) {
  var clean = cleanPreferencePartial(op);
  if (!clean) return;
  /* While the synced choice is unknown or
   * unset, queue the full local choice so a
   * partial update cannot fill the other
   * fields with defaults over this browser's
   * choices; once synced, partial updates
   * preserve another device's concurrent
   * change to a different field. */
  preferencesQueue(cleanPreferences(preferencesBase)
    ? clean
    : applyPreferenceOps(preferencesLocal(),
        [clean]));
  syncSnapBump("preferences");
  preferencesSyncError = "";
  preferencesWriteLocal(preferencesCurrent());
  preferencesFlush();
}
function preferencesFlush() {
  /* Never flush before the first sync that
   * reports preferences: a stale browser must
   * adopt a synced choice, not overwrite it. */
  if (preferencesFlushing ||
      !preferencesPost ||
      preferencesBase === undefined) return;
  var ops = preferencesOps();
  if (!ops.length) return;
  var op = ops[0];
  preferencesFlushing = true;
  var ok = false;
  preferencesPost(op).then(function (d) {
    ok = true;
    favouritesWrite(PREFERENCES_OPS_KEY,
      preferenceOpsAfterFlush(
        preferencesOps(), op));
    if (d && "preferences" in d) {
      preferencesBase =
        cleanPreferences(d.preferences);
      favouritesWrite(PREFERENCES_KEY,
        preferencesBase);
      syncSnapBump("preferences");
    }
    preferencesSyncError = "";
  }).catch(function () {
    preferencesSyncError = "Not synced yet " +
      "— kept in this browser until Devon " +
      "is reachable.";
  }).then(function () {
    preferencesFlushing = false;
    preferencesWriteLocal(preferencesCurrent());
    preferencesApplyAll();
    if (ok) preferencesFlush();
  });
}
function preferencesNoteSync(raw, snap) {
  /* Undefined means the server said nothing
   * about preferences (older Devon): keep
   * local choices, seed nothing. Null is
   * unset; an object is the synced choice. */
  if (raw === undefined) {
    if (preferencesOps().length) {
      preferencesSyncError = "Not synced yet " +
        "— Devon did not report preferences.";
      preferencesApplyAll();
    }
    return;
  }
  if (snap && !syncSnapSyncApplyPlan(
      syncSnapMutations, snap,
      "preferences").apply) {
    preferencesFlush();
    return;
  }
  var synced = cleanPreferences(raw);
  var merged = false;
  try {
    merged = localStorage.getItem(
      PREFERENCES_MERGED_KEY) === "1";
  } catch (e) { /* treat as unmerged */ }
  if (!merged) {
    preferenceSeedPlan(synced, preferencesLocal())
      .forEach(preferencesQueue);
    try {
      localStorage.setItem(
        PREFERENCES_MERGED_KEY, "1");
    } catch (e) { /* seed may re-queue; ops merge */ }
  }
  preferencesBase = synced;
  favouritesWrite(PREFERENCES_KEY, synced);
  if (synced || preferencesOps().length)
    preferencesWriteLocal(preferencesCurrent());
  preferencesApplyAll();
  preferencesFlush();
}
var NOTIFY_WANT_KEY =
  "devon.web.notify.want.v1";
var NOTIFY_WANT_OPS_KEY =
  "devon.web.notify.want.ops.v1";
var NOTIFY_WANT_MERGED_KEY =
  "devon.web.notify.want.merged.v1";
var notifyWantBase = (function () {
  var cached = favouritesRead(
    NOTIFY_WANT_KEY, undefined);
  return cached === undefined ? undefined
    : cleanNotifyWant(cached);
})();
var notifyWantPost = null;
var notifyWantFlushing = false;
var notifyWantSyncError = "";
var notifyWantAppliers = [];
function notifyWantLegacyOn() {
  /* Pre-sync the want lived under a per-UI
   * key; either may hold this browser's. */
  try {
    return localStorage.getItem(
      "devon.web.chat.notify") === "1" ||
      localStorage.getItem(
        "devon.console.chat.notify") === "1";
  } catch (e) { return false; }
}
function notifyWantOps() {
  return cleanNotifyOps(favouritesRead(
    NOTIFY_WANT_OPS_KEY, []));
}
function notifyWantCurrent() {
  var ops = notifyWantOps();
  if (ops.length) return ops[0].notify;
  if (notifyWantBase === true ||
      notifyWantBase === false)
    return notifyWantBase;
  if (notifyWantBase === undefined &&
      notifyWantLegacyOn()) return true;
  return null;
}
function notifyWantApply() {
  var want = notifyWantCurrent();
  if (want === true || want === false) {
    /* Keep both legacy keys in step so a
     * reload (either UI) starts from the
     * synced want, never a stale one. */
    try {
      localStorage.setItem(
        "devon.web.chat.notify",
        want ? "1" : "0");
      localStorage.setItem(
        "devon.console.chat.notify",
        want ? "1" : "0");
    } catch (e) { /* applies this tab */ }
  }
  notifyWantAppliers.forEach(function (fn) {
    fn(want === true);
  });
  return want;
}
function notifyWantQueue(want) {
  favouritesWrite(NOTIFY_WANT_OPS_KEY,
    cleanNotifyOps([{notify: want}]));
}
function notifyWantRecord(want) {
  if (want !== true && want !== false)
    return;
  notifyWantQueue(want);
  syncSnapBump("notify");
  notifyWantSyncError = "";
  notifyWantApply();
  notifyWantFlush();
}
function notifyWantFlush() {
  /* Never flush before the first sync that
   * reports the want: a stale browser must
   * adopt a synced want, not overwrite it
   * with a queued change from before. */
  if (notifyWantFlushing || !notifyWantPost ||
      notifyWantBase === undefined) return;
  var ops = notifyWantOps();
  if (!ops.length) return;
  var op = ops[0];
  notifyWantFlushing = true;
  var ok = false;
  notifyWantPost(op).then(function (d) {
    ok = true;
    favouritesWrite(NOTIFY_WANT_OPS_KEY,
      notifyOpsAfterFlush(
        notifyWantOps(), op));
    if (d && "notify_want" in d) {
      notifyWantBase =
        cleanNotifyWant(d.notify_want);
      favouritesWrite(NOTIFY_WANT_KEY,
        notifyWantBase);
      syncSnapBump("notify");
    }
    notifyWantSyncError = "";
  }).catch(function () {
    notifyWantSyncError = "Not synced yet " +
      "— kept in this browser until Devon " +
      "is reachable.";
  }).then(function () {
    notifyWantFlushing = false;
    notifyWantApply();
    if (ok) notifyWantFlush();
  });
}
function notifyWantNoteSync(raw, snap) {
  /* Undefined means the server said nothing
   * about the want (older Devon): keep the
   * local choice, seed nothing. Null is
   * unset; a boolean is the synced want. */
  if (raw === undefined) {
    if (notifyWantOps().length) {
      notifyWantSyncError = "Not synced " +
        "yet — Devon did not report the " +
        "notification choice.";
      notifyWantApply();
    }
    return;
  }
  if (snap && !syncSnapSyncApplyPlan(
      syncSnapMutations, snap, "notify").apply) {
    notifyWantFlush();
    return;
  }
  var synced = cleanNotifyWant(raw);
  var merged = false;
  try {
    merged = localStorage.getItem(
      NOTIFY_WANT_MERGED_KEY) === "1";
  } catch (e) { /* treat as unmerged */ }
  if (!merged) {
    if (!notifyWantOps().length) {
      notifySeedPlan(
        synced, notifyWantLegacyOn())
        .forEach(function (op) {
          notifyWantQueue(op.notify);
        });
    }
    try {
      localStorage.setItem(
        NOTIFY_WANT_MERGED_KEY, "1");
    } catch (e) { /* seed may re-queue */ }
  }
  notifyWantBase = synced;
  favouritesWrite(NOTIFY_WANT_KEY, synced);
  notifyWantApply();
  notifyWantFlush();
}
var READ_SEQ_KEY =
  "devon.web.read.seq.v1";
var READ_SEQ_OPS_KEY =
  "devon.web.read.seq.ops.v1";
var READ_SEQ_MERGED_KEY =
  "devon.web.read.seq.merged.v1";
var readSeqBase = (function () {
  var cached = favouritesRead(
    READ_SEQ_KEY, undefined);
  return cached === undefined ? undefined
    : cleanReadSeq(cached);
})();
var readSeqPost = null;
var readSeqFlushing = false;
var readSeqSyncError = "";
var readSeqAppliers = [];
function readSeqLegacy() {
  /* Pre-sync the read seq lived under a
   * per-UI key; either may hold this
   * browser's furthest read. */
  var best = 0;
  ["devon.web.chat.readseq",
   "devon.console.chat.readseq"]
    .forEach(function (key) {
      try {
        var seq = cleanReadSeq(parseInt(
          localStorage.getItem(key) || "0",
          10));
        if (seq !== null && seq > best)
          best = seq;
      } catch (e) { /* unreadable: no seed */ }
    });
  return best;
}
function readSeqOps() {
  return cleanReadOps(favouritesRead(
    READ_SEQ_OPS_KEY, []));
}
function readSeqCurrent() {
  var seq = applyReadOps(
    readSeqBase === undefined ? null
      : readSeqBase, readSeqOps());
  if (readSeqBase === undefined) {
    var legacy = readSeqLegacy();
    if (legacy > seq) seq = legacy;
  }
  return seq;
}
function readSeqApply() {
  var seq = readSeqCurrent();
  if (seq > 0) {
    /* Keep both legacy keys at least this
     * far so a reload (either UI) starts
     * from the synced read, never behind
     * it; never lower a key a this-browser
     * clear advanced locally. */
    ["devon.web.chat.readseq",
     "devon.console.chat.readseq"]
      .forEach(function (key) {
        try {
          var held = parseInt(
            localStorage.getItem(key) || "0",
            10) || 0;
          if (seq > held)
            localStorage.setItem(
              key, String(seq));
        } catch (e) { /* applies this tab */ }
      });
  }
  readSeqAppliers.forEach(function (fn) {
    fn(seq);
  });
  return seq;
}
function readSeqQueue(seq) {
  favouritesWrite(READ_SEQ_OPS_KEY,
    cleanReadOps(readSeqOps().concat(
      [{read_seq: seq}])));
}
function readSeqRecord(seq) {
  var clean = cleanReadSeq(seq);
  if (!clean || clean <= readSeqCurrent())
    return;
  readSeqQueue(clean);
  syncSnapBump("read");
  readSeqSyncError = "";
  readSeqApply();
  readSeqFlush();
}
function readSeqFlush() {
  /* Never flush before the first sync that
   * reports the read seq: a stale browser
   * must merge with the synced seq first.
   * The server max-merges too, so a queued
   * advance can never pull another device
   * back to unread. */
  if (readSeqFlushing || !readSeqPost ||
      readSeqBase === undefined) return;
  var ops = readSeqOps();
  if (!ops.length) return;
  var op = ops[0];
  readSeqFlushing = true;
  var ok = false;
  readSeqPost(op).then(function (d) {
    ok = true;
    favouritesWrite(READ_SEQ_OPS_KEY,
      readOpsAfterFlush(readSeqOps(), op));
    if (d && "read_seq" in d) {
      readSeqBase = cleanReadSeq(d.read_seq);
      favouritesWrite(
        READ_SEQ_KEY, readSeqBase);
    }
    readSeqSyncError = "";
  }).catch(function () {
    readSeqSyncError = "Read state not " +
      "synced yet — kept in this browser " +
      "until Devon is reachable.";
  }).then(function () {
    readSeqFlushing = false;
    syncSnapBump("read");
    readSeqApply();
    if (ok) readSeqFlush();
  });
}
function readSeqNoteSync(raw, snap) {
  /* Undefined means the server said nothing
   * about the read seq (older Devon): keep
   * the local read, seed nothing. Null is
   * unset; a number is the synced seq. */
  if (raw === undefined) {
    if (readSeqOps().length) {
      readSeqSyncError = "Read state not " +
        "synced yet — Devon did not report " +
        "the read state.";
      readSeqApply();
    }
    return;
  }
  if (snap && readSeqBase !== undefined &&
      !syncSnapSyncApplyPlan(syncSnapMutations, snap,
        "read").apply) {
    /* Stale snapshot: a read advance began since this
     * sync began and may already have flushed and
     * landed; regressing the base would resurrect
     * unread. Keep the base, still apply/flush. An
     * undefined base still seeds: no flush can have
     * landed before seeding. */
    readSeqApply();
    readSeqFlush();
    return;
  }
  var synced = cleanReadSeq(raw);
  var merged = false;
  try {
    merged = localStorage.getItem(
      READ_SEQ_MERGED_KEY) === "1";
  } catch (e) { /* treat as unmerged */ }
  if (!merged) {
    readSeedPlan(synced, readSeqLegacy())
      .forEach(function (op) {
        readSeqQueue(op.read_seq);
      });
    try {
      localStorage.setItem(
        READ_SEQ_MERGED_KEY, "1");
    } catch (e) { /* seed may re-queue */ }
  }
  readSeqBase = synced;
  favouritesWrite(READ_SEQ_KEY, synced);
  readSeqApply();
  readSeqFlush();
}
var DRAFT_SYNC_KEY =
  "devon.draft.sync.v1";
var DRAFT_SYNC_OPS_KEY =
  "devon.draft.sync.ops.v1";
var DRAFT_SYNC_MERGED_KEY =
  "devon.draft.sync.merged.v1";
var draftSyncBase = (function () {
  var cached = favouritesRead(
    DRAFT_SYNC_KEY, undefined);
  return cached === undefined ? undefined
    : cleanSyncedDraft(cached) || undefined;
})();
var draftSyncPost = null;
var draftSyncFlushing = false;
var draftSyncError = "";
var draftSyncAppliers = [];
var draftSyncComposer = null;
var draftSyncTimer = null;
function draftSyncLegacy() {
  /* Pre-sync the draft lived under a
   * per-UI key; either may hold this
   * browser's newest draft. */
  var best = null;
  ["devon.web.draft.v1",
   "devon.console.draft.v1"]
    .forEach(function (key) {
      try {
        var draft = parseDraft(
          localStorage.getItem(key));
        if (draft && (!best ||
            (draft.ts || 0) >=
              (best.ts || 0)))
          best = draft;
      } catch (e) { /* unreadable: no seed */ }
    });
  return best;
}
function draftSyncOps() {
  return cleanDraftOps(favouritesRead(
    DRAFT_SYNC_OPS_KEY, []));
}
function draftSyncQueue(draft, baseRev,
                        device) {
  favouritesWrite(DRAFT_SYNC_OPS_KEY,
    cleanDraftOps([{ draft: draft,
      base_rev: baseRev,
      device: device }]));
}
function draftSyncRecord(draft) {
  var clean = draft ? cleanDraft(draft)
    : null;
  var ops = draftSyncOps();
  if (!clean && draftSyncBase ===
        undefined && !ops.length)
    return;
  if (draftSyncBase !== undefined &&
      draftEqual(clean,
        draftSyncBase.draft) &&
      !ops.length &&
      (!draftSyncBase.device ||
       draftSyncBase.device ===
         (typeof placeDevice === "function"
           ? placeDevice() : "")))
    return;
  draftSyncQueue(clean, draftSyncBase
    ? draftSyncBase.rev : 0,
    typeof placeDevice === "function"
      ? placeDevice() : "");
  draftSyncError = "";
  draftSyncSchedule(!clean);
}
function draftSyncSchedule(immediate) {
  if (draftSyncTimer)
    clearTimeout(draftSyncTimer);
  draftSyncTimer = setTimeout(
    draftSyncFlush, immediate ? 0 : 700);
}
function draftSyncApplySynced(prevBase,
                              synced) {
  if (synced.rev === 0) return;
  var composer = draftSyncComposer
    ? draftSyncComposer() : null;
  var plan = draftAdoptPlan(composer,
    prevBase ? prevBase.draft : undefined,
    synced.draft);
  if (plan === "same") return;
  draftSyncAppliers.forEach(function (fn) {
    fn(plan, synced.draft, synced.device);
  });
}
function draftSyncFlush() {
  /* Never flush before the first sync
   * that reports the draft: a stale
   * browser must merge first. The server
   * revision guard refuses a stale base,
   * so nothing is silently overwritten. */
  if (draftSyncFlushing || !draftSyncPost ||
      draftSyncBase === undefined) return;
  var ops = draftSyncOps();
  if (!ops.length) return;
  var op = ops[0];
  draftSyncFlushing = true;
  var ok = false;
  draftSyncPost(op).then(function (d) {
    ok = true;
    var synced = d
      ? cleanSyncedDraft(d.composer_draft)
      : null;
    if (synced) {
      var prevBase = draftSyncBase;
      var revPlan = draftRevPlan(
        prevBase ? prevBase.rev : undefined,
        synced.rev);
      if (revPlan.action === "stale") {
        favouritesWrite(DRAFT_SYNC_OPS_KEY,
          draftOpsAfterFlush(
            draftSyncOps(), op, prevBase.rev));
      } else {
      draftSyncBase = synced;
      favouritesWrite(
        DRAFT_SYNC_KEY, synced);
      favouritesWrite(DRAFT_SYNC_OPS_KEY,
        draftOpsAfterFlush(
          draftSyncOps(), op, synced.rev));
      if (!draftSyncOps().length &&
          draftEqual(
            draftSyncComposer
              ? draftSyncComposer() : null,
            synced.draft))
        draftSyncAppliers.forEach(
          function (fn) {
            fn("saved", synced.draft);
          });
      else if (prevBase &&
          prevBase.rev !== synced.rev &&
          !draftSyncOps().length)
        draftSyncApplySynced(
          prevBase, synced);
      }
    }
    draftSyncError = "";
  }).catch(function (err) {
    var synced = err && err.data
      ? cleanSyncedDraft(
          err.data.composer_draft)
      : null;
    if (err && err.status === 409 &&
        synced) {
      /* Another device landed first: drop
       * the stale edit, keep this composer
       * exactly as typed, and name it. The
       * next keystroke records against the
       * new revision. */
      var prevBase = draftSyncBase;
      var revPlan = draftRevPlan(
        prevBase ? prevBase.rev : undefined,
        synced.rev);
      if (revPlan.action === "stale") {
        favouritesWrite(DRAFT_SYNC_OPS_KEY,
          draftOpsAfterFlush(
            draftSyncOps(), op, prevBase.rev));
        draftSyncError = "";
        return;
      }
      draftSyncBase = synced;
      favouritesWrite(
        DRAFT_SYNC_KEY, synced);
      favouritesWrite(
        DRAFT_SYNC_OPS_KEY, []);
      draftSyncError = "";
      draftSyncApplySynced(
        prevBase, synced);
      return;
    }
    draftSyncError = "Draft not synced " +
      "yet — kept in this browser until " +
      "Devon is reachable.";
    draftSyncAppliers.forEach(function (fn) {
      fn("error", null);
    });
  }).then(function () {
    draftSyncFlushing = false;
    if (ok && draftSyncOps().length)
      draftSyncFlush();
  });
}
function draftSyncNoteSync(raw) {
  /* Undefined means the server said
   * nothing about the draft (older
   * Devon): keep the local draft, seed
   * nothing, flush nothing blind. */
  if (raw === undefined) {
    if (draftSyncOps().length) {
      draftSyncError = "Draft not synced " +
        "yet — Devon did not report " +
        "the draft.";
      draftSyncAppliers.forEach(
        function (fn) {
          fn("error", null);
        });
    }
    return;
  }
  var synced = cleanSyncedDraft(raw);
  if (!synced) return;
  var prevBase = draftSyncBase;
  var revPlan = draftRevPlan(
    prevBase ? prevBase.rev : undefined,
    synced.rev);
  if (revPlan.action === "stale" ||
      revPlan.action === "ignore") return;
  var merged = false;
  try {
    merged = localStorage.getItem(
      DRAFT_SYNC_MERGED_KEY) === "1";
  } catch (e) { /* treat as unmerged */ }
  if (!merged) {
    draftSeedPlan(synced,
        draftSyncLegacy(),
        typeof placeDevice === "function"
          ? placeDevice() : "")
      .forEach(function (op) {
        draftSyncQueue(op.draft,
          op.base_rev, op.device);
      });
    try {
      localStorage.setItem(
        DRAFT_SYNC_MERGED_KEY, "1");
    } catch (e) { /* seed may re-queue */ }
  }
  draftSyncBase = synced;
  favouritesWrite(DRAFT_SYNC_KEY, synced);
  var ops = draftSyncOps();
  if (ops.length) {
    if (synced.rev === 0 ||
        ops[0].base_rev === synced.rev) {
      draftSyncFlush();
      return;
    }
    favouritesWrite(DRAFT_SYNC_OPS_KEY, []);
    if (draftEqual(ops[0].draft,
        synced.draft))
      return;
  }
  if (revPlan.action !== "same")
    draftSyncApplySynced(prevBase, synced);
}
if (typeof document !== "undefined" &&
    document.addEventListener) {
  document.addEventListener(
    "visibilitychange", function () {
      if (document.hidden)
        draftSyncFlush();
    });
}
if (typeof window !== "undefined" &&
    window.addEventListener) {
  window.addEventListener(
    "pagehide", function () {
      draftSyncFlush();
    });
}
var OUTBOX_SYNC_OPS_KEY =
  "devon.outbox.sync.ops.v1";
var outboxSyncBase = undefined;
var outboxSyncPost = null;
var outboxSyncFlushing = false;
var outboxSyncError = "";
var outboxSyncLocal = null;
var outboxSyncDrop = null;
var outboxSyncRender = null;
var scheduledNameRender = null;
var reminderNameRender = null;
var savedNameRender = null;
var pinNameRender = null;
var reactionNameRender = null;
var editedNameRender = null;
var draftNameRender = null;
function outboxSyncOps() {
  return cleanOutboxOps(favouritesRead(
    OUTBOX_SYNC_OPS_KEY, []));
}
function outboxSyncQueue(op) {
  favouritesWrite(OUTBOX_SYNC_OPS_KEY,
    outboxOpsQueue(outboxSyncOps(), op));
}
function outboxSyncRecord(action, itemOrId) {
  var op = action === "register"
    ? { action: action,
        client_id: itemOrId &&
          itemOrId.client_id,
        item: outboxMetadata(itemOrId,
          placeDevice()) }
    : { action: action, client_id: itemOrId };
  if (!cleanOutboxOp(op)) return;
  outboxSyncQueue(op);
  syncSnapBump("outbox");
  outboxSyncError = "";
  outboxSyncFlush();
}
function outboxSyncItems() {
  return outboxSyncBase
    ? outboxSyncBase.items : undefined;
}
function outboxSyncFlush() {
  /* Never flush before the first sync
   * that reports the outbox: a stale
   * browser must merge (and honour
   * cancels) first. */
  if (outboxSyncFlushing || !outboxSyncPost ||
      outboxSyncBase === undefined) return;
  var ops = outboxSyncOps();
  if (!ops.length) return;
  var op = ops[0];
  outboxSyncFlushing = true;
  var ok = false;
  outboxSyncPost(op).then(function (d) {
    ok = true;
    if (d && Array.isArray(d.outbox_items)) {
      outboxSyncBase = {
        items: cleanSyncedOutbox(d.outbox_items),
        cancelled: cleanOutboxCancelled(
          d.outbox_cancelled) };
    }
    favouritesWrite(OUTBOX_SYNC_OPS_KEY,
      outboxSyncOps().filter(function (o) {
        return JSON.stringify(o) !==
          JSON.stringify(op);
      }));
    outboxSyncError = "";
  }).catch(function (err) {
    var code = err && err.data && err.data.code;
    if (err && err.status === 409 &&
        (code === "outbox_already_delivered" ||
         code === "outbox_cancelled" ||
         code === "outbox_limit")) {
      if (err.data &&
          Array.isArray(err.data.outbox_items)) {
        outboxSyncBase = {
          items: cleanSyncedOutbox(
            err.data.outbox_items),
          cancelled: cleanOutboxCancelled(
            err.data.outbox_cancelled) };
      }
      favouritesWrite(OUTBOX_SYNC_OPS_KEY,
        outboxSyncOps().filter(function (o) {
          return JSON.stringify(o) !==
            JSON.stringify(op);
        }));
      outboxSyncError = err.message || "";
      ok = true;
      return;
    }
    outboxSyncError = "Queued preview not " +
      "synced yet — kept in this browser " +
      "until Devon is reachable.";
  }).then(function () {
    outboxSyncFlushing = false;
    syncSnapBump("outbox");
    if (outboxSyncRender) outboxSyncRender();
    if (ok && outboxSyncOps().length)
      outboxSyncFlush();
  });
}
function outboxSyncNoteSync(itemsRaw,
                            cancelledRaw, snap) {
  /* Undefined means the server said
   * nothing about the outbox (older
   * Devon): keep the local queue, flush
   * nothing blind. */
  if (itemsRaw === undefined) {
    if (outboxSyncOps().length)
      outboxSyncError = "Queued preview " +
        "not synced yet — Devon did not " +
        "report the outbox.";
    return;
  }
  if (snap && outboxSyncBase !== undefined &&
      !syncSnapSyncApplyPlan(syncSnapMutations, snap,
        "outbox").apply) {
    /* Stale snapshot: a register/cancel began since
     * this sync began and may already have flushed;
     * applying it would resurrect a cancelled preview
     * or drop a registered one. Keep the base, still
     * render/flush. An undefined base still seeds. */
    if (outboxSyncRender) outboxSyncRender();
    outboxSyncFlush();
    return;
  }
  outboxSyncBase = {
    items: cleanSyncedOutbox(itemsRaw),
    cancelled: cleanOutboxCancelled(
      cancelledRaw) };
  var local = outboxSyncLocal
    ? outboxSyncLocal() : [];
  var plan = outboxSyncPlan(local,
    outboxSyncBase.items,
    outboxSyncBase.cancelled, placeDevice());
  if (plan.drop.length && outboxSyncDrop)
    outboxSyncDrop(plan.drop);
  plan.register.forEach(function (meta) {
    outboxSyncQueue({ action: "register",
      client_id: meta.client_id, item: meta });
  });
  plan.ack.forEach(function (id) {
    outboxSyncQueue({ action: "ack",
      client_id: id });
  });
  if (outboxSyncRender) outboxSyncRender();
  outboxSyncFlush();
}
var UNDELIVERED_SYNC_OPS_KEY =
  "devon.undelivered.sync.ops.v1";
var undeliveredSyncBase = undefined;
var undeliveredSyncPost = null;
var undeliveredSyncFlushing = false;
var undeliveredSyncError = "";
var undeliveredSyncLocal = null;
var undeliveredSyncDrop = null;
var undeliveredSyncRender = null;
function undeliveredSyncOps() {
  return cleanUndeliveredOps(favouritesRead(
    UNDELIVERED_SYNC_OPS_KEY, []));
}
function undeliveredSyncQueue(op) {
  favouritesWrite(UNDELIVERED_SYNC_OPS_KEY,
    undeliveredOpsQueue(undeliveredSyncOps(), op));
}
function undeliveredSyncRecord(action, entryOrId) {
  var op = action === "register"
    ? { action: action,
        client_id: entryOrId && entryOrId.client_id,
        item: undeliveredMetadata(entryOrId,
          placeDevice()) }
    : { action: action, client_id: entryOrId };
  if (!cleanUndeliveredOp(op)) return;
  undeliveredSyncQueue(op);
  syncSnapBump("undelivered");
  undeliveredSyncError = "";
  undeliveredSyncFlush();
}
function undeliveredSyncItems() {
  return undeliveredSyncBase
    ? undeliveredSyncBase.items : undefined;
}
function undeliveredSyncFlush() {
  if (undeliveredSyncFlushing ||
      !undeliveredSyncPost ||
      undeliveredSyncBase === undefined) return;
  var ops = undeliveredSyncOps();
  if (!ops.length) return;
  var op = ops[0];
  undeliveredSyncFlushing = true;
  var ok = false;
  undeliveredSyncPost(op).then(function (d) {
    ok = true;
    if (d && Array.isArray(d.undelivered_items)) {
      undeliveredSyncBase = {
        items: cleanSyncedUndelivered(
          d.undelivered_items),
        resolved: cleanUndeliveredResolved(
          d.undelivered_resolved) };
    }
    favouritesWrite(UNDELIVERED_SYNC_OPS_KEY,
      undeliveredSyncOps().filter(function (o) {
        return JSON.stringify(o) !==
          JSON.stringify(op);
      }));
    undeliveredSyncError = "";
  }).catch(function (err) {
    var code = err && err.data && err.data.code;
    if (err && err.status === 409 &&
        (code === "undelivered_resolved" ||
         code === "undelivered_already_delivered" ||
         code === "undelivered_limit")) {
      if (err.data &&
          Array.isArray(err.data.undelivered_items)) {
        undeliveredSyncBase = {
          items: cleanSyncedUndelivered(
            err.data.undelivered_items),
          resolved: cleanUndeliveredResolved(
            err.data.undelivered_resolved) };
      }
      favouritesWrite(UNDELIVERED_SYNC_OPS_KEY,
        undeliveredSyncOps().filter(function (o) {
          return JSON.stringify(o) !==
            JSON.stringify(op);
        }));
      undeliveredSyncError = err.message || "";
      ok = true;
      return;
    }
    undeliveredSyncError = "Undelivered words " +
      "not synced yet — kept in this browser " +
      "until Devon is reachable.";
  }).then(function () {
    undeliveredSyncFlushing = false;
    syncSnapBump("undelivered");
    if (undeliveredSyncRender)
      undeliveredSyncRender();
    if (ok && undeliveredSyncOps().length)
      undeliveredSyncFlush();
  });
}
function undeliveredSyncNoteSync(itemsRaw, resolvedRaw, snap) {
  if (itemsRaw === undefined) {
    if (undeliveredSyncOps().length)
      undeliveredSyncError = "Undelivered words " +
        "not synced yet — Devon did not report them.";
    return;
  }
  if (snap && undeliveredSyncBase !== undefined &&
      !syncSnapSyncApplyPlan(syncSnapMutations, snap,
        "undelivered").apply) {
    /* Stale snapshot: a register/dismiss began since
     * this sync began and may already have flushed;
     * applying it would resurrect a resolved preview
     * or drop a registered one. Keep the base, still
     * render/flush. An undefined base still seeds. */
    if (undeliveredSyncRender)
      undeliveredSyncRender();
    undeliveredSyncFlush();
    return;
  }
  undeliveredSyncBase = {
    items: cleanSyncedUndelivered(itemsRaw),
    resolved: cleanUndeliveredResolved(resolvedRaw) };
  var local = undeliveredSyncLocal
    ? undeliveredSyncLocal() : [];
  var plan = undeliveredSyncPlan(local,
    undeliveredSyncBase.items,
    undeliveredSyncBase.resolved, placeDevice());
  if (plan.drop.length && undeliveredSyncDrop)
    undeliveredSyncDrop(plan.drop);
  plan.register.forEach(function (meta) {
    undeliveredSyncQueue({ action: "register",
      client_id: meta.client_id, item: meta });
  });
  plan.ack.forEach(function (id) {
    undeliveredSyncQueue({ action: "ack",
      client_id: id });
  });
  if (undeliveredSyncRender)
    undeliveredSyncRender();
  undeliveredSyncFlush();
}
function breadcrumbRender() {
  if (typeof document === "undefined" ||
      typeof location === "undefined") return;
  var nav = document.getElementById("breadcrumbs");
  if (!nav) return;
  var trail = breadcrumbTrail(location.hash || "");
  navFocusStashBar("breadcrumbs", nav);
  nav.textContent = "";
  trail.forEach(function (crumb, i) {
    if (i) {
      var sep = document.createElement("span");
      sep.className = "breadcrumb-sep";
      sep.setAttribute("aria-hidden", "true");
      sep.textContent = "›";
      nav.appendChild(sep);
    }
    if (crumb.current) {
      var cur = document.createElement("span");
      cur.className = "breadcrumb-current";
      cur.setAttribute("aria-current", "page");
      cur.textContent = crumb.label;
      nav.appendChild(cur);
    } else {
      var a = document.createElement("a");
      a.className = "breadcrumb-link";
      a.href = crumb.hash;
      a.textContent = crumb.label;
      a.title = "Go back up to " + crumb.label;
      navFocusTag(a, "breadcrumbs", "link",
        crumb.hash);
      nav.appendChild(a);
    }
  });
  nav.hidden = trail.length < 2;
  navFocusRestoreBar("breadcrumbs", nav);
  recentsRender();
  favouritesRender();
}
var hashHistoryApplying = false;
function hashHistoryWrite(want, mode) {
  if (typeof location === "undefined" ||
      typeof history === "undefined") return "none";
  var action = hashHistoryAction(location.hash || "",
    want, mode, hashHistoryApplying);
  if (action === "none") {
    breadcrumbRender();
    return action;
  }
  try {
    history[action + "State"](null, "",
      hashHistoryUrl(location.pathname, want));
  } catch (e) { /* file:// etc: link just lags */ }
  breadcrumbRender();
  return action;
}
/* textsize:start — pure text-size logic, node-tested by
 * extraction, identical in both UIs. Four stepped sizes scale
 * the transcript and composer via one CSS variable; anything
 * stored that is not a known step reads as Default, never as
 * a guessed size, and stepping clamps at both ends instead
 * of wrapping or running away. */
var TEXT_SIZES = [
  ["small", "Small", 0.9],
  ["default", "Default", 1],
  ["large", "Large", 1.15],
  ["xlarge", "Extra large", 1.3]
];
function textSizeChoice(raw) {
  for (var i = 0; i < TEXT_SIZES.length; i++) {
    if (TEXT_SIZES[i][0] === raw) return raw;
  }
  return "default";
}
function textSizeEntry(choice) {
  var c = textSizeChoice(choice);
  for (var i = 0; i < TEXT_SIZES.length; i++) {
    if (TEXT_SIZES[i][0] === c) return TEXT_SIZES[i];
  }
  return TEXT_SIZES[1];
}
function textSizeScale(choice) {
  return textSizeEntry(choice)[2];
}
function textSizeStep(choice, dir) {
  var c = textSizeChoice(choice);
  var idx = 1;
  for (var i = 0; i < TEXT_SIZES.length; i++) {
    if (TEXT_SIZES[i][0] === c) idx = i;
  }
  idx += dir < 0 ? -1 : 1;
  if (idx < 0) idx = 0;
  if (idx > TEXT_SIZES.length - 1) idx = TEXT_SIZES.length - 1;
  return TEXT_SIZES[idx][0];
}
function textSizeLabel(choice) {
  var e = textSizeEntry(choice);
  return "Text: " + e[1] + " (" +
    Math.round(e[2] * 100) + "%)";
}
/* textsize:end */
/* audiospeed:start — pure audio playback-speed logic,
 * node-tested by extraction, identical in both UIs. One
 * shared speed (0.75/1/1.25/1.5/2x) applies to every audio
 * and voice player, current and future; anything stored
 * that is not a known speed reads as 1x, never a guessed
 * rate, and pitch is preserved where the browser supports
 * it. */
var AUDIO_SPEEDS = [0.75, 1, 1.25, 1.5, 2];
function audioSpeedChoice(raw) {
  var n = typeof raw === "number" ? raw : parseFloat(raw);
  for (var i = 0; i < AUDIO_SPEEDS.length; i++) {
    if (AUDIO_SPEEDS[i] === n) return n;
  }
  return 1;
}
function audioSpeedNext(raw) {
  var c = audioSpeedChoice(raw);
  var idx = AUDIO_SPEEDS.indexOf(c);
  return AUDIO_SPEEDS[(idx + 1) % AUDIO_SPEEDS.length];
}
function audioSpeedLabel(raw) {
  var c = audioSpeedChoice(raw);
  return "Speed: " + c + "\u00d7" +
    (c === 1 ? " (normal)" : "");
}
function applyAudioSpeed(node, raw) {
  if (!node) return false;
  var c = audioSpeedChoice(raw);
  try {
    node.playbackRate = c;
    node.defaultPlaybackRate = c;
    if ("preservesPitch" in node) node.preservesPitch = true;
    if ("mozPreservesPitch" in node) {
      node.mozPreservesPitch = true;
    }
    if ("webkitPreservesPitch" in node) {
      node.webkitPreservesPitch = true;
    }
  } catch (e) { return false; }
  return true;
}
/* audiospeed:end */
/* pins:start — pure pin logic, node-tested by extraction.
 * Pins are server-held entry ids (bounded); the snapshot shown
 * is rebuilt server-side from the current entry on every sync,
 * so an edited pin shows current words marked edited and a
 * deleted/aged-out pin shows no words at all — never stale.
 * The client only ever sends the entry id. */
function cleanPin(raw) {
  if (!raw || typeof raw !== "object" ||
      typeof raw.id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(raw.id)) return null;
  var seq = (typeof raw.seq === "number" && raw.seq > 0 && isFinite(raw.seq) && raw.seq <= 9007199254740991)
    ? Math.floor(raw.seq) : 0;
  var device = (typeof raw.device === "string" &&
    /^[A-Za-z0-9_-]{8,64}$/.test(raw.device))
    ? raw.device : "";
  if (raw.deleted === true) {
    var gone = { id: raw.id, deleted: true };
    if (seq) gone.seq = seq;
    if (device) gone.device = device;
    return gone;
  }
  if (raw.unavailable === true) {
    var aged = { id: raw.id, unavailable: true };
    if (seq) aged.seq = seq;
    if (device) aged.device = device;
    return aged;
  }
  var role = raw.role === "user" ? "you" : raw.role;
  if (role !== "you" && role !== "devon") return null;
  if (typeof raw.text !== "string") return null;
  var out = { id: raw.id, role: role,
    text: raw.text.slice(0, 1000).replace(/[\uD800-\uDBFF]$/, "") };
  if (raw.text.length > 1000 ||
      raw.text_truncated === true) {
    out.text_truncated = true;
  }
  if (raw.edited === true) out.edited = true;
  if (seq) out.seq = seq;
  if (device) out.device = device;
  if (typeof raw.attachment_name === "string" &&
      raw.attachment_name) {
    out.attachment_name = raw.attachment_name.slice(0, 200);
  }
  if (["image", "audio", "video", "document", "voice",
      "file"].indexOf(raw.attachment_kind) >= 0) {
    out.attachment_kind = raw.attachment_kind;
  }
  if ((out.attachment_kind || out.attachment_name) &&
      typeof raw.attachment_count === "number" &&
      raw.attachment_count > 0) {
    out.attachment_count = Math.min(10,
      Math.floor(raw.attachment_count));
  }
  return out;
}
function cleanPins(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [], seen = Object.create(null);
  raw.forEach(function (item) {
    var pin = cleanPin(item);
    if (pin && !seen[pin.id]) {
      seen[pin.id] = true;
      out.push(pin);
    }
  });
  return out.slice(0, 20);
}
function pinLabel(pin, presenceRaw) {
  var p = cleanPin(pin);
  if (!p) return "";
  var deviceName = (typeof deviceLabelFor ===
      "function")
    ? deviceLabelFor(p.device, presenceRaw) : "";
  var origin = deviceName
    ? " · pinned on " + deviceName : "";
  if (p.deleted) {
    return "Pinned message was deleted." + origin;
  }
  if (p.unavailable) {
    return "Pinned message is no longer in the " +
      "synced transcript." + origin;
  }
  var who = p.role === "devon" ? "Devon" : "you";
  var text = p.text.length > 140
    ? p.text.slice(0, 140) + "…" : p.text;
  var media = "";
  if (p.attachment_kind || p.attachment_name) {
    media = "[" + (p.attachment_kind
      ? p.attachment_kind + (p.attachment_name
          ? ": " + p.attachment_name : "")
      : p.attachment_name) + "]";
  }
  if (!text) text = media;
  else if (media) text = text + " " + media;
  if (!text) text = "(no text)";
  return "Pinned · " + who + ": " + text +
    (p.edited ? " (edited)" : "") +
    (p.text_truncated ? " (first 1000 characters kept)" : "") + origin;
}
function canPinEntry(entry) {
  return !!(entry && typeof entry.id === "string" &&
    /^[A-Za-z0-9_-]{1,128}$/.test(entry.id) &&
    entry.undelivered !== true && entry.deleted !== true);
}
function isPinned(pins, id) {
  return cleanPins(pins).some(function (p) {
    return p.id === id;
  });
}
function visiblePins(pins, floor) {
  /* A this-browser clear sets a floor: pins at or under it
   * stay hidden here (their words were cleared from this
   * browser) even though the server still holds them for
   * other devices. */
  return cleanPins(pins).filter(function (p) {
    return !(typeof p.seq === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991 &&
      p.seq <= floor);
  });
}
function pinHasMedia(pin) {
  var p = cleanPin(pin);
  return !!(p && !p.deleted && !p.unavailable &&
    (p.attachment_name || p.attachment_kind ||
     p.attachment_count));
}
function filterPins(pins, floor, query, role, media,
    retainedIds, presenceRaw) {
  var q = String(query === undefined || query === null
    ? "" : query).trim().toLowerCase().slice(0, 200);
  var wantRole = role === "user" ? "you" : role;
  if (wantRole !== "you" && wantRole !== "devon") {
    wantRole = "all";
  }
  var wantMedia = media === true ? "with" : media;
  if (wantMedia !== "with" && wantMedia !== "without") {
    wantMedia = "all";
  }
  var retained = Object.create(null),
      retainedCount = 0;
  /* Clean before cap: junk, bad-id or duplicate
   * ids must never evict the honest retained id
   * and read it as outside the retained window. */
  (Array.isArray(retainedIds) ? retainedIds : [])
    .forEach(function (id) {
      if (retainedCount >= 500) return;
      if (typeof id === "string" &&
          /^[A-Za-z0-9_-]{1,128}$/.test(id) &&
          !retained[id]) {
        retained[id] = true;
        retainedCount += 1;
      }
    });
  var shown = visiblePins(pins, floor);
  var retainedTotal = 0, unknown = 0;
  var items = [];
  shown.forEach(function (pin) {
    var isRetained = !!retained[pin.id];
    if (isRetained) retainedTotal++;
    var gone = pin.deleted === true ||
      pin.unavailable === true;
    if (gone) unknown++;
    if (wantRole !== "all" &&
        (gone || pin.role !== wantRole)) return;
    if (wantMedia !== "all") {
      if (gone) return;
      if (wantMedia === "with" &&
          !pinHasMedia(pin)) return;
      if (wantMedia === "without" &&
          pinHasMedia(pin)) return;
    }
    if (q) {
      var deviceName = (typeof deviceLabelFor ===
          "function")
        ? deviceLabelFor(pin.device, presenceRaw) : "";
      var hay = [
        gone ? pinLabel(pin, presenceRaw)
          : (pin.role === "devon" ? "devon" : "you"),
        gone ? "" : pin.text,
        gone ? "" : (pin.attachment_name || ""),
        gone ? "" : (pin.attachment_kind || ""),
        pin.edited === true ? "edited" : "",
        deviceName,
        isRetained ? "retained" : "outside retained",
      ].join(" ").toLowerCase();
      if (hay.indexOf(q) === -1) return;
    }
    var copy = {};
    Object.keys(pin).forEach(function (k) {
      copy[k] = pin[k];
    });
    copy.retained = isRetained;
    items.push(copy);
  });
  return { items: items, total: shown.length,
    matching: items.length, retained: retainedTotal,
    outside: shown.length - retainedTotal,
    unknown: unknown, query: q, role: wantRole,
    media: wantMedia };
}
function pinnedSearchHeader(panel) {
  var p = panel || {};
  var head = "Pinned messages synced from Devon: " +
    (p.total || 0) + " pinned here — " +
    (p.retained || 0) + " in this browser's retained " +
    "window, " + (p.outside || 0) + " outside it " +
    "(still pinned; jumping to one may need a device " +
    "that kept it).";
  if (!p.total) {
    return head + " Nothing pinned yet — Pin on any " +
      "message keeps it in this list on every synced " +
      "device.";
  }
  var filters = [];
  if (p.query) filters.push("matching \"" + p.query + "\"");
  if (p.role === "you") filters.push("from you");
  if (p.role === "devon") filters.push("from Devon");
  if (p.media === "with") filters.push("with media");
  if (p.media === "without") filters.push("without media");
  if (filters.length) {
    head += " Showing " + (p.matching || 0) + " " +
      filters.join(", ") + ".";
    if (!p.matching) {
      head += " No pinned message matches those filters.";
    }
  }
  if (p.unknown && (p.role !== "all" ||
      p.media !== "all")) {
    head += " Deleted or aged-out pinned messages have " +
      "no sender or media details, so sender/media " +
      "filters hide them.";
  }
  return head;
}
/* pins:end */
/* saved:start — pure saved-message logic, node-tested by
 * extraction; identical in both UIs. Saved messages are
 * server-held entry ids (bounded, newest saved first); the
 * snapshot shown is rebuilt server-side from the current
 * entry on every sync, so an edited saved message shows
 * current words marked edited and a deleted/aged-out one
 * shows no words at all — never stale. The client only
 * ever sends the entry id. Distinct from pins: pins are
 * the few always-shown highlights; saved is the larger
 * keep-for-later list behind its toggle. */
function cleanSavedItem(raw) {
  if (!raw || typeof raw !== "object" ||
      typeof raw.id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(raw.id)) return null;
  var seq = (typeof raw.seq === "number" && raw.seq > 0 && isFinite(raw.seq) && raw.seq <= 9007199254740991)
    ? Math.floor(raw.seq) : 0;
  var savedTs = (typeof raw.saved_ts === "number" &&
    isFinite(raw.saved_ts) && raw.saved_ts > 0 &&
    raw.saved_ts < 4102444800 &&
    raw.saved_ts <= Date.now() / 1000 + 300)
    ? raw.saved_ts : 0;
  var device = (typeof raw.device === "string" &&
    /^[A-Za-z0-9_-]{8,64}$/.test(raw.device))
    ? raw.device : "";
  if (raw.deleted === true) {
    var gone = { id: raw.id, deleted: true };
    if (seq) gone.seq = seq;
    if (savedTs) gone.saved_ts = savedTs;
    if (device) gone.device = device;
    return gone;
  }
  if (raw.unavailable === true) {
    var aged = { id: raw.id, unavailable: true };
    if (seq) aged.seq = seq;
    if (savedTs) aged.saved_ts = savedTs;
    if (device) aged.device = device;
    return aged;
  }
  var role = raw.role === "user" ? "you" : raw.role;
  if (role !== "you" && role !== "devon") return null;
  if (typeof raw.text !== "string") return null;
  var out = { id: raw.id, role: role,
    text: raw.text.slice(0, 1000).replace(/[\uD800-\uDBFF]$/, "") };
  if (raw.text.length > 1000 ||
      raw.text_truncated === true) {
    out.text_truncated = true;
  }
  if (raw.edited === true) out.edited = true;
  if (seq) out.seq = seq;
  if (savedTs) out.saved_ts = savedTs;
  if (device) out.device = device;
  if (typeof raw.attachment_name === "string" &&
      raw.attachment_name) {
    out.attachment_name = raw.attachment_name.slice(0, 200);
  }
  if (["image", "audio", "video", "document", "voice",
      "file"].indexOf(raw.attachment_kind) >= 0) {
    out.attachment_kind = raw.attachment_kind;
  }
  if ((out.attachment_kind || out.attachment_name) &&
      typeof raw.attachment_count === "number" &&
      raw.attachment_count > 0) {
    out.attachment_count = Math.min(10,
      Math.floor(raw.attachment_count));
  }
  return out;
}
function cleanSaved(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [], seen = Object.create(null);
  raw.forEach(function (item) {
    var saved = cleanSavedItem(item);
    if (saved && !seen[saved.id]) {
      seen[saved.id] = true;
      out.push(saved);
    }
  });
  return out.slice(0, 200);
}
function savedLabel(item, presenceRaw) {
  var p = cleanSavedItem(item);
  if (!p) return "";
  var deviceName = (typeof deviceLabelFor ===
      "function")
    ? deviceLabelFor(p.device, presenceRaw) : "";
  var origin = deviceName
    ? " · saved on " + deviceName : "";
  if (p.deleted) {
    return "Saved message was deleted." + origin;
  }
  if (p.unavailable) {
    return "Saved message is no longer in the " +
      "synced transcript." + origin;
  }
  var who = p.role === "devon" ? "Devon" : "you";
  var text = p.text.split(String.fromCharCode(10))
    .join(" ");
  if (text.length > 140) text = text.slice(0, 140) + "…";
  var media = "";
  if (p.attachment_kind || p.attachment_name) {
    media = "[" + (p.attachment_kind
      ? p.attachment_kind + (p.attachment_name
          ? ": " + p.attachment_name : "")
      : p.attachment_name) + "]";
  }
  if (!text) text = media;
  else if (media) text = text + " " + media;
  if (!text) text = "(no text)";
  return "Saved · " + who + ": " + text +
    (p.edited ? " (edited)" : "") +
    (p.text_truncated ? " (first 1000 characters kept)" : "") + origin;
}
function canSaveEntry(entry) {
  return !!(entry && typeof entry.id === "string" &&
    /^[A-Za-z0-9_-]{1,128}$/.test(entry.id) &&
    entry.undelivered !== true && entry.deleted !== true &&
    entry.queued !== true);
}
function isSaved(saved, id) {
  return cleanSaved(saved).some(function (p) {
    return p.id === id;
  });
}
function visibleSaved(saved, floor) {
  /* A this-browser clear sets a floor: saved entries at or
   * under it stay hidden here (their words were cleared
   * from this browser) even though the server still holds
   * them for other devices. */
  return cleanSaved(saved).filter(function (p) {
    return !(typeof p.seq === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991 &&
      p.seq <= floor);
  });
}
function savedToggleLabel(count, open) {
  return "Saved (" + count + ")" +
    (open ? " — hide" : " — show");
}
function savedHasMedia(item) {
  var p = cleanSavedItem(item);
  return !!(p && !p.deleted && !p.unavailable &&
    (p.attachment_name || p.attachment_kind ||
     p.attachment_count));
}
function filterSaved(saved, floor, query, role, media,
    retainedIds, presenceRaw) {
  var q = String(query === undefined || query === null
    ? "" : query).trim().toLowerCase().slice(0, 200);
  var wantRole = role === "user" ? "you" : role;
  if (wantRole !== "you" && wantRole !== "devon") {
    wantRole = "all";
  }
  var wantMedia = media === true ? "with" : media;
  if (wantMedia !== "with" && wantMedia !== "without") {
    wantMedia = "all";
  }
  var retained = Object.create(null),
      retainedCount = 0;
  /* Clean before cap: junk, bad-id or duplicate
   * ids must never evict the honest retained id
   * and read it as outside the retained window. */
  (Array.isArray(retainedIds) ? retainedIds : [])
    .forEach(function (id) {
      if (retainedCount >= 500) return;
      if (typeof id === "string" &&
          /^[A-Za-z0-9_-]{1,128}$/.test(id) &&
          !retained[id]) {
        retained[id] = true;
        retainedCount += 1;
      }
    });
  var shown = visibleSaved(saved, floor);
  var retainedTotal = 0, unknown = 0;
  var items = [];
  shown.forEach(function (item) {
    var isRetained = !!retained[item.id];
    if (isRetained) retainedTotal++;
    var gone = item.deleted === true ||
      item.unavailable === true;
    if (gone) unknown++;
    if (wantRole !== "all" &&
        (gone || item.role !== wantRole)) return;
    if (wantMedia !== "all") {
      if (gone) return;
      if (wantMedia === "with" &&
          !savedHasMedia(item)) return;
      if (wantMedia === "without" &&
          savedHasMedia(item)) return;
    }
    if (q) {
      var deviceName = (typeof deviceLabelFor ===
          "function")
        ? deviceLabelFor(item.device, presenceRaw) : "";
      var hay = [
        gone ? savedLabel(item, presenceRaw)
          : (item.role === "devon" ? "devon" : "you"),
        gone ? "" : item.text,
        gone ? "" : (item.attachment_name || ""),
        gone ? "" : (item.attachment_kind || ""),
        item.edited === true ? "edited" : "",
        deviceName,
        isRetained ? "retained" : "outside retained",
      ].join(" ").toLowerCase();
      if (hay.indexOf(q) === -1) return;
    }
    var copy = {};
    Object.keys(item).forEach(function (k) {
      copy[k] = item[k];
    });
    copy.retained = isRetained;
    items.push(copy);
  });
  return { items: items, total: shown.length,
    matching: items.length, retained: retainedTotal,
    outside: shown.length - retainedTotal,
    unknown: unknown, query: q, role: wantRole,
    media: wantMedia };
}
function savedSearchHeader(panel) {
  var p = panel || {};
  var head = "Saved messages synced from Devon: " +
    (p.total || 0) + " saved here — " +
    (p.retained || 0) + " in this browser's retained " +
    "window, " + (p.outside || 0) + " outside it " +
    "(still saved; jumping to one may need a device " +
    "that kept it).";
  if (!p.total) {
    return head + " Nothing saved yet — Save on any " +
      "message keeps it in this list on every synced " +
      "device.";
  }
  var filters = [];
  if (p.query) filters.push("matching \"" + p.query + "\"");
  if (p.role === "you") filters.push("from you");
  if (p.role === "devon") filters.push("from Devon");
  if (p.media === "with") filters.push("with media");
  if (p.media === "without") filters.push("without media");
  if (filters.length) {
    head += " Showing " + (p.matching || 0) + " " +
      filters.join(", ") + ".";
    if (!p.matching) {
      head += " No saved message matches those filters.";
    }
  }
  if (p.unknown && (p.role !== "all" ||
      p.media !== "all")) {
    head += " Deleted or aged-out saved messages have " +
      "no sender or media details, so sender/media " +
      "filters hide them.";
  }
  return head;
}
/* saved:end */
/* remind:start — pure remind-me logic, node-tested by
 * extraction; identical in both UIs. A reminder is a
 * server-held entry id + due time (bounded, soonest
 * first); the snapshot shown is rebuilt server-side from
 * the current entry on every sync, so an edited target
 * shows current words marked edited and a deleted or
 * aged-out one shows no words at all — never stale. When
 * due, Devon surfaces a transcript entry quoting the
 * original honestly. The client only ever sends the
 * entry id + chosen time. */
function cleanReminderItem(raw) {
  if (!raw || typeof raw !== "object" ||
      typeof raw.reminder_id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(raw.reminder_id) ||
      /^t-[1-9]\d*$/.test(raw.reminder_id) ||
      typeof raw.id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(raw.id) ||
      typeof raw.remind_at !== "number" ||
      !isFinite(raw.remind_at) || raw.remind_at <= 0 ||
      raw.remind_at >= 4102444800)
    return null;
  var seq = (typeof raw.seq === "number" && raw.seq > 0 && isFinite(raw.seq) && raw.seq <= 9007199254740991)
    ? Math.floor(raw.seq) : 0;
  var base = { reminder_id: raw.reminder_id, id: raw.id,
    remind_at: raw.remind_at };
  if (seq) base.seq = seq;
  if (typeof raw.device === "string" &&
      /^[A-Za-z0-9_-]{8,64}$/.test(raw.device)) {
    base.device = raw.device;
  }
  if (raw.deleted === true) {
    base.deleted = true;
    return base;
  }
  if (raw.unavailable === true) {
    base.unavailable = true;
    return base;
  }
  var role = raw.role === "user" ? "you" : raw.role;
  if (role !== "you" && role !== "devon") return null;
  if (typeof raw.text !== "string") return null;
  base.role = role;
  base.text = raw.text.slice(0, 1000).replace(/[\uD800-\uDBFF]$/, "");
  if (raw.text.length > 1000 ||
      raw.text_truncated === true) {
    base.text_truncated = true;
  }
  if (raw.edited === true) base.edited = true;
  if (typeof raw.attachment_name === "string" &&
      raw.attachment_name) {
    base.attachment_name = raw.attachment_name.slice(0, 200);
  }
  if (["image", "audio", "video", "document", "voice",
      "file"].indexOf(raw.attachment_kind) >= 0) {
    base.attachment_kind = raw.attachment_kind;
  }
  if ((base.attachment_kind || base.attachment_name) &&
      typeof raw.attachment_count === "number" &&
      raw.attachment_count > 0) {
    base.attachment_count = Math.min(10,
      Math.floor(raw.attachment_count));
  }
  return base;
}
function cleanReminders(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [], seen = Object.create(null);
  raw.forEach(function (item) {
    var reminder = cleanReminderItem(item);
    if (reminder && !seen[reminder.reminder_id]) {
      seen[reminder.reminder_id] = true;
      out.push(reminder);
    }
  });
  /* Sort soonest first before the cap:
   * far-future rows must never evict the
   * soonest reminder. */
  out.sort(function (a, b) {
    return a.remind_at - b.remind_at;
  });
  return out.slice(0, 50);
}
function reminderWhenText(remindAtMs, nowMs) {
  var diff = remindAtMs - nowMs;
  if (diff <= 0) return "due — Devon surfaces it as " +
    "soon as it is running";
  if (diff < 60000) return "in under a minute";
  var mins = Math.round(diff / 60000);
  if (mins < 60) return "in " + mins + (mins === 1 ?
    " minute" : " minutes");
  var hours = Math.round(diff / 3600000);
  if (hours < 24) return "in " + hours + (hours === 1 ?
    " hour" : " hours");
  var days = Math.round(diff / 86400000);
  return "in " + days + (days === 1 ? " day" : " days");
}
function reminderLabel(item, nowMs, presenceRaw) {
  var p = cleanReminderItem(item);
  if (!p) return "";
  var when = reminderWhenText(p.remind_at * 1000, nowMs);
  var deviceName = (typeof deviceLabelFor ===
      "function")
    ? deviceLabelFor(p.device, presenceRaw) : "";
  var setOn = deviceName
    ? " · set on " + deviceName : "";
  if (p.deleted) {
    return "⏰ " + when + " · message was deleted" + setOn;
  }
  if (p.unavailable) {
    return "⏰ " + when + " · message is no longer in " +
      "the synced transcript" + setOn;
  }
  var who = p.role === "devon" ? "Devon" : "you";
  var text = p.text.split(String.fromCharCode(10))
    .join(" ");
  if (text.length > 120) text = text.slice(0, 120) + "…";
  var media = "";
  if (p.attachment_kind || p.attachment_name) {
    media = "[" + (p.attachment_kind
      ? p.attachment_kind + (p.attachment_name
          ? ": " + p.attachment_name : "")
      : p.attachment_name) + "]";
  }
  if (!text) text = media;
  else if (media) text = text + " " + media;
  if (!text) text = "(no text)";
  return "⏰ " + when + " · " + who + ": " + text +
    (p.edited ? " (edited)" : "") +
    (p.text_truncated ? " (first 1000 characters kept)" : "") + setOn;
}
function remindValidate(remindAtMs, nowMs) {
  if (typeof remindAtMs !== "number" ||
      !isFinite(remindAtMs))
    return { ok: false, error:
      "Pick a date and time for the reminder. " +
      "Nothing was set." };
  if (remindAtMs <= nowMs + 4000) return { ok: false,
    error: "That time is in the past (or too close " +
      "to now) - pick a future time. Nothing was set." };
  if (remindAtMs > nowMs + 366 * 24 * 3600 * 1000)
    return { ok: false, error:
      "That is more than a year ahead - pick a time " +
      "within the next year. Nothing was set." };
  return { ok: true, error: "" };
}
function remindPresetAt(kind, nowMs) {
  if (kind === "1h") return nowMs + 3600000;
  if (kind === "tomorrow") {
    var d = new Date(nowMs);
    d.setDate(d.getDate() + 1);
    d.setHours(9, 0, 0, 0);
    return d.getTime();
  }
  return NaN;
}
function canRemindEntry(entry) {
  return !!(entry && typeof entry.id === "string" &&
    /^[A-Za-z0-9_-]{1,128}$/.test(entry.id) &&
    entry.undelivered !== true && entry.deleted !== true &&
    entry.queued !== true);
}
function visibleReminders(reminders, floor) {
  /* A this-browser clear sets a floor: reminders about
   * entries at or under it stay hidden here (their words
   * were cleared from this browser) even though the
   * server still holds them for other devices. */
  return cleanReminders(reminders).filter(function (p) {
    return !(typeof p.seq === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991 &&
      p.seq <= floor);
  });
}
function reminderToggleLabel(count, open) {
  return "Reminders (" + count + ")" +
    (open ? " — hide" : " — show");
}
function snoozeReminderAt(kind, item, nowMs) {
  var p = cleanReminderItem(item);
  if (!p || typeof nowMs !== "number" ||
      !isFinite(nowMs)) return NaN;
  if (kind === "1h") {
    return Math.max(p.remind_at * 1000, nowMs) + 3600000;
  }
  if (kind === "tomorrow") {
    return remindPresetAt("tomorrow", nowMs);
  }
  return NaN;
}
function reminderHasMedia(item) {
  var p = cleanReminderItem(item);
  return !!(p && !p.deleted && !p.unavailable &&
    (p.attachment_name || p.attachment_kind ||
     p.attachment_count));
}
function filterReminders(reminders, floor, query, role,
    media, retainedIds, presenceRaw) {
  var q = String(query === undefined || query === null
    ? "" : query).trim().toLowerCase().slice(0, 200);
  var wantRole = role === "user" ? "you" : role;
  if (wantRole !== "you" && wantRole !== "devon") {
    wantRole = "all";
  }
  var wantMedia = media === true ? "with" : media;
  if (wantMedia !== "with" && wantMedia !== "without") {
    wantMedia = "all";
  }
  var retained = Object.create(null),
      retainedCount = 0;
  /* Clean before cap: junk, bad-id or duplicate
   * ids must never evict the honest retained id
   * and read it as outside the retained window. */
  (Array.isArray(retainedIds) ? retainedIds : [])
    .forEach(function (id) {
      if (retainedCount >= 500) return;
      if (typeof id === "string" &&
          /^[A-Za-z0-9_-]{1,128}$/.test(id) &&
          !retained[id]) {
        retained[id] = true;
        retainedCount += 1;
      }
    });
  var shown = visibleReminders(reminders, floor);
  var retainedTotal = 0, unknown = 0;
  var items = [];
  shown.forEach(function (item) {
    var isRetained = !!retained[item.id];
    if (isRetained) retainedTotal++;
    var gone = item.deleted === true ||
      item.unavailable === true;
    if (gone) unknown++;
    if (wantRole !== "all" &&
        (gone || item.role !== wantRole)) return;
    if (wantMedia !== "all") {
      if (gone) return;
      if (wantMedia === "with" &&
          !reminderHasMedia(item)) return;
      if (wantMedia === "without" &&
          reminderHasMedia(item)) return;
    }
    if (q) {
      var hay = [
        gone ? reminderLabel(item, 0)
          : (item.role === "devon" ? "devon" : "you"),
        gone ? "" : item.text,
        gone ? "" : (item.attachment_name || ""),
        gone ? "" : (item.attachment_kind || ""),
        item.edited === true ? "edited" : "",
        isRetained ? "retained" : "outside retained",
        (typeof deviceLabelFor === "function")
          ? deviceLabelFor(item.device, presenceRaw)
          : "",
      ].join(" ").toLowerCase();
      if (hay.indexOf(q) === -1) return;
    }
    var copy = {};
    Object.keys(item).forEach(function (k) {
      copy[k] = item[k];
    });
    copy.retained = isRetained;
    items.push(copy);
  });
  return { items: items, total: shown.length,
    matching: items.length, retained: retainedTotal,
    outside: shown.length - retainedTotal,
    unknown: unknown, query: q, role: wantRole,
    media: wantMedia };
}
function reminderSearchHeader(panel) {
  var p = panel || {};
  var head = "Pending reminders synced from Devon: " +
    (p.total || 0) + " pending here — " +
    (p.retained || 0) + " in this browser's retained " +
    "window, " + (p.outside || 0) + " outside it " +
    "(still set; jumping to one may need a device " +
    "that kept it). Snooze +1h pushes the due time an " +
    "hour later; snooze tomorrow 9am sets that time.";
  if (!p.total) {
    return head + " No reminders pending yet — Remind " +
      "on any message and Devon surfaces it again at " +
      "the time you pick, on every synced device.";
  }
  var filters = [];
  if (p.query) {
    filters.push('matching "' + p.query + '"');
  }
  if (p.role === "you") filters.push("from you");
  if (p.role === "devon") filters.push("from Devon");
  if (p.media === "with") filters.push("with media");
  if (p.media === "without") filters.push("without media");
  if (filters.length) {
    head += " Showing " + (p.matching || 0) + " " +
      filters.join(", ") + ".";
    if (!p.matching) {
      head += " No pending reminder matches those " +
        "filters.";
    }
  }
  if (p.unknown && (p.role !== "all" ||
      p.media !== "all")) {
    head += " Deleted or aged-out reminders have " +
      "no sender or media details, so sender/media " +
      "filters hide them.";
  }
  return head;
}
/* remind:end */
/* remindchooser:start — pure remind-chooser refresh,
 * identical in both UIs. The open chooser follows sync,
 * not the tap-time snapshot: edited words follow in a
 * label that names the message, a deleted target or one
 * at/under this browser's clear floor closes the chooser
 * with the discard named, and a target merely absent
 * from the retained window changes nothing -- it may
 * still resolve in the server's wider window. */
function remindChooserTarget(entry) {
  if (!entry || typeof entry.id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(entry.id) ||
      entry.undelivered === true ||
      entry.deleted === true || entry.queued === true)
    return null;
  var role = entry.role === "devon" ? "devon" : "user";
  var target = { id: entry.id, role: role,
    text: typeof entry.text === "string"
      ? entry.text.slice(0, 1000) : "" };
  if (typeof entry.seq === "number" && entry.seq > 0 &&
      isFinite(entry.seq) &&
      entry.seq <= 9007199254740991)
    target.seq = Math.floor(entry.seq);
  if (entry.edited === true) target.edited = true;
  return target;
}
function remindChooserPlan(target, entries, floor) {
  if (!target) return { action: "none" };
  if (typeof target.id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(target.id))
    return { action: "close", reason: "gone" };
  var fl = (typeof floor === "number" && floor > 0 &&
    isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var entry = null;
  if (Array.isArray(entries)) {
    entries.forEach(function (e) {
      if (e && e.id === target.id) entry = e;
    });
  }
  if (!entry) {
    if (fl && typeof target.seq === "number" &&
        target.seq > 0 && target.seq <= fl)
      return { action: "close", reason: "cleared" };
    return { action: "keep", target: target,
      changed: false };
  }
  if (entry.deleted === true)
    return { action: "close", reason: "deleted" };
  if (entry.queued === true ||
      entry.undelivered === true)
    return { action: "close", reason: "gone" };
  var seq = (typeof entry.seq === "number" &&
    entry.seq > 0) ? entry.seq : target.seq;
  if (fl && typeof seq === "number" && seq > 0 &&
      seq <= fl)
    return { action: "close", reason: "cleared" };
  var fresh = remindChooserTarget(entry);
  if (!fresh) return { action: "close", reason: "gone" };
  return { action: "keep", target: fresh,
    changed: JSON.stringify(fresh) !==
      JSON.stringify(target) };
}
function remindChooserLabel(target) {
  if (!target) return "Remind me about this message:";
  var who = target.role === "devon" ? "Devon" : "you";
  var text = (typeof target.text === "string"
    ? target.text : "")
    .split(String.fromCharCode(10)).join(" ").trim();
  if (text.length > 120) text = text.slice(0, 120) + "…";
  if (!text) text = "(no text)";
  return "Remind me about this message: " + who + ": " +
    text + (target.edited ? " (edited)" : "");
}
function remindChooserCloseText(reason) {
  if (reason === "deleted")
    return "Reminder chooser closed — that message " +
      "was deleted, so no reminder was set.";
  if (reason === "cleared")
    return "Reminder chooser closed — that message " +
      "was cleared from this browser, so no reminder " +
      "was set here.";
  return "Reminder chooser closed — that message is " +
    "no longer available, so no reminder was set.";
}
/* remindchooser:end */
/* remindset:start — pure reminder-set race logic,
 * identical in both UIs. One set in flight at a time: a
 * double-click on "In 1 hour" would otherwise set two
 * reminders (preset times differ by milliseconds, so the
 * server's exact-time dedupe misses) and 1h-then-Tomorrow
 * would set both. A settle only closes the chooser when
 * it still targets the message that was sent, so cancelling
 * and reopening for another message survives the old
 * settle. Junk never blocks and never closes. */
function remindSetBeginPlan(inFlight) {
  if (inFlight === true)
    return { send: false,
      note: "Still setting the previous reminder — " +
        "this pick was not sent. Wait for it to land, " +
        "then pick again." };
  return { send: true, note: "" };
}
function remindSetDonePlan(sentId, currentId) {
  var ok = typeof sentId === "string" && sentId.length > 0 &&
    sentId === currentId;
  return { closeChooser: ok };
}
/* remindset:end */
/* remindrow:start — pure reminder-row race logic,
 * identical in both UIs. One snooze/cancel action per
 * reminder in flight: snooze-then-cancel (or the reverse)
 * would otherwise send both and let server order decide,
 * resurrecting a cancelled reminder or vanishing a snoozed
 * one, and a double-click cancel would error after success.
 * Other reminders stay live; settle frees only its row.
 * Junk never blocks and is never tracked. */
function remindRowCleanIds(inFlight) {
  if (!Array.isArray(inFlight)) return [];
  return inFlight.filter(function (id) {
    return typeof id === "string" && id.length > 0;
  });
}
function remindRowBeginPlan(inFlight, id) {
  var ids = remindRowCleanIds(inFlight);
  if (typeof id !== "string" || !id.length)
    return { send: true, note: "", inFlight: ids };
  if (ids.indexOf(id) >= 0)
    return { send: false, inFlight: ids,
      note: "Already working on that reminder — this " +
        "action was not sent. Wait for it to land, " +
        "then act again." };
  return { send: true, note: "",
    inFlight: ids.concat([id]) };
}
function remindRowSettlePlan(inFlight, id) {
  return remindRowCleanIds(inFlight).filter(
    function (x) { return x !== id; });
}
/* remindrow:end */
/* marktoggle:start — pure pin/save/reaction toggle race
 * logic, identical in both UIs. Toggle buttons stayed live
 * while a toggle was in flight and each click computed its
 * want from the stale local mark list, so a double-click
 * Pin sent pinned=true twice and ended pinned instead of
 * toggling back, a double-click reaction resent the same
 * emoji instead of removing it, and opposite pairs let
 * server/response order decide the final mark. One toggle
 * per mark per message in flight; other marks and messages
 * stay live; settle frees only its key. Junk never blocks
 * and is never tracked. */
function markToggleKey(kind, id) {
  if (["pin", "saved", "react"].indexOf(kind) < 0)
    return "";
  if (typeof id !== "string" || !id.length) return "";
  return kind + ":" + id;
}
function markToggleCleanKeys(inFlight) {
  if (!Array.isArray(inFlight)) return [];
  return inFlight.filter(function (k) {
    return typeof k === "string" && k.length > 0;
  });
}
function markToggleBeginPlan(inFlight, kind, id) {
  var keys = markToggleCleanKeys(inFlight);
  var key = markToggleKey(kind, id);
  if (!key) return { send: true, note: "", inFlight: keys };
  if (keys.indexOf(key) >= 0)
    return { send: false, inFlight: keys,
      note: "Already updating that " +
        (kind === "react" ? "reaction" :
          kind === "saved" ? "saved mark" : "pin") +
        " — this change was not sent. Wait for it " +
        "to land, then act again." };
  return { send: true, note: "",
    inFlight: keys.concat([key]) };
}
function markToggleSettlePlan(inFlight, kind, id) {
  var key = markToggleKey(kind, id);
  return markToggleCleanKeys(inFlight).filter(
    function (x) { return x !== key; });
}
/* marktoggle:end */
/* importread:start — pure import-preview file-read race
 * logic, identical in both UIs. Picking an export started
 * an async read with no generation guard, so a slow
 * earlier pick settling after a newer pick replaced the
 * preview with the wrong export and cleared the search
 * typed for the newer one, a read settling after the
 * user closed the preview reopened it against that
 * explicit close, and a stale parse/read error toasted
 * over the newer preview. Every pick and every close
 * bumps the generation; only the latest may settle.
 * Junk generations never apply and never wedge a pick. */
function importReadCleanGen(gen) {
  return (typeof gen === "number" &&
    isFinite(gen) && Math.floor(gen) === gen && gen > 0)
    ? gen : 0;
}
function importReadBeginPlan(currentGen) {
  return importReadCleanGen(currentGen) + 1;
}
function importReadClosePlan(currentGen) {
  return importReadCleanGen(currentGen) + 1;
}
function importReadSettlePlan(currentGen, readGen) {
  var current = importReadCleanGen(currentGen);
  var read = importReadCleanGen(readGen);
  return { apply: current > 0 && read === current };
}
/* importread:end */
/* schedrow:start — pure scheduled-row race logic,
 * identical in both UIs. Scheduled rows stayed live
 * while a reschedule or cancel was in flight, so
 * reschedule-then-cancel (or the reverse) sent both
 * and let server order decide whether the message
 * still sends, and a double-click Cancel sent twice:
 * the second errored after success, or restored the
 * words into the composer again, duplicating them in
 * the draft. One action per scheduled message in
 * flight; other messages stay live; settle frees only
 * its row. Junk never blocks and is never tracked. */
function schedRowCleanIds(inFlight) {
  if (!Array.isArray(inFlight)) return [];
  return inFlight.filter(function (id) {
    return typeof id === "string" && id.length > 0;
  });
}
function schedRowBeginPlan(inFlight, id) {
  var ids = schedRowCleanIds(inFlight);
  if (typeof id !== "string" || !id.length)
    return { send: true, note: "", inFlight: ids };
  if (ids.indexOf(id) >= 0)
    return { send: false, inFlight: ids,
      note: "Already working on that scheduled " +
        "message — this action was not sent. Wait " +
        "for it to land, then act again." };
  return { send: true, note: "",
    inFlight: ids.concat([id]) };
}
function schedRowSettlePlan(inFlight, id) {
  return schedRowCleanIds(inFlight).filter(
    function (x) { return x !== id; });
}
/* schedrow:end */
/* schedlist:start — pure scheduled-list race logic,
 * identical in both UIs. The scheduled list refreshed
 * every 30s with no generation guard, and schedule /
 * reschedule settles applied their returned list
 * unconditionally, so a slow refresh begun before a
 * cancel could settle after it and resurrect the
 * cancelled row (inviting a second cancel), and a
 * refresh begun before a schedule could settle after
 * it and drop the new row (inviting a duplicate
 * schedule that sends twice). Every refresh bumps
 * the list generation and only the latest may apply;
 * every schedule/reschedule/cancel mutation bumps a
 * mutation counter, and its settle applies its list
 * only if no newer mutation began -- otherwise it
 * refreshes fresh instead of applying a stale
 * snapshot. Junk generations never apply and never
 * wedge the next refresh or mutation. */
function schedListCleanGen(gen) {
  return (typeof gen === "number" &&
    isFinite(gen) && Math.floor(gen) === gen && gen > 0)
    ? gen : 0;
}
function schedListNextGen(currentGen) {
  return schedListCleanGen(currentGen) + 1;
}
function schedListApplyPlan(currentGen, refreshGen) {
  var current = schedListCleanGen(currentGen);
  var refresh = schedListCleanGen(refreshGen);
  return { apply: current > 0 && refresh === current };
}
function schedListMutationSettlePlan(currentMutation,
    capturedMutation) {
  var current = schedListCleanGen(currentMutation);
  var captured = schedListCleanGen(capturedMutation);
  return { apply: current > 0 && captured === current };
}
/* schedlist:end */
/* marklist:start — pure mark-list race logic,
 * identical in both UIs. Pins, reactions, saved and
 * reminders arrived in the transcript-sync snapshot and
 * were applied unconditionally, and each mark mutation
 * settle applied its returned list unconditionally, so
 * a slow sync begun before a reminder cancel could
 * settle after it and resurrect the cancelled reminder
 * (inviting a second cancel), a sync begun before a
 * pin/save/react/reminder-set could settle after it and
 * drop the new mark, and reordered mutation responses
 * could apply an older list over a newer one. Every
 * mark mutation bumps its kind's counter; sync captures
 * the counters when it begins and applies a kind's list
 * only if no mutation of that kind began since; a
 * mutation settle applies its list only if no newer
 * mutation of that kind began -- otherwise it refreshes
 * fresh instead of applying a stale snapshot. Clear
 * everywhere bumps every kind. Junk kinds/generations
 * never apply and never wedge the next sync/mutation. */
function markListCleanGen(gen) {
  return (typeof gen === "number" &&
    isFinite(gen) && Math.floor(gen) === gen && gen > 0)
    ? gen : 0;
}
function markListKinds() {
  return ["pin", "react", "saved", "remind"];
}
function markListSnapshotPlan(mutations) {
  var out = { pin: 0, react: 0, saved: 0, remind: 0 };
  if (!mutations || typeof mutations !== "object")
    return out;
  markListKinds().forEach(function (kind) {
    out[kind] = markListCleanGen(mutations[kind]);
  });
  return out;
}
function markListBumpPlan(mutations, kind) {
  var out = markListSnapshotPlan(mutations);
  if (markListKinds().indexOf(kind) >= 0)
    out[kind] = out[kind] + 1;
  return out;
}
function markListBumpAllPlan(mutations) {
  var out = markListSnapshotPlan(mutations);
  markListKinds().forEach(function (kind) {
    out[kind] = out[kind] + 1;
  });
  return out;
}
function markListSyncApplyPlan(mutations, snapshot,
    kind) {
  if (markListKinds().indexOf(kind) < 0 ||
      !snapshot || typeof snapshot !== "object")
    return { apply: false };
  var current = markListSnapshotPlan(mutations)[kind];
  var captured = snapshot[kind];
  return { apply: typeof captured === "number" &&
    markListCleanGen(captured) === captured &&
    captured === current };
}
function markListMutationSettlePlan(mutations, kind,
    captured) {
  if (markListKinds().indexOf(kind) < 0)
    return { apply: false };
  var current = markListSnapshotPlan(mutations)[kind];
  return { apply: current > 0 &&
    markListCleanGen(captured) === captured &&
    captured === current };
}
/* marklist:end */
/* draftrev:start — pure draft revision race logic,
 * identical in both UIs. The synced composer draft was
 * applied unconditionally from every door, so a slow
 * transcript sync begun at draft rev 5 could settle
 * after a typing flush landed rev 6: the base regressed
 * to rev 5, queued ops based on rev 6 were dropped as
 * mismatched, and the older draft was applied over the
 * composer (it equalled the newer base), silently
 * reverting the user's words. A flush or 409 settle
 * arriving after a newer sync regressed the base the
 * same way. A synced draft older than the known base
 * is stale and ignored (a stale flush settle retires
 * only its op); an equal revision may flush queued ops
 * but is never re-applied; only a newer or first
 * revision applies. Junk revisions never apply. */
function draftRevClean(rev) {
  return (typeof rev === "number" && isFinite(rev) &&
    rev >= 0 && rev <= 9007199254740991 &&
    Math.floor(rev) === rev) ? rev : null;
}
function draftRevPlan(baseRev, syncedRev) {
  var synced = draftRevClean(syncedRev);
  if (synced === null)
    return { action: "ignore", apply: false };
  var base = draftRevClean(baseRev);
  if (base === null || synced > base)
    return { action: "newer", apply: true };
  if (synced === base)
    return { action: "same", apply: false };
  return { action: "stale", apply: false };
}
/* draftrev:end */
/* syncsnap:start — pure stale sync snapshot race
 * logic, identical in both UIs. Preferences, the
 * notification want, the current place, favourites,
 * recents, emoji recents, the read seq, the synced
 * outbox/undelivered previews, presence and the
 * owner typing/recording/dictating activity lists
 * arrived in the
 * transcript-sync snapshot with no server revision
 * and were applied unconditionally, so a slow sync
 * begun before the user changed theme (or the notify
 * want, or moved place, or pinned/unpinned a place,
 * or cleared recents, or picked an emoji) could
 * settle after that change had flushed and landed:
 * the base regressed to the older snapshot, the
 * queued op was already gone, and the choice visibly
 * reverted (theme/text-size/audio-speed, the notify
 * want, the elsewhere place, a vanished pin, a
 * resurrected unpin/clear, emoji order, resurrected
 * unread, a resurrected cancelled/resolved preview,
 * a reverted device name, this device last-seen
 * instead of online, a stopped activity resurrected
 * or a started one vanished),
 * with the
 * stored/legacy keys rewritten to match. Every local
 * record
 * and every flush settle bumps its kind's counter;
 * sync captures the counters when it begins (epoch
 * refetch captures fresh) and a kind's snapshot
 * applies only if no mutation of that kind began
 * since capture. Junk kinds/generations never apply
 * and never wedge the next sync. */
function syncSnapCleanGen(gen) {
  return (typeof gen === "number" &&
    isFinite(gen) && Math.floor(gen) === gen && gen > 0)
    ? gen : 0;
}
function syncSnapKinds() {
  return ["preferences", "notify", "place",
    "favourites", "recents", "emoji",
    "read", "outbox", "undelivered",
    "presence", "typing", "recording",
    "dictating"];
}
function syncSnapSnapshotPlan(mutations) {
  var out = { preferences: 0, notify: 0, place: 0,
    favourites: 0, recents: 0, emoji: 0,
    read: 0, outbox: 0, undelivered: 0,
    presence: 0, typing: 0, recording: 0,
    dictating: 0 };
  if (!mutations || typeof mutations !== "object")
    return out;
  syncSnapKinds().forEach(function (kind) {
    out[kind] = syncSnapCleanGen(mutations[kind]);
  });
  return out;
}
function syncSnapBumpPlan(mutations, kind) {
  var out = syncSnapSnapshotPlan(mutations);
  if (syncSnapKinds().indexOf(kind) >= 0)
    out[kind] = out[kind] + 1;
  return out;
}
function syncSnapSyncApplyPlan(mutations, snapshot,
    kind) {
  if (syncSnapKinds().indexOf(kind) < 0 ||
      !snapshot || typeof snapshot !== "object")
    return { apply: false };
  var current = syncSnapSnapshotPlan(mutations)[kind];
  var captured = snapshot[kind];
  return { apply: typeof captured === "number" &&
    syncSnapCleanGen(captured) === captured &&
    captured === current };
}
/* syncsnap:end */
var syncSnapMutations = { preferences: 0, notify: 0,
  place: 0, favourites: 0, recents: 0, emoji: 0,
  read: 0, outbox: 0, undelivered: 0,
  presence: 0, typing: 0, recording: 0,
  dictating: 0 };
function syncSnapBump(kind) {
  syncSnapMutations =
    syncSnapBumpPlan(syncSnapMutations, kind);
}
/* clearflight:start — pure clear-everywhere in-flight
 * race logic, identical in both UIs. The button stayed
 * live while a clear was in flight, so a second confirmed
 * clear could wipe a message sent after the first; the
 * settle dropped every synced entry (even one above the
 * new floor, arrived after the clear point) and cleared
 * the reply quote and search unconditionally, destroying
 * a quote picked or search typed in flight. One clear in
 * flight, post-clear entries stay, and only the captured
 * reply/search clear. The remind chooser is captured
 * the same way: only the chooser open at confirm time
 * closes on settle, one opened in flight survives, and
 * setting a reminder during the flight is refused by
 * name instead of racing the clear. Junk never blocks
 * or clears. */
function clearFlightBeginPlan(inFlight) {
  if (inFlight === true)
    return { send: false,
      note: "Already clearing everywhere — this clear " +
        "was not sent. Wait for it to land." };
  return { send: true, note: "" };
}
function clearFlightKeepEntry(entry, floorSeq) {
  if (!entry || typeof entry !== "object") return false;
  if (entry.queued === true ||
      entry.undelivered === true ||
      entry.sending === true) return true;
  return typeof entry.seq === "number" &&
    isFinite(entry.seq) && entry.seq > 0 &&
    typeof floorSeq === "number" &&
    isFinite(floorSeq) && entry.seq > floorSeq;
}
function clearFlightDonePlan(capturedReplyId,
    currentReplyId, capturedSearch, currentSearch) {
  var replyOk = typeof capturedReplyId === "string" &&
    capturedReplyId.length > 0 &&
    capturedReplyId === currentReplyId;
  var searchOk = typeof capturedSearch === "string" &&
    capturedSearch === currentSearch;
  return { clearReply: replyOk, clearSearch: searchOk };
}
function clearFlightChooserPlan(capturedChooserId,
    currentChooserId) {
  var ok = typeof capturedChooserId === "string" &&
    capturedChooserId.length > 0 &&
    capturedChooserId === currentChooserId;
  return { closeChooser: ok };
}
function clearFlightRemindSetPlan(clearInFlight) {
  if (clearInFlight === true)
    return { send: false,
      note: "Already clearing everywhere — that " +
        "reminder was not set. Wait for the clear to " +
        "land, then set it on a message that stays." };
  return { send: true, note: "" };
}
/* clearflight:end */
/* thread:start — pure reply-thread logic, node-tested by
 * extraction; identical in both UIs. A thread is the reply
 * chain around one entry, built only from entries already
 * in this browser's retained window: ancestors by walking
 * each entry's server-resolved quote id, descendants by
 * every entry quoting a chain member (branches kept, in
 * transcript order). A quoted parent outside the window is
 * named honestly (deleted / no longer synced / aged out)
 * and never invented; cycles and self-quotes stop the
 * walk. No server call — the words shown are the retained
 * entries' own current words. */
function threadEntryId(entry) {
  return (entry && typeof entry.id === "string" &&
    /^[A-Za-z0-9_-]{1,128}$/.test(entry.id))
    ? entry.id : null;
}
function threadParent(entry) {
  var id = threadEntryId(entry);
  if (!id) return null;
  var q = cleanQuote(entry.quote);
  if (!q || q.id === id) return null;
  return q;
}
function threadSnapshot(entry, relation, depth,
    presenceRaw) {
  var role = entry.role === "user" ? "you" : entry.role;
  var item = { id: entry.id, relation: relation,
    depth: depth };
  if (entry.deleted === true) {
    item.deleted = true;
    return item;
  }
  item.role = (role === "devon") ? "devon" : "you";
  item.text = (typeof entry.text === "string")
    ? entry.text.slice(0, 1000).replace(/[\uD800-\uDBFF]$/, "") : "";
  if ((typeof entry.text === "string" &&
       entry.text.length > 1000) ||
      entry.text_truncated === true) {
    item.text_truncated = true;
  }
  if (entry.edited === true) item.edited = true;
  if (item.role === "you" &&
      typeof deviceLabelFor === "function") {
    var deviceName = deviceLabelFor(
      entry.sent_device, presenceRaw);
    if (deviceName) item.deviceName = deviceName;
  }
  var atts = Array.isArray(entry.attachments)
    ? entry.attachments : [];
  if (atts.length && atts[0] &&
      typeof atts[0].name === "string" && atts[0].name) {
    item.attachment_name = atts[0].name.slice(0, 200);
  }
  return item;
}
function buildThread(entries, focusId, presenceRaw) {
  if (!Array.isArray(entries) ||
      typeof focusId !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(focusId)) return null;
  var byId = Object.create(null), order = [];
  /* Clean before cap: junk, duplicate or
   * undelivered/queued rows must never evict the
   * honest thread entry. */
  entries.forEach(function (entry) {
    if (order.length >= 500) return;
    var id = threadEntryId(entry);
    if (id && !byId[id] && entry.undelivered !== true &&
        entry.queued !== true) {
      byId[id] = entry;
      order.push(id);
    }
  });
  if (!byId[focusId]) return null;
  var ancestors = [], seen = Object.create(null), missing = null;
  seen[focusId] = true;
  var cur = byId[focusId];
  while (true) {
    var q = threadParent(cur);
    if (!q) break;
    if (seen[q.id]) {
      missing = { id: q.id, kind: "cycle" };
      break;
    }
    seen[q.id] = true;
    if (!byId[q.id]) {
      missing = { id: q.id,
        kind: q.deleted ? "deleted"
          : q.unresolved ? "unresolved" : "aged-out" };
      break;
    }
    ancestors.unshift(byId[q.id]);
    cur = byId[q.id];
  }
  var children = Object.create(null);
  order.forEach(function (id) {
    var p = threadParent(byId[id]);
    if (p && byId[p.id]) {
      if (!children[p.id]) children[p.id] = [];
      children[p.id].push(id);
    }
  });
  var items = [], rootDepth = 0;
  if (missing) {
    items.push({ id: missing.id, relation: "missing",
      depth: 0, missing: missing.kind });
    rootDepth = 1;
  }
  ancestors.forEach(function (entry, i) {
    items.push(threadSnapshot(entry, "ancestor",
      rootDepth + i, presenceRaw));
  });
  var focusDepth = rootDepth + ancestors.length;
  items.push(threadSnapshot(byId[focusId], "focus",
    focusDepth, presenceRaw));
  var queue = [{ id: focusId, depth: focusDepth }];
  var visited = Object.create(null);
  visited[focusId] = true;
  ancestors.forEach(function (e) { visited[e.id] = true; });
  while (queue.length) {
    var node = queue.shift();
    (children[node.id] || []).forEach(function (cid) {
      if (visited[cid]) return;
      visited[cid] = true;
      items.push(threadSnapshot(byId[cid], "descendant",
        node.depth + 1, presenceRaw));
      queue.push({ id: cid, depth: node.depth + 1 });
    });
  }
  return { focus_id: focusId, items: items,
    missing: missing };
}
function hasThread(entries, entry) {
  var id = threadEntryId(entry);
  if (!id || entry.undelivered === true ||
      entry.queued === true) return false;
  if (threadParent(entry)) return true;
  if (!Array.isArray(entries)) return false;
  return entries.some(function (other) {
    var p = threadParent(other);
    return !!(p && p.id === id &&
      other.undelivered !== true &&
      other.queued !== true);
  });
}
function threadLabel(item) {
  if (!item || typeof item !== "object") return "";
  var indent = "";
  var d = (typeof item.depth === "number" && item.depth > 0)
    ? Math.min(Math.floor(item.depth), 8) : 0;
  for (var i = 0; i < d; i++) indent += "↳ ";
  if (item.relation === "missing") {
    if (item.missing === "deleted") {
      return indent + "Earlier message was deleted.";
    }
    if (item.missing === "cycle") {
      return indent + "Earlier link loops back — " +
        "chain stopped here.";
    }
    return indent + "Earlier message is no longer in " +
      "this browser's retained window.";
  }
  if (item.deleted) {
    return indent + "This message was deleted.";
  }
  var who = item.role === "devon" ? "Devon" : "you";
  var text = (typeof item.text === "string" ? item.text : "")
    .split(String.fromCharCode(10)).join(" ");
  if (text.length > 140) text = text.slice(0, 140) + "…";
  if (!text && item.attachment_name) {
    text = "[" + item.attachment_name + "]";
  }
  if (!text) text = "(no text)";
  var sentName = (item.role === "you" &&
      typeof item.deviceName === "string" &&
      item.deviceName.length <= 24)
    ? item.deviceName : "";
  return indent + (item.relation === "focus" ? "● " : "") +
    who + (sentName ? " (sent on " + sentName + ")" : "") +
    ": " + text + (item.edited ? " (edited)" : "") +
    (item.text_truncated
      ? " (first 1000 characters kept)" : "");
}
function threadTitle(thread) {
  if (!thread || !Array.isArray(thread.items)) return "";
  var n = thread.items.filter(function (item) {
    return item.relation !== "missing";
  }).length;
  return "Reply thread — " + n +
    (n === 1 ? " message" : " messages") +
    " in this browser's retained window";
}
function threadRefreshSignature(thread) {
  if (!thread || !Array.isArray(thread.items)) return "";
  return JSON.stringify([threadTitle(thread),
    thread.items.map(function (item) {
      return [item && item.id || "",
        item && item.relation || "",
        threadLabel(item)];
    })]);
}
/* thread:end */
/* threads-panel:start — pure threads-panel logic,
 * node-tested by extraction, identical in both UIs. Every
 * reply thread in the retained window in this browser
 * (synced entries included): root, message count and latest
 * reply, newest activity first. A reply whose parent is
 * outside the window is a partial thread and says so; its
 * parent's words are never invented. Deleted entries are
 * wordless members. Words at/under the clear floor, forged,
 * queued and undelivered entries never list. */
function threadPreview(entry) {
  if (entry.deleted === true) {
    return "This message was deleted.";
  }
  var text = typeof entry.text === "string" ? entry.text : "";
  if (!text.trim()) {
    var list = Array.isArray(entry.attachments) &&
      entry.attachments.length ? entry.attachments
      : (entry.media ? [entry.media] : []);
    var first = list[0];
    if (first && typeof first.caption === "string" &&
        first.caption.trim()) {
      text = first.caption;
    } else if (first) {
      var kind = ["image", "audio", "video", "document"]
        .indexOf(first.kind) >= 0 ? first.kind : "file";
      var name = String(first.name || "file").slice(0, 80);
      text = "[" + kind + ": " + name + "]";
    }
  }
  var flat = text.slice(0, 2000).replace(/[\uD800-\uDBFF]$/, "").replace(/\s+/g, " ").trim();
  return flat.length > 140 ? flat.slice(0, 140) + "…" : flat;
}
function threadWhen(entry, tz) {
  var p = stampParts(entry.ts, tz);
  return p ? p.day + " " + p.time + " (" + p.zone + ")"
    : "Time not recorded";
}
function threadDeviceName(entry, role, presenceRaw) {
  if (!entry || role !== "you" ||
      entry.deleted === true ||
      typeof deviceLabelFor !== "function") return "";
  return deviceLabelFor(entry.sent_device, presenceRaw);
}
function buildThreadsPanel(entries, floor, query, tz,
    presenceRaw) {
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query === undefined || query === null
    ? "" : query).trim().toLowerCase().slice(0, 200);
  var byId = Object.create(null), order = [];
  /* Clean before cap: junk, duplicate or
   * filtered rows must never evict the honest
   * thread from the panel. */
  (Array.isArray(entries) ? entries : [])
    .forEach(function (e, idx) {
      if (order.length >= 500) return;
      if (!e || typeof e !== "object") return;
      var role = e.role === "user" ? "you" : e.role;
      if (role !== "you" && role !== "devon") return;
      var id = threadEntryId(e);
      if (!id || byId[id]) return;
      var seq = (typeof e.seq === "number" && e.seq > 0 && isFinite(e.seq) && e.seq <= 9007199254740991)
        ? Math.floor(e.seq) : 0;
      if (seq && fl && seq <= fl) return;
      if (e.undelivered === true || e.queued === true) return;
      byId[id] = { entry: e, role: role, seq: seq, idx: idx };
      order.push(id);
    });
  var parent = Object.create(null),
      missing = Object.create(null),
      children = Object.create(null);
  order.forEach(function (id) {
    var p = threadParent(byId[id].entry);
    if (!p) return;
    if (byId[p.id]) {
      parent[id] = p.id;
      if (!children[p.id]) children[p.id] = [];
      children[p.id].push(id);
    } else {
      missing[id] = p.deleted ? "deleted"
        : p.unresolved ? "unresolved" : "aged-out";
    }
  });
  var seen = Object.create(null), threads = [];
  order.forEach(function (id) {
    if (seen[id]) return;
    var members = [], stack = [id];
    seen[id] = true;
    while (stack.length) {
      var cur = stack.pop();
      members.push(cur);
      var near = (children[cur] || []).slice();
      if (parent[cur]) near.push(parent[cur]);
      near.forEach(function (n) {
        if (!seen[n]) { seen[n] = true; stack.push(n); }
      });
    }
    var partial = members.some(function (m) {
      return !!missing[m];
    });
    if (members.length < 2 && !partial) return;
    members.sort(function (a, b) {
      return byId[a].idx - byId[b].idx;
    });
    var roots = members.filter(function (m) {
      return !parent[m];
    });
    var cycle = roots.length === 0;
    var rootId = cycle ? members[0] : roots[0];
    var latestId = members[0];
    members.forEach(function (m) {
      if (byId[m].seq > byId[latestId].seq ||
          (byId[m].seq === byId[latestId].seq &&
           byId[m].idx > byId[latestId].idx)) {
        latestId = m;
      }
    });
    var root = byId[rootId], latest = byId[latestId];
    var item = { rootId: rootId, entryId: rootId,
      rootRole: root.role,
      rootPreview: threadPreview(root.entry),
      rootWhen: threadWhen(root.entry, tz),
      rootDeleted: root.entry.deleted === true,
      rootDeviceName: threadDeviceName(
        root.entry, root.role, presenceRaw),
      missing: missing[rootId] || "",
      cycle: cycle, count: members.length,
      latestId: latestId, latestRole: latest.role,
      latestDeviceName: threadDeviceName(
        latest.entry, latest.role, presenceRaw),
      latestPreview: threadPreview(latest.entry),
      latestWhen: threadWhen(latest.entry, tz),
      latestSeq: latest.seq, latestIdx: latest.idx };
    var hay = members.map(function (m) {
      var hit = byId[m];
      return (hit.role === "you" ? "you" : "devon") + " " +
        (hit.entry.deleted === true ? ""
          : threadPreview(hit.entry) + " " +
            threadDeviceName(
              hit.entry, hit.role, presenceRaw));
    }).join(" ").toLowerCase();
    item._hay = hay;
    threads.push(item);
  });
  threads.sort(function (a, b) {
    if (b.latestSeq !== a.latestSeq) {
      return b.latestSeq - a.latestSeq;
    }
    return b.latestIdx - a.latestIdx;
  });
  var total = threads.length;
  var shown = q ? threads.filter(function (t) {
    return t._hay.indexOf(q) !== -1;
  }) : threads;
  shown.forEach(function (t) { delete t._hay; });
  return { threads: shown, total: total,
    matching: shown.length, query: q };
}
function threadsHeader(panel) {
  var p = panel || {};
  var head = "Reply threads in the retained window only: " +
    (p.total || 0) + " thread(s) kept in this browser " +
    "(synced entries included). Older, cleared or aged-out " +
    "messages are not listed.";
  if (!p.total) {
    return head + " Nothing here yet — reply to a message " +
      "and its thread will show up here.";
  }
  if (p.query) {
    head += " Showing " + (p.matching || 0) +
      " matching \"" + p.query + "\".";
    if (!p.matching) {
      head += " No reply thread in this window matches " +
        "that search.";
    }
  }
  return head;
}
function threadItemLabel(item) {
  var t = item || {};
  var who = t.rootRole === "you" ? "You" : "Devon";
  var latestWho = t.latestRole === "you" ? "You" : "Devon";
  var rootName = (t.rootRole === "you" &&
      typeof t.rootDeviceName === "string" &&
      t.rootDeviceName.length <= 24)
    ? t.rootDeviceName : "";
  var latestName = (t.latestRole === "you" &&
      typeof t.latestDeviceName === "string" &&
      t.latestDeviceName.length <= 24)
    ? t.latestDeviceName : "";
  var label = who +
    (rootName ? " (sent on " + rootName + ")" : "") +
    " · " + (t.rootWhen ||
    "Time not recorded") + " · " + (t.count || 0) +
    ((t.count === 1) ? " message" : " messages") +
    (t.rootPreview ? " · " + t.rootPreview : "");
  if (t.missing === "deleted") {
    label += " · Earlier message was deleted.";
  } else if (t.missing) {
    label += " · Earlier message is no longer in this " +
      "window.";
  }
  if (t.cycle) label += " · Reply chain loops back.";
  if (t.latestId && t.latestId !== t.rootId) {
    label += " · Latest: " + latestWho +
      (latestName ? " (sent on " + latestName + ")" : "") +
      " · " +
      (t.latestWhen || "Time not recorded") +
      (t.latestPreview ? " · " + t.latestPreview : "");
  }
  return label;
}
/* threads-panel:end */
/* reactions:start — pure reaction logic, node-tested by
 * extraction. One owner-seat reaction per synced entry from a
 * bounded emoji set; tapping the same emoji toggles it off,
 * tapping another replaces it. Reactions are server-held and
 * ride every transcript sync, so they show on every device;
 * the client only ever sends the entry id, chosen emoji and
 * the random origin-device tag — claimed names never ride,
 * rows compose the owner-chosen presence label. */
var REACTION_EMOJIS = ["👍", "❤️", "😂", "🎉", "🤔", "😢", "🔥", "👀"];
function cleanReaction(raw) {
  if (!raw || typeof raw !== "object" ||
      typeof raw.id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(raw.id) ||
      REACTION_EMOJIS.indexOf(raw.emoji) < 0) return null;
  var out = { id: raw.id, emoji: raw.emoji };
  if (typeof raw.seq === "number" && raw.seq > 0 && isFinite(raw.seq) && raw.seq <= 9007199254740991) {
    out.seq = Math.floor(raw.seq);
  }
  if (typeof raw.device === "string" &&
      /^[A-Za-z0-9_-]{8,64}$/.test(raw.device)) {
    out.device = raw.device;
  }
  return out;
}
function cleanReactions(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [], seen = Object.create(null);
  raw.forEach(function (item) {
    var r = cleanReaction(item);
    if (r && !seen[r.id]) { seen[r.id] = true; out.push(r); }
  });
  return out.slice(0, 500);
}
function reactionFor(reactions, id) {
  var found = "";
  cleanReactions(reactions).forEach(function (r) {
    if (r.id === id) found = r.emoji;
  });
  return found;
}
function canReactEntry(entry) {
  return !!(entry && typeof entry.id === "string" &&
    /^[A-Za-z0-9_-]{1,128}$/.test(entry.id) &&
    entry.undelivered !== true && entry.deleted !== true);
}
function nextReaction(current, emoji) {
  /* Toggle/replace: same emoji clears, another replaces. */
  if (REACTION_EMOJIS.indexOf(emoji) < 0) return current || "";
  return current === emoji ? "" : emoji;
}
function visibleReactions(reactions, floor) {
  /* A this-browser clear sets a floor: reactions on entries at
   * or under it stay hidden here even though the server still
   * holds them for other devices. */
  return cleanReactions(reactions).filter(function (r) {
    return !(typeof r.seq === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991 &&
      r.seq <= floor);
  });
}
/* reactions:end */
/* reactions-panel:start — pure reactions-panel logic,
 * node-tested by extraction, identical in both UIs. Every
 * reacted entry in the retained window in this browser
 * (synced entries included), grouped by emoji. Reactions
 * whose entry is not in this window (aged out, cleared,
 * deleted or forged) are counted honestly as outside and
 * their words never show. Words at/under the clear floor
 * never list from a stale copy. */
function reactionPreview(entry) {
  var text = typeof entry.text === "string" ? entry.text : "";
  if (!text.trim()) {
    var list = Array.isArray(entry.attachments) &&
      entry.attachments.length ? entry.attachments
      : (entry.media ? [entry.media] : []);
    var first = list[0];
    if (first && typeof first.caption === "string" &&
        first.caption.trim()) {
      text = first.caption;
    } else if (first) {
      var kind = ["image", "audio", "video", "document"]
        .indexOf(first.kind) >= 0 ? first.kind : "file";
      var name = String(first.name || "file").slice(0, 80);
      text = "[" + kind + ": " + name + "]";
    }
  }
  var flat = text.slice(0, 2000).replace(/[\uD800-\uDBFF]$/, "").replace(/\s+/g, " ").trim();
  return flat.length > 140 ? flat.slice(0, 140) + "…" : flat;
}
function buildReactionsPanel(entries, reactions, floor,
    query, tz, presenceRaw) {
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query === undefined || query === null
    ? "" : query).trim().toLowerCase().slice(0, 200);
  var byId = Object.create(null);
  (Array.isArray(entries) ? entries : []).forEach(function (e) {
    if (!e || typeof e !== "object") return;
    var role = e.role === "user" ? "you" : e.role;
    if (role !== "you" && role !== "devon") return;
    if (typeof e.id !== "string" ||
        !/^[A-Za-z0-9_-]{1,128}$/.test(e.id)) return;
    var seq = (typeof e.seq === "number" && e.seq > 0 && isFinite(e.seq) && e.seq <= 9007199254740991)
      ? Math.floor(e.seq) : 0;
    if (seq && fl && seq <= fl) return;
    if (e.deleted === true || e.undelivered === true ||
        e.queued === true) return;
    if (!byId[e.id]) byId[e.id] = { entry: e, role: role };
  });
  var groups = Object.create(null), total = 0, outside = 0, matching = 0;
  visibleReactions(reactions, fl).forEach(function (r) {
    var hit = byId[r.id];
    if (!hit) { outside += 1; return; }
    total += 1;
    var p = stampParts(hit.entry.ts, tz);
    var deviceName = (typeof deviceLabelFor ===
        "function")
      ? deviceLabelFor(r.device, presenceRaw) : "";
    var item = { emoji: r.emoji, entryId: r.id,
      role: hit.role, preview: reactionPreview(hit.entry),
      deviceName: deviceName,
      when: p ? p.day + " " + p.time + " (" + p.zone + ")"
        : "Time not recorded" };
    if (q && (r.emoji + " " + item.preview + " " +
        deviceName + " " +
        (hit.role === "you" ? "you" : "devon"))
        .toLowerCase().indexOf(q) === -1) return;
    matching += 1;
    if (!groups[r.emoji]) groups[r.emoji] = [];
    groups[r.emoji].push(item);
  });
  var ordered = [];
  REACTION_EMOJIS.forEach(function (emoji) {
    if (groups[emoji] && groups[emoji].length) {
      ordered.push({ emoji: emoji,
        count: groups[emoji].length, items: groups[emoji] });
    }
  });
  return { groups: ordered, total: total, outside: outside,
    matching: matching, query: q };
}
function reactionsHeader(panel) {
  var p = panel || {};
  var head = "Reactions in the retained window only: " +
    (p.total || 0) + " reacted message(s) kept in this " +
    "browser (synced entries included). Older, cleared or " +
    "aged-out messages are not listed.";
  if (p.outside) {
    head += " " + p.outside + " reaction(s) point at " +
      "messages outside this window; they still show on " +
      "devices that kept those messages.";
  }
  if (!p.total && !p.outside) {
    return head + " Nothing here yet — react to a message " +
      "and it will show up here.";
  }
  if (p.query) {
    head += " Showing " + (p.matching || 0) +
      " matching \"" + p.query + "\".";
    if (!p.matching) {
      head += " No reacted message in this window matches " +
        "that search.";
    }
  }
  return head;
}
function reactionItemLabel(item) {
  var c = item || {};
  var who = c.role === "you" ? "You" : "Devon";
  return (c.emoji || "") + " · from " + who + " · " +
    (c.when || "Time not recorded") +
    (c.deviceName ? " · reacted on " + c.deviceName : "") +
    (c.preview ? " · " + c.preview : "");
}
/* reactions-panel:end */
/* outbox:start — pure offline-outbox logic, node-tested by
 * extraction. A send that cannot reach Devon (network failure,
 * 408/429, or a 5xx) queues in this browser instead of dying
 * undelivered: visible queued state, order preserved (the head
 * retries first, new sends never leapfrog), auto-retry with
 * backoff on reconnect, cancellable, and delivered exactly
 * once — every send carries a client_id the server dedupes,
 * so a retry after a lost response cannot double-deliver.
 * Bounds are honest: at most 20 queued messages and 4 MB of
 * queued payload (attachments ride as base64 inside that);
 * anything over refuses in words, never a silent drop. */
var OUTBOX_MAX_ITEMS = 20;
var OUTBOX_MAX_BYTES = 4000000;
function outboxBackoffMs(attempts) {
  var n = Math.max(0, Math.min(6, Math.floor(attempts) || 0));
  return Math.min(60000, 1000 * Math.pow(2, n));
}
function isRetryableSendError(err) {
  if (!err || typeof err.status !== "number" || !err.status) {
    return true;
  }
  return err.status === 408 || err.status === 429 ||
    err.status >= 500;
}
function cleanOutboxItem(raw) {
  if (!raw || typeof raw !== "object" ||
      typeof raw.client_id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(raw.client_id) ||
      !raw.payload || typeof raw.payload !== "object" ||
      typeof raw.payload.text !== "string") return null;
  var payload = { text: raw.payload.text.slice(0, 20000).replace(/[\uD800-\uDBFF]$/, "") };
  if (raw.payload.reply_to !== undefined &&
      raw.payload.reply_to !== "") {
    if (typeof raw.payload.reply_to !== "string" ||
        !/^[A-Za-z0-9_-]{1,128}$/.test(raw.payload.reply_to)) {
      return null;
    }
    payload.reply_to = raw.payload.reply_to;
  }
  if (raw.payload.attachments !== undefined) {
    if (!Array.isArray(raw.payload.attachments) ||
        raw.payload.attachments.length > 10) return null;
    var atts = [];
    for (var i = 0; i < raw.payload.attachments.length; i++) {
      var a = raw.payload.attachments[i];
      if (!a || typeof a !== "object" ||
          typeof a.data_b64 !== "string" || !a.data_b64) {
        return null;
      }
      atts.push({
        name: String(a.name || "file").slice(0, 200),
        mime: String(a.mime || "").slice(0, 100),
        data_b64: a.data_b64,
        voice: a.voice === true });
    }
    if (atts.length) payload.attachments = atts;
  }
  if (!payload.text.trim() &&
      !payload.attachments) return null;
  var item = {
    client_id: raw.client_id,
    label: String(raw.label || payload.text).slice(0, 20000),
    attempts: isFinite(raw.attempts)
      ? Math.max(0, Math.min(1000000000000000,
          Math.floor(raw.attempts) || 0)) : 0,
    queued_ts: typeof raw.queued_ts === "number" &&
      isFinite(raw.queued_ts) && raw.queued_ts > 0 &&
      raw.queued_ts < 4102444800000
      ? raw.queued_ts : 0,
    payload: payload };
  var q = cleanQuote(raw.quote);
  if (q) item.quote = q;
  return item;
}
function cleanOutbox(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [], seen = Object.create(null);
  raw.forEach(function (entry) {
    var item = cleanOutboxItem(entry);
    if (item && !seen[item.client_id] &&
        out.length < OUTBOX_MAX_ITEMS) {
      seen[item.client_id] = true;
      out.push(item);
    }
  });
  return out;
}
function outboxBytes(items) {
  try { return JSON.stringify(items).length; }
  catch (e) { return OUTBOX_MAX_BYTES + 1; }
}
function planOutboxAdd(items, rawItem) {
  var queue = cleanOutbox(items);
  var item = cleanOutboxItem(rawItem);
  if (!item) {
    return { ok: false, items: queue,
      error: "that message cannot be queued offline — it " +
        "stays undelivered here; reconnect and resend it" };
  }
  var existing = queue.filter(function (q) {
    return q.client_id === item.client_id;
  });
  if (existing.length) return { ok: true, items: queue };
  if (queue.length >= OUTBOX_MAX_ITEMS) {
    return { ok: false, items: queue,
      error: "the offline outbox already holds " +
        OUTBOX_MAX_ITEMS + " queued messages — this one " +
        "stays undelivered here; reconnect or cancel a " +
        "queued message, then resend" };
  }
  if (outboxBytes([item]) > OUTBOX_MAX_BYTES) {
    return { ok: false, items: queue,
      error: "that message is too large to queue offline " +
        "(over the 4 MB queued-payload limit, attachments " +
        "included) — it stays undelivered here and your " +
        "picks are kept; reconnect and resend" };
  }
  if (outboxBytes(queue.concat([item])) > OUTBOX_MAX_BYTES) {
    return { ok: false, items: queue,
      error: "the offline outbox is full (4 MB of queued " +
        "payload) — this message stays undelivered here; " +
        "reconnect or cancel a queued message, then resend" };
  }
  return { ok: true, items: queue.concat([item]) };
}
function queuedEntryText(label) {
  return "Queued — will send when Devon is reachable: " + label;
}
/* outbox:end */
/* sending-recovery:start — pure interrupted-send logic,
 * identical in both UIs, node-tested by extraction. A send
 * persists its local entry as sending with its client_id
 * (and lost-file descriptors when attachments ride) before
 * anything is prepared or posted, so closing or reloading
 * the tab mid-send never leaves an entry that looks like
 * pre-sync legacy history. Legacy import never touches a
 * sending/client_id entry: importing it would present a
 * maybe-undelivered message as delivered on every device,
 * or duplicate one Devon already received. On boot an
 * interrupted plain-text send re-queues under the same
 * client_id (the server dedupes it, so Devon gets the
 * message exactly once whether or not the first attempt
 * landed); an interrupted attachment send lands
 * undelivered naming its lost files, because the bytes
 * were never kept and its label must never resend as
 * words. Descriptors only — payload bytes never ride. */
function cleanSendingFiles(raw) {
  var out = [];
  /* Clean before cap: junk rows must never fill
   * the ten and evict the honest lost file. */
  (Array.isArray(raw) ? raw : [])
    .forEach(function (m) {
      if (out.length >= 10) return;
      if (!m || typeof m !== "object") return;
      out.push({
        name: String(m.name || "file").slice(0, 200),
        mime: String(m.mime || "").slice(0, 100),
        voice: m.voice === true });
    });
  return out;
}
function isSendingOwn(entry) {
  return !!(entry && (entry.role === "user" ||
      entry.role === "you") &&
    entry.sending === true &&
    entry.queued !== true &&
    entry.undelivered !== true &&
    entry.deleted !== true &&
    !entry.id && !entry.seq &&
    typeof entry.text === "string" &&
    typeof entry.client_id === "string" &&
    /^[A-Za-z0-9_-]{1,128}$/.test(entry.client_id));
}
function sendingRecoveryPlan(entry) {
  if (!isSendingOwn(entry)) return { action: "none" };
  var lost = cleanSendingFiles(entry.lost_files);
  if (lost.length) {
    return { action: "undelivered",
      client_id: entry.client_id, lost_files: lost };
  }
  if (!entry.text.trim()) return { action: "none" };
  var plan = { action: "queue",
    client_id: entry.client_id, text: entry.text };
  if (entry.quote &&
      typeof entry.quote.id === "string" &&
      /^[A-Za-z0-9_-]{1,128}$/.test(entry.quote.id)) {
    plan.reply_to = entry.quote.id;
  }
  return plan;
}
function isLegacyImportable(entry) {
  return !!(entry && !entry.id &&
    entry.undelivered !== true &&
    entry.queued !== true &&
    entry.sending !== true &&
    !entry.client_id);
}
/* sending-recovery:end */
/* sendcancel:start — pure in-flight send cancel
 * logic, identical in both UIs, node-tested by
 * extraction. A send in flight had no cancel door
 * and the fetch no timeout, so a hung connection
 * locked the composer until reload (and boot
 * recovery then re-queued words the user may have
 * wanted to stop). Stopping while still preparing
 * is a true not-sent: nothing was dispatched, the
 * entry goes and words/attachments stay in the
 * composer. Stopping after dispatch aborts the
 * fetch, but abort is not unsend -- Devon may
 * already have it -- so the entry stays
 * undelivered/unconfirmed under its original
 * client_id and a resend dedupes server-side;
 * attachment sends name that files must be
 * attached again. A settled send offers no door. */
function sendCancelPlan(phase, hasAttachments) {
  if (phase === "preparing") {
    return { action: "notsent",
      confirm: "Stop this send before it leaves " +
        "this browser? Nothing has been sent yet; " +
        "your words" +
        (hasAttachments ? " and attachments" : "") +
        " stay in the message box, unsent.",
      note: "Send stopped before it left this " +
        "browser — nothing was sent; your words " +
        "are back in the message box, unsent." };
  }
  if (phase === "sending") {
    return { action: "unconfirmed",
      confirm: "Stop waiting for this send? It " +
        "may already have reached Devon — stopping " +
        "here does not unsend it. It will stay in " +
        "the transcript as undelivered/unconfirmed; " +
        "resending reuses the same identity, so " +
        "Devon cannot get it twice" +
        (hasAttachments
          ? ", but its attachments must be " +
            "attached again before resending"
          : "") + ".",
      note: "Stopped waiting — this may already " +
        "have reached Devon, so it is kept as " +
        "undelivered/unconfirmed, not as never " +
        "sent. Resending reuses the same identity, " +
        "so Devon cannot get it twice" +
        (hasAttachments
          ? "; its attachments must be attached " +
            "again before resending"
          : "") + "." };
  }
  return { action: "none", confirm: "", note: "" };
}
function sendCancelIsAbort(name, cancelled) {
  return cancelled === true && name === "AbortError";
}
/* sendcancel:end */
/* flushcancel:start — pure outbox-flush cancel
 * logic, identical in both UIs, node-tested by
 * extraction. Cancelling the queued message whose
 * flush was already dispatched used to take the
 * ordinary queued-cancel path: the confirm said it
 * had not been sent and would not be sent, the entry
 * went, the words came back to the composer -- but
 * the fetch was on the wire, so a success settle
 * meant Devon had it while the user was told the
 * opposite, and resending the restored words minted
 * a fresh client_id and delivered it twice. A
 * retryable settle re-registered the cancelled
 * preview. Now cancelling the flushing item is
 * honest like a dispatched stop: abort is not
 * unsend, the entry stays undelivered/unconfirmed
 * under its original client_id so a resend dedupes,
 * and the words are not restored. A success settle
 * names that it had already reached Devon; an
 * abort/retryable settle never requeues it; a
 * server outbox_cancelled settle is truly not sent
 * and restores the words. Any other queued item
 * cancels exactly as before. */
function flushCancelPlan(flushingId, clientId,
    hasAttachments) {
  if (typeof flushingId === "string" && flushingId &&
      typeof clientId === "string" &&
      flushingId === clientId) {
    return { action: "unconfirmed",
      confirm: "Stop this queued message? It is " +
        "already sending and may already have " +
        "reached Devon — stopping here does not " +
        "unsend it. It will stay in the transcript " +
        "as undelivered/unconfirmed; resending " +
        "reuses the same identity, so Devon cannot " +
        "get it twice" +
        (hasAttachments
          ? ", but its attachments must be " +
            "attached again before resending"
          : "") + ".",
      note: "Stopped waiting — this queued message " +
        "may already have reached Devon, so it is " +
        "kept as undelivered/unconfirmed, not as " +
        "never sent. Resending reuses the same " +
        "identity, so Devon cannot get it twice" +
        (hasAttachments
          ? "; its attachments must be attached " +
            "again before resending"
          : "") + "." };
  }
  return { action: "queued", confirm: "", note: "" };
}
function flushCancelSettlePlan(cancelled, outcome) {
  if (cancelled !== true)
    return { action: "normal", note: "" };
  if (outcome === "success")
    return { action: "delivered",
      note: "That queued message had already " +
        "reached Devon before the stop landed — " +
        "it was sent exactly once." };
  if (outcome === "outbox_cancelled")
    return { action: "notsent",
      note: "Queued message cancelled — it was " +
        "not sent." };
  if (outcome === "fatal")
    return { action: "fatal", note: "" };
  return { action: "unconfirmed",
    note: "Stopped waiting — this queued message " +
      "may already have reached Devon, so it stays " +
      "undelivered/unconfirmed, not as never sent. " +
      "Resending reuses the same identity, so " +
      "Devon cannot get it twice." };
}
/* flushcancel:end */
/* outbox-panel:start — pure outbox-panel logic, identical
 * in both UIs, node-tested by extraction with the outbox
 * block. The panel lists this browser's queued sends in
 * send order: position, preview, attempts, queued time
 * and attachment descriptors only — payload bytes never
 * enter a row. Retry now exists only for the head, so
 * order is never leapfrogged; cancelling a queued send
 * means it is not sent. A preview of each queued send
 * syncs to other devices (payload bytes never do), so
 * another device sees it and can cancel it; the send
 * itself still retries only from the browser that
 * queued it. */
function outboxPanelPreview(item) {
  var label = String(item.label || item.payload.text || "")
    .replace(/\s+/g, " ").trim();
  if (label.length > 140) label = label.slice(0, 139) + "…";
  return label || "[attachment]";
}
function buildOutboxPanel(rawItems, query, busy,
                          syncedRaw, presenceRaw) {
  var queue = cleanOutbox(rawItems);
  var synced = cleanSyncedOutbox(syncedRaw);
  var syncedIds = Object.create(null);
  synced.forEach(function (item) {
    syncedIds[item.client_id] = true;
  });
  var q = String(query || "").trim().toLowerCase();
  var rows = [];
  queue.forEach(function (item, idx) {
    var atts = (item.payload.attachments || []).map(
      function (a) {
        return { name: String(a.name || "file").slice(0, 200),
          voice: a.voice === true,
          kind: a.voice === true ? "voice"
            : String(a.mime || "").split("/")[0] || "file" };
      });
    var hay = (item.label + " " + item.payload.text + " " +
      atts.map(function (a) {
        return a.name + " " + a.kind;
      }).join(" ")).toLowerCase();
    if (q && hay.indexOf(q) < 0) return;
    rows.push({ client_id: item.client_id,
      position: idx + 1, head: idx === 0,
      preview: outboxPanelPreview(item),
      attempts: item.attempts,
      queued_ts: item.queued_ts || 0,
      reply: !!item.payload.reply_to,
      attachments: atts, mine: true,
      synced: !!syncedIds[item.client_id],
      sending: idx === 0 && busy === true });
  });
  var localIds = Object.create(null);
  queue.forEach(function (item) {
    localIds[item.client_id] = true;
  });
  synced.forEach(function (item) {
    if (localIds[item.client_id]) return;
    var atts = (item.attachments || []).map(
      function (a) {
        return { name: a.name, voice: a.voice,
          kind: a.voice ? "voice"
            : String(a.mime || "").split("/")[0] ||
              "file" };
      });
    var deviceName = (typeof deviceLabelFor ===
        "function")
      ? deviceLabelFor(item.device, presenceRaw)
      : "";
    var hay = (item.preview + " " + deviceName +
      " " + atts.map(
      function (a) {
        return a.name + " " + a.kind;
      }).join(" ")).toLowerCase();
    if (q && hay.indexOf(q) < 0) return;
    rows.push({ client_id: item.client_id,
      position: rows.length + 1, head: false,
      preview: outboxPanelPreview(
        { label: item.preview, payload: {} }),
      attempts: item.attempts,
      queued_ts: item.queued_ts || 0,
      reply: item.reply === true,
      attachments: atts, mine: false,
      deviceName: deviceName,
      synced: true, sending: false });
  });
  return { total: queue.length +
      synced.filter(function (item) {
        return !localIds[item.client_id];
      }).length,
    mine: queue.length,
    items: rows,
    bytes: outboxBytes(queue), busy: busy === true,
    query: q };
}
function outboxPanelHeader(panel) {
  var scope = "Queued payloads live in this browser only — " +
    "these sends have not reached Devon yet. A preview " +
    "syncs to your other devices so you can see and " +
    "cancel them there, but each send retries only " +
    "from the browser that queued it, in order, head " +
    "first, automatically when Devon is reachable; " +
    "Retry now tries the head immediately and never " +
    "leapfrogs earlier queued messages. Cancel queued " +
    "means that message is not sent.";
  if (!panel.total) {
    return "Outbox — nothing queued. " + scope;
  }
  var head = "Outbox — " + panel.total + " queued (" +
    Math.max(1, Math.round(panel.bytes / 1024)) +
    " KB of the 4 MB queued-payload limit, at most " +
    OUTBOX_MAX_ITEMS + " messages). ";
  if (panel.query && !panel.items.length) {
    head += "No queued message matches that search. ";
  } else if (panel.query) {
    head += "Showing " + panel.items.length + " matching. ";
  }
  return head + scope;
}
function outboxItemLabel(row) {
  var parts = ["#" + row.position + " " + row.preview];
  if (row.attachments.length) {
    parts.push(row.attachments.map(function (a) {
      return "[" + a.kind + ": " + a.name + "]";
    }).join(" "));
  }
  if (row.reply) parts.push("(reply)");
  parts.push(row.attempts
    ? row.attempts + (row.attempts === 1
        ? " attempt" : " attempts")
    : "not tried yet");
  if (row.queued_ts) {
    parts.push("queued " +
      new Date(row.queued_ts).toLocaleString());
  }
  if (row.mine === false) {
    parts.push("queued on " +
      (row.deviceName || "another device") +
      " — its payload stays there; " +
      "cancelling here stops it");
  } else if (row.sending) parts.push("sending now…");
  else if (!row.head) {
    parts.push("waiting behind earlier queued messages");
  }
  return parts.join(" · ");
}
function removeOutboxItem(items, clientId) {
  return cleanOutbox(items).filter(function (q) {
    return q.client_id !== clientId;
  });
}
/* outbox-panel:end */
/* outboxsync:start — pure outbox sync
 * logic, node-tested by extraction. A
 * preview of each queued send (words
 * capped, attachment descriptors only,
 * never payload bytes) syncs through
 * Devon, so another device sees what is
 * still queued and can cancel it. The
 * payload stays in the browser that
 * queued it and retries only there;
 * delivery stays exactly-once through
 * the client_id dedupe, and a cancel
 * tombstone refuses a late retry. */
var OUTBOX_SYNC_MAX_ITEMS = 60;
function cleanSyncedOutboxItem(raw) {
  if (!raw || typeof raw !== "object" ||
      typeof raw.client_id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(
        raw.client_id) ||
      /^t-[1-9]\d*$/.test(raw.client_id) ||
      typeof raw.preview !== "string" ||
      raw.preview.length > 500) return null;
  var atts = [];
  if (raw.attachments !== undefined) {
    if (!Array.isArray(raw.attachments) ||
        raw.attachments.length > 10) return null;
    for (var i = 0; i < raw.attachments.length;
         i++) {
      var a = raw.attachments[i];
      if (!a || typeof a !== "object") return null;
      atts.push({
        name: String(a.name || "file").slice(0, 200),
        mime: String(a.mime || "").slice(0, 100),
        voice: a.voice === true });
    }
  }
  if (!raw.preview.trim() && !atts.length)
    return null;
  var item = { client_id: raw.client_id,
    preview: raw.preview,
    attempts: isFinite(raw.attempts)
      ? Math.max(0, Math.min(1000000000000000,
          Math.floor(raw.attempts) || 0)) : 0,
    queued_ts: typeof raw.queued_ts === "number" &&
      isFinite(raw.queued_ts) && raw.queued_ts > 0 &&
      raw.queued_ts < 4102444800000
      ? raw.queued_ts : 0,
    reply: raw.reply === true };
  /* Only the random per-browser tag rides, so
   * another device can name where this queued
   * from the label already synced with
   * presence; claimed names never ride. */
  if (typeof raw.device === "string" &&
      /^[A-Za-z0-9_-]{8,64}$/.test(raw.device))
    item.device = raw.device;
  if (atts.length) item.attachments = atts;
  return item;
}
function cleanSyncedOutbox(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [], seen = Object.create(null);
  raw.forEach(function (entry) {
    var item = cleanSyncedOutboxItem(entry);
    if (item && !seen[item.client_id] &&
        out.length < OUTBOX_SYNC_MAX_ITEMS) {
      seen[item.client_id] = true;
      out.push(item);
    }
  });
  return out;
}
function cleanOutboxCancelled(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [], seen = Object.create(null);
  raw.forEach(function (id) {
    if (typeof id === "string" &&
        /^[A-Za-z0-9_-]{1,128}$/.test(id) &&
        !/^t-[1-9]\d*$/.test(id) &&
        !seen[id] && out.length < 500) {
      seen[id] = true;
      out.push(id);
    }
  });
  return out;
}
function outboxMetadata(item, device) {
  var clean = cleanOutboxItem(item);
  if (!clean) return null;
  var meta = { client_id: clean.client_id,
    preview: String(clean.label || "").slice(0, 500),
    attempts: clean.attempts,
    queued_ts: clean.queued_ts || 0,
    reply: !!clean.payload.reply_to };
  if (typeof device === "string" &&
      /^[A-Za-z0-9_-]{8,64}$/.test(device))
    meta.device = device;
  var atts = (clean.payload.attachments || []).map(
    function (a) {
      return { name: a.name, mime: a.mime,
        voice: a.voice === true };
    });
  if (atts.length) meta.attachments = atts;
  return cleanSyncedOutboxItem(meta);
}
function cleanOutboxOp(raw) {
  if (!raw || typeof raw !== "object" ||
      ["register", "remove", "cancel", "ack"]
        .indexOf(raw.action) < 0 ||
      typeof raw.client_id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(
        raw.client_id)) return null;
  var op = { action: raw.action,
    client_id: raw.client_id };
  if (raw.action === "register") {
    var item = cleanSyncedOutboxItem(raw.item);
    if (!item ||
        item.client_id !== raw.client_id)
      return null;
    op.item = item;
  }
  return op;
}
function cleanOutboxOps(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [];
  raw.forEach(function (entry) {
    var op = cleanOutboxOp(entry);
    if (op) out = outboxOpsQueue(out, op);
  });
  return out;
}
function outboxOpsQueue(ops, rawOp) {
  var op = cleanOutboxOp(rawOp);
  var kept = (Array.isArray(ops) ? ops : [])
    .map(cleanOutboxOp).filter(Boolean);
  if (!op) return kept;
  var prior = kept.filter(function (o) {
    return o.client_id === op.client_id;
  })[0];
  /* A queued cancel is sticky: a later
   * register/remove for the same send
   * must not quietly undo it. Only the
   * origin device's ack clears it. */
  if (prior && prior.action === "cancel" &&
      op.action !== "ack") return kept;
  return kept.filter(function (o) {
    return o.client_id !== op.client_id;
  }).concat([op]);
}
function outboxSyncPlan(localItems, syncedRaw,
                        cancelledRaw, device) {
  var local = cleanOutbox(localItems);
  var synced = cleanSyncedOutbox(syncedRaw);
  var cancelled = cleanOutboxCancelled(
    cancelledRaw);
  var syncedById = Object.create(null), cancelledIds = Object.create(null);
  synced.forEach(function (item) {
    syncedById[item.client_id] = item;
  });
  cancelled.forEach(function (id) {
    cancelledIds[id] = true;
  });
  var drop = [], register = [], ack = [];
  local.forEach(function (item) {
    if (cancelledIds[item.client_id]) {
      drop.push(item.client_id);
      ack.push(item.client_id);
      return;
    }
    var held = syncedById[item.client_id];
    var tag = (typeof device === "string" &&
      /^[A-Za-z0-9_-]{8,64}$/.test(device))
      ? device : "";
    if (!held || held.attempts !== item.attempts ||
        (tag && held.device !== tag))
      register.push(outboxMetadata(item, tag));
  });
  return { drop: drop,
    register: register.filter(Boolean),
    ack: ack };
}
/* outboxsync:end */
/* undelivered-panel:start — pure undelivered-panel logic,
 * identical in both UIs, node-tested by extraction. The
 * panel lists this browser's own sends that finally failed
 * (labelled undelivered; words sync, bytes never): preview,
 * attempt time and reply mark. Plain text can be resent;
 * attachment bytes were never kept with an undelivered
 * entry, so an attachment send says so and must be attached
 * again — its label is never resent as if it were words.
 * Dismiss removes the entry and its paired Devon error
 * note, nothing else. Queued sends belong to the Outbox
 * panel and never list here. */
function isUndeliveredOwn(entry) {
  return !!(entry && (entry.role === "user" ||
      entry.role === "you") &&
    entry.undelivered === true &&
    entry.queued !== true && entry.deleted !== true &&
    typeof entry.text === "string");
}
function undeliveredAttachmentOnly(text) {
  var t = String(text || "").trim();
  if (t.charAt(0) !== "[" ||
      t.charAt(t.length - 1) !== "]") return false;
  var kinds = ["image", "audio", "video", "document",
    "voice", "file"];
  return t.slice(1, -1).split("] [").every(
    function (part) {
      var at = part.indexOf(": ");
      return at > 0 &&
        kinds.indexOf(part.slice(0, at)) >= 0 &&
        part.slice(at + 2).trim().length > 0 &&
        part.indexOf("[") < 0 &&
        part.indexOf("]") < 0;
    });
}
function buildUndeliveredPanel(rawEntries, query,
                                syncedRaw,
                                presenceRaw) {
  var entries = Array.isArray(rawEntries) ? rawEntries : [];
  var q = String(query || "").trim().toLowerCase();
  var rows = [], total = 0;
  var synced = cleanSyncedUndelivered(syncedRaw);
  var syncedById = Object.create(null), localIds = Object.create(null);
  synced.forEach(function (item) {
    syncedById[item.client_id] = item;
  });
  entries.forEach(function (entry, idx) {
    if (!isUndeliveredOwn(entry)) return;
    total += 1;
    var atts = (Array.isArray(entry.attachments) &&
        entry.attachments.length)
      ? entry.attachments
      : (entry.media ? [entry.media] : []);
    var lostFiles = (typeof cleanSendingFiles ===
        "function")
      ? cleanSendingFiles(entry.lost_files) : [];
    var names = atts.map(function (m) {
      return String((m && m.name) || "file").slice(0, 200);
    }).concat(lostFiles.map(function (m) {
      return m.name;
    }));
    var hay = (entry.text + " " + names.join(" "))
      .toLowerCase();
    if (q && hay.indexOf(q) < 0) return;
    var preview = entry.text.replace(/\s+/g, " ").trim();
    if (preview.length > 140) {
      preview = preview.slice(0, 139) + "…";
    }
    var resendable = !!entry.text.trim() &&
      !atts.length && !lostFiles.length &&
      !undeliveredAttachmentOnly(entry.text);
    var cid = (typeof entry.client_id === "string" &&
        /^[A-Za-z0-9_-]{1,128}$/.test(entry.client_id))
      ? entry.client_id : "";
    if (cid) localIds[cid] = true;
    rows.push({ index: idx, client_id: cid,
      mine: true, synced: !!(cid && syncedById[cid]),
      text: entry.text,
      preview: preview || "[attachment]",
      ts: (typeof entry.ts === "number" &&
        isFinite(entry.ts) && entry.ts > 0)
        ? entry.ts : 0,
      reply: !!(entry.quote &&
        typeof entry.quote.id === "string"),
      attachments: names,
      resendable: resendable,
      reason: resendable ? ""
        : "attachment bytes were not kept — attach " +
          "the file again to resend" });
  });
  synced.forEach(function (item) {
    if (localIds[item.client_id]) return;
    total += 1;
    var names = (item.attachments || []).map(
      function (m) { return m.name; });
    var deviceName = (typeof deviceLabelFor ===
        "function")
      ? deviceLabelFor(item.device, presenceRaw)
      : "";
    var hay = (item.text + " " + deviceName +
      " " + names.join(" ")).toLowerCase();
    if (q && hay.indexOf(q) < 0) return;
    var preview = item.text.replace(/\s+/g, " ").trim();
    if (preview.length > 140) {
      preview = preview.slice(0, 139) + "…";
    }
    var resendable = !!item.text.trim() &&
      !(item.attachments || []).length &&
      !item.truncated &&
      !undeliveredAttachmentOnly(item.text);
    rows.push({ index: -1, client_id: item.client_id,
      mine: false, synced: true, text: item.text,
      deviceName: deviceName,
      quote_id: item.quote_id || "",
      preview: preview || "[attachment]",
      ts: item.ts, reply: item.reply,
      attachments: names, resendable: resendable,
      reason: resendable ? ""
        : item.truncated
          ? "the full words stayed on the device " +
            "that failed — resend from there"
          : "attachment bytes were not kept — " +
            "attach the file again to resend" });
  });
  return { total: total, items: rows, query: q };
}
function undeliveredPanelHeader(panel) {
  var scope = "These sends did not reach Devon, and " +
    "Devon has not seen them. Their words sync through " +
    "Devon so another device can resend or dismiss " +
    "them; attachment bytes live in this browser only " +
    "and were never kept. Resend sends the same words " +
    "again (queued behind earlier queued messages, " +
    "never leapfrogging them); Dismiss removes the " +
    "entry everywhere.";
  if (!panel.total) {
    return "Undelivered — nothing failed. " + scope;
  }
  var head = "Undelivered — " + panel.total +
    " failed send" + (panel.total === 1 ? "" : "s") + ". ";
  if (panel.query && !panel.items.length) {
    head += "No undelivered message matches that search. ";
  } else if (panel.query) {
    head += "Showing " + panel.items.length +
      " matching. ";
  }
  return head + scope;
}
function undeliveredItemLabel(row) {
  var parts = [row.preview];
  if (row.attachments.length) {
    parts.push(row.attachments.map(function (n) {
      return "[" + n + "]";
    }).join(" "));
  }
  parts.push(row.ts
    ? "attempted " +
      new Date(row.ts * 1000).toLocaleString()
    : "attempt time not recorded");
  if (row.reply) parts.push("reply");
  if (row.mine === false) {
    parts.push("failed on " +
      (row.deviceName || "another device") +
      " — resend or dismiss here");
  }
  if (!row.resendable) parts.push(row.reason);
  return parts.join(" · ");
}
var UNDELIVERED_SYNC_MAX_ITEMS = 60;
var UNDELIVERED_SYNC_MAX_TEXT = 4000;
function cleanSyncedUndeliveredItem(raw) {
  if (!raw || typeof raw !== "object" ||
      typeof raw.client_id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(raw.client_id) ||
      /^t-[1-9]\d*$/.test(raw.client_id) ||
      typeof raw.text !== "string" ||
      raw.text.length > UNDELIVERED_SYNC_MAX_TEXT)
    return null;
  var atts = [];
  if (raw.attachments !== undefined) {
    if (!Array.isArray(raw.attachments) ||
        raw.attachments.length > 10) return null;
    for (var i = 0; i < raw.attachments.length; i++) {
      var a = raw.attachments[i];
      if (!a || typeof a !== "object") return null;
      atts.push({ name: String(a.name || "file").slice(0, 200),
        mime: String(a.mime || "").slice(0, 100),
        voice: a.voice === true });
    }
  }
  if (!raw.text.trim() && !atts.length) return null;
  var item = { client_id: raw.client_id, text: raw.text,
    truncated: raw.truncated === true,
    ts: typeof raw.ts === "number" && isFinite(raw.ts) &&
      raw.ts > 0 && raw.ts < 4102444800 &&
      raw.ts <= Date.now() / 1000 + 300 ? raw.ts : 0,
    reply: raw.reply === true };
  if (typeof raw.quote_id === "string" &&
      /^[A-Za-z0-9_-]{1,128}$/.test(raw.quote_id))
    item.quote_id = raw.quote_id;
  /* Only the random per-browser tag rides, so
   * another device can name where this failed
   * from the label already synced with
   * presence; claimed names never ride. */
  if (typeof raw.device === "string" &&
      /^[A-Za-z0-9_-]{8,64}$/.test(raw.device))
    item.device = raw.device;
  if (atts.length) item.attachments = atts;
  return item;
}
function cleanSyncedUndelivered(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [], seen = Object.create(null);
  raw.forEach(function (entry) {
    var item = cleanSyncedUndeliveredItem(entry);
    if (item && !seen[item.client_id] &&
        out.length < UNDELIVERED_SYNC_MAX_ITEMS) {
      seen[item.client_id] = true; out.push(item);
    }
  });
  return out;
}
function cleanUndeliveredResolved(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [], seen = Object.create(null);
  raw.forEach(function (id) {
    if (typeof id === "string" &&
        /^[A-Za-z0-9_-]{1,128}$/.test(id) &&
        !/^t-[1-9]\d*$/.test(id) &&
        !seen[id] && out.length < 500) {
      seen[id] = true; out.push(id);
    }
  });
  return out;
}
function undeliveredMetadata(entry, device) {
  if (!isUndeliveredOwn(entry) ||
      typeof entry.client_id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(entry.client_id))
    return null;
  var atts = Array.isArray(entry.attachments)
    ? entry.attachments : [];
  var meta = { client_id: entry.client_id,
    text: entry.text.slice(0, UNDELIVERED_SYNC_MAX_TEXT),
    truncated: entry.text.length > UNDELIVERED_SYNC_MAX_TEXT,
    ts: (typeof entry.ts === "number" &&
      isFinite(entry.ts) && entry.ts > 0) ? entry.ts : 0,
    reply: !!(entry.quote &&
      typeof entry.quote.id === "string") };
  if (meta.reply &&
      /^[A-Za-z0-9_-]{1,128}$/.test(entry.quote.id))
    meta.quote_id = entry.quote.id;
  /* Clean before cap: junk rows must never sync
   * as fake "file" descriptors or evict the
   * honest one; a junk list never suppresses
   * the honest media / lost-files fallback. */
  var desc = [];
  function collectDesc(rows) {
    (Array.isArray(rows) ? rows : [])
      .forEach(function (m) {
        if (desc.length >= 10) return;
        if (!m || typeof m !== "object") return;
        desc.push({
          name: String(m.name || "file").slice(0, 200),
          mime: String(m.mime || "").slice(0, 100),
          voice: m.voice === true });
      });
  }
  collectDesc(atts);
  if (!desc.length && entry.media) {
    collectDesc([entry.media]);
  }
  if (!desc.length &&
      typeof cleanSendingFiles === "function") {
    desc = cleanSendingFiles(entry.lost_files);
  }
  if (desc.length) meta.attachments = desc;
  if (typeof device === "string" &&
      /^[A-Za-z0-9_-]{8,64}$/.test(device))
    meta.device = device;
  return cleanSyncedUndeliveredItem(meta);
}
function cleanUndeliveredOp(raw) {
  if (!raw || typeof raw !== "object" ||
      ["register", "resolve", "ack"].indexOf(raw.action) < 0 ||
      typeof raw.client_id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(raw.client_id))
    return null;
  var op = { action: raw.action, client_id: raw.client_id };
  if (raw.action === "register") {
    var item = cleanSyncedUndeliveredItem(raw.item);
    if (!item || item.client_id !== raw.client_id)
      return null;
    op.item = item;
  }
  return op;
}
function undeliveredOpsQueue(ops, rawOp) {
  var op = cleanUndeliveredOp(rawOp);
  var kept = (Array.isArray(ops) ? ops : [])
    .map(cleanUndeliveredOp).filter(Boolean);
  if (!op) return kept;
  var prior = kept.filter(function (o) {
    return o.client_id === op.client_id;
  })[0];
  if (prior && prior.action === "resolve" &&
      op.action !== "ack") return kept;
  return kept.filter(function (o) {
    return o.client_id !== op.client_id;
  }).concat([op]);
}
function cleanUndeliveredOps(raw) {
  if (!Array.isArray(raw)) return [];
  var out = [];
  raw.forEach(function (entry) {
    var op = cleanUndeliveredOp(entry);
    if (op) out = undeliveredOpsQueue(out, op);
  });
  return out;
}
function undeliveredSyncPlan(localEntries, syncedRaw,
                             resolvedRaw, device) {
  var synced = cleanSyncedUndelivered(syncedRaw);
  var resolved = cleanUndeliveredResolved(resolvedRaw);
  var syncedById = Object.create(null), resolvedIds = Object.create(null);
  synced.forEach(function (item) {
    syncedById[item.client_id] = item;
  });
  resolved.forEach(function (id) {
    resolvedIds[id] = true;
  });
  var drop = [], register = [], ack = [];
  (Array.isArray(localEntries) ? localEntries : [])
    .forEach(function (entry) {
      var meta = undeliveredMetadata(entry, device);
      if (!meta) return;
      if (resolvedIds[meta.client_id]) {
        drop.push(meta.client_id);
        ack.push(meta.client_id);
        return;
      }
      var held = syncedById[meta.client_id];
      if (!held || JSON.stringify(held) !==
            JSON.stringify(meta))
        register.push(meta);
    });
  return { drop: drop, register: register, ack: ack };
}
function undeliveredDismissIndexes(entries, index) {
  var list = Array.isArray(entries) ? entries : [];
  if (!isUndeliveredOwn(list[index])) return [];
  var out = [index];
  var next = list[index + 1];
  if (next && next.role === "devon" &&
      next.undelivered === true &&
      next.deleted !== true) {
    out.push(index + 1);
  }
  return out;
}
/* undelivered-panel:end */
/* edited-panel:start — pure edited/deleted panel logic,
 * identical in both UIs, node-tested by extraction. The
 * panel lists edited and deleted entries in the retained
 * window only. An edited row shows the current words; the
 * earlier wording is not kept anywhere and is never
 * invented. A deleted row is wordless whatever text a
 * forged entry smuggles in. The recorded time is the
 * original send time — edit and deletion times are not
 * recorded. Queued and undelivered sends never list.
 * Edited and deleted rows name their origin device
 * from the owner-chosen presence label, matched by
 * the random per-browser tag only — claimed names
 * never ride, and a deleted row stays wordless
 * whatever device deleted it. */
function editedPanelKind(entry) {
  if (!entry || entry.undelivered === true ||
      entry.queued === true) return "";
  var role = entry.role === "user" ? "you" : entry.role;
  if (role !== "you" && role !== "devon") return "";
  if (entry.deleted === true) return "deleted";
  if (entry.edited === true &&
      typeof entry.text === "string") return "edited";
  return "";
}
function buildEditedPanel(rawEntries, query, filter,
    presenceRaw) {
  var entries = Array.isArray(rawEntries) ? rawEntries : [];
  var q = String(query || "").trim().toLowerCase();
  var f = (filter === "edited" || filter === "deleted")
    ? filter : "all";
  var rows = [], edited = 0, deleted = 0;
  entries.forEach(function (entry, idx) {
    var kind = editedPanelKind(entry);
    if (!kind) return;
    if (kind === "edited") edited += 1;
    else deleted += 1;
    if (f !== "all" && f !== kind) return;
    var sender = (entry.role === "devon")
      ? "Devon" : "you";
    var atts = (kind === "edited" &&
        Array.isArray(entry.attachments))
      ? entry.attachments
      : (kind === "edited" && entry.media
        ? [entry.media] : []);
    var names = atts.map(function (m) {
      return String((m && m.name) || "file").slice(0, 200);
    });
    var preview = kind === "deleted"
      ? "This message was deleted."
      : entry.text.replace(/\s+/g, " ").trim();
    if (preview.length > 140) {
      preview = preview.slice(0, 139) + "…";
    }
    var deviceName =
        (typeof deviceLabelFor === "function")
      ? deviceLabelFor(kind === "edited"
          ? entry.edited_device
          : entry.deleted_device,
          presenceRaw) : "";
    var hay = (kind + " " + sender + " " + preview +
      " " + names.join(" ") + " " +
      deviceName).toLowerCase();
    if (q && hay.indexOf(q) < 0) return;
    rows.push({ index: idx, kind: kind, sender: sender,
      deviceName: deviceName,
      preview: preview || "[attachment]",
      attachments: names,
      ts: (typeof entry.ts === "number" &&
        isFinite(entry.ts) && entry.ts > 0)
        ? entry.ts : 0 });
  });
  return { total: edited + deleted, edited: edited,
    deleted: deleted, items: rows, query: q, filter: f };
}
function editedPanelHeader(panel) {
  var scope = "Only the retained window in this " +
    "browser is listed. Edited rows show the current " +
    "words only — the earlier wording is not kept. " +
    "Deleted rows keep no words. Times are the " +
    "original send times; edit and deletion times " +
    "are not recorded.";
  if (!panel.total) {
    return "Edited & deleted — none in this window. " +
      scope;
  }
  var head = "Edited & deleted — " + panel.edited +
    " edited, " + panel.deleted + " deleted. ";
  if ((panel.query || panel.filter !== "all") &&
      !panel.items.length) {
    head += "No edited or deleted message matches " +
      "that search or filter. ";
  } else if (panel.query || panel.filter !== "all") {
    head += "Showing " + panel.items.length +
      " matching. ";
  }
  return head + scope;
}
function editedItemLabel(row) {
  var parts = [(row.kind === "edited"
      ? "Edited" : "Deleted") + " · " + row.sender +
    ": " + row.preview];
  if (row.attachments.length) {
    parts.push(row.attachments.map(function (n) {
      return "[" + n + "]";
    }).join(" "));
  }
  if (row.deviceName) {
    parts.push((row.kind === "edited"
      ? "edited on " : "deleted on ") +
      row.deviceName);
  }
  parts.push(row.ts
    ? "sent " +
      new Date(row.ts * 1000).toLocaleString()
    : "send time not recorded");
  parts.push(row.kind === "edited"
    ? "current words; earlier wording not kept"
    : "words not kept");
  return parts.join(" · ");
}
/* edited-panel:end */
/* quoted-panel:start — pure quoted/reply panel logic,
 * identical in both UIs, node-tested by extraction. The
 * panel lists retained-window entries that quote another
 * message. The quote snapshot is the server-resolved one
 * already on the entry (cleanQuote); a quoted parent
 * outside this window is named as such and its words are
 * never invented beyond that snapshot. Queued,
 * undelivered and deleted replies never list. */
function quotedPanelRow(entries, entry, idx, presenceRaw) {
  if (!entry || entry.undelivered === true ||
      entry.queued === true ||
      entry.deleted === true) return null;
  var role = entry.role === "user" ? "you" : entry.role;
  if (role !== "you" && role !== "devon") return null;
  var quote = cleanQuote(entry.quote);
  if (!quote || quote.id === entry.id) return null;
  var parentIndex = -1, parentState = "outside";
  for (var i = 0; i < entries.length; i += 1) {
    var p = entries[i];
    if (!p || p.id !== quote.id ||
        p.undelivered === true || p.queued === true) {
      continue;
    }
    var prole = p.role === "user" ? "you" : p.role;
    if (prole !== "you" && prole !== "devon") continue;
    parentIndex = i;
    parentState = p.deleted === true
      ? "deleted" : "in-window";
    break;
  }
  if (quote.deleted === true) parentState = "deleted";
  else if (quote.unresolved === true &&
      parentState !== "in-window") {
    parentState = "unresolved";
  }
  var atts = Array.isArray(entry.attachments)
    ? entry.attachments
    : (entry.media ? [entry.media] : []);
  var names = atts.map(function (m) {
    return String((m && m.name) || "file").slice(0, 200);
  });
  var preview = String(entry.text || "")
    .replace(/\s+/g, " ").trim();
  if (preview.length > 140) {
    preview = preview.slice(0, 139) + "…";
  }
  var quotePreview, quoteSender = "";
  if (quote.deleted === true) {
    quotePreview = "a message that was deleted";
  } else if (quote.unresolved === true) {
    quotePreview = "a message no longer in the " +
      "synced transcript";
  } else {
    quoteSender = quote.role === "devon"
      ? "Devon" : "you";
    quotePreview = quote.text.replace(/\s+/g, " ")
      .trim();
    if (quotePreview.length > 140) {
      quotePreview = quotePreview.slice(0, 139) + "…";
    }
    if (quote.edited === true) {
      quotePreview += " (edited)";
    }
  }
  return { index: idx,
    sender: role === "devon" ? "Devon" : "you",
    preview: preview || "[attachment]",
    attachments: names,
    quoteId: quote.id,
    quoteSender: quoteSender,
    quoteDeviceName: (quote.device &&
        typeof deviceLabelFor === "function")
      ? deviceLabelFor(quote.device, presenceRaw) : "",
    quotePreview: quotePreview || "[attachment]",
    parentIndex: parentIndex,
    parentState: parentState,
    ts: (typeof entry.ts === "number" &&
      isFinite(entry.ts) && entry.ts > 0)
      ? entry.ts : 0 };
}
function buildQuotedPanel(rawEntries, query, filter, presenceRaw) {
  var entries = Array.isArray(rawEntries) ? rawEntries : [];
  var q = String(query || "").trim().toLowerCase();
  var f = (filter === "in-window" || filter === "outside")
    ? filter : "all";
  var rows = [], total = 0, inWindow = 0;
  entries.forEach(function (entry, idx) {
    var row = quotedPanelRow(entries, entry, idx, presenceRaw);
    if (!row) return;
    total += 1;
    if (row.parentState === "in-window") inWindow += 1;
    if (f === "in-window" &&
        row.parentState !== "in-window") return;
    if (f === "outside" &&
        row.parentState === "in-window") return;
    var hay = (row.sender + " " + row.preview + " " +
      row.quoteSender + " " + row.quotePreview + " " +
      (row.quoteDeviceName || "") + " " +
      row.parentState + " " +
      row.attachments.join(" ")).toLowerCase();
    if (q && hay.indexOf(q) < 0) return;
    rows.push(row);
  });
  return { total: total, inWindow: inWindow,
    outside: total - inWindow, items: rows,
    query: q, filter: f };
}
function quotedPanelHeader(panel) {
  var scope = "Only replies in the retained window " +
    "in this browser are listed. Quoted words are the " +
    "server-resolved snapshot on each reply; a quoted " +
    "message outside this window is named as such and " +
    "cannot be jumped to here.";
  if (!panel.total) {
    return "Quoted — none in this window. " + scope;
  }
  var head = "Quoted — " + panel.total +
    (panel.total === 1 ? " reply" : " replies") +
    " quoting another message, " + panel.inWindow +
    " quoted in this window, " + panel.outside +
    " not. ";
  if ((panel.query || panel.filter !== "all") &&
      !panel.items.length) {
    head += "No quoted reply matches that search " +
      "or filter. ";
  } else if (panel.query || panel.filter !== "all") {
    head += "Showing " + panel.items.length +
      " matching. ";
  }
  return head + scope;
}
function quotedItemLabel(row) {
  var parts = [row.sender + ": " + row.preview];
  if (row.attachments.length) {
    parts.push(row.attachments.map(function (n) {
      return "[" + n + "]";
    }).join(" "));
  }
  parts.push("quoting " +
    (row.quoteSender ? row.quoteSender : "") +
    (row.quoteDeviceName
      ? " (sent on " + row.quoteDeviceName + ")" : "") +
    (row.quoteSender ? ": " : "") +
    row.quotePreview);
  parts.push(row.parentState === "in-window"
    ? "quoted message in this window"
    : row.parentState === "deleted"
      ? "quoted message deleted"
      : row.parentState === "unresolved"
        ? "quoted message unresolved"
        : "quoted message outside this window");
  parts.push(row.ts
    ? "sent " +
      new Date(row.ts * 1000).toLocaleString()
    : "send time not recorded");
  return parts.join(" · ");
}
/* quoted-panel:end */
/* voice-panel:start — pure voice/audio panel logic,
 * identical in both UIs, node-tested by extraction. The
 * panel lists retained-window voice notes and audio
 * attachments in one place with in-panel playback; the
 * gallery mixes every media kind and its audio rows only
 * jump. Descriptors only (opaque id via exportAttachment):
 * bytes are fetched with the owner header when Play is
 * pressed, never from a credential in a URL, and media
 * past its server TTL answers expired in words. Queued,
 * undelivered, deleted and forged entries never list;
 * words at/under the clear floor never list. */
function voicePanelFilter(raw) {
  return ["voice", "audio", "you", "devon"]
    .indexOf(raw) >= 0 ? raw : "all";
}
function buildVoicePanel(rawEntries, floor, query,
    filter, presenceRaw) {
  var entries = Array.isArray(rawEntries) ? rawEntries : [];
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query || "").trim().toLowerCase();
  var f = voicePanelFilter(filter);
  var rows = [], total = 0, voice = 0, seen = Object.create(null);
  entries.forEach(function (entry, idx) {
    if (!entry || typeof entry !== "object" ||
        entry.undelivered === true ||
        entry.queued === true ||
        entry.deleted === true) return;
    var role = entry.role === "user" ? "you" : entry.role;
    if (role !== "you" && role !== "devon") return;
    var seq = (typeof entry.seq === "number" && entry.seq > 0 && isFinite(entry.seq) && entry.seq <= 9007199254740991)
      ? Math.floor(entry.seq) : 0;
    if (seq && fl && seq <= fl) return;
    var list = entryAttachmentList(entry);
    var preview = String(entry.text || "")
      .replace(/\s+/g, " ").trim();
    if (preview.length > 140) {
      preview = preview.slice(0, 139) + "…";
    }
    list.forEach(function (d) {
      if (d.kind !== "audio" || seen[d.id]) return;
      seen[d.id] = true;
      total += 1;
      var isVoice = d.voice === true;
      if (isVoice) voice += 1;
      if (f === "voice" && !isVoice) return;
      if (f === "audio" && isVoice) return;
      if ((f === "you" || f === "devon") && role !== f) {
        return;
      }
      var deviceName = (role === "you" &&
          typeof deviceLabelFor === "function")
        ? deviceLabelFor(entry.sent_device,
            presenceRaw) : "";
      var row = { index: idx, mediaId: d.id,
        voice: isVoice,
        sender: role === "devon" ? "Devon" : "you",
        deviceName: deviceName,
        role: role, name: d.name, caption: d.caption,
        preview: preview,
        ts: (typeof entry.ts === "number" &&
          isFinite(entry.ts) && entry.ts > 0)
          ? entry.ts : 0 };
      var hay = (row.sender + " " +
        (row.deviceName || "") + " " +
        (isVoice ? "voice" : "audio") + " " + row.name +
        " " + row.caption + " " + row.preview)
        .toLowerCase();
      if (q && hay.indexOf(q) < 0) return;
      rows.push(row);
    });
  });
  return { total: total, voice: voice,
    audio: total - voice, items: rows,
    query: q, filter: f };
}
function voicePanelHeader(panel) {
  var scope = "Only voice notes and audio in the " +
    "retained window in this browser are listed. " +
    "Play fetches the bytes with your owner header; " +
    "audio past its server expiry answers expired " +
    "in words instead of playing.";
  if (!panel.total) {
    return "Voice — none in this window. " + scope;
  }
  var head = "Voice — " + panel.total +
    (panel.total === 1 ? " item" : " items") + ", " +
    panel.voice + " voice, " + panel.audio +
    " other audio. ";
  if ((panel.query || panel.filter !== "all") &&
      !panel.items.length) {
    head += "No voice or audio matches that search " +
      "or filter. ";
  } else if (panel.query || panel.filter !== "all") {
    head += "Showing " + panel.items.length +
      " matching. ";
  }
  return head + scope;
}
function voiceItemLabel(row) {
  var parts = [(row.voice ? "voice" : "audio") +
    " · from " + row.sender +
    (row.deviceName
      ? " (sent on " + row.deviceName + ")" : "")];
  if (row.caption) parts.push(row.caption);
  if (row.name) parts.push("[" + row.name + "]");
  if (row.preview) parts.push(row.preview);
  parts.push(row.ts
    ? "sent " +
      new Date(row.ts * 1000).toLocaleString()
    : "send time not recorded");
  return parts.join(" · ");
}
function voicePlayStateLabel(state) {
  if (state === "loading") return "Loading audio…";
  if (state === "playing") return "Playing";
  if (state === "paused") return "Paused";
  if (state === "ended") return "Finished — play again";
  if (state === "unavailable") {
    return "Audio unavailable";
  }
  return "Not played yet";
}
/* voice-panel:end */
/* panelrow:start — pure logic, identical in both UIs.
 * Voice/video panels keep their list (and any playing
 * player) when the row signature is unchanged, but the
 * kept rows still need their entry index and label fields
 * refreshed: a delete/trim before the row or an edit sync
 * must not leave Jump reading a stale index or the label
 * showing old words. Only a row set lining up by mediaId
 * refreshes in place; anything else returns null and the
 * normal rebuild handles it. */
function panelRowRefreshPlan(oldRows,newRows){
  if(!Array.isArray(oldRows)||!Array.isArray(newRows)||
      oldRows.length!==newRows.length)return null;
  function str(v){return typeof v==="string"?v:"";}
  var out=[];
  for(var i=0;i<oldRows.length;i++){
    var o=oldRows[i],n=newRows[i];
    if(!o||!n||typeof o.mediaId!=="string"||
        o.mediaId!==n.mediaId)return null;
    out.push({at:i,
      index:(typeof n.index==="number"&&isFinite(n.index))?
        Math.floor(n.index):-1,
      caption:str(n.caption),preview:str(n.preview),
      name:str(n.name),sender:str(n.sender),
      deviceName:str(n.deviceName),
      ts:(typeof n.ts==="number"&&isFinite(n.ts)&&n.ts>0)?
        n.ts:0,
      voice:n.voice===true,mime:str(n.mime)});}
  return out;}
/* panelrow:end */
/* labelage:start — pure logic, identical in both UIs.
 * Reminder/scheduled rows carry countdown labels
 * ("in 2 minutes", "due") computed from Date.now() at
 * render time, but renders only happen on list or
 * transcript change (scheduled also on a 30s api refresh
 * that can fail). In an idle or offline chat the labels
 * froze at birth and never flipped to due. A tick
 * recomputes the labels and re-renders locally only when
 * one actually changed, so rows are never rebuilt (and
 * clicks/focus never eaten) when nothing aged. Junk
 * never renders. The same tick tracks the calendar day
 * in the chat timezone (dayAgePlan): left open across
 * midnight, an idle chat kept calling yesterday "Today"
 * in dividers, the search date filter and the activity
 * buckets, so a real day change rebuilds once. The
 * Devices/Elsewhere/activity bars likewise only
 * re-rendered on sync settles, so offline a device
 * read "online" and "typing now" forever; the tick
 * recomputes those texts from last synced state and
 * re-renders only on a real change. */
function timeLabelSignature(labels) {
  if (!Array.isArray(labels)) return "";
  return labels.filter(function (label) {
    return typeof label === "string" && label;
  }).join("\n");
}
function timeLabelAgePlan(prevSignature, labels) {
  if (!Array.isArray(labels)) {
    return { render: false,
      signature: typeof prevSignature === "string"
        ? prevSignature : "" };
  }
  var signature = timeLabelSignature(labels);
  return { render: signature !==
      (typeof prevSignature === "string"
        ? prevSignature : null),
    signature: signature };
}
function cleanAgeDay(raw) {
  if (typeof raw !== "string" || raw.length !== 10 ||
      raw[4] !== "-" || raw[7] !== "-") return "";
  for (var i = 0; i < 10; i++) {
    if (i === 4 || i === 7) continue;
    if (raw[i] < "0" || raw[i] > "9") return "";
  }
  var d = new Date(raw + "T00:00:00Z");
  if (isNaN(d.getTime()) ||
      d.toISOString().slice(0, 10) !== raw) return "";
  return raw;
}
function dayAgePlan(prevDay, day) {
  var prev = cleanAgeDay(prevDay);
  var now = cleanAgeDay(day);
  if (!now) return { render: false, day: prev };
  if (!prev) return { render: false, day: now };
  return { render: now !== prev, day: now };
}
/* labelage:end */
/* documents-panel:start — pure documents panel logic,
 * identical in both UIs, node-tested by extraction. The
 * panel lists retained-window document attachments in
 * one place with in-panel Download; the gallery mixes
 * every media kind and its document rows only jump, and
 * the transcript download link uses the raw file name.
 * Descriptors only (opaque id via exportAttachment):
 * bytes are fetched with the owner header when Download
 * is pressed, never from a credential in a URL, the
 * saved name is sanitized, and media past its server
 * TTL answers expired in words. Queued, undelivered,
 * deleted and forged entries never list; words at/under
 * the clear floor never list. */
function documentsPanelFilter(raw) {
  return ["you", "devon"].indexOf(raw) >= 0 ? raw : "all";
}
function buildDocumentsPanel(rawEntries, floor, query,
    filter, presenceRaw) {
  var entries = Array.isArray(rawEntries) ? rawEntries : [];
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query || "").trim().toLowerCase();
  var f = documentsPanelFilter(filter);
  var rows = [], total = 0, seen = Object.create(null);
  entries.forEach(function (entry, idx) {
    if (!entry || typeof entry !== "object" ||
        entry.undelivered === true ||
        entry.queued === true ||
        entry.deleted === true) return;
    var role = entry.role === "user" ? "you" : entry.role;
    if (role !== "you" && role !== "devon") return;
    var seq = (typeof entry.seq === "number" && entry.seq > 0 && isFinite(entry.seq) && entry.seq <= 9007199254740991)
      ? Math.floor(entry.seq) : 0;
    if (seq && fl && seq <= fl) return;
    var list = entryAttachmentList(entry);
    var preview = String(entry.text || "")
      .replace(/\s+/g, " ").trim();
    if (preview.length > 140) {
      preview = preview.slice(0, 139) + "…";
    }
    list.forEach(function (d) {
      if (d.kind !== "document" || seen[d.id]) return;
      seen[d.id] = true;
      total += 1;
      if ((f === "you" || f === "devon") && role !== f) {
        return;
      }
      var deviceName = (role === "you" &&
          typeof deviceLabelFor === "function")
        ? deviceLabelFor(entry.sent_device,
            presenceRaw) : "";
      var row = { index: idx, mediaId: d.id,
        sender: role === "devon" ? "Devon" : "you",
        deviceName: deviceName,
        role: role, name: d.name, caption: d.caption,
        mime: d.mime, preview: preview,
        ts: (typeof entry.ts === "number" &&
          isFinite(entry.ts) && entry.ts > 0)
          ? entry.ts : 0 };
      var hay = (row.sender + " " +
        (row.deviceName || "") + " document " +
        row.name +
        " " + row.caption + " " + row.mime + " " +
        row.preview).toLowerCase();
      if (q && hay.indexOf(q) < 0) return;
      rows.push(row);
    });
  });
  return { total: total, items: rows, query: q,
    filter: f };
}
function documentsPanelHeader(panel) {
  var scope = "Only documents in the retained window " +
    "in this browser are listed. Download fetches the " +
    "bytes with your owner header; a document past its " +
    "server expiry answers expired in words instead " +
    "of downloading.";
  if (!panel.total) {
    return "Documents — none in this window. " + scope;
  }
  var head = "Documents — " + panel.total +
    (panel.total === 1 ? " document. " : " documents. ");
  if ((panel.query || panel.filter !== "all") &&
      !panel.items.length) {
    head += "No document matches that search " +
      "or filter. ";
  } else if (panel.query || panel.filter !== "all") {
    head += "Showing " + panel.items.length +
      " matching. ";
  }
  return head + scope;
}
function documentItemLabel(row) {
  var parts = ["document · from " + row.sender +
    (row.deviceName
      ? " (sent on " + row.deviceName + ")" : "")];
  if (row.caption) parts.push(row.caption);
  if (row.name) parts.push("[" + row.name + "]");
  if (row.mime) parts.push(row.mime);
  if (row.preview) parts.push(row.preview);
  parts.push(row.ts
    ? "sent " +
      new Date(row.ts * 1000).toLocaleString()
    : "send time not recorded");
  return parts.join(" · ");
}
function documentDownloadName(row) {
  var raw = String((row && row.name) || "file");
  var out = "";
  for (var i = 0; i < raw.length && out.length < 200;
      i += 1) {
    var ch = raw.charAt(i);
    var code = raw.charCodeAt(i);
    out += (ch === "/" || code === 92 || code < 32 ||
      code === 127) ? "-" : ch;
  }
  var dotsOnly = out.length > 0;
  for (var j = 0; j < out.length; j += 1) {
    if (out.charAt(j) !== ".") dotsOnly = false;
  }
  return (!out || dotsOnly) ? "file" : out;
}
function documentDownloadStateLabel(state) {
  if (state === "loading") return "Fetching document…";
  if (state === "ready") return "Download started";
  if (state === "unavailable") {
    return "Document unavailable";
  }
  return "Not downloaded yet";
}
/* documents-panel:end */
/* images-panel:start — pure images panel logic,
 * identical in both UIs, node-tested by extraction. The
 * panel lists retained-window image attachments in
 * one place with in-panel Open and Download; the
 * gallery mixes every media kind, and Download lives
 * only inside the lightbox after tapping a thumbnail.
 * Descriptors only (opaque id via exportAttachment):
 * bytes are fetched with the owner header when Open or
 * Download is pressed, never from a credential in a URL, the
 * saved name is sanitized, and media past its server
 * TTL answers expired in words. Queued, undelivered,
 * deleted and forged entries never list; words at/under
 * the clear floor never list. */
function imagesPanelFilter(raw) {
  return ["you", "devon"].indexOf(raw) >= 0 ? raw : "all";
}
function buildImagesPanel(rawEntries, floor, query,
    filter, presenceRaw) {
  var entries = Array.isArray(rawEntries) ? rawEntries : [];
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query || "").trim().toLowerCase();
  var f = imagesPanelFilter(filter);
  var rows = [], total = 0, seen = Object.create(null);
  entries.forEach(function (entry, idx) {
    if (!entry || typeof entry !== "object" ||
        entry.undelivered === true ||
        entry.queued === true ||
        entry.deleted === true) return;
    var role = entry.role === "user" ? "you" : entry.role;
    if (role !== "you" && role !== "devon") return;
    var seq = (typeof entry.seq === "number" && entry.seq > 0 && isFinite(entry.seq) && entry.seq <= 9007199254740991)
      ? Math.floor(entry.seq) : 0;
    if (seq && fl && seq <= fl) return;
    var list = entryAttachmentList(entry);
    var preview = String(entry.text || "")
      .replace(/\s+/g, " ").trim();
    if (preview.length > 140) {
      preview = preview.slice(0, 139) + "…";
    }
    list.forEach(function (d) {
      if (d.kind !== "image" || seen[d.id]) return;
      seen[d.id] = true;
      total += 1;
      if ((f === "you" || f === "devon") && role !== f) {
        return;
      }
      var deviceName = (role === "you" &&
          typeof deviceLabelFor === "function")
        ? deviceLabelFor(entry.sent_device,
            presenceRaw) : "";
      var row = { index: idx, mediaId: d.id,
        sender: role === "devon" ? "Devon" : "you",
        deviceName: deviceName,
        role: role, name: d.name, caption: d.caption,
        mime: d.mime, preview: preview,
        ts: (typeof entry.ts === "number" &&
          isFinite(entry.ts) && entry.ts > 0)
          ? entry.ts : 0 };
      var hay = (row.sender + " " +
        (row.deviceName || "") + " image " +
        row.name +
        " " + row.caption + " " + row.mime + " " +
        row.preview).toLowerCase();
      if (q && hay.indexOf(q) < 0) return;
      rows.push(row);
    });
  });
  return { total: total, items: rows, query: q,
    filter: f };
}
function imagesPanelHeader(panel) {
  var scope = "Only images in the retained window " +
    "in this browser are listed. Download fetches the " +
    "bytes with your owner header; a image past its " +
    "server expiry answers expired in words instead " +
    "of downloading.";
  if (!panel.total) {
    return "Images — none in this window. " + scope;
  }
  var head = "Images — " + panel.total +
    (panel.total === 1 ? " image. " : " images. ");
  if ((panel.query || panel.filter !== "all") &&
      !panel.items.length) {
    head += "No image matches that search " +
      "or filter. ";
  } else if (panel.query || panel.filter !== "all") {
    head += "Showing " + panel.items.length +
      " matching. ";
  }
  return head + scope;
}
function imageItemLabel(row) {
  var parts = ["image · from " + row.sender +
    (row.deviceName
      ? " (sent on " + row.deviceName + ")" : "")];
  if (row.caption) parts.push(row.caption);
  if (row.name) parts.push("[" + row.name + "]");
  if (row.mime) parts.push(row.mime);
  if (row.preview) parts.push(row.preview);
  parts.push(row.ts
    ? "sent " +
      new Date(row.ts * 1000).toLocaleString()
    : "send time not recorded");
  return parts.join(" · ");
}
function imageDownloadName(row) {
  var raw = String((row && row.name) || "file");
  var out = "";
  for (var i = 0; i < raw.length && out.length < 200;
      i += 1) {
    var ch = raw.charAt(i);
    var code = raw.charCodeAt(i);
    out += (ch === "/" || code === 92 || code < 32 ||
      code === 127) ? "-" : ch;
  }
  var dotsOnly = out.length > 0;
  for (var j = 0; j < out.length; j += 1) {
    if (out.charAt(j) !== ".") dotsOnly = false;
  }
  return (!out || dotsOnly) ? "file" : out;
}
function imageDownloadStateLabel(state) {
  if (state === "loading") return "Fetching image…";
  if (state === "ready") return "Download started";
  if (state === "unavailable") {
    return "Image unavailable";
  }
  return "Not downloaded yet";
}
/* images-panel:end */
/* video-panel:start — pure video panel logic,
 * identical in both UIs, node-tested by extraction. The
 * panel lists retained-window video attachments in
 * one place with in-panel Play and Download; the
 * gallery mixes every media kind and its video rows
 * only jump. Descriptors only (opaque id via
 * exportAttachment): bytes are fetched with the owner
 * header when Play or Download is pressed, never from
 * a credential in a URL, the saved name is sanitized,
 * and media past its server TTL answers expired in
 * words. Queued, undelivered, deleted and forged
 * entries never list; words at/under the clear floor
 * never list. */
function videoPanelFilter(raw) {
  return ["you", "devon"].indexOf(raw) >= 0 ? raw : "all";
}
function buildVideoPanel(rawEntries, floor, query,
    filter, presenceRaw) {
  var entries = Array.isArray(rawEntries) ? rawEntries : [];
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query || "").trim().toLowerCase();
  var f = videoPanelFilter(filter);
  var rows = [], total = 0, seen = Object.create(null);
  entries.forEach(function (entry, idx) {
    if (!entry || typeof entry !== "object" ||
        entry.undelivered === true ||
        entry.queued === true ||
        entry.deleted === true) return;
    var role = entry.role === "user" ? "you" : entry.role;
    if (role !== "you" && role !== "devon") return;
    var seq = (typeof entry.seq === "number" && entry.seq > 0 && isFinite(entry.seq) && entry.seq <= 9007199254740991)
      ? Math.floor(entry.seq) : 0;
    if (seq && fl && seq <= fl) return;
    var list = entryAttachmentList(entry);
    var preview = String(entry.text || "")
      .replace(/\s+/g, " ").trim();
    if (preview.length > 140) {
      preview = preview.slice(0, 139) + "…";
    }
    list.forEach(function (d) {
      if (d.kind !== "video" || seen[d.id]) return;
      seen[d.id] = true;
      total += 1;
      if ((f === "you" || f === "devon") && role !== f) {
        return;
      }
      var deviceName = (role === "you" &&
          typeof deviceLabelFor === "function")
        ? deviceLabelFor(entry.sent_device,
            presenceRaw) : "";
      var row = { index: idx, mediaId: d.id,
        sender: role === "devon" ? "Devon" : "you",
        deviceName: deviceName,
        role: role, name: d.name, caption: d.caption,
        mime: d.mime, preview: preview,
        ts: (typeof entry.ts === "number" &&
          isFinite(entry.ts) && entry.ts > 0)
          ? entry.ts : 0 };
      var hay = (row.sender + " " +
        (row.deviceName || "") + " video " +
        row.name +
        " " + row.caption + " " + row.mime + " " +
        row.preview).toLowerCase();
      if (q && hay.indexOf(q) < 0) return;
      rows.push(row);
    });
  });
  return { total: total, items: rows, query: q,
    filter: f };
}
function videoPanelHeader(panel) {
  var scope = "Only videos in the retained window " +
    "in this browser are listed. Play and Download " +
    "fetch the bytes with your owner header; a video " +
    "past its server expiry answers expired in words " +
    "instead of playing or downloading.";
  if (!panel.total) {
    return "Video — none in this window. " + scope;
  }
  var head = "Video — " + panel.total +
    (panel.total === 1 ? " video. " : " videos. ");
  if ((panel.query || panel.filter !== "all") &&
      !panel.items.length) {
    head += "No video matches that search " +
      "or filter. ";
  } else if (panel.query || panel.filter !== "all") {
    head += "Showing " + panel.items.length +
      " matching. ";
  }
  return head + scope;
}
function videoItemLabel(row) {
  var parts = ["video · from " + row.sender +
    (row.deviceName
      ? " (sent on " + row.deviceName + ")" : "")];
  if (row.caption) parts.push(row.caption);
  if (row.name) parts.push("[" + row.name + "]");
  if (row.mime) parts.push(row.mime);
  if (row.preview) parts.push(row.preview);
  parts.push(row.ts
    ? "sent " +
      new Date(row.ts * 1000).toLocaleString()
    : "send time not recorded");
  return parts.join(" · ");
}
function videoDownloadName(row) {
  var raw = String((row && row.name) || "file");
  var out = "";
  for (var i = 0; i < raw.length && out.length < 200;
      i += 1) {
    var ch = raw.charAt(i);
    var code = raw.charCodeAt(i);
    out += (ch === "/" || code === 92 || code < 32 ||
      code === 127) ? "-" : ch;
  }
  var dotsOnly = out.length > 0;
  for (var j = 0; j < out.length; j += 1) {
    if (out.charAt(j) !== ".") dotsOnly = false;
  }
  return (!out || dotsOnly) ? "file" : out;
}
function videoPlayStateLabel(state) {
  if (state === "loading") return "Loading video…";
  if (state === "playing") return "Playing";
  if (state === "paused") return "Paused";
  if (state === "ended") return "Finished — play again";
  if (state === "unavailable") {
    return "Video unavailable";
  }
  return "Not played yet";
}
function videoDownloadStateLabel(state) {
  if (state === "loading") return "Fetching video…";
  if (state === "ready") return "Download started";
  if (state === "unavailable") {
    return "Video unavailable";
  }
  return "Not downloaded yet";
}
/* video-panel:end */
/* attachments-overview:start — pure attachments
 * overview logic, identical in both UIs, node-tested
 * by extraction. One place counts every delivered
 * attachment kind in the retained window (images,
 * audio incl. voice, video, documents), who sent
 * them, how many messages carry them, and the latest
 * of each kind, with cross-kind search and Jump to
 * message. Playback and download stay in the Voice,
 * Documents, Images and Video panels; this overview
 * never duplicates them. Queued and undelivered
 * attachments are counted separately in words and
 * never merged into the delivered total (the gallery
 * and stats count them in, the kind panels leave
 * them out — here the split is named). Descriptors
 * only via exportAttachment; bytes are never fetched
 * here, and media past its server TTL answers expired
 * in the kind panels. Deleted, forged and at/under
 * clear-floor entries count nowhere. */
function attachmentsKindFilter(raw) {
  return ["image", "audio", "voice", "video",
    "document"].indexOf(raw) >= 0 ? raw : "all";
}
function attachmentsSenderFilter(raw) {
  return ["you", "devon"].indexOf(raw) >= 0
    ? raw : "all";
}
function buildAttachmentsOverview(rawEntries, floor,
    query, kind, sender, presenceRaw) {
  var entries = Array.isArray(rawEntries)
    ? rawEntries : [];
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query || "").trim().toLowerCase();
  var kf = attachmentsKindFilter(kind);
  var sf = attachmentsSenderFilter(sender);
  var ov = { total: 0, voice: 0, mine: 0, devon: 0,
    messages: 0, multiMessages: 0, queued: 0,
    undelivered: 0,
    counts: { image: 0, audio: 0, video: 0,
      document: 0 },
    latest: { image: null, audio: null, video: null,
      document: null },
    items: [], query: q, kind: kf, sender: sf };
  var seen = Object.create(null), seenPending = Object.create(null);
  entries.forEach(function (entry, idx) {
    if (!entry || typeof entry !== "object" ||
        entry.deleted === true) return;
    var role = entry.role === "user" ? "you"
      : entry.role;
    if (role !== "you" && role !== "devon") return;
    var seq = (typeof entry.seq === "number" &&
      entry.seq > 0 && isFinite(entry.seq) && entry.seq <= 9007199254740991) ? Math.floor(entry.seq) : 0;
    if (seq && fl && seq <= fl) return;
    var list = entryAttachmentList(entry);
    if (!list.length) return;
    if (entry.queued === true ||
        entry.undelivered === true) {
      list.forEach(function (d) {
        if (seen[d.id] || seenPending[d.id]) return;
        seenPending[d.id] = true;
        if (entry.queued === true) ov.queued += 1;
        else ov.undelivered += 1;
      });
      return;
    }
    var preview = String(entry.text || "")
      .replace(/\s+/g, " ").trim();
    if (preview.length > 140) {
      preview = preview.slice(0, 139) + "…";
    }
    var carried = 0;
    list.forEach(function (d) {
      if (seen[d.id]) return;
      seen[d.id] = true;
      carried += 1;
      ov.total += 1;
      ov.counts[d.kind] += 1;
      if (d.voice === true) ov.voice += 1;
      if (role === "you") ov.mine += 1;
      else ov.devon += 1;
      var deviceName = (role === "you" &&
          typeof deviceLabelFor === "function")
        ? deviceLabelFor(entry.sent_device,
            presenceRaw) : "";
      var row = { index: idx, mediaId: d.id,
        kind: d.kind,
        sender: role === "devon" ? "Devon" : "you",
        deviceName: deviceName,
        role: role, name: d.name,
        caption: d.caption, mime: d.mime,
        preview: preview,
        ts: (typeof entry.ts === "number" &&
          isFinite(entry.ts) && entry.ts > 0)
          ? entry.ts : 0 };
      if (d.voice === true) row.voice = true;
      ov.latest[d.kind] = row;
      if (kf === "voice" && d.voice !== true) return;
      if (kf !== "all" && kf !== "voice" &&
          d.kind !== kf) return;
      if (sf !== "all" && role !== sf) return;
      var hay = (row.sender + " " +
        (row.deviceName || "") + " " +
        (row.voice ? "voice " : "") + row.kind +
        " " + row.name + " " + row.caption + " " +
        row.mime + " " + row.preview).toLowerCase();
      if (q && hay.indexOf(q) < 0) return;
      ov.items.push(row);
    });
    if (carried) {
      ov.messages += 1;
      if (carried > 1) ov.multiMessages += 1;
    }
  });
  return ov;
}
function attachmentsOverviewLines(ov) {
  var o = ov || {};
  var c = o.counts || {};
  var scope = "Only delivered attachments in the " +
    "retained window in this browser are counted. " +
    "Play and Download live in the Voice, Documents, " +
    "Images and Video panels; bytes past their " +
    "server expiry answer expired in words there.";
  if (!o.total && !o.queued && !o.undelivered) {
    return ["Attachments — none in this window. " +
      scope];
  }
  var lines = ["Attachments — " + (o.total || 0) +
    " delivered (images " + (c.image || 0) +
    ", audio " + (c.audio || 0) + " incl. " +
    (o.voice || 0) + " voice, video " +
    (c.video || 0) + ", documents " +
    (c.document || 0) + "). " + scope];
  lines.push("From you: " + (o.mine || 0) +
    " · From Devon: " + (o.devon || 0) +
    " · In " + (o.messages || 0) + " message(s)" +
    (o.multiMessages
      ? ", " + o.multiMessages +
        " carrying more than one"
      : "") + ".");
  if (o.queued || o.undelivered) {
    lines.push("Not delivered yet, not in the " +
      "total above: " + (o.queued || 0) +
      " queued, " + (o.undelivered || 0) +
      " undelivered.");
  }
  if ((o.query || o.kind !== "all" ||
       o.sender !== "all") && o.total) {
    lines.push(o.items && o.items.length
      ? "Showing " + o.items.length + " matching."
      : "No attachment matches that search " +
        "or filter.");
  }
  return lines;
}
function attachmentOverviewLabel(row) {
  var kind = row.voice === true ? "voice"
    : row.kind;
  var parts = [kind + " · from " + row.sender +
    (row.deviceName
      ? " (sent on " + row.deviceName + ")" : "")];
  if (row.caption) parts.push(row.caption);
  if (row.name) parts.push("[" + row.name + "]");
  if (row.mime) parts.push(row.mime);
  if (row.preview) parts.push(row.preview);
  parts.push(row.ts
    ? "sent " +
      new Date(row.ts * 1000).toLocaleString()
    : "send time not recorded");
  return parts.join(" · ");
}
/* attachments-overview:end */
/* activity-overview:start — pure activity overview
 * logic, identical in both UIs, node-tested by
 * extraction. Recent activity over the retained
 * window in this browser, bucketed by calendar day
 * in the chat timezone the server reports, else
 * this browser's (the panel says which): today,
 * yesterday, earlier, future-dated and no recorded
 * time, each with you/Devon counts and attachment
 * kinds (voice named). Stats only named days active
 * and the busiest day; nothing split today from
 * yesterday by sender or kind, and nothing jumped
 * to the latest message of a day or sender.
 * Queued and undelivered messages are counted
 * separately in words and never merged into a day
 * total (their stamps are queue/attempt times, not
 * send times). Deleted entries count as deleted
 * only: their words and media never list or count.
 * Forged roles and at/under clear-floor entries
 * count nowhere; descriptors only via
 * exportAttachment, duplicate media ids count once;
 * entries with no recorded time are named, never
 * assigned a day. */
function activityDayFilter(raw) {
  return ["today", "yesterday", "earlier", "future",
    "notime"].indexOf(raw) >= 0 ? raw : "all";
}
function activitySenderFilter(raw) {
  return ["you", "devon"].indexOf(raw) >= 0
    ? raw : "all";
}
function activityBucket() {
  return { total: 0, you: 0, devon: 0, deleted: 0,
    edited: 0, replies: 0, attachments: 0, voice: 0,
    media: { image: 0, audio: 0, video: 0,
      document: 0 } };
}
function buildActivityOverview(rawEntries, floor, tz,
    nowTs, query, day, sender, presenceRaw) {
  var entries = Array.isArray(rawEntries)
    ? rawEntries : [];
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query || "").trim().toLowerCase();
  var df = activityDayFilter(day);
  var sf = activitySenderFilter(sender);
  var nowParts = stampParts(nowTs, tz);
  var todayDay = nowParts ? nowParts.day : "";
  var yesterdayDay = "";
  if (todayDay) {
    var t = new Date(todayDay + "T00:00:00Z");
    if (!isNaN(t.getTime())) {
      yesterdayDay = new Date(t.getTime() - 86400000)
        .toISOString().slice(0, 10);
    }
  }
  var ov = { total: 0, queued: 0, undelivered: 0,
    todayDay: todayDay, yesterdayDay: yesterdayDay,
    zone: stampZone(tz),
    serverZone: !!cleanTimezone(tz),
    buckets: { today: activityBucket(),
      yesterday: activityBucket(),
      earlier: activityBucket(),
      future: activityBucket(),
      notime: activityBucket() },
    latest: { today: null, yesterday: null,
      you: null, devon: null, overall: null },
    items: [], query: q, day: df, sender: sf };
  var seenMedia = Object.create(null);
  entries.forEach(function (entry, idx) {
    if (!entry || typeof entry !== "object") return;
    var role = entry.role === "user" ? "you"
      : entry.role;
    if (role !== "you" && role !== "devon") return;
    var seq = (typeof entry.seq === "number" &&
      entry.seq > 0 && isFinite(entry.seq) && entry.seq <= 9007199254740991) ? Math.floor(entry.seq) : 0;
    if (seq && fl && seq <= fl) return;
    var deleted = entry.deleted === true;
    if (!deleted && entry.queued === true) {
      ov.queued += 1;
      return;
    }
    if (!deleted && entry.undelivered === true) {
      ov.undelivered += 1;
      return;
    }
    var parts = stampParts(entry.ts, tz);
    var bucketName = "notime";
    if (parts && todayDay) {
      bucketName = parts.day === todayDay ? "today"
        : parts.day === yesterdayDay ? "yesterday"
        : parts.day > todayDay ? "future" : "earlier";
    } else if (parts) {
      bucketName = "earlier";
    }
    var bucket = ov.buckets[bucketName];
    ov.total += 1;
    bucket.total += 1;
    bucket[role] += 1;
    if (deleted) {
      bucket.deleted += 1;
      return;
    }
    if (entry.edited === true) bucket.edited += 1;
    var quote = entry.quote;
    if (quote && typeof quote === "object" &&
        typeof quote.id === "string" && quote.id &&
        quote.id !== entry.id) {
      bucket.replies += 1;
    }
    var list = entryAttachmentList(entry);
    var kinds = [];
    list.forEach(function (d) {
      if (seenMedia[d.id]) return;
      seenMedia[d.id] = true;
      bucket.attachments += 1;
      bucket.media[d.kind] += 1;
      if (d.voice === true) bucket.voice += 1;
      kinds.push(d.voice === true ? "voice" : d.kind);
    });
    var preview = String(entry.text || "")
      .replace(/\s+/g, " ").trim();
    if (preview.length > 140) {
      preview = preview.slice(0, 139) + "…";
    }
    var deviceName = (role === "you" &&
        typeof deviceLabelFor === "function")
      ? deviceLabelFor(entry.sent_device,
          presenceRaw) : "";
    var row = { index: idx,
      id: (typeof entry.id === "string" &&
        entry.id.length <= 128) ? entry.id : "",
      role: role,
      sender: role === "devon" ? "Devon" : "you",
      bucket: bucketName,
      day: parts ? parts.day : "",
      time: parts ? parts.time : "",
      ts: parts ? entry.ts : 0,
      preview: preview, kinds: kinds,
      deviceName: deviceName,
      edited: entry.edited === true };
    ov.latest.overall = row;
    ov.latest[role] = row;
    if (bucketName === "today" ||
        bucketName === "yesterday") {
      ov.latest[bucketName] = row;
    }
    if (df !== "all" && bucketName !== df) return;
    if (sf !== "all" && role !== sf) return;
    var hay = (row.sender + " " + deviceName + " " +
      bucketName + " " +
      row.day + " " + kinds.join(" ") + " " +
      preview).toLowerCase();
    if (q && hay.indexOf(q) < 0) return;
    ov.items.push(row);
  });
  return ov;
}
function activityBucketLine(label, b) {
  var x = b || activityBucket();
  var m = x.media || {};
  return label + ": " + x.total + " message(s) (you " +
    x.you + ", Devon " + x.devon + ") · attachments " +
    x.attachments + " (images " + (m.image || 0) +
    ", audio " + (m.audio || 0) + " incl. " + x.voice +
    " voice, video " + (m.video || 0) + ", documents " +
    (m.document || 0) + ") · replies " + x.replies +
    " · edited " + x.edited + " · deleted " +
    x.deleted + ".";
}
function activityOverviewLines(ov) {
  var o = ov || {};
  var b = o.buckets || {};
  var scope = "Only messages in the retained window " +
    "in this browser are counted (synced entries " +
    "included); older, cleared or aged-out messages " +
    "are not counted, and this is not Devon's memory. " +
    "Days use " + (o.serverZone
      ? "the chat timezone (" + o.zone + ")"
      : "this browser's timezone (" + o.zone + ")") +
    ".";
  if (!o.total && !o.queued && !o.undelivered) {
    return ["Activity — nothing in this window yet. " +
      scope];
  }
  var lines = ["Activity — " + (o.total || 0) +
    " delivered message(s) in this window. " + scope];
  lines.push(activityBucketLine(
    "Today" + (o.todayDay ? " (" + o.todayDay + ")"
      : ""), b.today));
  lines.push(activityBucketLine(
    "Yesterday" + (o.yesterdayDay
      ? " (" + o.yesterdayDay + ")" : ""),
    b.yesterday));
  if (b.earlier && b.earlier.total) {
    lines.push(activityBucketLine("Earlier",
      b.earlier));
  }
  if (b.future && b.future.total) {
    lines.push(activityBucketLine(
      "Future-dated (clock or timezone skew)",
      b.future));
  }
  if (b.notime && b.notime.total) {
    lines.push(activityBucketLine(
      "No recorded time (counted in totals, " +
      "assigned no day)", b.notime));
  }
  if (o.queued || o.undelivered) {
    lines.push("Not delivered yet, not in any day " +
      "total above: " + (o.queued || 0) + " queued, " +
      (o.undelivered || 0) + " undelivered.");
  }
  if ((o.query || o.day !== "all" ||
       o.sender !== "all") && o.total) {
    lines.push(o.items && o.items.length
      ? "Showing " + o.items.length + " matching."
      : "No message matches that search or filter.");
  }
  return lines;
}
function activityRowLabel(row) {
  var sentName = (row.role === "you" &&
      typeof row.deviceName === "string" &&
      row.deviceName.length <= 24)
    ? row.deviceName : "";
  var parts = [row.bucket + " · from " + row.sender +
    (sentName ? " (sent on " + sentName + ")" : "")];
  if (row.kinds && row.kinds.length) {
    parts.push(row.kinds.join(", "));
  }
  if (row.preview) parts.push(row.preview);
  if (row.edited) parts.push("(edited)");
  parts.push(row.day
    ? row.day + " " + row.time
    : "time not recorded");
  return parts.join(" · ");
}
/* activity-overview:end */
/* pending-overview:start — pure pending overview
 * logic, identical in both UIs, node-tested by
 * extraction. One view over everything still
 * pending: scheduled messages and reminders held
 * by Devon (synced to every device), queued sends
 * whose preview syncs (payload in the browser that
 * queued it), and undelivered sends that live in
 * this browser only. Before this,
 * each kind lived in its own panel with its own
 * count, so nothing answered "what is still
 * pending, what is due next, and what never left
 * this browser" in one place. Rows are rebuilt
 * only through the existing cleaners
 * (scheduledCleanList, visibleReminders,
 * buildOutboxPanel, buildUndeliveredPanel), so
 * forged items, payload bytes and smuggled fields
 * never list; deleted or aged-out reminders stay
 * wordless; reminders hidden by a this-browser
 * clear floor stay hidden here too. Timed rows
 * sort by due time, then queued in send order,
 * then undelivered by attempt time. No server
 * change; actions stay in the kind panels. */
function pendingKindFilter(raw) {
  return ["scheduled", "reminder", "queued",
    "undelivered"].indexOf(raw) >= 0 ? raw : "all";
}
function pendingPreview(text) {
  var words = String(text || "")
    .replace(/\s+/g, " ").trim();
  if (words.length > 140) {
    words = words.slice(0, 139) + "…";
  }
  return words;
}
function buildPendingOverview(scheduled, reminders,
    floor, outboxItems, entries, nowMs, query, kind,
    busy, syncedOutboxRaw, syncedUndeliveredRaw,
    presenceRaw) {
  var now = (typeof nowMs === "number" &&
    isFinite(nowMs)) ? nowMs : Date.now();
  var q = String(query || "").trim().toLowerCase()
    .slice(0, 200);
  var kf = pendingKindFilter(kind);
  var list = Array.isArray(entries) ? entries : [];
  var retained = Object.create(null);
  list.forEach(function (entry) {
    if (!entry || typeof entry.id !== "string" ||
        !/^[A-Za-z0-9_-]{1,128}$/.test(entry.id)) return;
    if (entry.queued === true ||
        entry.undelivered === true ||
        entry.deleted === true) return;
    var seq = (typeof entry.seq === "number" &&
      entry.seq > 0 && isFinite(entry.seq) && entry.seq <= 9007199254740991) ? Math.floor(entry.seq) : 0;
    if (seq && floor > 0 && isFinite(floor) && floor <= 9007199254740991 && seq <= floor) return;
    retained[entry.id] = true;
  });
  var rows = [];
  scheduledCleanList(scheduled).forEach(function (item) {
    rows.push({ kind: "scheduled", id: item.id,
      due: item.send_at, scope: "synced",
      preview: pendingPreview(item.text),
      quote: !!item.quote_text,
      deviceName: (typeof deviceLabelFor ===
          "function")
        ? deviceLabelFor(item.device, presenceRaw) : "",
      when: scheduledWhenText(item.send_at * 1000, now) });
  });
  visibleReminders(reminders, floor)
    .forEach(function (item) {
      var preview;
      if (item.deleted) {
        preview = "message was deleted";
      } else if (item.unavailable) {
        preview = "message is no longer in the " +
          "synced transcript";
      } else {
        preview = pendingPreview(item.text);
        if (item.attachment_kind ||
            item.attachment_name) {
          var media = "[" + (item.attachment_kind
            ? item.attachment_kind +
              (item.attachment_name
                ? ": " + item.attachment_name : "")
            : item.attachment_name) + "]";
          preview = preview ? preview + " " + media
            : media;
        }
        if (!preview) preview = "(no text)";
        if (item.role === "devon") {
          preview = "Devon: " + preview;
        } else {
          preview = "you: " + preview;
        }
        if (item.edited) preview += " (edited)";
      }
      rows.push({ kind: "reminder",
        id: item.reminder_id, entryId: item.id,
        due: item.remind_at, scope: "synced",
        deviceName: (typeof deviceLabelFor ===
            "function")
          ? deviceLabelFor(item.device, presenceRaw)
          : "",
        preview: pendingPreview(preview),
        retained: !!retained[item.id],
        gone: item.deleted === true ||
          item.unavailable === true,
        when: reminderWhenText(
          item.remind_at * 1000, now) });
    });
  buildOutboxPanel(outboxItems, "", busy,
      syncedOutboxRaw, presenceRaw).items
    .forEach(function (row) {
      rows.push({ kind: "queued",
        id: row.client_id, due: 0,
        scope: row.synced ? "synced" : "browser",
        preview: row.preview,
        position: row.position, head: row.head,
        attempts: row.attempts, reply: row.reply,
        sending: row.sending, mine: row.mine,
        attachments: row.attachments,
        when: row.mine === false
          ? "queued on " +
            (row.deviceName || "another device")
          : row.sending ? "sending now"
          : row.head ? "next to send when Devon " +
              "is reachable"
          : "waiting behind earlier queued messages" });
    });
  buildUndeliveredPanel(list, "",
      syncedUndeliveredRaw, presenceRaw).items
    .forEach(function (row) {
      rows.push({ kind: "undelivered",
        id: row.client_id || "",
        index: row.index, due: 0,
        scope: row.synced ? "synced" : "browser",
        mine: row.mine,
        preview: row.preview, ts: row.ts,
        reply: row.reply,
        attachments: row.attachments,
        resendable: row.resendable,
        when: row.ts ? "attempted " +
            new Date(row.ts * 1000).toLocaleString()
          : "attempt time not recorded" });
    });
  var counts = { scheduled: 0, reminder: 0,
    queued: 0, undelivered: 0 };
  var overdue = 0, next = null;
  rows.forEach(function (row) {
    counts[row.kind] += 1;
    if (row.due) {
      if (row.due * 1000 <= now) overdue += 1;
      if (!next || row.due < next.due) next = row;
    }
  });
  var order = { scheduled: 0, reminder: 0,
    queued: 1, undelivered: 2 };
  var items = rows.filter(function (row) {
    if (kf !== "all" && row.kind !== kf) return false;
    if (!q) return true;
    var hay = (row.kind + " " + row.scope + " " +
      row.when + " " + row.preview + " " +
      (row.deviceName || "")).toLowerCase();
    return hay.indexOf(q) >= 0;
  });
  items.sort(function (a, b) {
    if (order[a.kind] !== order[b.kind]) {
      return order[a.kind] - order[b.kind];
    }
    if (a.due && b.due) return a.due - b.due;
    if (a.kind === "queued") {
      return a.position - b.position;
    }
    if (a.kind === "undelivered") {
      return (a.ts || Infinity) - (b.ts || Infinity);
    }
    return 0;
  });
  var syncedCount = rows.filter(function (row) {
    return row.scope === "synced";
  }).length;
  return { total: rows.length, counts: counts,
    synced: syncedCount,
    browser: rows.length - syncedCount,
    overdue: overdue, next: next, items: items,
    query: q, kind: kf, now: now };
}
function pendingOverviewLines(ov) {
  var o = ov || {};
  var c = o.counts || {};
  var scope = "Scheduled messages and reminders " +
    "are held by Devon and synced to every device; " +
    "a queued send's preview syncs too, but its " +
    "payload stays in the browser that queued it " +
    "and it has not reached Devon yet; undelivered " +
    "sends sync their words so another device can " +
    "resend or dismiss them. " +
    "Cancel, reschedule, snooze, retry, resend and " +
    "dismiss stay in each kind's own panel.";
  if (!o.total) {
    return ["Pending — nothing pending. " + scope];
  }
  var lines = ["Pending — " + o.total + " item(s): " +
    (c.scheduled || 0) + " scheduled, " +
    (c.reminder || 0) + " reminder(s), " +
    (c.queued || 0) + " queued, " +
    (c.undelivered || 0) + " undelivered. " +
    (o.synced || 0) + " held by Devon (synced), " +
    (o.browser || 0) + " in this browser only. " +
    scope];
  if (o.overdue) {
    lines.push(o.overdue + " timed item(s) are due " +
      "or overdue — Devon fires or surfaces them " +
      "as soon as it is running.");
  }
  if (o.next) {
    lines.push("Next due: " +
      (o.next.kind === "scheduled"
        ? "scheduled message" : "reminder") +
      " " + o.next.when + " — " + o.next.preview);
  }
  if ((o.query || o.kind !== "all") && o.total) {
    lines.push(o.items && o.items.length
      ? "Showing " + o.items.length + " matching."
      : "No pending item matches that search " +
        "or filter.");
  }
  return lines;
}
function pendingRowLabel(row) {
  var names = { scheduled: "Scheduled",
    reminder: "Reminder", queued: "Queued",
    undelivered: "Undelivered" };
  var parts = [(names[row.kind] || row.kind) +
    " · " + row.when];
  if (row.kind === "queued") {
    parts.push("#" + row.position + " " + row.preview);
    if (row.attachments && row.attachments.length) {
      parts.push(row.attachments.map(function (a) {
        return "[" + a.kind + ": " + a.name + "]";
      }).join(" "));
    }
    parts.push(row.attempts
      ? row.attempts + (row.attempts === 1
          ? " attempt" : " attempts")
      : "not tried yet");
  } else {
    parts.push(row.preview);
  }
  if (row.deviceName) {
    parts.push("set on " + row.deviceName);
  }
  if (row.quote) parts.push("(replying to a message)");
  if (row.reply) parts.push("(reply)");
  if (row.kind === "reminder" && !row.retained &&
      !row.gone) {
    parts.push("outside this browser's retained " +
      "window");
  }
  if (row.kind === "undelivered" &&
      row.attachments && row.attachments.length) {
    parts.push(row.attachments.map(function (n) {
      return "[" + n + "]";
    }).join(" "));
    if (!row.resendable) {
      parts.push("attachment bytes were not kept");
    }
  }
  parts.push(row.scope === "synced"
    ? "held by Devon (synced)"
    : "this browser only");
  return parts.join(" · ");
}
/* pending-overview:end */
/* marks-overview:start — pure marks overview
 * logic, identical in both UIs, node-tested by
 * extraction. One view over every mark on a
 * message: saved, pinned and reacted, all held
 * by Devon and synced to every device. Before
 * this, each kind lived in its own panel with
 * its own count, so nothing answered "what have
 * I marked, how many distinct messages is that,
 * and which marks point outside this browser's
 * retained window" in one place. Rows rebuild
 * only through the existing cleaners
 * (visibleSaved, visiblePins, buildReactionsPanel,
 * visibleReactions), so forged items and smuggled
 * fields never list; deleted or aged-out saved
 * and pinned messages stay wordless; reactions
 * outside the window are counted, never worded;
 * marks hidden by a this-browser clear floor
 * stay hidden here too. No server change;
 * unsave, unpin and reaction changes stay in
 * each kind's own panel. */
function marksKindFilter(raw) {
  return ["saved", "pinned", "reaction"]
    .indexOf(raw) >= 0 ? raw : "all";
}
function marksPreview(text) {
  var words = String(text || "")
    .replace(/\s+/g, " ").trim();
  if (words.length > 140) {
    words = words.slice(0, 139) + "…";
  }
  return words;
}
function marksSnapshotPreview(item) {
  if (item.deleted) return "message was deleted";
  if (item.unavailable) {
    return "message is no longer in the " +
      "synced transcript";
  }
  var preview = marksPreview(item.text);
  if (item.attachment_kind || item.attachment_name) {
    var media = "[" + (item.attachment_kind
      ? item.attachment_kind + (item.attachment_name
          ? ": " + item.attachment_name : "")
      : item.attachment_name) + "]";
    preview = preview ? preview + " " + media : media;
  }
  if (!preview) preview = "(no text)";
  preview = (item.role === "devon" ? "Devon: "
    : "you: ") + preview;
  if (item.edited) preview += " (edited)";
  return marksPreview(preview);
}
function buildMarksOverview(entries, saved, pins,
    reactions, floor, query, kind, tz, presenceRaw) {
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query || "").trim().toLowerCase()
    .slice(0, 200);
  var kf = marksKindFilter(kind);
  var list = Array.isArray(entries) ? entries : [];
  var retained = Object.create(null);
  list.forEach(function (entry) {
    if (!entry || typeof entry.id !== "string" ||
        !/^[A-Za-z0-9_-]{1,128}$/.test(entry.id)) return;
    var role = entry.role === "user" ? "you" : entry.role;
    if (role !== "you" && role !== "devon") return;
    if (entry.queued === true ||
        entry.undelivered === true ||
        entry.deleted === true) return;
    var seq = (typeof entry.seq === "number" &&
      entry.seq > 0 && isFinite(entry.seq) && entry.seq <= 9007199254740991) ? Math.floor(entry.seq) : 0;
    if (seq && fl && seq <= fl) return;
    retained[entry.id] = true;
  });
  var rows = [];
  var kindsById = Object.create(null);
  function noteKind(id, kindName) {
    if (!kindsById[id]) kindsById[id] = Object.create(null);
    kindsById[id][kindName] = true;
  }
  visibleSaved(saved, fl).forEach(function (item) {
    noteKind(item.id, "saved");
    rows.push({ kind: "saved", entryId: item.id,
      preview: marksSnapshotPreview(item),
      deviceName: (typeof deviceLabelFor ===
          "function")
        ? deviceLabelFor(item.device, presenceRaw)
        : "",
      retained: !!retained[item.id],
      gone: item.deleted === true ||
        item.unavailable === true });
  });
  visiblePins(pins, fl).forEach(function (item) {
    noteKind(item.id, "pinned");
    rows.push({ kind: "pinned", entryId: item.id,
      preview: marksSnapshotPreview(item),
      deviceName: (typeof deviceLabelFor ===
          "function")
        ? deviceLabelFor(item.device, presenceRaw)
        : "",
      retained: !!retained[item.id],
      gone: item.deleted === true ||
        item.unavailable === true });
  });
  var panel = buildReactionsPanel(list, reactions, fl,
    "", tz, presenceRaw);
  panel.groups.forEach(function (group) {
    group.items.forEach(function (item) {
      rows.push({ kind: "reaction",
        entryId: item.entryId, emoji: item.emoji,
        deviceName: item.deviceName || "",
        preview: marksPreview(
          (item.role === "devon" ? "Devon: "
            : "you: ") + item.preview),
        when: item.when, retained: true,
        gone: false });
    });
  });
  var reactionTotal = 0;
  var emojiCounts = Object.create(null);
  visibleReactions(reactions, fl).forEach(function (r) {
    reactionTotal += 1;
    noteKind(r.id, "reaction");
    emojiCounts[r.emoji] =
      (emojiCounts[r.emoji] || 0) + 1;
  });
  var counts = { saved: 0, pinned: 0,
    reaction: reactionTotal };
  var retainedTotal = 0, outside = panel.outside || 0;
  var gone = 0;
  rows.forEach(function (row) {
    if (row.kind !== "reaction") counts[row.kind] += 1;
    if (row.retained) retainedTotal += 1;
    else outside += 1;
    if (row.gone) gone += 1;
  });
  var distinct = 0, multi = 0;
  Object.keys(kindsById).forEach(function (id) {
    distinct += 1;
    if (Object.keys(kindsById[id]).length > 1) {
      multi += 1;
    }
  });
  var order = { saved: 0, pinned: 1, reaction: 2 };
  var items = rows.filter(function (row) {
    if (kf !== "all" && row.kind !== kf) return false;
    if (!q) return true;
    var hay = (row.kind + " " + (row.emoji || "") +
      " " + row.preview + " " +
      (row.deviceName || "") + " " +
      (row.retained ? "retained"
        : "outside retained") + " " +
      (row.gone ? "deleted aged-out" : ""))
      .toLowerCase();
    return hay.indexOf(q) >= 0;
  });
  items.sort(function (a, b) {
    return order[a.kind] - order[b.kind];
  });
  return { total: counts.saved + counts.pinned +
      counts.reaction,
    counts: counts, distinct: distinct, multi: multi,
    retained: retainedTotal, outside: outside,
    gone: gone, emojiCounts: emojiCounts,
    items: items, query: q, kind: kf };
}
function marksOverviewLines(ov) {
  var o = ov || {};
  var c = o.counts || {};
  var scope = "Saved, pinned and reacted marks " +
    "are held by Devon and synced to every device; " +
    "a mark outside this browser's retained window " +
    "still shows on devices that kept that message. " +
    "Unsave, unpin and reaction changes stay in " +
    "each kind's own panel.";
  if (!o.total) {
    return ["Marks — nothing marked yet. Save, Pin " +
      "or react to a message and it will show up " +
      "here. " + scope];
  }
  var lines = ["Marks — " + o.total + " mark(s) on " +
    (o.distinct || 0) + " distinct message(s): " +
    (c.saved || 0) + " saved, " + (c.pinned || 0) +
    " pinned, " + (c.reaction || 0) +
    " reaction(s). " + (o.retained || 0) +
    " in this browser's retained window, " +
    (o.outside || 0) + " outside it. " + scope];
  if (o.multi) {
    lines.push(o.multi + " message(s) carry more " +
      "than one kind of mark.");
  }
  var emojis = [];
  REACTION_EMOJIS.forEach(function (emoji) {
    var n = o.emojiCounts && o.emojiCounts[emoji];
    if (n) emojis.push(emoji + " ×" + n);
  });
  if (emojis.length) {
    lines.push("Reactions by emoji: " +
      emojis.join(", ") + ".");
  }
  if (o.gone) {
    lines.push(o.gone + " saved or pinned " +
      "message(s) were deleted or aged out; they " +
      "show no words and can be removed in their " +
      "own panel.");
  }
  if ((o.query || o.kind !== "all") && o.total) {
    lines.push(o.items && o.items.length
      ? "Showing " + o.items.length + " matching."
      : "No mark matches that search or filter.");
  }
  return lines;
}
function marksRowLabel(row) {
  var names = { saved: "Saved", pinned: "Pinned",
    reaction: "Reaction" };
  var parts = [(names[row.kind] || row.kind) +
    (row.emoji ? " " + row.emoji : "")];
  parts.push(row.preview);
  if (row.deviceName) {
    parts.push((row.kind === "pinned"
      ? "pinned on " : row.kind === "reaction"
      ? "reacted on " : "saved on ") +
      row.deviceName);
  }
  if (row.when) parts.push(row.when);
  parts.push(row.retained
    ? "in this browser's retained window"
    : "outside this browser's retained window");
  return parts.join(" · ");
}
/* marks-overview:end */
/* conversation-overview:start — pure conversation
 * overview logic, identical in both UIs, node-tested
 * by extraction. One view over the shape of the
 * conversation in this browser's retained window:
 * reply threads, quoted replies and edited/deleted
 * messages. Before this, each lived in its own panel
 * with its own count, so nothing answered "how is
 * this conversation threaded, what quotes what, and
 * what was edited or deleted" in one place. Rows
 * rebuild only through the existing builders
 * (buildThreadsPanel, buildQuotedPanel,
 * buildEditedPanel), so forged, queued and
 * undelivered entries never list; words at/under a
 * this-browser clear floor stay hidden here too,
 * including a quoted parent under the floor, whose
 * snapshot words are not shown. Deleted rows stay
 * wordless; edited rows show current words only, and
 * both name their origin device from the presence
 * label.
 * The full thread, quoted and
 * edited views stay in each kind's own panel. */
function conversationKindFilter(raw) {
  return ["thread", "quoted", "edited", "deleted"]
    .indexOf(raw) >= 0 ? raw : "all";
}
function conversationVisible(entry, floor) {
  if (!entry || typeof entry !== "object" ||
      entry.queued === true ||
      entry.undelivered === true) return false;
  var role = entry.role === "user" ? "you" : entry.role;
  if (role !== "you" && role !== "devon") return false;
  var seq = (typeof entry.seq === "number" &&
    entry.seq > 0 && isFinite(entry.seq) && entry.seq <= 9007199254740991) ? Math.floor(entry.seq) : 0;
  if (seq && floor && seq <= floor) return false;
  return true;
}
function conversationEntryId(entry) {
  return (entry && typeof entry.id === "string" &&
    /^[A-Za-z0-9_-]{1,128}$/.test(entry.id))
    ? entry.id : "";
}
function buildConversationOverview(entries, floor,
    query, kind, tz, presenceRaw) {
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query || "").trim().toLowerCase()
    .slice(0, 200);
  var kf = conversationKindFilter(kind);
  var list = Array.isArray(entries) ? entries : [];
  var rows = [];
  var threadMessages = 0, partialThreads = 0;
  buildThreadsPanel(list, fl, "", tz, presenceRaw)
    .threads
    .forEach(function (item) {
      threadMessages += item.count || 0;
      var partial = !!(item.missing || item.cycle);
      if (partial) partialThreads += 1;
      rows.push({ kind: "thread",
        entryId: item.rootId, index: -1,
        count: item.count || 0, partial: partial,
        deviceName: (item.rootRole === "you" &&
            item.rootDeviceName)
          ? item.rootDeviceName
          : (item.latestRole === "you"
            ? (item.latestDeviceName || "") : ""),
        preview: threadItemLabel(item) });
    });
  var quotedInWindow = 0, quotedOutside = 0;
  buildQuotedPanel(list, "", "all", presenceRaw).items
    .forEach(function (row) {
      var entry = list[row.index];
      if (!conversationVisible(entry, fl) ||
          entry.deleted === true) return;
      var shown = row;
      if (row.parentState === "in-window" &&
          !conversationVisible(
            list[row.parentIndex], fl)) {
        shown = { index: row.index,
          sender: row.sender, preview: row.preview,
          attachments: row.attachments,
          quoteId: row.quoteId, quoteSender: "",
          quoteDeviceName: "",
          quotePreview: "a message outside this " +
            "window",
          parentIndex: -1, parentState: "outside",
          ts: row.ts };
      }
      if (shown.parentState === "in-window") {
        quotedInWindow += 1;
      } else {
        quotedOutside += 1;
      }
      var entryRole = entry.role === "user"
        ? "you" : entry.role;
      rows.push({ kind: "quoted",
        entryId: conversationEntryId(entry),
        index: row.index, quoteId: row.quoteId,
        parentIndex: shown.parentIndex,
        parentState: shown.parentState,
        deviceName: (entryRole === "you" &&
            entry.deleted !== true &&
            typeof deviceLabelFor === "function")
          ? deviceLabelFor(entry.sent_device,
              presenceRaw) : "",
        preview: quotedItemLabel(shown) });
    });
  buildEditedPanel(list, "", "all",
      presenceRaw).items
    .forEach(function (row) {
      var entry = list[row.index];
      if (!conversationVisible(entry, fl)) return;
      rows.push({ kind: row.kind,
        entryId: conversationEntryId(entry),
        index: row.index,
        deviceName: row.deviceName || "",
        preview: editedItemLabel(row) });
    });
  var counts = { thread: 0, quoted: 0,
    edited: 0, deleted: 0 };
  rows.forEach(function (row) {
    counts[row.kind] += 1;
  });
  var order = { thread: 0, quoted: 1,
    edited: 2, deleted: 3 };
  var items = rows.filter(function (row) {
    if (kf !== "all" && row.kind !== kf) return false;
    if (!q) return true;
    var hay = (row.kind + " " + row.preview + " " +
      (row.deviceName || "") + " " +
      (row.partial ? "partial " : "") +
      (row.parentState || "")).toLowerCase();
    return hay.indexOf(q) >= 0;
  });
  items.sort(function (a, b) {
    return order[a.kind] - order[b.kind];
  });
  return { total: counts.thread + counts.quoted +
      counts.edited + counts.deleted,
    counts: counts,
    threadMessages: threadMessages,
    partialThreads: partialThreads,
    quotedInWindow: quotedInWindow,
    quotedOutside: quotedOutside,
    items: items, query: q, kind: kf };
}
function conversationOverviewLines(ov) {
  var o = ov || {};
  var c = o.counts || {};
  var scope = "Only this browser's retained window " +
    "is listed (synced entries included); older, " +
    "cleared or aged-out messages are not. Edited " +
    "rows show current words only — earlier wording " +
    "is not kept. Deleted rows keep no words. " +
    "Quoted words are the server-resolved snapshot " +
    "on each reply. The full thread, quoted and " +
    "edited views stay in each kind's own panel.";
  if (!o.total) {
    return ["Conversation — no threads, quoted " +
      "replies or edited/deleted messages in this " +
      "window yet. Reply to, quote or edit a " +
      "message and it will show up here. " + scope];
  }
  var lines = ["Conversation — " + o.total +
    " item(s) in this window: " + (c.thread || 0) +
    " thread(s) covering " +
    (o.threadMessages || 0) + " message(s), " +
    (c.quoted || 0) + " quoted repl" +
    ((c.quoted === 1) ? "y" : "ies") + " (" +
    (o.quotedInWindow || 0) +
    " quoting in this window, " +
    (o.quotedOutside || 0) + " not), " +
    (c.edited || 0) + " edited, " +
    (c.deleted || 0) + " deleted. " + scope];
  if (o.partialThreads) {
    lines.push(o.partialThreads +
      " thread(s) are partial — an earlier message " +
      "is deleted, unresolved or no longer in this " +
      "window, and its words are never invented.");
  }
  if ((o.query || o.kind !== "all") && o.total) {
    lines.push(o.items && o.items.length
      ? "Showing " + o.items.length + " matching."
      : "No conversation item matches that search " +
        "or filter.");
  }
  return lines;
}
function conversationRowLabel(row) {
  var names = { thread: "Thread",
    quoted: "Quoted reply", edited: "Edited",
    deleted: "Deleted" };
  return (names[row.kind] || row.kind) + " · " +
    row.preview;
}
/* conversation-overview:end */
/* content-overview:start — pure content overview
 * logic, identical in both UIs, node-tested by
 * extraction. One view over the content carried
 * by this browser's retained window: links, code
 * snippets and media. Before this, each lived in
 * its own panel with its own count, so nothing
 * answered "what links, code and media are in
 * this conversation" in one place. Rows rebuild
 * only through the existing builders
 * (buildLinksPanel, buildCodePanel,
 * buildMediaGallery) over delivered entries only:
 * queued and undelivered sends never count here
 * (they live in Pending), forged roles and
 * deleted entries list nothing, words at/under a
 * this-browser clear floor stay hidden, only
 * http/https links list, inline code is not a
 * snippet, and media rows are descriptors only.
 * No server change; opening links, copying code
 * and playing/downloading media stay in each
 * kind's own panel. */
function contentKindFilter(raw) {
  return ["link", "code", "media"]
    .indexOf(raw) >= 0 ? raw : "all";
}
function buildContentOverview(entries, floor,
    query, kind, tz, presenceRaw) {
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query || "").trim().toLowerCase()
    .slice(0, 200);
  var kf = contentKindFilter(kind);
  var delivered = (Array.isArray(entries)
    ? entries : []).filter(function (e) {
      return e && typeof e === "object" &&
        e.queued !== true && e.undelivered !== true;
    });
  var rows = [];
  var seenLinks = Object.create(null), distinctLinks = 0;
  buildLinksPanel(delivered, fl, "", tz,
    presenceRaw).items
    .forEach(function (item) {
      if (!seenLinks[item.href]) {
        seenLinks[item.href] = true;
        distinctLinks += 1;
      }
      rows.push({ kind: "link",
        entryId: item.entryId || "",
        deviceName: item.deviceName || "",
        preview: linkItemLabel(item),
        search: item.href + " " + item.label +
          " " + (item.deviceName || "") });
    });
  var codeLines = 0;
  buildCodePanel(delivered, fl, "", tz,
    presenceRaw).items
    .forEach(function (item) {
      codeLines += item.lines || 0;
      rows.push({ kind: "code",
        entryId: item.entryId || "",
        deviceName: item.deviceName || "",
        preview: codeItemLabel(item),
        search: item.lang + " " +
          String(item.code || "").slice(0, 2000) +
          " " + (item.deviceName || "") });
    });
  var gallery = buildMediaGallery(delivered, fl,
    "all", presenceRaw);
  var voice = 0;
  gallery.items.forEach(function (item) {
    if (item.voice === true) voice += 1;
    rows.push({ kind: "media",
      entryId: item.entryId || "",
      mediaKind: item.voice === true
        ? "voice" : item.kind,
      deviceName: item.deviceName || "",
      preview: galleryItemLabel(item),
      search: item.kind + " " +
        (item.caption || "") + " " +
        (item.name || "") + " " +
        (item.deviceName || "") });
  });
  var counts = { link: 0, code: 0, media: 0 };
  var seenEntries = Object.create(null), distinctMessages = 0;
  rows.forEach(function (row) {
    counts[row.kind] += 1;
    if (row.entryId) {
      if (!seenEntries[row.entryId]) {
        seenEntries[row.entryId] = true;
        distinctMessages += 1;
      }
    } else {
      distinctMessages += 1;
    }
  });
  var order = { link: 0, code: 1, media: 2 };
  var items = rows.filter(function (row) {
    if (kf !== "all" && row.kind !== kf) return false;
    if (!q) return true;
    var hay = (row.kind + " " + row.preview + " " +
      (row.deviceName || "") + " " +
      (row.mediaKind || "") + " " + row.search)
      .toLowerCase();
    return hay.indexOf(q) >= 0;
  });
  items.sort(function (a, b) {
    return order[a.kind] - order[b.kind];
  });
  return { total: counts.link + counts.code +
      counts.media,
    counts: counts,
    mediaCounts: gallery.counts,
    voice: voice,
    codeLines: codeLines,
    distinctLinks: distinctLinks,
    distinctMessages: distinctMessages,
    items: items, query: q, kind: kf };
}
function contentOverviewLines(ov) {
  var o = ov || {};
  var c = o.counts || {};
  var m = o.mediaCounts || {};
  var scope = "Only this browser's retained window " +
    "is listed (synced entries included); older, " +
    "cleared or aged-out messages are not. Queued " +
    "and undelivered sends are not counted here — " +
    "they live in Pending. Only http/https links " +
    "list; inline code is not a snippet; media " +
    "bytes past their server expiry answer expired " +
    "in words. Opening links, copying code and " +
    "playing or downloading media stay in each " +
    "kind's own panel.";
  if (!o.total) {
    return ["Content — no links, code snippets or " +
      "media in this window yet. Send or receive a " +
      "link, a fenced code block, a photo, voice " +
      "note, video or file and it will show up " +
      "here. " + scope];
  }
  var lines = ["Content — " + o.total +
    " item(s) across " + (o.distinctMessages || 0) +
    " message(s) in this window: " + (c.link || 0) +
    " link(s) (" + (o.distinctLinks || 0) +
    " distinct), " + (c.code || 0) +
    " code snippet(s) (" + (o.codeLines || 0) +
    " line(s)), " + (c.media || 0) + " media item(s) " +
    "(images " + (m.image || 0) + ", audio " +
    (m.audio || 0) + " including " + (o.voice || 0) +
    " voice, video " + (m.video || 0) +
    ", documents " + (m.document || 0) + "). " +
    scope];
  if ((o.query || o.kind !== "all") && o.total) {
    lines.push(o.items && o.items.length
      ? "Showing " + o.items.length + " matching."
      : "No content item matches that search " +
        "or filter.");
  }
  return lines;
}
function contentRowLabel(row) {
  var names = { link: "Link", code: "Code",
    media: "Media" };
  return (names[row.kind] || row.kind) + " · " +
    row.preview;
}
/* content-overview:end */
/* home-overview:start — pure home overview
 * logic, identical in both UIs, node-tested by
 * extraction. One home panel tying the existing
 * overviews together: pending, marks, activity,
 * attachments, conversation and content. Before
 * this, each overview had its own button and
 * count, so nothing answered "what needs
 * attention, what is marked, what happened today
 * and what is in this conversation" in one place.
 * Cards are built only from the existing overview
 * builders' counts and the validated origin-device
 * name already composed on each overview row — no
 * message words, previews, descriptors, raw device
 * tags or credentials are copied here, and the
 * next pending item is named by kind and time
 * only. Each card appends a bounded named-origins
 * breakdown so Home answers which of your devices
 * its items came from, and Home search matches the
 * device name. Panel counts overlap (one message can be
 * marked, carry an attachment and hold a link),
 * so they are never added into a grand total.
 * Scopes differ per card and are stated on each:
 * pending mixes Devon-held synced items with
 * this-browser-only sends, marks are synced, and
 * activity/attachments/conversation/content cover
 * only this browser's retained window. Opening a
 * card jumps to that overview; every action stays
 * in its own panel. No server change. */
function homeScopeFilter(raw) {
  return ["attention", "synced", "retained",
    "browser"].indexOf(raw) >= 0 ? raw : "all";
}
function homeCount(raw) {
  var n = (typeof raw === "number" &&
    isFinite(raw) && raw > 0) ? Math.floor(raw) : 0;
  return Math.min(n, 1000000);
}
function cleanHomeDeviceName(raw) {
  /* Same label grammar as presence/device naming:
   * bounded, never markup, address, URL, long digit
   * run or single long token. Home re-validates the
   * name already composed on each overview row, so
   * a claimed or junk label names none and the raw
   * random tag never enters a card. */
  if (typeof raw !== "string") return "";
  var label = raw;
  [9, 10, 13].forEach(function (code) {
    label = label.split(
      String.fromCharCode(code)).join(" ");
  });
  label = label.trim();
  while (label.indexOf("  ") !== -1)
    label = label.split("  ").join(" ");
  if (!label || label.length > 24 ||
      label.indexOf("://") !== -1 ||
      (label.length >= 20 &&
       label.indexOf(" ") === -1)) return "";
  var bad = "<>&@" + String.fromCharCode(92);
  for (var i = 0; i < bad.length; i++) {
    if (label.indexOf(bad.charAt(i)) !== -1)
      return "";
  }
  var digits = 0;
  for (var j = 0; j < label.length; j++) {
    var ch = label.charAt(j);
    digits = ch >= "0" && ch <= "9"
      ? digits + 1 : 0;
    if (digits >= 7) return "";
  }
  return label;
}
function homeDeviceBreakdown(part) {
  var items = (part && Array.isArray(part.items))
    ? part.items : [];
  var counts = Object.create(null), order = [],
      counted = 0;
  /* Clean before cap: junk rows must never erase
   * the honest named-device breakdown. */
  items.forEach(function (row) {
    if (counted >= 10000) return;
    var name = cleanHomeDeviceName(
      row && row.deviceName);
    if (!name) return;
    counted += 1;
    if (!counts[name]) order.push(name);
    counts[name] = (counts[name] || 0) + 1;
  });
  order.sort(function (a, b) {
    if (counts[b] !== counts[a])
      return counts[b] - counts[a];
    return a < b ? -1 : a > b ? 1 : 0;
  });
  var shown = order.slice(0, 4).map(function (name) {
    return { name: name, count: counts[name] };
  });
  if (!shown.length) return { devices: [], text: "" };
  var text = " · named origins in this overview: " +
    shown.map(function (d) {
      return d.name + " ×" + d.count;
    }).join(", ") +
    (order.length > shown.length
      ? ", +" + (order.length - shown.length) +
        " more device(s)" : "");
  return { devices: shown, text: text };
}
function buildHomeOverview(parts, query, scope) {
  var p = (parts && typeof parts === "object")
    ? parts : {};
  var q = String(query || "").trim().toLowerCase()
    .slice(0, 200);
  var sf = homeScopeFilter(scope);
  var pending = p.pending || {};
  var pc = pending.counts || {};
  var pScheduled = homeCount(pc.scheduled);
  var pReminder = homeCount(pc.reminder);
  var pQueued = homeCount(pc.queued);
  var pUndelivered = homeCount(pc.undelivered);
  var pTotal = pScheduled + pReminder + pQueued +
    pUndelivered;
  var pOverdue = Math.min(homeCount(pending.overdue),
    pScheduled + pReminder);
  var nextKind = pending.next &&
    ["scheduled", "reminder"].indexOf(
      pending.next.kind) >= 0 ? pending.next.kind : "";
  var nextWhen = nextKind
    ? String(pending.next.when || "").slice(0, 80)
      .split("").filter(function (ch) {
        var code = ch.charCodeAt(0);
        return code >= 32 && code !== 127;
      }).join("").trim()
    : "";
  var marks = p.marks || {};
  var mc = marks.counts || {};
  var mSaved = homeCount(mc.saved);
  var mPinned = homeCount(mc.pinned);
  var mReaction = homeCount(mc.reaction);
  var mTotal = mSaved + mPinned + mReaction;
  var activity = p.activity || {};
  var buckets = activity.buckets || {};
  function bucket(name) {
    var b = buckets[name] || {};
    return { total: homeCount(b.total),
      you: homeCount(b.you),
      devon: homeCount(b.devon) };
  }
  var today = bucket("today");
  var yesterday = bucket("yesterday");
  var aTotal = today.total + yesterday.total +
    bucket("earlier").total + bucket("future").total +
    bucket("notime").total;
  var attach = p.attachments || {};
  var ac = attach.counts || {};
  var aImage = homeCount(ac.image);
  var aAudio = homeCount(ac.audio);
  var aVideo = homeCount(ac.video);
  var aDocument = homeCount(ac.document);
  var attTotal = aImage + aAudio + aVideo + aDocument;
  var attVoice = Math.min(homeCount(attach.voice),
    aAudio);
  var conv = p.conversation || {};
  var cc = conv.counts || {};
  var cThread = homeCount(cc.thread);
  var cQuoted = homeCount(cc.quoted);
  var cEdited = homeCount(cc.edited);
  var cDeleted = homeCount(cc.deleted);
  var convTotal = cThread + cQuoted + cEdited +
    cDeleted;
  var content = p.content || {};
  var xc = content.counts || {};
  var xLink = homeCount(xc.link);
  var xCode = homeCount(xc.code);
  var xMedia = homeCount(xc.media);
  var contentTotal = xLink + xCode + xMedia;
  var attention = pOverdue + pQueued + pUndelivered;
  var cards = [
    { key: "pending", title: "Pending",
      count: pTotal, scopes: ["synced", "browser"],
      scope: "Scheduled messages and reminders are " +
        "held by Devon and synced; queued and " +
        "undelivered sends live in this browser only.",
      detail: pScheduled + " scheduled · " +
        pReminder + " reminder(s) · " + pQueued +
        " queued · " + pUndelivered +
        " undelivered" +
        (pOverdue ? " · " + pOverdue +
          " due or overdue" : "") +
        (nextKind ? " · next " +
          (nextKind === "scheduled"
            ? "scheduled message" : "reminder") +
          (nextWhen ? " " + nextWhen : "") : ""),
      attention: attention > 0 },
    { key: "marks", title: "Marks", count: mTotal,
      scopes: ["synced"],
      scope: "Saved, pinned and reacted marks are " +
        "held by Devon and synced to every device.",
      detail: mSaved + " saved · " + mPinned +
        " pinned · " + mReaction +
        " reaction(s) across " +
        Math.min(homeCount(marks.distinct), mTotal) +
        " distinct message(s) · " +
        Math.min(homeCount(marks.retained), mTotal) +
        " in this window, " +
        Math.min(homeCount(marks.outside), mTotal) +
        " outside it",
      attention: false },
    { key: "activity", title: "Activity",
      count: today.total, scopes: ["retained"],
      scope: "Only this browser's retained window " +
        "is counted; older, cleared or aged-out " +
        "messages are not.",
      detail: today.total + " today (" + today.you +
        " yours, " + today.devon + " Devon's) · " +
        yesterday.total + " yesterday · " + aTotal +
        " retained in all" +
        ((homeCount(activity.queued) ||
          homeCount(activity.undelivered))
          ? " · " + homeCount(activity.queued) +
            " queued and " +
            homeCount(activity.undelivered) +
            " undelivered counted separately"
          : ""),
      attention: false },
    { key: "attachments", title: "Attachments",
      count: attTotal, scopes: ["retained"],
      scope: "Delivered attachments in this " +
        "browser's retained window only; bytes past " +
        "their server expiry answer expired in " +
        "words in the kind panels.",
      detail: aImage + " image(s) · " + aAudio +
        " audio including " + attVoice + " voice · " +
        aVideo + " video(s) · " + aDocument +
        " document(s) across " +
        Math.min(homeCount(attach.messages),
          attTotal) + " message(s)" +
        ((homeCount(attach.queued) ||
          homeCount(attach.undelivered))
          ? " · " + homeCount(attach.queued) +
            " queued and " +
            homeCount(attach.undelivered) +
            " undelivered not in the delivered total"
          : ""),
      attention: false },
    { key: "conversation", title: "Conversation",
      count: convTotal, scopes: ["retained"],
      scope: "Threads, quoted replies and " +
        "edited/deleted messages in this browser's " +
        "retained window only.",
      detail: cThread + " thread(s) covering " +
        homeCount(conv.threadMessages) +
        " message(s) · " + cQuoted +
        " quoted repl" + (cQuoted === 1 ? "y" : "ies") +
        " · " + cEdited + " edited · " + cDeleted +
        " deleted" +
        (homeCount(conv.partialThreads)
          ? " · " + homeCount(conv.partialThreads) +
            " partial thread(s)" : ""),
      attention: false },
    { key: "content", title: "Content",
      count: contentTotal, scopes: ["retained"],
      scope: "Links, code snippets and media in " +
        "this browser's retained window only; " +
        "queued and undelivered sends live in " +
        "Pending.",
      detail: xLink + " link(s) (" +
        Math.min(homeCount(content.distinctLinks),
          xLink) + " distinct) · " + xCode +
        " code snippet(s) (" +
        homeCount(content.codeLines) +
        " line(s)) · " + xMedia +
        " media item(s) across " +
        Math.min(homeCount(content.distinctMessages),
          contentTotal) + " message(s)",
      attention: false }
  ];
  var homePartsByKey = { pending: pending,
    marks: marks, activity: activity,
    attachments: attach, conversation: conv,
    content: content };
  cards.forEach(function (card) {
    var breakdown = homeDeviceBreakdown(
      homePartsByKey[card.key]);
    card.devices = breakdown.devices;
    card.detail += breakdown.text;
  });
  var items = cards.filter(function (card) {
    if (sf === "attention" && !card.attention) {
      return false;
    }
    if (sf !== "all" && sf !== "attention" &&
        card.scopes.indexOf(sf) < 0) return false;
    if (!q) return true;
    var hay = (card.title + " " + card.detail + " " +
      card.scope).toLowerCase();
    return hay.indexOf(q) >= 0;
  });
  return { attention: attention, cards: cards,
    items: items, query: q, scope: sf };
}
function homeOverviewLines(ov) {
  var o = ov || {};
  var scope = "Each card opens its own overview, " +
    "where every action stays. Counts overlap — " +
    "one message can be marked, carry an " +
    "attachment and hold a link — so they are " +
    "never added into a grand total. Scopes " +
    "differ per card and are stated on each.";
  var lines = [];
  if (o.attention) {
    lines.push("Home — " + o.attention +
      " item(s) need attention: due or overdue " +
      "timed items, queued sends and undelivered " +
      "sends. " + scope);
  } else {
    lines.push("Home — nothing needs attention " +
      "right now. " + scope);
  }
  if ((o.query || o.scope !== "all")) {
    lines.push(o.items && o.items.length
      ? "Showing " + o.items.length + " card(s)."
      : "No home card matches that search " +
        "or filter.");
  }
  return lines;
}
function homeCardLabel(card) {
  return card.title + " (" + card.count + ") · " +
    card.detail + " — " + card.scope;
}
/* home-overview:end */
/* transcript-export:start — pure export logic, node-tested by
 * extraction. Export covers only the retained transcript window
 * kept in this browser (synced entries from other devices
 * included); the header says so, so an export never claims to
 * be Devon's memory or the full history. Every entry is rebuilt
 * from safe fields only: attachment descriptors (id/kind/name/
 * caption/mime/voice), never bytes, server paths or credentials;
 * deleted entries export wordless; quote (with its thread
 * parent id)/pin/saved/reminder/reaction/edit/undelivered/
 * queued state rides along. Saved and reminder snapshots are
 * rebuilt by their cleaners (smuggled fields dropped, deleted
 * or aged-out targets wordless) and respect the clear floor. */
function cleanExportDeviceName(raw) {
  /* Same label grammar as presence/device naming:
   * bounded, never markup, address, URL, long digit
   * run or single long token. Import re-validates
   * with this, so a forged file cannot smuggle a
   * claimed name past the preview. */
  if (typeof raw !== "string") return "";
  var label = raw;
  [9, 10, 13].forEach(function (code) {
    label = label.split(
      String.fromCharCode(code)).join(" ");
  });
  label = label.trim();
  while (label.indexOf("  ") !== -1)
    label = label.split("  ").join(" ");
  if (!label || label.length > 24 ||
      label.indexOf("://") !== -1 ||
      (label.length >= 20 &&
       label.indexOf(" ") === -1)) return "";
  var bad = "<>&@" + String.fromCharCode(92);
  for (var i = 0; i < bad.length; i++) {
    if (label.indexOf(bad.charAt(i)) !== -1)
      return "";
  }
  var digits = 0;
  for (var j = 0; j < label.length; j++) {
    var ch = label.charAt(j);
    digits = ch >= "0" && ch <= "9"
      ? digits + 1 : 0;
    if (digits >= 7) return "";
  }
  return label;
}
function exportDeviceName(device, presenceRaw) {
  /* Only the random tag already on the entry is
   * read; the owner-chosen label already synced
   * with presence is composed from it. Claimed
   * names never ride, junk tags/labels name none,
   * and the raw tag itself never enters the file. */
  return (typeof deviceLabelFor === "function")
    ? cleanExportDeviceName(
        deviceLabelFor(device, presenceRaw)) : "";
}
function exportTs(raw) {
  return (typeof raw === "number" && isFinite(raw) &&
    raw > 0 && raw < 4102444800) ? raw : 0;
}
function exportAttachment(raw) {
  if (!raw || typeof raw !== "object" ||
      typeof raw.id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(raw.id)) return null;
  var kind = ["image", "audio", "video", "document"]
    .indexOf(raw.kind) >= 0 ? raw.kind : "document";
  var cap = String(raw.caption || "");
  var out = { id: raw.id, kind: kind,
    name: String(raw.name || "file").slice(0, 200),
    caption: cap.slice(0, 2000).replace(/[\uD800-\uDBFF]$/, ""),
    mime: String(raw.mime || "").slice(0, 100) };
  /* A cut caption is named, never presented whole; a
   * claimed flag under the cap strips, exact cap with
   * the flag (persisted cut) keeps it. */
  if (cap.length > 2000 ||
      (cap.length === 2000 &&
       raw.caption_truncated === true)) {
    out.caption_truncated = true;
  }
  if (raw.voice === true && kind === "audio") out.voice = true;
  return out;
}
function repairEditedCaption(entry, list) {
  /* The first attachment's caption mirrors the message
   * words on send, so an edit rewrites it from the
   * edited text; edited-out words must not live on in
   * the descriptor (lightbox, panels, search, export).
   * Other attachments never carried the words and stay
   * untouched; Devon captions are their own. */
  if (!entry || entry.edited !== true ||
      !list || !list.length) return list;
  var role = entry.role === "user" ? "you" : entry.role;
  if (role !== "you") return list;
  var text = typeof entry.text === "string"
    ? entry.text : "";
  var first = list[0];
  var label = "[" + first.kind + ": " + first.name + "]";
  if (text === label) text = "";
  else if (text.length > label.length &&
      text.slice(text.length - label.length - 1) ===
        " " + label) {
    text = text.slice(0, text.length - label.length - 1);
  }
  first.caption = text.slice(0, 2000).replace(/[\uD800-\uDBFF]$/, "");
  if (text.length > 2000) {
    first.caption_truncated = true;
  } else {
    delete first.caption_truncated;
  }
  return list;
}
function entryAttachmentList(entry) {
  var list = [], seen = Object.create(null);
  /* Clean and dedupe before cap: junk, bad-id
   * or duplicate rows must never fill the ten
   * and evict the honest descriptor. */
  (entry && Array.isArray(entry.attachments)
    ? entry.attachments : [])
    .forEach(function (m) {
      if (list.length >= 10) return;
      var d = exportAttachment(m);
      if (d && !seen[d.id]) {
        seen[d.id] = true; list.push(d);
      }
    });
  if (!list.length && entry) {
    var single = exportAttachment(entry.media);
    if (single) list = [single];
  }
  return repairEditedCaption(entry, list);
}
function buildTranscriptExport(entries, pins, reactions, floor,
    exportedAt, saved, reminders, presenceRaw) {
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var shownPins = visiblePins(pins, fl);
  var pinnedIds = Object.create(null);
  shownPins.forEach(function (p) { pinnedIds[p.id] = true; });
  var shownReactions = visibleReactions(reactions, fl);
  var shownSaved = visibleSaved(saved, fl);
  var savedIds = Object.create(null);
  shownSaved.forEach(function (p) { savedIds[p.id] = true; });
  var shownReminders = visibleReminders(reminders, fl);
  var remindersById = Object.create(null);
  shownReminders.forEach(function (r) {
    if (!remindersById[r.id]) remindersById[r.id] = [];
    remindersById[r.id].push(r);
  });
  function exportMark(item, field) {
    var copy = {};
    Object.keys(item).forEach(function (k) {
      if (k !== "device") copy[k] = item[k];
    });
    var name = exportDeviceName(item.device,
      presenceRaw);
    if (name) copy[field] = name;
    return copy;
  }
  var exportPins = shownPins.map(function (p) {
    return exportMark(p, "pinned_on");
  });
  var exportSaved = shownSaved.map(function (p) {
    return exportMark(p, "saved_on");
  });
  var exportReminders = shownReminders.map(
    function (r) {
      return exportMark(r, "set_on");
    });
  var out = [];
  (Array.isArray(entries) ? entries : []).forEach(function (e) {
    if (!e || typeof e !== "object") return;
    var role = e.role === "user" ? "you" : e.role;
    if (role !== "you" && role !== "devon") return;
    var seq = (typeof e.seq === "number" && e.seq > 0 && isFinite(e.seq) && e.seq <= 9007199254740991)
      ? Math.floor(e.seq) : 0;
    /* Words cleared from this browser (at/under the local
     * floor) never export from a stale in-memory copy. */
    if (seq && fl && seq <= fl) return;
    var item = { role: role };
    if (typeof e.id === "string" &&
        /^[A-Za-z0-9_-]{1,128}$/.test(e.id)) item.id = e.id;
    if (seq) item.seq = seq;
    var ts = exportTs(e.ts);
    if (ts) {
      item.ts = ts;
      item.timestamp = new Date(ts * 1000).toISOString();
    }
    var quote = cleanQuote(e.quote);
    if (quote && quote.id !== item.id) {
      item.reply_to = quote.id;
    }
    if (e.deleted === true) {
      item.deleted = true;
      item.text = "";
      if (item.id && pinnedIds[item.id]) item.pinned = true;
      if (item.id && savedIds[item.id]) item.saved = true;
      out.push(item);
      return;
    }
    item.text = typeof e.text === "string"
      ? e.text.slice(0, 20000).replace(/[\uD800-\uDBFF]$/, "") : "";
    if (e.edited === true) item.edited = true;
    if (e.text_truncated === true &&
        e.queued !== true &&
        e.undelivered !== true &&
        e.sending !== true) {
      item.text_truncated = true;
    }
    if (e.undelivered === true) item.undelivered = true;
    if (e.queued === true) item.queued = true;
    if (e.sending === true && e.queued !== true &&
        e.undelivered !== true) item.sending = true;
    if (role === "you" && e.queued !== true &&
        e.undelivered !== true && e.sending !== true) {
      var sentOn = exportDeviceName(e.sent_device,
        presenceRaw);
      if (sentOn) item.sent_on = sentOn;
    }
    if (quote && quote.id !== item.id) {
      var exportedQuote = { id: quote.id };
      if (quote.unresolved) exportedQuote.unresolved = true;
      else if (quote.deleted) exportedQuote.deleted = true;
      else {
        exportedQuote.role = quote.role;
        exportedQuote.text = quote.text;
        if (quote.text_truncated) {
          exportedQuote.text_truncated = true;
        }
        if (quote.edited) exportedQuote.edited = true;
        if (quote.role === "you") {
          var quoteSentOn = exportDeviceName(
            quote.device, presenceRaw);
          if (quoteSentOn)
            exportedQuote.sent_on = quoteSentOn;
        }
      }
      item.quote = exportedQuote;
    }
    var list = entryAttachmentList(e);
    if (list.length) item.attachments = list;
    if (item.id && pinnedIds[item.id]) item.pinned = true;
    if (item.id && savedIds[item.id]) item.saved = true;
    if (item.id && remindersById[item.id]) {
      item.reminders = remindersById[item.id].map(
        function (r) {
          return { reminder_id: r.reminder_id,
            remind_at: r.remind_at,
            remind_at_iso: new Date(
              r.remind_at * 1000).toISOString() };
        });
    }
    if (item.id) {
      var emoji = reactionFor(shownReactions, item.id);
      if (emoji) item.reaction = emoji;
    }
    out.push(item);
  });
  var at = (typeof exportedAt === "string" &&
    /^\d{4}-\d{2}-\d{2}T/.test(exportedAt)) ? exportedAt : "";
  return {
    kind: "devon-transcript-export",
    version: 2,
    exported_at: at,
    window: {
      entries: out.length,
      note: "This export covers only the " + out.length +
        " message(s) kept in this browser's retained " +
        "transcript window (synced entries from other " +
        "devices included). Older, cleared or aged-out " +
        "messages are not included, and this is not " +
        "Devon's memory. Attachment bytes are not " +
        "included — descriptors only (name, kind, mime, " +
        "caption). Deleted messages export wordless. " +
        "Your messages name the device they were " +
        "sent on where known; raw device tags are " +
        "never included."
    },
    entries: out,
    pins: exportPins,
    saved: exportSaved,
    reminders: exportReminders
  };
}
function exportInline(raw) {
  return String(raw === undefined || raw === null ? "" : raw)
    .replace(/[\r\n`]+/g, " ").slice(0, 200);
}
function transcriptExportMarkdown(exp) {
  var lines = ["# Devon transcript export", ""];
  if (exp.exported_at) {
    lines.push("Exported: " + exp.exported_at, "");
  }
  lines.push("> " + exp.window.note, "");
  if (!exp.entries.length) {
    lines.push("_No messages in the retained window._", "");
  }
  exp.entries.forEach(function (e) {
    var who = e.role === "devon" ? "Devon" : "You";
    var head = "## " + who;
    if (e.timestamp) head += " — " + e.timestamp;
    var marks = [];
    if (e.pinned) marks.push("pinned");
    if (e.saved) marks.push("saved");
    (e.reminders || []).forEach(function (r) {
      marks.push("reminder " + r.remind_at_iso);
    });
    if (e.reaction) marks.push("reaction " + e.reaction);
    if (e.edited) marks.push("edited");
    if (e.text_truncated === true && !e.deleted &&
        !e.queued && !e.undelivered) {
      marks.push("first 20000 characters kept");
    }
    if (e.undelivered) marks.push("undelivered");
    if (e.queued) marks.push("queued");
    if (e.sending && !e.queued && !e.undelivered) {
      marks.push("sending — not yet confirmed");
    }
    var sentOn = (e.role !== "devon" && !e.deleted &&
        !e.queued && !e.undelivered && !e.sending)
      ? cleanExportDeviceName(e.sent_on) : "";
    if (sentOn) marks.push("sent on " + sentOn);
    if (marks.length) head += " (" + marks.join(", ") + ")";
    lines.push(head, "");
    if (e.deleted) {
      lines.push("_This message was deleted._", "");
      return;
    }
    if (e.reply_to) {
      lines.push("Reply to: `" + exportInline(e.reply_to) +
        "`", "");
    }
    if (e.quote) {
      var q = e.quote;
      if (q.deleted) {
        lines.push("> Replying to a message that was deleted.",
          "");
      } else if (q.unresolved) {
        lines.push("> Replying to a message that is no " +
          "longer in the synced transcript.", "");
      } else {
        var qwho = q.role === "devon" ? "Devon" : "you";
        String(q.text || "").split("\n").forEach(function (ln) {
          lines.push("> " + ln);
        });
        var qSentOn = q.role !== "devon"
          ? cleanExportDeviceName(q.sent_on) : "";
        lines.push("> — " + qwho +
          (qSentOn ? " (sent on " + qSentOn + ")" : "") +
          (q.edited ? " (edited)" : "") +
          (q.text_truncated ? " (first 1000 characters kept)" : ""), "");
      }
    }
    if (e.text) lines.push(e.text, "");
    (e.attachments || []).forEach(function (a) {
      var line = "- Attachment: `" + exportInline(a.name) +
        "` (" + a.kind +
        (a.mime ? ", " + exportInline(a.mime) : "") +
        (a.voice ? ", voice note" : "") + ")";
      lines.push(line);
      if (a.caption) {
        lines.push("  Caption: " + a.caption +
          (a.caption_truncated
            ? " (first 2000 characters kept)" : ""));
      }
    });
    if ((e.attachments || []).length) lines.push("");
    if (!e.text && !(e.attachments || []).length) {
      lines.push("_(no text)_", "");
    }
  });
  if (exp.pins && exp.pins.length) {
    lines.push("## Pinned messages", "");
    exp.pins.forEach(function (p) {
      var pinnedOn = cleanExportDeviceName(
        p.pinned_on);
      lines.push("- " + pinLabel(p) +
        (pinnedOn ? " · pinned on " + pinnedOn
          : ""));
    });
    lines.push("");
  }
  if (exp.saved && exp.saved.length) {
    lines.push("## Saved messages", "");
    exp.saved.forEach(function (p) {
      var savedOn = cleanExportDeviceName(p.saved_on);
      lines.push("- " + savedLabel(p) +
        (savedOn ? " · saved on " + savedOn
          : ""));
    });
    lines.push("");
  }
  if (exp.reminders && exp.reminders.length) {
    lines.push("## Reminders", "");
    exp.reminders.forEach(function (r) {
      var when = new Date(r.remind_at * 1000).toISOString();
      var label = r.deleted
        ? "message was deleted"
        : r.unavailable
          ? "message is no longer in the synced transcript"
          : (r.role === "devon" ? "Devon" : "you") + ": " +
            exportInline(r.text || r.attachment_name ||
              "(no text)") +
            (r.edited ? " (edited)" : "");
      var setOn = cleanExportDeviceName(r.set_on);
      lines.push("- " + when + " · " + label +
        (setOn ? " · set on " + setOn : "") +
        " (entry `" + exportInline(r.id) + "`)");
    });
    lines.push("");
  }
  return lines.join("\n");
}
function transcriptExportFilename(ext, exportedAt) {
  var day = (typeof exportedAt === "string" &&
    /^\d{4}-\d{2}-\d{2}/.test(exportedAt))
    ? exportedAt.slice(0, 10) : "undated";
  return "devon-transcript-" + day + "." +
    (ext === "json" ? "json" : "md");
}
/* transcript-export:end */
/* import-preview:start — pure import-preview logic, node-tested
 * by extraction, identical in both UIs. An exported transcript
 * JSON (version 1 or 2) opens as a READ-ONLY preview: it never
 * merges into the live transcript, never sends, and never
 * touches Devon. Every entry is rebuilt from safe fields only
 * (smuggled tokens/paths/bytes dropped, deleted wordless,
 * forged roles refused); counts, date range and
 * saved/pinned/reminder marks are computed from the cleaned
 * copy, and search runs over that copy only. */
function importId(raw) {
  return (typeof raw === "string" &&
    /^[A-Za-z0-9_-]{1,128}$/.test(raw)) ? raw : "";
}
function cleanImportEntry(raw, pinnedIds, savedIds) {
  if (!raw || typeof raw !== "object") return null;
  var role = raw.role === "user" ? "you" : raw.role;
  if (role !== "you" && role !== "devon") return null;
  var item = { role: role };
  var id = importId(raw.id);
  if (id) item.id = id;
  if (typeof raw.seq === "number" && raw.seq > 0 && isFinite(raw.seq) && raw.seq <= 9007199254740991) {
    item.seq = Math.floor(raw.seq);
  }
  var ts = exportTs(raw.ts);
  if (ts) {
    item.ts = ts;
    item.timestamp = new Date(ts * 1000).toISOString();
  }
  var replyTo = importId(raw.reply_to);
  if (replyTo && replyTo !== id) item.reply_to = replyTo;
  if (raw.deleted === true) {
    item.deleted = true;
    item.text = "";
  } else {
    item.text = typeof raw.text === "string"
      ? raw.text.slice(0, 20000).replace(/[\uD800-\uDBFF]$/, "") : "";
    if (raw.edited === true) item.edited = true;
    if ((raw.text_truncated === true ||
        (typeof raw.text === "string" &&
         raw.text.length > 20000)) &&
        raw.queued !== true &&
        raw.undelivered !== true &&
        raw.sending !== true) {
      item.text_truncated = true;
    }
    if (raw.undelivered === true) item.undelivered = true;
    if (raw.queued === true) item.queued = true;
    if (raw.sending === true && raw.queued !== true &&
        raw.undelivered !== true) item.sending = true;
    if (role === "you" && raw.queued !== true &&
        raw.undelivered !== true &&
        raw.sending !== true) {
      var sentOn = cleanExportDeviceName(raw.sent_on);
      if (sentOn) item.sent_on = sentOn;
    }
    var quote = cleanQuote(raw.quote);
    if (quote && quote.id !== id) {
      if (quote.role === "you" && raw.quote) {
        var quoteSentOn = cleanExportDeviceName(
          raw.quote.sent_on);
        if (quoteSentOn) quote.sent_on = quoteSentOn;
      }
      item.quote = quote;
      if (!item.reply_to) item.reply_to = quote.id;
    }
    var list = entryAttachmentList(raw);
    if (list.length) item.attachments = list;
    if (typeof raw.reaction === "string" &&
        raw.reaction.length <= 8 &&
        !/[<>&]/.test(raw.reaction)) {
      item.reaction = raw.reaction;
    }
    var rems = [], remSeen = Object.create(null);
    /* Clean before cap: junk or duplicate rows in
     * an export file must never evict the honest
     * reminder from the preview. */
    (Array.isArray(raw.reminders)
      ? raw.reminders : [])
      .forEach(function (r) {
        if (rems.length >= 10) return;
        if (!r || typeof r !== "object") return;
        var rid = importId(r.reminder_id);
        var at = exportTs(r.remind_at);
        if (rid && at && !remSeen[rid]) {
          remSeen[rid] = true;
          rems.push({ reminder_id: rid, remind_at: at,
            remind_at_iso: new Date(at * 1000).toISOString() });
        }
      });
    if (rems.length) item.reminders = rems;
  }
  if (raw.pinned === true || (id && pinnedIds[id])) {
    item.pinned = true;
  }
  if (raw.saved === true || (id && savedIds[id])) {
    item.saved = true;
  }
  return item;
}
function parseTranscriptImport(rawText) {
  function fail(error) {
    return { ok: false, error: error, preview: null };
  }
  if (typeof rawText !== "string" || !rawText.trim()) {
    return fail("That file is empty — choose a Devon " +
      "transcript export JSON file.");
  }
  if (rawText.length > 10000000) {
    return fail("That file is over 10 MB — too large " +
      "for a transcript export preview.");
  }
  var data;
  try { data = JSON.parse(rawText); } catch (e) {
    return fail("That file is not valid JSON — export " +
      "JSON from Devon first, then preview that file.");
  }
  if (!data || typeof data !== "object" ||
      data.kind !== "devon-transcript-export") {
    return fail("That JSON is not a Devon transcript " +
      "export (its kind is not devon-transcript-export).");
  }
  if (data.version !== 1 && data.version !== 2) {
    return fail("Unsupported export version " +
      String(data.version).slice(0, 20) +
      " — this preview reads version 1 and 2 exports.");
  }
  if (!Array.isArray(data.entries)) {
    return fail("That export has no entries list — " +
      "nothing to preview.");
  }
  var pins = cleanPins(data.pins);
  var saved = cleanSaved(data.saved);
  var reminders = cleanReminders(data.reminders);
  function importMarks(cleaned, rawList, key, field) {
    return cleaned.map(function (item) {
      var copy = {};
      Object.keys(item).forEach(function (k) {
        if (k !== "device") copy[k] = item[k];
      });
      (Array.isArray(rawList) ? rawList : [])
        .forEach(function (raw) {
          if (raw && raw[key] === item[key]) {
            var name = cleanExportDeviceName(
              raw[field]);
            if (name) copy[field] = name;
          }
        });
      return copy;
    });
  }
  pins = importMarks(pins, data.pins, "id",
    "pinned_on");
  saved = importMarks(saved, data.saved, "id",
    "saved_on");
  reminders = importMarks(reminders, data.reminders,
    "reminder_id", "set_on");
  var pinnedIds = Object.create(null),
      savedIds = Object.create(null);
  pins.forEach(function (p) { pinnedIds[p.id] = true; });
  saved.forEach(function (p) { savedIds[p.id] = true; });
  var entries = [], dropped = 0;
  /* Clean before cap: junk rows in an export file
   * must never evict the honest entries from the
   * preview; honest over-cap entries still cap. */
  data.entries.forEach(function (raw) {
    if (entries.length >= 5000) { dropped++; return; }
    var item = cleanImportEntry(raw, pinnedIds, savedIds);
    if (item) entries.push(item); else dropped++;
  });
  var summary = { total: entries.length, you: 0, devon: 0,
    deleted: 0, edited: 0, attachments: 0, pinned: 0,
    saved: 0, reminders: reminders.length, dropped: dropped,
    from: "", to: "" };
  var minTs = 0, maxTs = 0;
  entries.forEach(function (e) {
    summary[e.role]++;
    if (e.deleted) summary.deleted++;
    if (e.edited) summary.edited++;
    summary.attachments += (e.attachments || []).length;
    if (e.pinned) summary.pinned++;
    if (e.saved) summary.saved++;
    if (e.ts && (!minTs || e.ts < minTs)) minTs = e.ts;
    if (e.ts && e.ts > maxTs) maxTs = e.ts;
  });
  if (minTs) {
    summary.from = new Date(minTs * 1000).toISOString();
    summary.to = new Date(maxTs * 1000).toISOString();
  }
  var exportedAt = (typeof data.exported_at === "string" &&
    /^\d{4}-\d{2}-\d{2}T/.test(data.exported_at))
    ? data.exported_at.slice(0, 40) : "";
  return { ok: true, error: "", preview: {
    version: data.version, exported_at: exportedAt,
    entries: entries, pins: pins, saved: saved,
    reminders: reminders, summary: summary } };
}
function searchImportPreview(preview, query) {
  var entries = (preview && Array.isArray(preview.entries))
    ? preview.entries : [];
  var q = String(query || "").trim().toLowerCase();
  var out = [];
  entries.forEach(function (e, i) {
    if (!q) { out.push(i); return; }
    var hay = [e.text || ""];
    if (e.sent_on) {
      hay.push(e.sent_on, "sent on " + e.sent_on);
    }
    if (e.quote && e.quote.sent_on) {
      hay.push(e.quote.sent_on,
        "sent on " + e.quote.sent_on);
    }
    (e.attachments || []).forEach(function (a) {
      hay.push(a.name || "", a.caption || "");
    });
    if (hay.join("\n").toLowerCase().indexOf(q) >= 0) {
      out.push(i);
    }
  });
  return out;
}
function importPreviewSummaryLine(preview) {
  var s = preview.summary;
  var parts = [s.total + " message(s): " + s.you +
    " from you, " + s.devon + " from Devon"];
  if (s.from) {
    parts.push(s.from.slice(0, 10) + " to " + s.to.slice(0, 10));
  } else { parts.push("no recorded times"); }
  if (s.pinned) parts.push(s.pinned + " pinned");
  if (s.saved) parts.push(s.saved + " saved");
  if (s.reminders) parts.push(s.reminders + " reminder(s)");
  if (s.attachments) {
    parts.push(s.attachments + " attachment descriptor(s)");
  }
  if (s.deleted) parts.push(s.deleted + " deleted");
  if (s.dropped) {
    parts.push(s.dropped + " entr(ies) refused as " +
      "forged or over the preview cap");
  }
  return "Read-only preview of export version " +
    preview.version + " — " + parts.join(" · ") +
    ". Nothing was merged into this chat or sent.";
}
function importPreviewLabel(entry) {
  var who = entry.role === "devon" ? "Devon" : "You";
  var head = who;
  if (entry.timestamp) head += " — " + entry.timestamp;
  var marks = [];
  if (entry.pinned) marks.push("pinned");
  if (entry.saved) marks.push("saved");
  (entry.reminders || []).forEach(function (r) {
    marks.push("reminder " + r.remind_at_iso);
  });
  if (entry.reaction) marks.push("reaction " + entry.reaction);
  if (entry.edited) marks.push("edited");
  var sentOn = (entry.role !== "devon" &&
      !entry.deleted && !entry.queued &&
      !entry.undelivered)
    ? cleanExportDeviceName(entry.sent_on) : "";
  if (sentOn) marks.push("sent on " + sentOn);
  if (marks.length) head += " (" + marks.join(", ") + ")";
  if (entry.deleted) return head + ": (deleted message)";
  var body = String(entry.text || "").slice(0, 500);
  var names = (entry.attachments || []).map(function (a) {
    return "[" + a.kind + ": " + a.name + "]";
  }).join(" ");
  var tail = [body, names].filter(Boolean).join(" ");
  return head + ": " + (tail || "(no text)");
}
/* import-preview:end */
/* transcript-stats:start — pure stats logic, node-tested by
 * extraction, identical in both UIs. Counts cover only the
 * retained transcript window in this browser (synced entries
 * included); older, cleared or aged-out messages are not
 * counted and this is not Devon's memory. Words at/under the
 * clear floor never count from a stale copy; forged roles are
 * dropped; deleted entries count as deleted only (their media
 * and words never count); saved/pinned/reminder/reaction marks
 * count only when their entry is in the window, with marks
 * outside it named separately. Days use the chat timezone the
 * server reports, else this browser's, and the panel says
 * which; entries with no recorded time are named, never
 * assigned a day. */
function buildTranscriptStats(entries, pins, reactions, floor,
    tz, saved, reminders, presenceRaw) {
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var stats = { total: 0, you: 0, devon: 0, deleted: 0,
    edited: 0, queued: 0, undelivered: 0, replies: 0,
    characters: 0, attachments: 0, voice: 0,
    media: { image: 0, audio: 0, video: 0, document: 0 },
    saved: 0, savedOutside: 0, pinned: 0, pinnedOutside: 0,
    reminders: 0, remindersOutside: 0, reactions: 0,
    reactionsOutside: 0, reactionKinds: Object.create(null),
    sentDevices: [],
    daysActive: 0, firstDay: "", lastDay: "",
    busiestDay: "", busiestCount: 0, noTime: 0,
    zone: stampZone(tz), serverZone: !!cleanTimezone(tz) };
  var ids = Object.create(null), days = {};
  (Array.isArray(entries) ? entries : []).forEach(function (e) {
    if (!e || typeof e !== "object") return;
    var role = e.role === "user" ? "you" : e.role;
    if (role !== "you" && role !== "devon") return;
    var seq = (typeof e.seq === "number" && e.seq > 0 && isFinite(e.seq) && e.seq <= 9007199254740991)
      ? Math.floor(e.seq) : 0;
    if (seq && fl && seq <= fl) return;
    stats.total += 1;
    stats[role] += 1;
    if (typeof e.id === "string" &&
        /^[A-Za-z0-9_-]{1,128}$/.test(e.id)) ids[e.id] = true;
    var parts = stampParts(e.ts, tz);
    if (parts) {
      days[parts.day] = (days[parts.day] || 0) + 1;
      if (!stats.firstDay || parts.day < stats.firstDay) {
        stats.firstDay = parts.day;
      }
      if (parts.day > stats.lastDay) stats.lastDay = parts.day;
    } else {
      stats.noTime += 1;
    }
    if (e.deleted === true) { stats.deleted += 1; return; }
    if (e.edited === true) stats.edited += 1;
    if (e.queued === true) stats.queued += 1;
    if (e.undelivered === true) stats.undelivered += 1;
    if (role === "you" && e.queued !== true &&
        e.undelivered !== true &&
        typeof deviceLabelFor === "function") {
      var sentName = deviceLabelFor(e.sent_device,
        presenceRaw);
      if (sentName) {
        var known = null;
        stats.sentDevices.forEach(function (d) {
          if (d.name === sentName) known = d;
        });
        if (known) known.count += 1;
        else stats.sentDevices.push(
          { name: sentName, count: 1 });
      }
    }
    var quote = cleanQuote(e.quote);
    if (quote && quote.id !== e.id) stats.replies += 1;
    if (typeof e.text === "string") {
      stats.characters += Math.min(e.text.length, 20000);
    }
    var list = entryAttachmentList(e);
    list.forEach(function (d) {
      stats.attachments += 1;
      stats.media[d.kind] += 1;
      if (d.voice === true) stats.voice += 1;
    });
  });
  /* Busiest first before the cap: twelve
   * one-off names must never evict the
   * device that sent the most. */
  stats.sentDevices.sort(function (a, b) {
    return b.count - a.count ||
      (a.name < b.name ? -1 : 1);
  });
  stats.sentDevices =
    stats.sentDevices.slice(0, 12);
  Object.keys(days).sort().forEach(function (day) {
    stats.daysActive += 1;
    if (days[day] > stats.busiestCount) {
      stats.busiestDay = day;
      stats.busiestCount = days[day];
    }
  });
  visibleSaved(saved, fl).forEach(function (p) {
    if (ids[p.id]) stats.saved += 1;
    else stats.savedOutside += 1;
  });
  visiblePins(pins, fl).forEach(function (p) {
    if (ids[p.id]) stats.pinned += 1;
    else stats.pinnedOutside += 1;
  });
  visibleReminders(reminders, fl).forEach(function (r) {
    if (ids[r.id]) stats.reminders += 1;
    else stats.remindersOutside += 1;
  });
  visibleReactions(reactions, fl).forEach(function (r) {
    if (ids[r.id]) {
      stats.reactions += 1;
      stats.reactionKinds[r.emoji] =
        (stats.reactionKinds[r.emoji] || 0) + 1;
    } else {
      stats.reactionsOutside += 1;
    }
  });
  return stats;
}
function statsOutside(n) {
  return n ? " (" + n + " more outside the retained window)"
    : "";
}
function transcriptStatsLines(stats) {
  var s = stats || {};
  var lines = ["Retained window only: " + (s.total || 0) +
    " message(s) kept in this browser (synced entries " +
    "included). Older, cleared or aged-out messages are " +
    "not counted, and this is not Devon's memory."];
  if (!s.total) {
    lines.push("Nothing to count yet — send Devon a message " +
      "and the stats will fill in.");
    return lines;
  }
  lines.push("You: " + s.you + " · Devon: " + s.devon +
    " · " + s.characters + " character(s) of text");
  var devices = (Array.isArray(s.sentDevices)
    ? s.sentDevices : []).filter(function (d) {
      return d && typeof d.name === "string" &&
        d.name && d.name.length <= 24 &&
        typeof d.count === "number" && d.count > 0;
    }).sort(function (a, b) {
      return b.count - a.count ||
        (a.name < b.name ? -1 : 1);
    }).slice(0, 12);
  if (devices.length) {
    lines.push("Your delivered messages sent on " +
      devices.map(function (d) {
        return d.name + " ×" +
          Math.floor(d.count);
      }).join(", ") + ".");
  }
  lines.push("Attachments: " + s.attachments + " (images " +
    s.media.image + ", audio " + s.media.audio + " incl. " +
    s.voice + " voice, video " + s.media.video +
    ", documents " + s.media.document + ")");
  lines.push("Saved: " + s.saved + statsOutside(s.savedOutside) +
    " · Pinned: " + s.pinned +
    statsOutside(s.pinnedOutside) +
    " · Reminders pending: " + s.reminders +
    statsOutside(s.remindersOutside));
  var kinds = Object.keys(s.reactionKinds || {}).sort()
    .map(function (k) {
      return k + " ×" + s.reactionKinds[k];
    }).join(", ");
  lines.push("Reactions: " + s.reactions +
    (kinds ? " (" + kinds + ")" : "") +
    statsOutside(s.reactionsOutside));
  lines.push("Replies: " + s.replies + " · Edited: " +
    s.edited + " · Deleted: " + s.deleted +
    " · Queued: " + s.queued + " · Undelivered: " +
    s.undelivered);
  if (s.daysActive) {
    lines.push("Days active: " + s.daysActive + " (" +
      s.firstDay + " to " + s.lastDay + ") · Busiest day: " +
      s.busiestDay + " with " + s.busiestCount +
      " message(s), in " + (s.serverZone
        ? "the chat timezone (" + s.zone + ")"
        : "this browser's timezone (" + s.zone + ")"));
  }
  if (s.noTime) {
    lines.push(s.noTime + " message(s) have no recorded " +
      "time, so they count toward totals but no day.");
  }
  return lines;
}
/* transcript-stats:end */
/* media-gallery:start — pure gallery logic, node-tested by
 * extraction, identical in both UIs. Items come only from the
 * retained transcript window in this browser (synced entries
 * included); older, cleared or aged-out media is not listed.
 * Descriptors only (opaque id, kind, name, caption, mime):
 * bytes are fetched with the owner header when a thumbnail or
 * the lightbox needs them, never from a credential in a URL,
 * and media past its server TTL answers expired in words.
 * Words at/under the clear floor never list from a stale copy;
 * forged roles are dropped; deleted entries list nothing;
 * duplicate media ids list once; smuggled fields are dropped
 * by the descriptor cleaner. */
function galleryFilter(raw) {
  return ["image", "audio", "video", "document"]
    .indexOf(raw) >= 0 ? raw : "all";
}
function buildMediaGallery(entries, floor, filter,
    presenceRaw) {
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var want = galleryFilter(filter);
  var counts = { image: 0, audio: 0, video: 0, document: 0 };
  var items = [], seen = Object.create(null);
  (Array.isArray(entries) ? entries : []).forEach(function (e) {
    if (!e || typeof e !== "object") return;
    var role = e.role === "user" ? "you" : e.role;
    if (role !== "you" && role !== "devon") return;
    var seq = (typeof e.seq === "number" && e.seq > 0 && isFinite(e.seq) && e.seq <= 9007199254740991)
      ? Math.floor(e.seq) : 0;
    if (seq && fl && seq <= fl) return;
    if (e.deleted === true) return;
    var entryId = (typeof e.id === "string" &&
      /^[A-Za-z0-9_-]{1,128}$/.test(e.id)) ? e.id : "";
    var list = entryAttachmentList(e);
    list.forEach(function (d) {
      if (seen[d.id]) return;
      seen[d.id] = true;
      counts[d.kind] += 1;
      if (want !== "all" && d.kind !== want) return;
      var deviceName = (role === "you" &&
          typeof deviceLabelFor === "function")
        ? deviceLabelFor(e.sent_device,
            presenceRaw) : "";
      var item = { id: d.id, kind: d.kind, name: d.name,
        caption: d.caption, mime: d.mime, entryId: entryId,
        role: role, deviceName: deviceName };
      if (d.voice === true) item.voice = true;
      items.push(item);
    });
  });
  var total = counts.image + counts.audio + counts.video +
    counts.document;
  return { items: items, counts: counts, total: total,
    filter: want };
}
function galleryHeader(gallery) {
  var g = gallery || {};
  var c = g.counts || {};
  var head = "Media in the retained window only: " +
    (g.total || 0) + " item(s) kept in this browser (synced " +
    "entries included) — images " + (c.image || 0) +
    ", audio " + (c.audio || 0) + ", video " +
    (c.video || 0) + ", documents " + (c.document || 0) +
    ". Older, cleared or aged-out media is not listed, and " +
    "bytes past their server expiry answer expired in words.";
  if (!g.total) {
    return head + " Nothing here yet — send or receive a " +
      "photo, voice note, video or file and it will show up.";
  }
  if (g.filter && g.filter !== "all") {
    head += " Showing " + (g.items || []).length + " " +
      g.filter + " item(s).";
    if (!(g.items || []).length) {
      head += " None of that kind in this window.";
    }
  }
  return head;
}
function galleryItemLabel(item) {
  var m = item || {};
  var kind = m.voice === true ? "voice" : (m.kind || "file");
  var who = m.role === "you" ? "You" : "Devon";
  var label = kind + " · " + (m.caption || m.name || "file") +
    " · from " + who +
    (m.deviceName
      ? " (sent on " + m.deviceName + ")" : "");
  if (m.caption && m.name && m.caption !== m.name) {
    label += " (" + m.name + ")";
  }
  return label;
}
/* media-gallery:end */
/* links-panel:start — pure links logic, node-tested by
 * extraction, identical in both UIs. Links come only from the
 * retained transcript window in this browser (synced entries
 * included); older, cleared or aged-out messages contribute
 * nothing. Only http/https hrefs that pass safeRichHref list —
 * javascript:, data:, credential-bearing and protocol-relative
 * forms stay literal words in the message and never list.
 * Links inside code spans/fences are not listed, matching how
 * the message renders. Words at/under the clear floor never
 * list from a stale copy; forged roles are dropped; deleted
 * entries list nothing. */
function extractEntryLinks(text) {
  var s = String(text === undefined || text === null ? "" : text)
    .slice(0, 20000)
    .replace(/```[\s\S]*?(?:```|$)/g, " ")
    .replace(/`[^`\n]*`/g, " ");
  var out = [], seen = Object.create(null);
  function add(href, label) {
    var safe = safeRichHref(href);
    if (!safe || seen[safe]) return;
    seen[safe] = true;
    var words = String(label || "").replace(/\s+/g, " ")
      .trim().slice(0, 200);
    out.push({ href: safe, label: words || safe });
  }
  var md = /\[([^\]\n]+)\]\((https?:\/\/[^\s()]+)\)/gi, m;
  var masked = s.replace(md, function (whole, label, href) {
    add(href, label);
    return " ";
  });
  var bare = /https?:\/\/[^\s<>"']+/gi;
  while ((m = bare.exec(masked)) !== null) {
    var url = m[0];
    while (url && ".,;:!?".indexOf(url[url.length - 1]) !== -1) {
      url = url.slice(0, -1);
    }
    while (url && url[url.length - 1] === ")" &&
        url.split("(").length <= url.split(")").length - 1) {
      url = url.slice(0, -1);
    }
    while (url && "]}\u201d".indexOf(url[url.length - 1]) !== -1) {
      url = url.slice(0, -1);
    }
    add(url, url);
  }
  return out;
}
function buildLinksPanel(entries, floor, query, tz,
    presenceRaw) {
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query === undefined || query === null
    ? "" : query).trim().toLowerCase().slice(0, 200);
  var items = [], total = 0;
  (Array.isArray(entries) ? entries : []).forEach(function (e) {
    if (!e || typeof e !== "object") return;
    var role = e.role === "user" ? "you" : e.role;
    if (role !== "you" && role !== "devon") return;
    var seq = (typeof e.seq === "number" && e.seq > 0 && isFinite(e.seq) && e.seq <= 9007199254740991)
      ? Math.floor(e.seq) : 0;
    if (seq && fl && seq <= fl) return;
    if (e.deleted === true) return;
    var entryId = (typeof e.id === "string" &&
      /^[A-Za-z0-9_-]{1,128}$/.test(e.id)) ? e.id : "";
    var words = [typeof e.text === "string" ? e.text : ""];
    /* Clean before cap: junk or duplicate rows
     * must never evict the honest caption. */
    var capSeen = Object.create(null), capCount = 0;
    (Array.isArray(e.attachments) ? e.attachments
      : []).forEach(function (a) {
        if (capCount >= 10) return;
        if (!a || typeof a.caption !== "string") return;
        if (typeof a.id === "string" &&
            /^[A-Za-z0-9_-]{1,128}$/.test(a.id)) {
          if (capSeen[a.id]) return;
          capSeen[a.id] = true;
        }
        capCount += 1;
        words.push(a.caption);
      });
    if (e.media && typeof e.media.caption === "string") {
      words.push(e.media.caption);
    }
    var found = [], seenHere = Object.create(null);
    words.forEach(function (w) {
      extractEntryLinks(w).forEach(function (l) {
        if (seenHere[l.href]) return;
        seenHere[l.href] = true;
        found.push(l);
      });
    });
    var p = stampParts(e.ts, tz);
    var when = p ? p.day + " " + p.time + " (" + p.zone + ")"
      : "Time not recorded";
    var deviceName = (role === "you" &&
        e.queued !== true &&
        e.undelivered !== true &&
        typeof deviceLabelFor === "function")
      ? deviceLabelFor(e.sent_device,
          presenceRaw) : "";
    found.forEach(function (l) {
      total += 1;
      var item = { href: l.href, label: l.label, role: role,
        entryId: entryId, when: when,
        deviceName: deviceName };
      if (q && (l.href + " " + l.label + " " +
          deviceName + " " +
          (role === "you" ? "you" : "devon"))
          .toLowerCase().indexOf(q) === -1) return;
      items.push(item);
    });
  });
  return { items: items, total: total, query: q };
}
function linksHeader(panel) {
  var p = panel || {};
  var head = "Links in the retained window only: " +
    (p.total || 0) + " link(s) kept in this browser (synced " +
    "entries included). Older, cleared or aged-out messages " +
    "are not listed; only http/https links list.";
  if (!p.total) {
    return head + " Nothing here yet — send or receive a " +
      "message with a link and it will show up.";
  }
  if (p.query) {
    head += " Showing " + (p.items || []).length +
      " matching \"" + p.query + "\".";
    if (!(p.items || []).length) {
      head += " No link in this window matches that search.";
    }
  }
  return head;
}
function linkItemLabel(item) {
  var l = item || {};
  var who = l.role === "you" ? "You" : "Devon";
  var sentName = (l.role === "you" &&
      typeof l.deviceName === "string" &&
      l.deviceName.length <= 24)
    ? l.deviceName : "";
  var label = (l.label || l.href || "link") + " · from " +
    who + (sentName
      ? " (sent on " + sentName + ")" : "") +
    " · " + (l.when || "Time not recorded");
  if (l.label && l.href && l.label !== l.href) {
    label += " (" + l.href + ")";
  }
  return label;
}
/* links-panel:end */
/* unread-awareness:start — pure unread logic, node-tested by
 * extraction, identical in both UIs. Read state is a per-browser
 * last-read seq: Devon entries past it (and past any clear floor)
 * are unread. Deleted entries never count, your own entries never
 * count, and seq-less local notes never count — no fake badges. */
function unreadSeq(v) {
  return (typeof v === "number" && isFinite(v) && v > 0)
    ? Math.floor(v) : 0;
}
function unreadCount(entries, readSeq, floor) {
  var base = Math.max(unreadSeq(readSeq), unreadSeq(floor));
  var n = 0;
  (Array.isArray(entries) ? entries : []).forEach(function (e) {
    if (e && e.role === "devon" && e.deleted !== true &&
        unreadSeq(e.seq) > base) n++;
  });
  return n;
}
function unreadMaxSeq(entries, floor) {
  var m = unreadSeq(floor);
  (Array.isArray(entries) ? entries : []).forEach(function (e) {
    if (e && unreadSeq(e.seq) > m) m = unreadSeq(e.seq);
  });
  return m;
}
function unreadNearBottom(top, height, total) {
  var t = unreadSeq(top), h = unreadSeq(height),
      s = unreadSeq(total);
  if (!s || s <= h) return true;
  return t + h >= s - 80;
}
function unreadViewing(hidden, nearBottom) {
  return !hidden && !!nearBottom;
}
function unreadTitle(base, count) {
  var b = String(base || "Devon");
  var n = unreadSeq(count);
  return n > 0 ? "(" + (n > 99 ? "99+" : n) + ") " + b : b;
}
function unreadBadgePlan(count, supported) {
  if (!supported) return {action: "none"};
  var n = unreadSeq(count);
  return n > 0 ? {action: "set", count: n}
    : {action: "clear"};
}
function unreadJumpLabel(count) {
  var n = unreadSeq(count);
  return n === 1 ? "1 new message ↓" : n + " new messages ↓";
}
function jumpButtonPlan(count, nearBottom) {
  /* The jump button is the way home from history: it
   * shows whenever the reader is away from the bottom,
   * labelled by unread replies when any wait and
   * "Back to latest" when everything is read. At the
   * bottom it never shows. Only a strict true is near;
   * a junk count is zero unread, never a fake badge. */
  if (nearBottom === true) return {show: false, label: ""};
  var n = unreadSeq(count);
  return {show: true,
    label: n > 0 ? unreadJumpLabel(n) : "Back to latest ↓"};
}
function unreadNotifyDecision(enabled, supported, permission,
                              hidden, count) {
  if (!enabled || unreadSeq(count) <= 0) return "off";
  if (!supported) return "unsupported";
  if (permission === "denied") return "denied";
  if (permission !== "granted") return "ask";
  return hidden ? "show" : "visible";
}
function unreadNotifyStatus(enabled, supported, permission) {
  if (!supported) {
    return "Browser notifications are not supported in this " +
      "browser — the unread count and tab title still work.";
  }
  if (permission === "denied") {
    return "Notifications are blocked for this site in the " +
      "browser — allow them in site settings to use this. " +
      "The unread count and tab title still work.";
  }
  if (enabled && permission === "granted") {
    return "On — Devon notifies only while this tab is hidden.";
  }
  return "Off — turn on to be notified while this tab is hidden.";
}
/* unread-awareness:end */
/* notify-delivery:start — pure notification-delivery logic,
 * node-tested by extraction, identical in both UIs. The
 * constructor door is illegal on Android Chrome and in an
 * installed iOS web app, so the service-worker registration
 * is the first door wherever it exists and the constructor
 * only a fallback. Only strict true readings count; junk
 * capability readings deliver nothing. The open path the
 * notification carries is a bare path plus hash, never a
 * query, so no token or search words ride it. */
function notifyDeliveryPlan(worker, ctor) {
  if (worker === true)
    return {via: "worker", fallback: ctor === true};
  if (ctor === true)
    return {via: "constructor", fallback: false};
  return {via: "none", fallback: false};
}
function notifyOpenPath(raw) {
  if (typeof raw !== "string" || !raw ||
      raw.length > 200) return "";
  if (raw.charAt(0) !== "/" ||
      raw.charAt(1) === "/") return "";
  for (var i = 0; i < raw.length; i++) {
    var c = raw.charCodeAt(i);
    if (c <= 32 || c === 92 || c === 63) return "";
  }
  return raw;
}
/* notify-delivery:end */
/* scroll-anchor:start — pure reading-position logic,
 * node-tested by extraction, identical in both UIs. While
 * the reader is away from the bottom, the topmost visible
 * entry anchors the place: only its id and the offset of
 * its top from the viewport top are kept, in this browser
 * only — no message words ride the anchor, and nothing is
 * synced. At the bottom no anchor is kept, so reopening
 * lands on the latest exactly as before. A junk or
 * vanished anchor restores nothing rather than guessing. */
function scrollAnchorId(raw) {
  return (typeof raw === "string" &&
    /^[A-Za-z0-9_-]{1,128}$/.test(raw)) ? raw : "";
}
function scrollAnchorNum(v) {
  return (typeof v === "number" && isFinite(v)) ? v : null;
}
function cleanScrollAnchor(raw) {
  var o = raw;
  if (typeof raw === "string") {
    try { o = JSON.parse(raw); } catch (e) { return null; }
  }
  if (!o || typeof o !== "object" || Array.isArray(o))
    return null;
  var id = scrollAnchorId(o.id);
  var off = scrollAnchorNum(o.offset);
  if (!id || off === null || off < -20000 || off > 20000)
    return null;
  return {id: id, offset: Math.round(off)};
}
function scrollAnchorRows(rows) {
  if (!Array.isArray(rows)) return null;
  var out = [];
  rows.forEach(function (r) {
    if (!r) return;
    var id = scrollAnchorId(r.id);
    var top = scrollAnchorNum(r.top);
    var height = scrollAnchorNum(r.height);
    if (id && top !== null && top >= 0 &&
        height !== null && height > 0)
      out.push({id: id, top: top, height: height});
  });
  return out;
}
function scrollAnchorPlan(rows, scrollTop, nearBottom) {
  if (nearBottom === true) return null;
  var top = scrollAnchorNum(scrollTop);
  if (top === null || top < 0) return null;
  var list = scrollAnchorRows(rows);
  if (!list) return null;
  for (var i = 0; i < list.length; i++) {
    if (list[i].top + list[i].height > top)
      return {id: list[i].id,
        offset: Math.round(list[i].top - top)};
  }
  return null;
}
function scrollAnchorRestore(saved, rows) {
  var anchor = cleanScrollAnchor(saved);
  if (!anchor) return null;
  var list = scrollAnchorRows(rows);
  if (!list) return null;
  for (var i = 0; i < list.length; i++) {
    if (list[i].id === anchor.id)
      return Math.max(0,
        Math.round(list[i].top - anchor.offset));
  }
  return null;
}
/* scroll-anchor:end */
/* code-render:start — pure code parsing, node-tested by
 * extraction, identical in both UIs. Fenced blocks and inline
 * code are split out of the raw reply text; the raw text itself
 * is never mutated, so search, export and quotes still see
 * exactly what Devon sent. Rendering builds nodes with
 * textContent only — reply words are never parsed as HTML. */
function codeLang(raw) {
  var s = String(raw === undefined || raw === null ? "" : raw)
    .trim().toLowerCase().split(/\s+/)[0] || "";
  return /^[a-z0-9][a-z0-9_+#.-]{0,31}$/.test(s) ? s : "";
}
function parseCodeSegments(text) {
  var s = String(text === undefined || text === null ? "" : text);
  var lines = s.split("\n"), out = [], buf = [];
  function flushText() {
    if (buf.length) {
      out.push({ type: "text", text: buf.join("\n") });
      buf = [];
    }
  }
  for (var i = 0; i < lines.length; i++) {
    var m = lines[i].match(/^\s{0,3}`{3,}([^`]*)$/);
    if (m) {
      flushText();
      var code = [];
      i++;
      for (; i < lines.length; i++) {
        if (/^\s{0,3}`{3,}\s*$/.test(lines[i])) break;
        code.push(lines[i]);
      }
      out.push({ type: "code", lang: codeLang(m[1]),
        code: code.join("\n") });
    } else {
      buf.push(lines[i]);
    }
  }
  flushText();
  return out.length ? out : [{ type: "text", text: "" }];
}
function parseInlineCode(text) {
  var s = String(text === undefined || text === null ? "" : text);
  var out = [], re = /`([^`\n]+)`/g, pos = 0, m;
  while ((m = re.exec(s)) !== null) {
    if (m.index > pos) {
      out.push({ text: s.slice(pos, m.index), code: false });
    }
    out.push({ text: m[1], code: true });
    pos = m.index + m[0].length;
  }
  if (pos < s.length || !out.length) {
    out.push({ text: s.slice(pos), code: false });
  }
  return out;
}
function codeBlockLabel(lang) {
  return codeLang(lang) || "code";
}
function copyFeedbackText(ok) {
  return ok ? "Copied"
    : "Copy failed — select the code and copy it manually";
}
/* code-render:end */
/* code-panel:start — pure code-snippets logic, node-tested
 * by extraction, identical in both UIs. Snippets come only
 * from fenced blocks in the retained transcript window in
 * this browser (synced entries included); older, cleared or
 * aged-out messages contribute nothing. Inline code is not
 * a snippet. Words at/under the clear floor never list from
 * a stale copy; forged roles are dropped; deleted entries
 * list nothing; empty blocks list nothing. */
function extractEntryCode(text) {
  var s = String(text === undefined || text === null ? "" : text)
    .slice(0, 20000);
  var out = [];
  parseCodeSegments(s).forEach(function (seg) {
    if (seg.type !== "code") return;
    var code = String(seg.code || "").slice(0, 20000);
    if (!code.trim()) return;
    out.push({ lang: codeBlockLabel(seg.lang), code: code });
  });
  return out;
}
function buildCodePanel(entries, floor, query, tz,
    presenceRaw) {
  var fl = (typeof floor === "number" && floor > 0 && isFinite(floor) && floor <= 9007199254740991)
    ? Math.floor(floor) : 0;
  var q = String(query === undefined || query === null
    ? "" : query).trim().toLowerCase().slice(0, 200);
  var items = [], total = 0;
  (Array.isArray(entries) ? entries : []).forEach(function (e) {
    if (!e || typeof e !== "object") return;
    var role = e.role === "user" ? "you" : e.role;
    if (role !== "you" && role !== "devon") return;
    var seq = (typeof e.seq === "number" && e.seq > 0 && isFinite(e.seq) && e.seq <= 9007199254740991)
      ? Math.floor(e.seq) : 0;
    if (seq && fl && seq <= fl) return;
    if (e.deleted === true) return;
    var entryId = (typeof e.id === "string" &&
      /^[A-Za-z0-9_-]{1,128}$/.test(e.id)) ? e.id : "";
    var words = [typeof e.text === "string" ? e.text : ""];
    /* Clean before cap: junk or duplicate rows
     * must never evict the honest caption. */
    var capSeen = Object.create(null), capCount = 0;
    (Array.isArray(e.attachments) ? e.attachments
      : []).forEach(function (a) {
        if (capCount >= 10) return;
        if (!a || typeof a.caption !== "string") return;
        if (typeof a.id === "string" &&
            /^[A-Za-z0-9_-]{1,128}$/.test(a.id)) {
          if (capSeen[a.id]) return;
          capSeen[a.id] = true;
        }
        capCount += 1;
        words.push(a.caption);
      });
    if (e.media && typeof e.media.caption === "string") {
      words.push(e.media.caption);
    }
    var found = [];
    words.forEach(function (w) {
      extractEntryCode(w).forEach(function (c) {
        found.push(c);
      });
    });
    var p = stampParts(e.ts, tz);
    var when = p ? p.day + " " + p.time + " (" + p.zone + ")"
      : "Time not recorded";
    var deviceName = (role === "you" &&
        e.queued !== true &&
        e.undelivered !== true &&
        typeof deviceLabelFor === "function")
      ? deviceLabelFor(e.sent_device,
          presenceRaw) : "";
    found.forEach(function (c) {
      total += 1;
      var lines = c.code.split("\n").length;
      var item = { lang: c.lang, code: c.code, lines: lines,
        role: role, entryId: entryId, when: when,
        deviceName: deviceName };
      if (q && (c.lang + " " + c.code + " " +
          deviceName + " " +
          (role === "you" ? "you" : "devon"))
          .toLowerCase().indexOf(q) === -1) return;
      items.push(item);
    });
  });
  return { items: items, total: total, query: q };
}
function codeHeader(panel) {
  var p = panel || {};
  var head = "Code snippets in the retained window only: " +
    (p.total || 0) + " fenced block(s) kept in this browser " +
    "(synced entries included). Older, cleared or aged-out " +
    "messages are not listed; inline code is not a snippet.";
  if (!p.total) {
    return head + " Nothing here yet — a message with a " +
      "fenced code block will show up here.";
  }
  if (p.query) {
    head += " Showing " + (p.items || []).length +
      " matching \"" + p.query + "\".";
    if (!(p.items || []).length) {
      head += " No snippet in this window matches that search.";
    }
  }
  return head;
}
function codeItemLabel(item) {
  var c = item || {};
  var who = c.role === "you" ? "You" : "Devon";
  var sentName = (c.role === "you" &&
      typeof c.deviceName === "string" &&
      c.deviceName.length <= 24)
    ? c.deviceName : "";
  var n = c.lines || 1;
  return (c.lang || "code") + " · " + n + " line" +
    (n === 1 ? "" : "s") + " · from " + who +
    (sentName ? " (sent on " + sentName + ")" : "") +
    " · " + (c.when || "Time not recorded");
}
/* code-panel:end */
/* rich-render:start — pure rich-text parsing, node-tested by
 * extraction, identical in both UIs. Links, bold/italic, lists,
 * headings and blockquotes are split out of the raw reply text
 * (code segments are handled before this and never reach it);
 * the raw text itself is never mutated, so search, export and
 * quotes still see exactly what Devon sent. Only http/https
 * links become links — javascript:, data: and friends stay
 * literal words. Rendering builds nodes with textContent only,
 * so reply words are never parsed as HTML. */
function safeRichHref(raw) {
  var s = String(raw === undefined || raw === null ? "" : raw).trim();
  if (!/^https?:\/\/[A-Za-z0-9][A-Za-z0-9.-]*[A-Za-z0-9](?::[0-9]{1,5})?(?:[/?#][^\s<>"'\\]*)?$/i
      .test(s) &&
      !/^https?:\/\/[A-Za-z0-9](?::[0-9]{1,5})?(?:[/?#][^\s<>"'\\]*)?$/i
      .test(s)) return "";
  if (s.indexOf("..") !== -1 &&
      s.split("/")[2].indexOf("..") !== -1) return "";
  return s;
}
function richInlineTokens(text, allowLinks) {
  var s = String(text === undefined || text === null ? "" : text);
  var out = [], buf = "";
  function flush() {
    if (buf) { out.push({ type: "text", text: buf }); buf = ""; }
  }
  var i = 0;
  while (i < s.length) {
    var rest = s.slice(i), m = null;
    if (rest[0] === "\\" && rest.length > 1 &&
        "*_`[]~\\".indexOf(rest[1]) !== -1) {
      buf += rest[1]; i += 2; continue;
    }
    if ((m = rest.match(/^`([^`\n]+)`/))) {
      flush();
      out.push({ type: "code", text: m[1] });
      i += m[0].length; continue;
    }
    if (allowLinks &&
        (m = rest.match(/^\[([^\]\n]+)\]\(([^\s()]+)\)/))) {
      var href = safeRichHref(m[2]);
      if (href) {
        flush();
        out.push({ type: "link", href: href,
          children: richInlineTokens(m[1], false) });
        i += m[0].length; continue;
      }
    }
    if (allowLinks &&
        (m = rest.match(/^https?:\/\/[^\s<>"']+/i))) {
      var url = m[0];
      while (url && ".,;:!?".indexOf(url[url.length - 1]) !== -1) {
        url = url.slice(0, -1);
      }
      while (url && url[url.length - 1] === ")" &&
          url.split("(").length <= url.split(")").length - 1) {
        url = url.slice(0, -1);
      }
      while (url && "]}\u201d".indexOf(url[url.length - 1]) !== -1) {
        url = url.slice(0, -1);
      }
      var bare = safeRichHref(url);
      if (bare) {
        flush();
        out.push({ type: "link", href: bare,
          children: [{ type: "text", text: bare }] });
        i += bare.length; continue;
      }
    }
    if ((m = rest.match(/^(\*\*|__)(?=\S)([\s\S]*?\S)\1/)) &&
        m[2].indexOf("\n\n") === -1) {
      flush();
      out.push({ type: "strong",
        children: richInlineTokens(m[2], allowLinks) });
      i += m[0].length; continue;
    }
    if ((m = rest.match(/^\*(?=\S)([^*\n]*?\S)\*/))) {
      flush();
      out.push({ type: "em",
        children: richInlineTokens(m[1], allowLinks) });
      i += m[0].length; continue;
    }
    if ((m = rest.match(/^~~(?![~\s])([\s\S]*?[^~\s])~~(?!~)/)) &&
        m[1].indexOf("\n\n") === -1) {
      flush();
      out.push({ type: "del",
        children: richInlineTokens(m[1], allowLinks) });
      i += m[0].length; continue;
    }
    if (rest[0] === "_" &&
        (i === 0 || /[\s(\u201c]/.test(s[i - 1])) &&
        (m = rest.match(/^_(?=\S)([^_\n]*?\S)_(?=$|[\s).,;:!?])/))) {
      flush();
      out.push({ type: "em",
        children: richInlineTokens(m[1], allowLinks) });
      i += m[0].length; continue;
    }
    buf += rest[0]; i++;
  }
  flush();
  return out.length ? out : [{ type: "text", text: "" }];
}
function parseRichInline(text) {
  return richInlineTokens(text, true);
}
function splitTableRow(line) {
  var s = String(line === undefined || line === null ? "" : line).trim();
  if (s.charAt(0) === "|") s = s.slice(1);
  if (s.length && s.charAt(s.length - 1) === "|" &&
      s.charAt(s.length - 2) !== "\\") s = s.slice(0, -1);
  var cells = [], cur = "", code = false;
  for (var i = 0; i < s.length; i++) {
    var ch = s.charAt(i);
    if (ch === "\\" && s.charAt(i + 1) === "|") {
      cur += "|"; i++; continue;
    }
    if (ch === "`") { code = !code; cur += ch; continue; }
    if (ch === "|" && !code) {
      cells.push(cur.trim()); cur = ""; continue;
    }
    cur += ch;
  }
  cells.push(cur.trim());
  return cells;
}
function tableAlign(cell) {
  if (!/^:?-+:?$/.test(cell)) return undefined;
  var left = cell.charAt(0) === ":";
  var right = cell.charAt(cell.length - 1) === ":";
  return left && right ? "center" : right ? "right"
    : left ? "left" : null;
}
function parseTableAt(lines, idx) {
  if (idx + 1 >= lines.length) return null;
  var headLine = lines[idx], delimLine = lines[idx + 1];
  if (headLine.indexOf("|") === -1) return null;
  if (!/^[\s|:-]+$/.test(delimLine) ||
      delimLine.indexOf("-") === -1) return null;
  var header = splitTableRow(headLine);
  var delim = splitTableRow(delimLine);
  if (!header.length || header.length !== delim.length) return null;
  if (!header.some(function (c) { return c; })) return null;
  var align = [];
  for (var k = 0; k < delim.length; k++) {
    var a = tableAlign(delim[k]);
    if (a === undefined) return null;
    align.push(a);
  }
  var rows = [], j = idx + 2;
  while (j < lines.length && lines[j].trim() &&
      lines[j].indexOf("|") !== -1) {
    var cells = splitTableRow(lines[j]);
    while (cells.length < header.length) cells.push("");
    rows.push(cells.slice(0, header.length));
    j++;
  }
  return { block: { type: "table", header: header,
    align: align, rows: rows }, next: j };
}
function parseRichBlocks(text) {
  var s = String(text === undefined || text === null ? "" : text);
  var lines = s.split("\n"), out = [], i = 0;
  function isBlockStart(line) {
    return /^\s{0,3}#{1,6}\s+\S/.test(line) ||
      /^\s{0,3}>\s?/.test(line) ||
      /^\s{0,6}[-*+]\s+\S/.test(line) ||
      /^\s{0,6}[0-9]{1,9}[.)]\s+\S/.test(line) ||
      /^\s{0,3}([-*_])(\s*\1){2,}\s*$/.test(line);
  }
  while (i < lines.length) {
    var line = lines[i], m = null;
    if (!line.trim()) { i++; continue; }
    if ((m = line.match(/^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$/))) {
      out.push({ type: "heading", level: m[1].length,
        text: m[2] });
      i++; continue;
    }
    if (/^\s{0,3}([-*_])(\s*\1){2,}\s*$/.test(line)) {
      out.push({ type: "rule" }); i++; continue;
    }
    if (/^\s{0,3}>/.test(line)) {
      var quote = [];
      while (i < lines.length && /^\s{0,3}>/.test(lines[i])) {
        quote.push(lines[i].replace(/^\s{0,3}>\s?/, ""));
        i++;
      }
      out.push({ type: "quote", text: quote.join("\n") });
      continue;
    }
    var table = parseTableAt(lines, i);
    if (table) {
      out.push(table.block); i = table.next; continue;
    }
    var ordered = /^\s{0,6}[0-9]{1,9}[.)]\s+\S/.test(line);
    if (ordered || /^\s{0,6}[-*+]\s+\S/.test(line)) {
      var items = [], start = 1;
      while (i < lines.length) {
        var cur = lines[i];
        var im = ordered
          ? cur.match(/^(\s{0,6})([0-9]{1,9})[.)]\s+(.*)$/)
          : cur.match(/^(\s{0,6})[-*+]\s+(.*)$/);
        if (im) {
          if (ordered && !items.length) start = parseInt(im[2], 10);
          var itemText = ordered ? im[3] : im[2];
          var tm = itemText.match(
            /^\[([ xX])\]\s+(\S[\s\S]*)$/);
          var item = {
            level: Math.min(3, Math.floor(im[1].length / 2)),
            text: tm ? tm[2] : itemText };
          if (tm) {
            item.task = true;
            item.checked = tm[1] !== " ";
          }
          items.push(item);
          i++; continue;
        }
        if (items.length && /^\s{2,}\S/.test(cur) &&
            !isBlockStart(cur.trimStart())) {
          items[items.length - 1].text += "\n" + cur.trim();
          i++; continue;
        }
        break;
      }
      out.push({ type: "list", ordered: ordered,
        start: start, items: items });
      continue;
    }
    var para = [line]; i++;
    while (i < lines.length && lines[i].trim() &&
        !isBlockStart(lines[i]) && !parseTableAt(lines, i)) {
      para.push(lines[i]); i++;
    }
    out.push({ type: "paragraph", text: para.join("\n") });
  }
  return out;
}
/* rich-render:end */

/* Rich-text DOM: headings, quotes, lists, links, bold/italic
 * built from textContent / text nodes only — markup in a reply
 * stays inert words and only http/https hrefs (safeRichHref)
 * ever reach an anchor, always rel="noopener noreferrer". */
function appendRichInline(parent, tokens, prefix, codeClass) {
  tokens.forEach(function (t) {
    if (t.type === "code") {
      var c = document.createElement("code");
      c.className = codeClass; c.textContent = t.text;
      parent.appendChild(c);
    } else if (t.type === "link") {
      var a = document.createElement("a");
      a.className = prefix + "link";
      a.href = t.href; a.target = "_blank";
      a.rel = "noopener noreferrer";
      appendRichInline(a, t.children, prefix, codeClass);
      parent.appendChild(a);
    } else if (t.type === "del") {
      var sEl = document.createElement("s");
      sEl.className = prefix + "del";
      appendRichInline(sEl, t.children, prefix, codeClass);
      parent.appendChild(sEl);
    } else if (t.type === "strong" || t.type === "em") {
      var n = document.createElement(t.type);
      appendRichInline(n, t.children, prefix, codeClass);
      parent.appendChild(n);
    } else if (t.text) {
      parent.appendChild(document.createTextNode(t.text));
    }
  });
}
function appendRichBlocks(parent, text, prefix, codeClass) {
  parseRichBlocks(text).forEach(function (b) {
    if (b.type === "rule") {
      var hr = document.createElement("hr");
      hr.className = prefix + "rule";
      parent.appendChild(hr);
    } else if (b.type === "list") {
      var list = document.createElement(b.ordered ? "ol" : "ul");
      list.className = prefix + "list";
      if (b.ordered && b.start !== 1) list.start = b.start;
      b.items.forEach(function (item) {
        var li = document.createElement("li");
        li.className = prefix + "li" +
          (item.level ? " " + prefix + "li-" + item.level : "");
        if (item.task) {
          li.className += " " + prefix + "task" +
            (item.checked ? " " + prefix + "task-done" : "");
          var cb = document.createElement("input");
          cb.type = "checkbox";
          cb.className = prefix + "task-box";
          cb.disabled = true;
          cb.checked = !!item.checked;
          cb.setAttribute("aria-label",
            item.checked ? "Done" : "Not done");
          li.appendChild(cb);
        }
        applyTextDir(li, item.text);
        appendRichInline(li, parseRichInline(item.text),
          prefix, codeClass);
        list.appendChild(li);
      });
      parent.appendChild(list);
    } else if (b.type === "table") {
      var wrap = document.createElement("div");
      wrap.className = prefix + "table-wrap";
      var tbl = document.createElement("table");
      tbl.className = prefix + "table";
      function tableRow(cells, tag, cls) {
        var tr = document.createElement("tr");
        cells.forEach(function (cell, idx) {
          var td = document.createElement(tag);
          td.className = prefix + cls;
          applyTextDir(td, cell);
          if (b.align[idx]) td.style.textAlign = b.align[idx];
          appendRichInline(td, parseRichInline(cell),
            prefix, codeClass);
          tr.appendChild(td);
        });
        return tr;
      }
      var thead = document.createElement("thead");
      thead.appendChild(tableRow(b.header, "th", "th"));
      tbl.appendChild(thead);
      var tbody = document.createElement("tbody");
      b.rows.forEach(function (row) {
        tbody.appendChild(tableRow(row, "td", "td"));
      });
      tbl.appendChild(tbody);
      wrap.appendChild(tbl);
      parent.appendChild(wrap);
    } else {
      var tag = b.type === "heading" ? "h" + b.level
        : b.type === "quote" ? "blockquote" : "p";
      var node = document.createElement(tag);
      node.className = prefix + b.type;
      applyTextDir(node, b.text);
      if (b.type === "quote") {
        appendRichBlocks(node, b.text, prefix, codeClass);
      } else {
        appendRichInline(node, parseRichInline(b.text),
          prefix, codeClass);
      }
      parent.appendChild(node);
    }
  });
}

  /* Code rendering DOM: fenced blocks become a labelled,
   * horizontally scrolling <pre> with a Copy button; inline
   * code is styled. Every node is built with textContent /
   * text nodes only, so markup in a reply stays inert words. */
  function copyTextToClipboard(text, btn, feedback,
      resetLabel) {
    function done(ok) {
      btn.textContent = feedback(ok);
      setTimeout(function () {
        btn.textContent = resetLabel || "Copy";
      }, 2500);
    }
    function fallback() {
      try {
        var ta = document.createElement("textarea");
        ta.value = text;
        ta.setAttribute("readonly", "");
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        var ok = document.execCommand &&
          document.execCommand("copy");
        document.body.removeChild(ta);
        done(!!ok);
      } catch (e) { done(false); }
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(
        function () { done(true); }, fallback);
    } else {
      fallback();
    }
  }
  function copyCodeText(code, btn) {
    copyTextToClipboard(code, btn, copyFeedbackText);
  }
  /* Message copy: every entry gets a Copy button carrying its
   * raw words only. Deleted / attachment-only entries say so
   * in words (toast + button) instead of copying a tombstone
   * or a descriptor label. */
  function copyButton(entry) {
    var btn = el("button", "btn btn-ghost chat-copy-btn",
      "Copy");
    btn.type = "button";
    btn.setAttribute("aria-label", "Copy message text");
    btn.addEventListener("click", function () {
      var plan = copyEntryText(entry);
      if (!plan.ok) {
        toast(plan.note, "err");
        btn.textContent = "Nothing to copy";
        setTimeout(function () {
          btn.textContent = "Copy";
        }, 2500);
        return;
      }
      copyTextToClipboard(plan.text, btn,
        messageCopyFeedbackText);
    });
    return btn;
  }
  /* Message share: entries get a Share button only
   * where the browser really has a share sheet; it
   * shares the same raw words Copy carries. A cancelled
   * sheet is silent; a refused share names Copy. */
  function shareButton(entry) {
    if (!shareSupported(navigator)) return null;
    var btn = el("button", "btn btn-ghost chat-share-btn",
      "Share");
    btn.type = "button";
    btn.setAttribute("aria-label", "Share message text");
    btn.addEventListener("click", function () {
      var plan = copyEntryText(entry);
      if (!plan.ok) {
        toast(plan.note, "err");
        btn.textContent = "Nothing to share";
        setTimeout(function () {
          btn.textContent = "Share";
        }, 2500);
        return;
      }
      shareMessageText(navigator, plan.text).then(
        function (outcome) {
          if (outcome !== "failed" &&
              outcome !== "unavailable") return;
          toast("Share failed — use Copy instead", "err");
          btn.textContent = "Share failed";
          setTimeout(function () {
            btn.textContent = "Share";
          }, 2500);
        });
    });
    return btn;
  }
  /* Message deep link: synced entries get a Copy
   * link button carrying origin + pathname + hash
   * only (query dropped, so no credential can ride
   * it). Clicking also points the address bar at
   * the message, panels preserved. Queued,
   * undelivered, deleted and id-less entries get
   * no button — there is nothing honest to link. */
  function copyLinkButton(entry) {
    var id = msgDeepLinkEntryId(entry);
    if (!id) return null;
    var btn = el("button", "btn btn-ghost " +
      "chat-copy-link-btn", "Copy link");
    btn.type = "button";
    btn.setAttribute("aria-label",
      "Copy link to this message");
    btn.addEventListener("click", function () {
      var url = msgDeepLinkUrl(location.origin,
        location.pathname, panelNavStack, id);
      msgDeepLinkSet(id);
      copyTextToClipboard(url, btn,
        msgDeepLinkFeedback, "Copy link");
    });
    return btn;
  }

  /* Read aloud: Listen/Stop on Devon's text entries via the
   * browser speechSynthesis. One entry speaks at a time as a
   * sentence-chunk chain; a new Listen, Stop, navigation
   * (route/pagehide), or the entry leaving the transcript
   * cancels it. Unsupported browsers say so on the button. */
  var readAloudState = { btn: null, key: "", token: 0,
    adopted: false };
  function readAloudKey(entry, plan) {
    return (entry && entry.id ? String(entry.id) : "") +
      "|" + (plan ? plan.text.slice(0, 200) : "");
  }
  function resetListenButton(btn) {
    if (!btn) return;
    btn.textContent = readAloudButtonLabel(false,
      readAloudSupported(window));
    btn.setAttribute("aria-pressed", "false");
    btn.setAttribute("aria-label", "Listen to this message");
  }
  function stopReadAloud() {
    readAloudState.token += 1;
    var btn = readAloudState.btn;
    readAloudState.btn = null;
    readAloudState.key = "";
    resetListenButton(btn);
    if (readAloudSupported(window)) {
      try { window.speechSynthesis.cancel(); } catch (e) {}
    }
  }
  function listenButton(entry) {
    if (!entry || entry.role !== "devon") return null;
    var supported = readAloudSupported(window);
    var btn = el("button", "btn btn-ghost chat-listen-btn",
      readAloudButtonLabel(false, supported));
    btn.type = "button";
    btn.setAttribute("aria-pressed", "false");
    if (!supported) {
      btn.disabled = true;
      btn.title = "Read aloud is not supported " +
        "in this browser";
      btn.setAttribute("aria-label", btn.title);
      return btn;
    }
    btn.setAttribute("aria-label", "Listen to this message");
    var plan0 = readAloudPlan(entry);
    var key = readAloudKey(entry, plan0);
    if (readAloudState.btn &&
        readAloudState.key === key) {
      /* Transcript re-rendered mid-speech: adopt the fresh
       * button so Stop stays reachable. */
      readAloudState.btn = btn;
      readAloudState.adopted = true;
      btn.textContent = readAloudButtonLabel(true, true);
      btn.setAttribute("aria-pressed", "true");
      btn.setAttribute("aria-label",
        "Stop listening to this message");
    }
    btn.addEventListener("click", function () {
      if (readAloudState.btn === btn) {
        stopReadAloud();
        return;
      }
      var plan = readAloudPlan(entry);
      if (!plan.ok) {
        toast(plan.note, "err");
        btn.textContent = "Nothing to listen to";
        setTimeout(function () {
          if (readAloudState.btn !== btn) {
            resetListenButton(btn);
          }
        }, 2500);
        return;
      }
      stopReadAloud();
      var token = ++readAloudState.token;
      readAloudState.btn = btn;
      readAloudState.key = readAloudKey(entry, plan);
      btn.textContent = readAloudButtonLabel(true, true);
      btn.setAttribute("aria-pressed", "true");
      btn.setAttribute("aria-label",
        "Stop listening to this message");
      var index = 0;
      function speakNext() {
        if (token !== readAloudState.token) return;
        if (index >= plan.chunks.length) {
          stopReadAloud();
          return;
        }
        var utter = new window.SpeechSynthesisUtterance(
          plan.chunks[index]);
        index += 1;
        utter.onend = speakNext;
        utter.onerror = function (ev) {
          if (token !== readAloudState.token) return;
          var err = ev && ev.error;
          stopReadAloud();
          if (err !== "canceled" && err !== "interrupted") {
            toast("Read aloud failed in this browser.",
              "err");
          }
        };
        try {
          window.speechSynthesis.speak(utter);
        } catch (e) {
          stopReadAloud();
          toast("Read aloud failed in this browser.", "err");
        }
      }
      speakNext();
    });
    return btn;
  }
  window.addEventListener("pagehide", stopReadAloud);
  var longMsgExpanded = {};
  function expandLongMsg(entry) {
    var key = longMsgKey(entry);
    if (key) longMsgExpanded[key] = true;
    if (entry && entry._longMsgPaints)
      entry._longMsgPaints.forEach(function (p) { p(); });
    else if (entry && entry._longMsgPaint)
      entry._longMsgPaint();
  }
  function longMsgToggle(entry, body, text, suffix) {
    var plan = longMsgPlan(text);
    if (!plan.collapsible) return null;
    var baseKey = longMsgKey(entry);
    var key = longMsgKey(entry, suffix);
    var localOpen = false;
    var btn = el("button", "longmsgtoggle");
    btn.type = "button";
    function paint() {
      var open = key ? !!(longMsgExpanded[key] ||
        longMsgExpanded[baseKey]) : localOpen;
      body.classList.toggle("longmsg-collapsed", !open);
      btn.textContent = open ? plan.lessLabel :
        plan.moreLabel;
      btn.setAttribute("aria-expanded",
        open ? "true" : "false");
    }
    btn.onclick = function () {
      if (key) {
        if (longMsgExpanded[key] ||
            longMsgExpanded[baseKey]) {
          delete longMsgExpanded[key];
          delete longMsgExpanded[baseKey];
        } else {
          var keys = Object.keys(longMsgExpanded);
          if (keys.length >= 200)
            delete longMsgExpanded[keys[0]];
          longMsgExpanded[key] = true;
        }
      } else localOpen = !localOpen;
      paint();
    };
    if (entry && typeof entry === "object") {
      var paints = entry._longMsgPaints || [];
      paints.push(paint);
      try {
        Object.defineProperty(entry, "_longMsgPaints",
          { value: paints, configurable: true });
        Object.defineProperty(entry, "_longMsgPaint",
          { value: paint, configurable: true });
      } catch (e) {
        entry._longMsgPaints = paints;
        entry._longMsgPaint = paint;
      }
    }
    paint();
    return btn;
  }
  function applyTextDir(node, text) {
    if (!node) return;
    var dir = textDirPlan(text);
    if (dir) node.dir = dir;
    else if (node.removeAttribute)
      node.removeAttribute("dir");
  }
  function refreshTextDir() {
    var input = $("chat-input");
    if (input) applyTextDir(input, input.value);
  }
  function applyFramedDir(node, words, frame) {
    if (!node) return;
    var dir = framedDirPlan(words, frame);
    if (dir) node.dir = dir;
    else if (node.removeAttribute)
      node.removeAttribute("dir");
  }
  function paintQuoteLabel(label, quote) {
    if (!label) return;
    label.textContent = quoteLabel(quote, presenceSynced);
    var q = cleanQuote(quote);
    applyFramedDir(label, q && q.text, label.textContent);
  }
  function paintLightboxCaption(m) {
    var node = $("chat-lightbox-caption");
    if (!node) return;
    node.textContent = m ? lightboxCaption(m) : "";
    applyFramedDir(node, m && (m.caption || m.name),
      node.textContent);
  }
  function renderRichText(body, text) {
    applyTextDir(body, text);
    body.textContent = "";
    parseCodeSegments(text).forEach(function (seg) {
      if (seg.type === "code") {
        var wrap = el("div", "chat-codeblock");
        var head = el("div", "chat-codeblock-head");
        head.appendChild(el("span", "chat-codeblock-lang",
          codeBlockLabel(seg.lang)));
        var btn = el("button", "chat-codeblock-copy", "Copy");
        btn.type = "button";
        btn.setAttribute("aria-label",
          "Copy " + codeBlockLabel(seg.lang) + " code");
        (function (code, b) {
          b.addEventListener("click", function () {
            copyCodeText(code, b);
          });
        })(seg.code, btn);
        head.appendChild(btn);
        wrap.appendChild(head);
        var pre = el("pre", "chat-codeblock-pre");
        pre.appendChild(el("code", "", seg.code));
        wrap.appendChild(pre);
        body.appendChild(wrap);
      } else {
        appendRichBlocks(body, seg.text, "chat-rich-",
          "chat-inline-code");
      }
    });
  }

  /* Unread awareness DOM: read seq + opt-in notify
   * want synced through Devon (permission stays
   * per-browser). Permission is requested only from the
   * explicit toggle or Allow button, never unasked. */
  var CHAT_READ_KEY = "devon.web.chat.readseq";
  var CHAT_ANCHOR_KEY = "devon.web.chat.scrollanchor";
  var scrollAnchorPending = true, scrollAnchorTries = 0;
  var scrollAnchorTimer = null;
  var CHAT_NOTIFY_KEY = "devon.web.chat.notify";
  var unreadReadSeq = 0, unreadNotifyOn = false;
  var unreadLastCount = 0;
  var unreadLastBadge = -1;
  var unreadBaseTitle = document.title;
  try {
    unreadReadSeq = parseInt(
      localStorage.getItem(CHAT_READ_KEY) || "0", 10) || 0;
    unreadNotifyOn =
      localStorage.getItem(CHAT_NOTIFY_KEY) === "1";
  } catch (e) { /* read state just won't persist */ }
  function saveUnreadRead() {
    try {
      localStorage.setItem(CHAT_READ_KEY, String(unreadReadSeq));
    } catch (e) { /* ignore */ }
  }
  function unreadNear() {
    var log = $("chat-log");
    if (!log) return true;
    return unreadNearBottom(log.scrollTop, log.clientHeight,
      log.scrollHeight);
  }
  function unreadIsViewing() {
    var view = $("view-chat");
    return unreadViewing(document.hidden, unreadNear()) &&
      !(view && view.hidden);
  }
  function markUnreadRead() {
    var m = unreadMaxSeq(chatTranscript, chatSyncFloor);
    if (m > unreadReadSeq) {
      unreadReadSeq = m;
      saveUnreadRead();
      /* Viewing is reading everywhere: record
       * the advance so other devices clear
       * their unread count too. */
      readSeqRecord(m);
    }
  }
  function maybeNotifyUnread(count) {
    var supported = "Notification" in window;
    var perm = supported ? Notification.permission : "unsupported";
    if (unreadNotifyDecision(unreadNotifyOn, supported, perm,
        document.hidden, count) !== "show") return;
    /* Worker first: new Notification throws on Android
     * Chrome and in an installed iOS web app, which used
     * to swallow the notification whole on the very
     * phones it was enabled on. The constructor stays
     * only as the no-worker fallback. Body is count-only;
     * the open path is a bare path plus hash. */
    var opts = {
      body: count === 1 ? "1 new message"
        : count + " new messages",
      tag: "devon-unread",
      renotify: true,
      icon: "/icon-192.png",
      data: {path: notifyOpenPath("/#/chat") || "/"},
    };
    function viaConstructor() {
      try {
        var n = new Notification("Devon", opts);
        n.onclick = function () {
          window.focus();
          jumpToNew();
          n.close();
        };
      } catch (e) { /* badge/title still carry it */ }
    }
    var plan = notifyDeliveryPlan(
      "serviceWorker" in navigator &&
        typeof navigator.serviceWorker
          .getRegistration === "function",
      typeof Notification === "function");
    if (plan.via === "worker") {
      ensureMediaWorker().then(function () {
        return navigator.serviceWorker.getRegistration("/");
      }).then(function (reg) {
        if (reg &&
            typeof reg.showNotification === "function") {
          return reg.showNotification("Devon", opts);
        }
        if (plan.fallback) viaConstructor();
      }).catch(function () {
        if (plan.fallback) viaConstructor();
      });
    } else if (plan.via === "constructor") {
      viaConstructor();
    }
  }
  function paintUnreadBadge(count) {
    /* Installed-app icon badge (audit99 manifest):
     * same count as the title, exact, cleared at
     * zero -- the first paint clears any stale badge
     * an earlier session left. Missing/refused
     * Badging API (not installed, no permission)
     * never breaks refresh; title/jump still carry
     * it. Only repaint on change: refresh runs on
     * every scroll/focus/sync settle. */
    var n = unreadSeq(count);
    if (n === unreadLastBadge) return;
    unreadLastBadge = n;
    var plan = unreadBadgePlan(n,
      typeof navigator !== "undefined" &&
      typeof navigator.setAppBadge === "function" &&
      typeof navigator.clearAppBadge === "function");
    try {
      var done = plan.action === "set"
        ? navigator.setAppBadge(plan.count)
        : plan.action === "clear"
          ? navigator.clearAppBadge() : null;
      if (done && typeof done.catch === "function") {
        done.catch(function () { /* badge refused */ });
      }
    } catch (e) { /* badge is best-effort */ }
  }
  function refreshUnread(notify) {
    announceNewMessages();
    if (unreadIsViewing()) markUnreadRead();
    var count = unreadCount(chatTranscript, unreadReadSeq,
      chatSyncFloor);
    var btn = $("chat-jump-new");
    if (btn) {
      var jumpPlan = jumpButtonPlan(count, unreadNear());
      btn.hidden = !jumpPlan.show;
      btn.textContent = jumpPlan.label;
      btn.title = readSeqSyncError || "";
    }
    document.title = unreadTitle(unreadBaseTitle, count);
    paintUnreadBadge(count);
    if (notify && count > unreadLastCount) {
      maybeNotifyUnread(count);
    }
    unreadLastCount = count;
    return count;
  }
  function scrollAnchorRowList() {
    var log = $("chat-log");
    if (!log || !log.getBoundingClientRect) return [];
    var logRect = log.getBoundingClientRect(), rows = [];
    chatTranscript.forEach(function (e) {
      if (!e || !e.id || !e._node ||
          !e._node.getBoundingClientRect) return;
      var r = e._node.getBoundingClientRect();
      rows.push({id: e.id,
        top: r.top - logRect.top + log.scrollTop,
        height: r.height});
    });
    return rows;
  }
  function saveScrollAnchor() {
    if (scrollAnchorPending) return;
    var log = $("chat-log");
    if (!log) return;
    var plan = scrollAnchorPlan(scrollAnchorRowList(),
      log.scrollTop, unreadNear());
    try {
      if (plan) localStorage.setItem(CHAT_ANCHOR_KEY,
        JSON.stringify(plan));
      else localStorage.removeItem(CHAT_ANCHOR_KEY);
    } catch (e) { /* place just won't persist */ }
  }
  function scheduleScrollAnchorSave() {
    if (scrollAnchorTimer) clearTimeout(scrollAnchorTimer);
    scrollAnchorTimer = setTimeout(saveScrollAnchor, 200);
  }
  function restoreScrollAnchor() {
    if (!scrollAnchorPending) return;
    var log = $("chat-log");
    if (!log) return;
    var saved = null;
    try {
      saved = cleanScrollAnchor(
        localStorage.getItem(CHAT_ANCHOR_KEY));
    } catch (e) { /* no anchor to restore */ }
    if (!saved) { scrollAnchorPending = false; return; }
    var top = scrollAnchorRestore(saved,
      scrollAnchorRowList());
    if (top === null) {
      /* Entry not rendered yet (sync may still bring
       * it); after a few renders a vanished anchor is
       * dropped instead of blocking saves forever. */
      if (++scrollAnchorTries > 3) {
        scrollAnchorPending = false;
        try {
          localStorage.removeItem(CHAT_ANCHOR_KEY);
        } catch (e) { /* ignore */ }
      }
      return;
    }
    log.scrollTop = top;
    scrollAnchorPending = false;
  }
  function jumpToNew() {
    var log = $("chat-log");
    if (log) log.scrollTop = log.scrollHeight;
    scrollAnchorPending = false;
    saveScrollAnchor();
    markUnreadRead();
    refreshUnread(false);
  }
  function syncNotifyToggle() {
    var box = $("chat-notify"), status = $("chat-notify-status");
    var allow = $("chat-notify-allow");
    var supported = "Notification" in window;
    var perm = supported ? Notification.permission : "unsupported";
    /* The box is the synced want; the status line
     * carries this browser's permission truth. */
    if (box) box.checked = unreadNotifyOn;
    if (allow) {
      allow.hidden = !(unreadNotifyOn && supported &&
        perm === "default");
    }
    if (status) {
      status.textContent = notifySyncStatus(
        unreadNotifyOn, supported, perm) +
        (notifyWantSyncError
          ? " " + notifyWantSyncError : "");
    }
  }
  function wireUnread() {
    var btn = $("chat-jump-new");
    if (btn) btn.addEventListener("click", jumpToNew);
    var log = $("chat-log");
    if (log) log.addEventListener("scroll", function () {
      /* Every scroll: up reveals Back to latest, down
       * to the bottom hides it and marks read. The
       * reading place is kept (debounced) so a reload
       * returns here instead of the latest. */
      refreshUnread(false);
      scheduleScrollAnchorSave();
    });
    document.addEventListener("visibilitychange", function () {
      if (!document.hidden) refreshUnread(false);
    });
    window.addEventListener("focus", function () {
      refreshUnread(false);
    });
    if ("serviceWorker" in navigator &&
        navigator.serviceWorker.addEventListener) {
      navigator.serviceWorker.addEventListener(
        "message", function (ev) {
          if (ev.data &&
              ev.data.type ===
                "devon-notification-open") {
            window.focus();
            jumpToNew();
          }
        });
    }
    notifyWantAppliers.push(function (want) {
      unreadNotifyOn = want;
      syncNotifyToggle();
    });
    readSeqAppliers.push(function (seq) {
      /* A synced read from another device
       * clears this browser's unread too;
       * it never moves this browser back. */
      if (seq > unreadReadSeq) {
        unreadReadSeq = seq;
        saveUnreadRead();
      }
      refreshUnread(false);
    });
    var box = $("chat-notify");
    if (box) box.addEventListener("change", function () {
      /* Ticking records the want everywhere; the
       * permission prompt only gates this browser,
       * so a dismissed prompt leaves the want on
       * with an Allow button to retry here. */
      var want = box.checked;
      notifyWantRecord(want);
      if (want && "Notification" in window &&
          Notification.permission === "default") {
        Notification.requestPermission()
          .then(syncNotifyToggle)
          .catch(syncNotifyToggle);
      }
    });
    var allow = $("chat-notify-allow");
    if (allow) allow.addEventListener("click", function () {
      if ("Notification" in window &&
          Notification.permission === "default") {
        Notification.requestPermission()
          .then(syncNotifyToggle)
          .catch(syncNotifyToggle);
      }
    });
    notifyWantApply();
    syncNotifyToggle();
    readSeqApply();
    refreshUnread(false);
  }


  /* transcript-search:start — pure search logic, node-tested by
   * extraction. Search covers only the retained transcript window
   * kept in this browser (synced entries from other devices
   * included); it never claims to search Devon's memory or
   * aged-out/cleared history. Matching is plain case-insensitive
   * substring over message text, attachment captions and
   * attachment names — no regex, so a query is always literal. */
  function searchQuery(raw) {
    return String(raw === undefined || raw === null ? "" : raw)
      .trim().slice(0, 200);
  }
  function entrySearchFields(entry, presenceRaw) {
    var fields = [];
    if (!entry) return fields;
    if (typeof entry.text === "string" && entry.text) {
      fields.push({ field: "text", text: entry.text });
    }
    var list = Array.isArray(entry.attachments) &&
      entry.attachments.length ? entry.attachments
      : (entry.media ? [entry.media] : []);
    list.forEach(function (m) {
      if (!m) return;
      if (m.caption) {
        fields.push({ field: "caption", text: String(m.caption) });
      }
      if (m.name) {
        fields.push({ field: "attachment", text: String(m.name) });
      }
    });
    if ((entry.role === "you" ||
          entry.role === "user") &&
        entry.deleted !== true &&
        entry.queued !== true &&
        entry.undelivered !== true &&
        typeof deviceLabelFor === "function") {
      var sentName = deviceLabelFor(entry.sent_device,
        presenceRaw);
      if (sentName) {
        fields.push({ field: "device",
          text: "sent on " + sentName });
      }
    }
    return fields;
  }
  function findTranscriptMatches(entries, rawQuery,
    presenceRaw) {
    var q = searchQuery(rawQuery);
    if (!q || !Array.isArray(entries)) return [];
    var needle = q.toLowerCase(), out = [];
    entries.forEach(function (entry, index) {
      var fields = entrySearchFields(entry, presenceRaw),
      hit = null;
      for (var i = 0; i < fields.length; i++) {
        if (fields[i].text.toLowerCase().indexOf(needle) >= 0) {
          hit = fields[i].field;
          break;
        }
      }
      if (hit) {
        out.push({ index: index,
          id: entry && entry.id ? entry.id : null, field: hit });
      }
    });
    return out;
  }
  function highlightParts(text, rawQuery) {
    var s = String(text === undefined || text === null ? "" : text);
    var q = searchQuery(rawQuery);
    if (!q || !s) return [{ text: s, match: false }];
    var hay = s.toLowerCase(), needle = q.toLowerCase();
    var parts = [], pos = 0, hits = 0;
    while (hits < 50) {
      var at = hay.indexOf(needle, pos);
      if (at < 0) break;
      if (at > pos) parts.push({ text: s.slice(pos, at), match: false });
      parts.push({ text: s.slice(at, at + q.length), match: true });
      pos = at + q.length;
      hits++;
    }
    if (pos < s.length) {
      parts.push({ text: s.slice(pos), match: false });
    }
    return parts.length ? parts : [{ text: s, match: false }];
  }
  function searchStatusText(rawQuery, matchCount, total) {
    var q = searchQuery(rawQuery);
    var note = " Search covers only the " + total +
      " message(s) kept in this browser's retained transcript " +
      "window (synced entries included) — older or cleared " +
      "messages are not searched.";
    if (!q) return "Search the transcript kept here." + note;
    if (!matchCount) return "No matches for \"" + q + "\"." + note;
    return matchCount + " matching message(s) for \"" + q + "\"." + note;
  }
  /* transcript-search:end */

/* search-filters:start — pure search-filter logic,
 * node-tested by extraction; identical in both UIs.
 * Filters compose with the text query (AND): role
 * (all / mine / Devon's), has-media, saved only,
 * pinned only, and a date range (today / yesterday /
 * last 7 days / custom from-to). With no query,
 * active filters alone browse the retained window;
 * with neither, there is no search. Saved/pinned
 * match by entry id against the ids the UI passes in
 * (the visible saved/pin lists) — an entry with no id
 * can never be saved or pinned. Dates are calendar
 * days in the chat timezone the server reports, else
 * this browser's timezone; an entry with no recorded
 * time or no sequence number never matches a date
 * filter, and the status line says so. Junk filter
 * shapes read as no filter. Counts stay honest: only
 * the retained window. */
function cleanSearchDay(raw) {
  if (typeof raw !== "string") return "";
  var day = raw.trim();
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return "";
  var d = new Date(day + "T00:00:00Z");
  if (isNaN(d.getTime()) ||
      d.toISOString().slice(0, 10) !== day) return "";
  return day;
}
function cleanSearchFilters(raw) {
  var f = { role: "all", media: false, saved: false,
    pinned: false, date: "all", from: "", to: "" };
  if (!raw || typeof raw !== "object") return f;
  if (raw.role === "you" || raw.role === "devon") {
    f.role = raw.role;
  }
  f.media = raw.media === true;
  f.saved = raw.saved === true;
  f.pinned = raw.pinned === true;
  if (raw.date === "today" || raw.date === "yesterday" ||
      raw.date === "week" || raw.date === "custom") {
    f.date = raw.date;
  }
  f.from = cleanSearchDay(raw.from);
  f.to = cleanSearchDay(raw.to);
  if (f.from && f.to && f.from > f.to) {
    var swap = f.from; f.from = f.to; f.to = swap;
  }
  return f;
}
function searchDateActive(raw) {
  var f = cleanSearchFilters(raw);
  if (f.date === "custom") return !!(f.from || f.to);
  return f.date !== "all";
}
function searchFiltersActive(raw) {
  var f = cleanSearchFilters(raw);
  return f.role !== "all" || f.media || f.saved ||
    f.pinned || searchDateActive(f);
}
function searchDateLabel(raw) {
  var f = cleanSearchFilters(raw);
  if (f.date === "today") return "today";
  if (f.date === "yesterday") return "yesterday";
  if (f.date === "week") return "last 7 days";
  if (f.date === "custom") {
    if (f.from && f.to) return f.from + " to " + f.to;
    if (f.from) return "from " + f.from;
    if (f.to) return "until " + f.to;
  }
  return "";
}
function searchFilterLabel(raw) {
  var f = cleanSearchFilters(raw), parts = [];
  if (f.role === "you") parts.push("from you");
  if (f.role === "devon") parts.push("from Devon");
  if (f.media) parts.push("with media");
  if (f.saved) parts.push("saved only");
  if (f.pinned) parts.push("pinned only");
  var when = searchDateLabel(f);
  if (when) parts.push(when);
  return parts.join(", ");
}
function searchDayOf(ts, tz) {
  if (typeof ts !== "number" || !isFinite(ts) ||
      ts <= 0 || ts >= 4102444800) return "";
  var opts = { year: "numeric", month: "2-digit",
    day: "2-digit" };
  if (typeof tz === "string" && tz.trim() &&
      tz.trim().length <= 80) {
    try {
      new Intl.DateTimeFormat("en",
        { timeZone: tz.trim() });
      opts.timeZone = tz.trim();
    } catch (e) { /* fall back to browser timezone */ }
  }
  var parts = {};
  try {
    new Intl.DateTimeFormat("en-GB", opts)
      .formatToParts(new Date(ts * 1000))
      .forEach(function (p) { parts[p.type] = p.value; });
  } catch (e) { return ""; }
  if (!parts.year || !parts.month || !parts.day) return "";
  return parts.year + "-" + parts.month + "-" + parts.day;
}
function searchDayShift(day, delta) {
  var d = new Date(day + "T00:00:00Z");
  if (isNaN(d.getTime())) return "";
  return new Date(d.getTime() + delta * 86400000)
    .toISOString().slice(0, 10);
}
function searchDateRange(raw, nowTs, tz) {
  var f = cleanSearchFilters(raw);
  if (!searchDateActive(f)) return null;
  if (f.date === "custom") {
    return { from: f.from, to: f.to };
  }
  var today = searchDayOf(
    (typeof nowTs === "number" && nowTs > 0)
      ? nowTs : Date.now() / 1000, tz);
  if (!today) return null;
  if (f.date === "today") return { from: today, to: today };
  if (f.date === "yesterday") {
    var y = searchDayShift(today, -1);
    return { from: y, to: y };
  }
  return { from: searchDayShift(today, -6), to: today };
}
function entryMatchesSearchDate(entry, raw, nowTs, tz) {
  var range = searchDateRange(raw, nowTs, tz);
  if (!range) return true;
  if (!entry || typeof entry.seq !== "number" ||
      !(entry.seq > 0 && isFinite(entry.seq) && entry.seq <= 9007199254740991)) return false;
  var day = searchDayOf(entry.ts, tz);
  if (!day) return false;
  if (range.from && day < range.from) return false;
  if (range.to && day > range.to) return false;
  return true;
}
function searchDateZoneNote(raw, tz) {
  if (!searchDateActive(raw)) return "";
  var zone = "";
  if (typeof tz === "string" && tz.trim() &&
      tz.trim().length <= 80) {
    try {
      new Intl.DateTimeFormat("en",
        { timeZone: tz.trim() });
      zone = tz.trim();
    } catch (e) { zone = ""; }
  }
  return " Dates are calendar days in " +
    (zone ? "the chat timezone (" + zone + ")"
      : "this browser's timezone") +
    "; messages with no recorded time or no sequence " +
    "number never match a date filter.";
}
function searchIdSet(list) {
  var set = Object.create(null), setCount = 0;
  /* Clean before cap: junk, bad-id or duplicate
   * ids must never evict the honest saved/pinned
   * id from the search filter. */
  (Array.isArray(list) ? list : [])
    .forEach(function (item) {
      if (setCount >= 1000) return;
      var id = typeof item === "string" ? item
        : (item && typeof item.id === "string"
          ? item.id : null);
      if (id && /^[A-Za-z0-9_-]{1,128}$/.test(id) &&
          !set[id]) {
        set[id] = true;
        setCount += 1;
      }
    });
  return set;
}
function entryMatchesSearchFilters(entry, raw, savedIds,
    pinnedIds, nowTs, tz) {
  var f = cleanSearchFilters(raw);
  if (!entry) return false;
  var role = entry.role === "user" ? "you" : entry.role;
  if (f.role !== "all" && role !== f.role) return false;
  if (f.media) {
    var has = (Array.isArray(entry.attachments) &&
      entry.attachments.length > 0) || !!entry.media;
    if (!has) return false;
  }
  if (f.saved && !(entry.id &&
      searchIdSet(savedIds)[entry.id])) return false;
  if (f.pinned && !(entry.id &&
      searchIdSet(pinnedIds)[entry.id])) return false;
  if (!entryMatchesSearchDate(entry, f, nowTs, tz)) {
    return false;
  }
  return true;
}
function findFilteredMatches(entries, rawQuery, rawFilters,
    savedIds, pinnedIds, nowTs, tz, presenceRaw) {
  var q = searchQuery(rawQuery);
  var f = cleanSearchFilters(rawFilters);
  if (!Array.isArray(entries) ||
      (!q && !searchFiltersActive(f))) return [];
  var needle = q.toLowerCase(), out = [];
  entries.forEach(function (entry, index) {
    if (!entryMatchesSearchFilters(entry, f, savedIds,
        pinnedIds, nowTs, tz)) return;
    if (!q) {
      out.push({ index: index,
        id: entry && entry.id ? entry.id : null,
        field: "filter" });
      return;
    }
    var fields = entrySearchFields(entry, presenceRaw),
      hit = null;
    for (var i = 0; i < fields.length; i++) {
      if (fields[i].text.toLowerCase()
          .indexOf(needle) >= 0) {
        hit = fields[i].field;
        break;
      }
    }
    if (hit) {
      out.push({ index: index,
        id: entry && entry.id ? entry.id : null,
        field: hit });
    }
  });
  return out;
}
function searchFilterStatusText(rawQuery, rawFilters,
    matchCount, total, tz) {
  var q = searchQuery(rawQuery);
  var label = searchFilterLabel(rawFilters);
  if (!label) {
    return searchStatusText(q, matchCount, total);
  }
  var note = " Search covers only the " + total +
    " message(s) kept in this browser's retained " +
    "transcript window (synced entries included) — " +
    "older or cleared messages are not searched." +
    searchDateZoneNote(rawFilters, tz);
  var what = q ? "\"" + q + "\" (" + label + ")"
    : label;
  if (!matchCount) {
    return "No matches for " + what + "." + note;
  }
  return matchCount + " matching message(s) for " +
    what + "." + note;
}
/* search-filters:end */

/* searchcurrent:start — pure logic, identical in both UIs.
 * The current search match follows its entry id across a
 * transcript rebuild, so a match inserted or removed before
 * it never silently moves the outline to a different
 * message. If the current match is gone, the nearest
 * surviving neighbour (next, else previous) becomes
 * current; id-less legacy matches keep a clamped index. */
function searchCurrentPlan(oldMatches,oldPos,newMatches){
  var next=Array.isArray(newMatches)?newMatches:[];
  if(!next.length)return -1;
  var pos=(typeof oldPos==="number"&&isFinite(oldPos))?
    Math.floor(oldPos):-1;
  if(pos<0)return -1;
  var prev=Array.isArray(oldMatches)?oldMatches:[];
  if(pos>=prev.length)return Math.min(pos,next.length-1);
  var byId={},i,id;
  for(i=0;i<next.length;i++){
    id=next[i]&&typeof next[i].id==="string"?
      next[i].id:null;
    if(id&&!(id in byId))byId[id]=i;}
  function lookup(m){
    return (m&&typeof m.id==="string"&&m.id in byId)?
      byId[m.id]:-1;}
  if(!prev[pos]||typeof prev[pos].id!=="string")
    return Math.min(pos,next.length-1);
  var hit=lookup(prev[pos]);
  if(hit>=0)return hit;
  for(i=pos+1;i<prev.length;i++){
    hit=lookup(prev[i]);if(hit>=0)return hit;}
  for(i=Math.min(pos,prev.length)-1;i>=0;i--){
    hit=lookup(prev[i]);if(hit>=0)return hit;}
  return Math.min(pos,next.length-1);}
/* searchcurrent:end */

/* entryfocus:start — pure logic, identical in both UIs.
 * The focused entry action button keeps its identity
 * (entry id + action) across a transcript rebuild, so a
 * sync change never drops keyboard focus to the page
 * body. If that exact action is gone but the entry
 * remains, focus lands on the same entry's first
 * remaining action — never another entry's button.
 * Anchors (rich-text links, media downloads) keep theirs
 * too: identity is a hash of the href / file name, never
 * the words, and never a per-fetch blob URL. */
var ENTRY_FOCUS_ACTIONS = ["reply", "copy", "copy-link",
  "listen", "cancel-queued", "edit", "edit-save",
  "edit-cancel", "delete", "pin", "save", "remind",
  "thread", "media-open", "audio-speed"];
function entryFocusAction(className, text, emoji) {
  var tokens = typeof className === "string"
    ? className.split(/\s+/) : [];
  function has(t) { return tokens.indexOf(t) >= 0; }
  var label = typeof text === "string" ? text.trim() : "";
  if (has("chat-reply-btn") || has("reply")) return "reply";
  if (has("chat-copy-link-btn") || has("copylinkbtn"))
    return "copy-link";
  if (has("chat-copy-btn") || has("copybtn")) return "copy";
  if (has("chat-listen-btn") || has("listenbtn"))
    return "listen";
  if (has("chat-cancel-queued") || has("cancelqueued"))
    return "cancel-queued";
  if (has("chat-edit-btn") || has("editbtn")) {
    if (label === "Save edit") return "edit-save";
    if (label === "Cancel") return "edit-cancel";
    return "edit";
  }
  if (has("chat-delete-btn") || has("deletebtn"))
    return "delete";
  if (has("chat-pin-btn") || has("pinbtn")) return "pin";
  if (has("chat-save-btn") || has("savebtn")) return "save";
  if (has("chat-remind-btn") || has("remindbtn"))
    return "remind";
  if (has("chat-thread-btn") || has("threadbtn"))
    return "thread";
  if (has("chat-media-open") || has("mediaopen"))
    return "media-open";
  if (has("audiospeedbtn")) return "audio-speed";
  if (has("chat-react-btn") || has("reactbtn")) {
    return typeof emoji === "string" && emoji &&
      emoji.length <= 16 ? "react:" + emoji : null;
  }
  return null;
}
function entryFocusAnchorAction(className, identity,
                                occurrence) {
  var tokens = typeof className === "string"
    ? className.split(" ") : [];
  function has(t) { return tokens.indexOf(t) >= 0; }
  var kind = null;
  if (has("chat-rich-link") || has("richlink"))
    kind = "link";
  else if (has("chat-media-download") ||
           has("mediadownload"))
    kind = "download";
  if (!kind || typeof identity !== "string" ||
      !identity || identity.length > 4096)
    return null;
  if (typeof occurrence !== "number" ||
      occurrence !== Math.floor(occurrence) ||
      occurrence < 0 || occurrence > 999)
    return null;
  var hash = 2166136261;
  for (var i = 0; i < identity.length; i++) {
    hash ^= identity.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  var hex = (hash >>> 0).toString(16);
  while (hex.length < 8) hex = "0" + hex;
  return kind + ":" + hex + ":" + occurrence;
}
function entryFocusAnchorValid(action) {
  if (typeof action !== "string") return false;
  var parts = action.split(":");
  if (parts.length !== 3) return false;
  if (parts[0] !== "link" && parts[0] !== "download")
    return false;
  if (parts[1].length !== 8) return false;
  for (var i = 0; i < 8; i++) {
    if ("0123456789abcdef".indexOf(parts[1][i]) < 0)
      return false;
  }
  if (!parts[2] || parts[2].length > 3) return false;
  if (parts[2].length > 1 && parts[2][0] === "0")
    return false;
  for (var j = 0; j < parts[2].length; j++) {
    if ("0123456789".indexOf(parts[2][j]) < 0)
      return false;
  }
  return true;
}
function entryFocusKey(id, action) {
  if (typeof id !== "string" ||
      !/^[A-Za-z0-9_-]{1,128}$/.test(id)) return null;
  if (ENTRY_FOCUS_ACTIONS.indexOf(action) >= 0)
    return id + "|" + action;
  if (typeof action === "string" &&
      action.indexOf("react:") === 0 &&
      action.length > 6 && action.length <= 22)
    return id + "|" + action;
  if (entryFocusAnchorValid(action))
    return id + "|" + action;
  return null;
}
function entryFocusPlan(savedKey, entries, availableKeys) {
  if (typeof savedKey !== "string" ||
      !Array.isArray(entries) ||
      !Array.isArray(availableKeys)) return null;
  var cut = savedKey.indexOf("|");
  if (cut <= 0) return null;
  var id = savedKey.slice(0, cut);
  var action = savedKey.slice(cut + 1);
  if (entryFocusKey(id, action) !== savedKey) return null;
  var alive = entries.some(function (e) {
    return e && e.id === id && !e.deleted;
  });
  if (!alive) return null;
  if (availableKeys.indexOf(savedKey) >= 0) return savedKey;
  for (var i = 0; i < availableKeys.length; i++) {
    var k = availableKeys[i];
    if (typeof k === "string" &&
        k.indexOf(id + "|") === 0 &&
        entryFocusKey(id, k.slice(id.length + 1)) === k)
      return k;
  }
  return null;
}
/* entryfocus:end */
/* deletefocus:start — pure delete focus-return
 * logic, node-tested by extraction, identical
 * in both UIs. Deleting your own message disabled
 * the focused Delete button (dropping focus to the
 * page body) and the rebuild left a wordless
 * tombstone, for which entryFocusPlan invents no
 * focus -- a keyboard user tabbed from the top to
 * get back, and a failed delete left focus on the
 * body though the button returned. When Delete
 * held focus and focus is now on the body, a
 * deleted entry lands focus on the next surviving
 * entry's first action (else the previous one's,
 * else the composer) and a failed delete returns
 * it to Delete; focus moved during the flight is
 * never stolen and junk never moves focus. */
function deleteNeighbourKey(deletedId, entries,
                            availableKeys) {
  if (typeof deletedId !== "string" ||
      !Array.isArray(entries) ||
      !Array.isArray(availableKeys)) return null;
  if (!entryFocusKey(deletedId, "delete"))
    return null;
  var pos = -1;
  for (var i = 0; i < entries.length; i++) {
    if (entries[i] && entries[i].id === deletedId) {
      pos = i;
      break;
    }
  }
  if (pos < 0) return null;
  function firstKey(entry) {
    if (!entry || entry.deleted ||
        typeof entry.id !== "string") return null;
    for (var j = 0; j < availableKeys.length; j++) {
      var k = availableKeys[j];
      if (typeof k === "string" &&
          k.indexOf(entry.id + "|") === 0 &&
          entryFocusKey(entry.id,
            k.slice(entry.id.length + 1)) === k)
        return k;
    }
    return null;
  }
  for (var n = pos + 1; n < entries.length; n++) {
    var fwd = firstKey(entries[n]);
    if (fwd) return fwd;
  }
  for (var p = pos - 1; p >= 0; p--) {
    var back = firstKey(entries[p]);
    if (back) return back;
  }
  return null;
}
function deleteFocusPlan(focused, outcome, focusNow,
                         neighbourKey) {
  if (focused !== "delete" || focusNow !== "body")
    return "";
  if (outcome === "failed") return "delete";
  if (outcome !== "deleted") return "";
  if (typeof neighbourKey === "string") {
    var cut = neighbourKey.indexOf("|");
    if (cut > 0 &&
        entryFocusKey(neighbourKey.slice(0, cut),
          neighbourKey.slice(cut + 1)) ===
          neighbourKey)
      return neighbourKey;
  }
  return "composer";
}
/* deletefocus:end */
/* modalfocus:start — pure modal focus logic,
 * node-tested by extraction, identical in both
 * UIs. Settings and Keyboard-shortcuts declared
 * aria-modal but Tab walked straight out into the
 * page behind (only the lightbox trapped Tab),
 * and closing Settings dropped keyboard focus to
 * the page body with no opener captured. The tab
 * plan wraps at the dialog edges and pulls focus
 * back in when it is not on a dialog control;
 * mid-dialog Tab stays the browser's own. The
 * return plan goes back to the opener (else a
 * named fallback) only when focus was inside the
 * dialog or on the body; focus the user already
 * moved elsewhere is never stolen and junk never
 * moves focus. */
function modalTabPlan(count, index, shift) {
  if (typeof count !== "number" ||
      !isFinite(count) || count < 1 ||
      Math.floor(count) !== count)
    return -1;
  if (typeof index !== "number" ||
      !isFinite(index) ||
      Math.floor(index) !== index ||
      index < -1 || index >= count)
    return -1;
  if (shift !== true && shift !== false)
    return -1;
  if (index === -1) return shift ? count - 1 : 0;
  if (!shift && index === count - 1) return 0;
  if (shift && index === 0) return count - 1;
  return -1;
}
function modalReturnPlan(hasOpener, focusWhere) {
  if (focusWhere !== "inside" &&
      focusWhere !== "body")
    return "";
  return hasOpener === true ? "opener" : "fallback";
}
/* modalfocus:end */


  /* Transcript search DOM: highlights are <mark> elements built
   * from textContent/text nodes only — message text and the
   * query are never parsed as HTML. Jump scrolls the matching
   * entry into view in its transcript context and outlines it. */
  var searchMatches = [], searchPos = -1, searchPainted = [];
  function linkEntryNode(entry, row, bubble, body, displayText) {
    if (!entry) return;
    Object.defineProperty(entry, "_node",
      { value: row, configurable: true });
    Object.defineProperty(entry, "_bubble",
      { value: bubble, configurable: true });
    if (body) {
      Object.defineProperty(entry, "_body",
        { value: body, configurable: true });
      Object.defineProperty(entry, "_displayText",
        { value: displayText, configurable: true });
    }
  }
  function paintHighlighted(node, text, q) {
    node.textContent = "";
    highlightParts(text, q).forEach(function (p) {
      if (p.match) {
        node.appendChild(el("mark", "chat-search-mark", p.text));
      } else {
        node.appendChild(document.createTextNode(p.text));
      }
    });
  }
  function clearSearchPaint() {
    searchPainted.forEach(function (rec) {
      if (rec.line && rec.line.parentNode) {
        rec.line.parentNode.removeChild(rec.line);
      }
    });
    searchPainted = [];
    chatTranscript.forEach(function (e) {
      if (e._body && typeof e._displayText === "string") {
        renderRichText(e._body, e._displayText);
        if (e._bubble && e.id) {
          tagEntryFocus(e._bubble, e.id);
        }
      }
      if (e._node) e._node.classList.remove("chat-search-current");
    });
  }
  function currentSearchFilters() {
    var role = $("chat-search-role");
    var media = $("chat-search-media");
    var saved = $("chat-search-saved");
    var pinned = $("chat-search-pinned");
    var when = $("chat-search-date");
    var from = $("chat-search-from");
    var to = $("chat-search-to");
    var custom = !!(when && when.value === "custom");
    [from, to].forEach(function (input) {
      if (input) input.hidden = !custom;
    });
    return cleanSearchFilters({
      role: role ? role.value : "all",
      media: !!(media && media.checked),
      saved: !!(saved && saved.checked),
      pinned: !!(pinned && pinned.checked),
      date: when ? when.value : "all",
      from: from ? from.value : "",
      to: to ? to.value : "" });
  }
  function searchStatusLine(q) {
    var status = $("chat-search-status");
    if (!status) return;
    var prefix = searchMatches.length && searchPos >= 0
      ? "Match " + (searchPos + 1) + " of " +
        searchMatches.length + ". " : "";
    status.textContent = prefix +
      searchFilterStatusText(q, currentSearchFilters(),
        searchMatches.length, chatTranscript.length,
        chatTimezone);
  }
  function applyTranscriptSearch(jumpFirst) {
    var input = $("chat-search");
    var q = searchQuery(input ? input.value : "");
    stashEntryFocus();
    clearSearchPaint();
    var filters = currentSearchFilters();
    var prevMatches = searchMatches, prevPos = searchPos;
    searchMatches = findFilteredMatches(chatTranscript, q,
      filters, visibleSaved(chatSaved, chatSyncFloor),
      visiblePins(chatPins, chatSyncFloor),
      Date.now() / 1000, chatTimezone, presenceSynced);
    if (typeof searchDeepLinkMirror === "function") {
      searchDeepLinkMirror();
    }
    if (!q && !searchFiltersActive(filters)) {
      searchPos = -1; searchStatusLine(q);
      restoreEntryFocus();
      return;
    }
    searchPos = jumpFirst
      ? (searchMatches.length ? 0 : -1)
      : searchCurrentPlan(prevMatches, prevPos,
          searchMatches);
    searchMatches.forEach(function (m) {
      var e = chatTranscript[m.index];
      if (!e) return;
      if (e._body && typeof e._displayText === "string" &&
          highlightParts(e._displayText, q).some(function (p) {
            return p.match;
          })) {
        paintHighlighted(e._body, e._displayText, q);
      }
      if (!q) return;
      var needle = q.toLowerCase();
      var fields = entrySearchFields(e, presenceSynced)
        .filter(function (f) {
        return f.field !== "text" &&
          f.text.toLowerCase().indexOf(needle) >= 0;
      });
      if (fields.length && e._bubble) {
        var line = el("div", "chat-search-line");
        fields.forEach(function (f, i) {
          if (i) line.appendChild(document.createTextNode(" · "));
          var span = el("span", "");
          paintHighlighted(span, f.text, q);
          line.appendChild(span);
        });
        e._bubble.appendChild(line);
        searchPainted.push({ entry: e, line: line });
      }
    });
    if (searchPos >= 0 && searchMatches.length) {
      markSearchCurrent(jumpFirst);
    }
    searchStatusLine(q);
    restoreEntryFocus();
    if (typeof searchDeepLinkMirror === "function") {
      searchDeepLinkMirror();
    }
  }
  function markSearchCurrent(scroll) {
    chatTranscript.forEach(function (e) {
      if (e._node) e._node.classList.remove("chat-search-current");
    });
    var m = searchMatches[searchPos];
    var e = m && chatTranscript[m.index];
    if (e && e._node) {
      expandLongMsg(e);
      e._node.classList.add("chat-search-current");
      if (scroll && e._node.scrollIntoView) {
        e._node.scrollIntoView({ block: "center",
          behavior: jumpBehavior() });
      }
    }
  }
  function jumpTranscriptSearch(delta) {
    if (!searchMatches.length) return;
    searchPos = (searchPos + delta + searchMatches.length) %
      searchMatches.length;
    markSearchCurrent(true);
    var input = $("chat-search");
    searchStatusLine(searchQuery(input ? input.value : ""));
  }
  function clearTranscriptSearch() {
    var input = $("chat-search");
    if (input) input.value = "";
    var role = $("chat-search-role");
    if (role) role.value = "all";
    ["chat-search-media", "chat-search-saved",
     "chat-search-pinned"].forEach(function (id) {
      var box = $(id);
      if (box) box.checked = false;
    });
    var when = $("chat-search-date");
    if (when) when.value = "all";
    ["chat-search-from", "chat-search-to"]
      .forEach(function (id) {
        var input = $(id);
        if (input) { input.value = ""; input.hidden = true; }
      });
    searchPos = -1;
    applyTranscriptSearch(false);
  }

  var pendingReply = null;
  var chatPins = [];
  var chatSaved = [];
  var chatSavedOpen = false;
  var chatReminders = [];
  var chatRemindersOpen = false;
  var remindTarget = null;
  var remindSetInFlight = false;
  var clearFlightInFlight = false;
  function clearFlightSearchSnapshot() {
    return ["chat-search", "chat-search-role",
      "chat-search-date", "chat-search-from",
      "chat-search-to"].map(function (id) {
        var el = $(id);
        return el ? el.value : "";
      }).join("|") + "|" +
      ["chat-search-media", "chat-search-saved",
       "chat-search-pinned"].map(function (id) {
        var el = $(id);
        return el && el.checked ? "1" : "0";
      }).join("");
  }
  var chatReactions = [];
  function setReply(entry) {
    if (!canReply(entry)) return;
    pendingReply = { id: entry.id,
      role: entry.role === "user" ? "you" : entry.role,
      text: entry.text };
    if (entry.sent_device) {
      pendingReply.device = entry.sent_device;
    }
    var bar = $("chat-reply-bar"), label = $("chat-reply-text");
    if (bar && label) {
      paintQuoteLabel(label, pendingReply);
      bar.hidden = false;
    }
    saveDraft();
    var input = $("chat-input");
    if (input) input.focus();
  }
  function clearReply() {
    pendingReply = null;
    var bar = $("chat-reply-bar");
    if (bar) bar.hidden = true;
    saveDraft();
  }
  /* Rebuild the pending quote from the current transcript
   * on every render: edited-out words leave the bar and
   * the saved draft, a deleted parent clears the reply,
   * and the label always composes the current device
   * name. Unchanged quotes save nothing. */
  function refreshReplyBar() {
    if (!pendingReply) return;
    var plan = replyBarRefreshPlan(pendingReply,
      chatTranscript);
    if (plan.action === "clear") { clearReply(); return; }
    if (plan.action === "update") {
      pendingReply = plan.quote;
      saveDraft();
    }
    var bar = $("chat-reply-bar"),
      label = $("chat-reply-text");
    if (bar && label) {
      paintQuoteLabel(label, pendingReply);
      bar.hidden = false;
    }
  }
  /* Draft autosave DOM: composer text + pending quote persist
   * per browser and restore on reload; attachments are counted
   * only, never stored, and the status line says so. The draft
   * clears when a send is captured (delivered or queued) and
   * never sends itself. Storage refusal is said in words. */
  function draftAttachCount() {
    return (typeof pickedFiles !== "undefined" && pickedFiles
      ? pickedFiles.length : 0) +
      (typeof recordedFile !== "undefined" && recordedFile
        ? 1 : 0);
  }
  draftSyncComposer = function () {
    var input = $("chat-input");
    return buildDraft(input ? input.value : "",
      pendingReply, draftAttachCount(), 0);
  };
  var lastDraftNotice = null;
  function draftDeviceName(device) {
    return (typeof deviceLabelFor ===
      "function")
      ? deviceLabelFor(device, presenceSynced)
      : "";
  }
  draftNameRender = function () {
    if (!lastDraftNotice) return;
    var status = $("chat-draft-status");
    if (!status || status.textContent !==
        lastDraftNotice.text) return;
    var text = lastDraftNotice.plan ===
        "conflict"
      ? draftConflictNote(draftDeviceName(
          lastDraftNotice.device))
      : draftSyncNotice(lastDraftNotice.synced,
          draftDeviceName(
            lastDraftNotice.device));
    lastDraftNotice.text = text;
    status.textContent = text;
  };
  draftSyncAppliers.push(function (plan, synced,
                                   device) {
    var status = $("chat-draft-status");
    if (plan === "error") {
      if (status) status.textContent =
        draftSyncError;
      return;
    }
    if (plan === "conflict") {
      var conflictText = draftConflictNote(
        draftDeviceName(device));
      lastDraftNotice = { plan: plan,
        synced: synced, device: device,
        text: conflictText };
      if (status) status.textContent =
        conflictText;
      return;
    }
    if (plan === "saved") {
      if (status && synced)
        status.textContent =
          draftSavedNote(synced) +
          " Synced to your other devices.";
      return;
    }
    /* apply: the composer was empty or still
     * showing the previous synced draft, so
     * replacing it loses no typing. It is
     * restored, never sent. */
    var input = $("chat-input");
    if (input) input.value =
      synced ? synced.text : "";
    slashComposerWritten();
    pendingReply = synced && synced.quote
      ? synced.quote : null;
    var bar = $("chat-reply-bar"),
      label = $("chat-reply-text");
    if (bar && label) {
      paintQuoteLabel(label, pendingReply);
      bar.hidden = !pendingReply;
    }
    try {
      ["devon.web.draft.v1",
       "devon.console.draft.v1"]
        .forEach(function (key) {
          if (synced)
            localStorage.setItem(key,
              JSON.stringify(synced));
          else
            localStorage.removeItem(key);
        });
    } catch (e) { /* applies this tab */ }
    var noticeText = draftSyncNotice(synced,
      draftDeviceName(device));
    lastDraftNotice = { plan: plan,
      synced: synced, device: device,
      text: noticeText };
    if (status) status.textContent =
      noticeText;
  });
  var draftStorageRefused = false;
  function saveDraft() {
    var input = $("chat-input");
    var draft = buildDraft(input ? input.value : "",
      pendingReply, draftAttachCount(), Date.now());
    draftSyncRecord(draft);
    ownerTypingActivity(!!(input && input.value));
    var status = $("chat-draft-status");
    try {
      draftStorageRefused = false;
      if (draft) {
        localStorage.setItem(CHAT_DRAFT_KEY,
          JSON.stringify(draft));
        protectDevonStorage(true);
        if (status) status.textContent = draftSavedNote(draft);
      } else {
        localStorage.removeItem(CHAT_DRAFT_KEY);
        if (status) status.textContent = "";
      }
    } catch (e) {
      draftStorageRefused = !!draft;
      if (status) status.textContent = draft
        ? "Draft could not be saved in this browser " +
          "(storage refused) - it will not survive a reload."
        : "";
    }
  }
  function clearDraft() {
    draftStorageRefused = false;
    draftSyncRecord(null);
    ownerTypingActivity(false);
    try { localStorage.removeItem(CHAT_DRAFT_KEY); }
    catch (e) { /* nothing stored to clear */ }
    var status = $("chat-draft-status");
    if (status) status.textContent = "";
  }
  function restoreDraft() {
    var draft = null;
    try {
      draft = parseDraft(
        localStorage.getItem(CHAT_DRAFT_KEY));
    } catch (e) { draft = null; }
    if (!draft) return;
    var input = $("chat-input");
    if (input && draft.text) input.value = draft.text;
    slashComposerWritten();
    if (draft.quote) {
      pendingReply = draft.quote;
      var bar = $("chat-reply-bar"),
        label = $("chat-reply-text");
      if (bar && label) {
        paintQuoteLabel(label, pendingReply);
        bar.hidden = false;
      }
    }
    var status = $("chat-draft-status");
    if (status) status.textContent = draftNotice(draft);
  }
  /* Share-in: words another app shared to the installed
   * Devon land in the composer after any restored
   * draft, for review. Nothing is sent; the share
   * params strip off the URL either way. */
  function applyShareIn() {
    if (typeof location === "undefined") return;
    var plan = shareInPlan(location.search);
    if (!plan) return;
    try {
      history.replaceState(null, "",
        location.pathname + plan.clean + location.hash);
    } catch (e) { /* words still land below */ }
    if (!plan.text) return;
    var input = $("chat-input");
    if (!input) return;
    input.value = shareInMerge(input.value, plan.text);
    slashComposerWritten();
    saveDraft();
    growComposer();
    refreshCharCount();
    var status = $("chat-draft-status");
    if (status) status.textContent =
      "Shared text is in the composer — review it " +
      "and send when ready. Nothing was sent.";
    input.focus();
  }
  function quoteBlock(quote) {
    var q = cleanQuote(quote);
    if (!q) return null;
    var node = el("div", "chat-quote");
    paintQuoteLabel(node, q);
    return node;
  }
  function replyButton(entry) {
    if (!canReply(entry)) return null;
    var btn = el("button", "btn btn-ghost chat-reply-btn", "Reply");
    btn.type = "button";
    btn.addEventListener("click", function () { setReply(entry); });
    return btn;
  }
  /* Swipe right on a message to reply, like every phone
   * chat app. touch-action: pan-y keeps vertical scroll
   * native (the browser cancels the gesture); controls
   * inside the bubble keep their own taps; mouse drags
   * stay text selection. */
  function attachSwipeReply(node, entry) {
    if (!node || !canReply(entry)) return;
    var start = null;
    node.addEventListener("pointerdown", function (ev) {
      if (ev.pointerType !== "touch" &&
          ev.pointerType !== "pen") return;
      if (ev.target && ev.target.closest &&
          ev.target.closest(
            "button, a, input, textarea, select, " +
            "audio, video")) return;
      start = { x: ev.clientX, y: ev.clientY,
        id: ev.pointerId };
    });
    node.addEventListener("pointermove", function (ev) {
      if (!start || ev.pointerId !== start.id) return;
      var plan = swipeReplyPlan(ev.clientX - start.x,
        ev.clientY - start.y, ev.pointerType);
      node.style.transform = plan.offset ?
        "translateX(" + plan.offset + "px)" : "";
    });
    function endSwipe(ev) {
      if (!start || ev.pointerId !== start.id) return;
      var plan = swipeReplyPlan(ev.clientX - start.x,
        ev.clientY - start.y, ev.pointerType);
      start = null;
      node.style.transform = "";
      if (ev.type === "pointerup" && plan.commit)
        setReply(entry);
    }
    node.addEventListener("pointerup", endSwipe);
    node.addEventListener("pointercancel", endSwipe);
  }
  /* Double-tap a message to heart it, like every phone
   * chat app. Same setReaction toggle the emoji bar
   * uses: heart on, heart again off, another emoji
   * replaced. Drags, long presses, controls and media
   * keep their own gestures; mouse stays selection. */
  function attachDoubleTapHeart(node, entry) {
    if (!node || !canReactEntry(entry)) return;
    var down = null;
    var last = null;
    node.addEventListener("pointerdown", function (ev) {
      if (ev.pointerType !== "touch" &&
          ev.pointerType !== "pen") return;
      if (ev.target && ev.target.closest &&
          ev.target.closest(
            "button, a, input, textarea, select, " +
            "audio, video, img")) { down = null; return; }
      down = { x: ev.clientX, y: ev.clientY,
        t: ev.timeStamp, id: ev.pointerId };
    });
    node.addEventListener("pointerup", function (ev) {
      if (!down || ev.pointerId !== down.id) return;
      var held = ev.timeStamp - down.t;
      var moved = Math.max(
        Math.abs(ev.clientX - down.x),
        Math.abs(ev.clientY - down.y));
      down = null;
      if (!(held >= 0 && held <= 400) || moved > 12) {
        last = null;
        return;
      }
      var plan = doubleTapPlan(last, ev.timeStamp,
        ev.clientX, ev.clientY, ev.pointerType);
      last = plan.next;
      if (plan.commit)
        setReaction(entry.id, nextReaction(
          reactionFor(visibleReactions(
            chatReactions, chatSyncFloor), entry.id),
          "\u2764\uFE0F"));
    });
    node.addEventListener("pointercancel", function () {
      down = null;
      last = null;
    });
  }
  function applyLocalUpdate(raw) {
    var e = cleanChatEntry(raw);
    if (!e || !e.id) return;
    chatTranscript = applyTranscriptUpdate(
      chatTranscript, e).slice(-100);
    saveChatState();
    renderChatAll();
  }
  function settleDeleteFocus(entryId, hadFocus,
                             outcome, db) {
    var log = $("chat-log");
    var keys = [];
    if (log) {
      Array.prototype.forEach.call(
        log.querySelectorAll("[data-entry-focus]"),
        function (b) {
          keys.push(b.getAttribute("data-entry-focus"));
        });
    }
    var active = document.activeElement;
    var target = deleteFocusPlan(
      hadFocus ? "delete" : "", outcome,
      (!active || active === document.body)
        ? "body" : "elsewhere",
      deleteNeighbourKey(entryId, chatTranscript,
        keys));
    if (!target) return;
    if (target === "delete") {
      if (db && db.focus) {
        try { db.focus({ preventScroll: true }); }
        catch (e) { db.focus(); }
      }
      return;
    }
    if (target === "composer") {
      var composer = $("chat-input");
      if (composer && composer.focus) composer.focus();
      return;
    }
    if (log) {
      Array.prototype.forEach.call(
        log.querySelectorAll("[data-entry-focus]"),
        function (b) {
          if (b.getAttribute("data-entry-focus") ===
                target && b.focus) {
            try { b.focus({ preventScroll: true }); }
            catch (e) { b.focus(); }
          }
        });
    }
  }
  function editDeleteButtons(entry, bubble) {
    if (!canEditEntry(entry)) return;
    var eb = el("button", "btn btn-ghost chat-edit-btn", "Edit");
    eb.type = "button";
    eb.addEventListener("click", function () {
      startEdit(entry, bubble);
    });
    bubble.appendChild(eb);
    var db = el("button", "btn btn-ghost chat-delete-btn",
      "Delete");
    db.type = "button";
    db.addEventListener("click", function () {
      var hadFocus = document.activeElement === db;
      function currentEditPlan() {
        var editBox = null;
        Array.prototype.forEach.call(
          bubble.querySelectorAll(
            ".chat-edit-box[data-edit-id]"),
          function (box) {
            if (box.getAttribute("data-edit-id") ===
                entry.id) editBox = box;
          });
        var editState = openEditBoxes[entry.id] || {};
        return deleteEditPlan(
          editBox ? editBox.value : "",
          typeof editState.base === "string"
            ? editState.base : entry.text);
      }
      if (!confirm(deleteMessageConfirmText(
          currentEditPlan()))) return;
      db.disabled = true;
      api("/console/transcript/delete", {
        method: "POST",
        body: { id: entry.id,
          device: placeDevice() },
      }).then(function (d) {
        /* Re-read the box: words typed while the delete
         * was in flight are restored by the rebuild
         * stash, and this note must not overwrite that
         * fate silently. */
        var plan = currentEditPlan();
        applyLocalUpdate(d && d.entry);
        settleDeleteFocus(entry.id, hadFocus,
          "deleted", db);
        toast("Message deleted everywhere the synced " +
          "transcript shows." + (plan.restore
            ? " Your unsaved edit is back in the " +
              "message box, unsent."
            : ""));
      }).catch(function (err) {
        db.disabled = false;
        settleDeleteFocus(entry.id, hadFocus,
          "failed", db);
        toast("Could not delete: " + err.message, "err");
      });
    });
    bubble.appendChild(db);
  }
  var openEditBoxes = {};
  var editBoxStash = [];
  function startEdit(entry, bubble, restored) {
    if (bubble.querySelector(".chat-edit-box")) return;
    var box = el("textarea", "chat-edit-box");
    box.value = restored ? restored.text : entry.text;
    box.setAttribute("aria-label", "Edit message");
    box.setAttribute("enterkeyhint", "enter");
    box.setAttribute("data-edit-id", entry.id);
    openEditBoxes[entry.id] = {
      base: restored ? restored.base : entry.text,
      warned: !!(restored && restored.warned) };
    bubble.appendChild(box);
    var editCount = el("div", "edit-char-count field-hint");
    editCount.setAttribute("role", "status");
    bubble.appendChild(editCount);
    function refreshEditCount() {
      var plan = charCapPlan(box.value);
      editCount.textContent = plan.label;
      editCount.hidden = !plan.show;
    }
    growBox(box);
    refreshEditCount();
    applyTextDir(box, box.value);
    box.addEventListener("input", function () {
      growBox(box);
      refreshEditCount();
      applyTextDir(box, box.value);
    });
    if (!restored || restored.focus) box.focus();
    if (restored && restored.focus &&
        typeof restored.selStart === "number" &&
        box.setSelectionRange) {
      try {
        box.setSelectionRange(restored.selStart,
          restored.selEnd);
      } catch (e) { /* caret just lands at the start */ }
    }
    var save = el("button", "btn btn-ghost chat-edit-btn",
      "Save edit");
    save.type = "button";
    var cancel = el("button", "btn btn-ghost chat-edit-btn",
      "Cancel");
    cancel.type = "button";
    function done(outcome) {
      var active = document.activeElement;
      var focused = active === box ? "box" :
        active === save ? "save" :
        active === cancel ? "cancel" : "";
      var target = editFocusPlan(focused, outcome);
      delete openEditBoxes[entry.id];
      [box, editCount, save, cancel].forEach(function (n) {
        if (n.parentNode) n.parentNode.removeChild(n);
      });
      if (target === "edit") {
        var key = entryFocusKey(entry.id, "edit");
        Array.prototype.forEach.call(
          bubble.querySelectorAll("[data-entry-focus]"),
          function (b) {
            if (key && b.focus &&
                b.getAttribute("data-entry-focus") ===
                  key) {
              try { b.focus({ preventScroll: true }); }
              catch (e) { b.focus(); }
            }
          });
      }
    }
    cancel.addEventListener("click", function () {
      var editState = openEditBoxes[entry.id] || {};
      var cancelPlan = editCancelPlan(box.value,
        typeof editState.base === "string"
          ? editState.base : entry.text);
      if (cancelPlan.confirm &&
          !confirm(cancelPlan.confirm)) return;
      done("cancel");
    });
    save.addEventListener("click", function () {
      if (!box.value.trim()) {
        toast("Edited text cannot be empty — delete the " +
          "message instead.", "err");
        return;
      }
      if (box.value.length > 20000) {
        toast("Edited text is over 20000 characters — " +
          "shorten it; nothing was changed.", "err");
        return;
      }
      var sentText = box.value;
      save.disabled = true;
      cancel.disabled = true;
      api("/console/transcript/edit", {
        method: "POST",
        body: { id: entry.id, text: sentText,
          device: placeDevice() },
      }).then(function (d) {
        var plan = editSavePlan(sentText, box.value);
        if (plan.keepBox) {
          /* Words typed in flight were never saved: keep
           * the box open on them, base moved to the saved
           * text so the rebuild keeps them unsaved. */
          if (openEditBoxes[entry.id]) {
            openEditBoxes[entry.id].base = sentText;
            openEditBoxes[entry.id].warned = false;
          }
          save.disabled = false;
          cancel.disabled = false;
        } else {
          done("save");
        }
        applyLocalUpdate(d && d.entry);
        toast("Message edited; other devices pick it up " +
          "on next sync." + editSaveKeptNote(plan));
      }).catch(function (err) {
        save.disabled = false;
        cancel.disabled = false;
        toast("Could not edit: " + err.message, "err");
      });
    });
    bubble.appendChild(save);
    bubble.appendChild(cancel);
    tagEntryFocus(bubble, entry.id);
  }

  /* An open edit box must survive a transcript rebuild:
   * any sync change used to clear the log and silently
   * destroy the unsaved words being typed. Stash every
   * open box before the clear, reopen the survivors
   * after with focus/caret, and name any discard. */
  /* The focused entry action button must survive a
   * transcript rebuild: any sync change used to clear
   * the log, destroy the button and drop keyboard focus
   * to the page body. Tag every action button with its
   * entry id + action, stash the focused key before
   * the clear, refocus it after. */
  var entryFocusStash = null;
  function tagEntryFocus(container, entryId) {
    if (!container || !container.querySelectorAll ||
        !entryId) return;
    var anchorSeen = Object.create(null);
    Array.prototype.forEach.call(
      container.querySelectorAll("button, a"),
      function (b) {
        var action = entryFocusAction(b.className,
          b.textContent,
          b.getAttribute &&
            b.getAttribute("data-emoji"));
        if (!action && b.tagName === "A") {
          var identity = (b.className || "").indexOf(
              "chat-media-download") >= 0
            ? b.textContent
            : (b.getAttribute &&
               b.getAttribute("href"));
          var probe = entryFocusAnchorAction(
            b.className, identity, 0);
          if (probe) {
            var base = probe.slice(0,
              probe.lastIndexOf(":"));
            var occ = anchorSeen[base] || 0;
            anchorSeen[base] = occ + 1;
            action = entryFocusAnchorAction(
              b.className, identity, occ);
          }
        }
        var key = entryFocusKey(entryId, action);
        if (key) b.setAttribute("data-entry-focus", key);
      });
  }
  function stashEntryFocus() {
    entryFocusStash = null;
    var log = $("chat-log");
    var a = document.activeElement;
    if (!log || !a || !a.getAttribute ||
        (log.contains && !log.contains(a))) return;
    entryFocusStash = a.getAttribute("data-entry-focus");
  }
  function restoreEntryFocus() {
    var log = $("chat-log");
    if (!entryFocusStash || !log ||
        !log.querySelectorAll) {
      entryFocusStash = null;
      return;
    }
    var buttons = log.querySelectorAll(
      "[data-entry-focus]");
    var keys = [];
    Array.prototype.forEach.call(buttons, function (b) {
      keys.push(b.getAttribute("data-entry-focus"));
    });
    var plan = entryFocusPlan(entryFocusStash,
      chatTranscript, keys);
    entryFocusStash = null;
    if (!plan) return;
    Array.prototype.forEach.call(buttons, function (b) {
      if (b.getAttribute("data-entry-focus") === plan &&
          b.focus) {
        try { b.focus({ preventScroll: true }); }
        catch (e) { b.focus(); }
      }
    });
  }
  function stashEditBoxes() {
    editBoxStash = [];
    var log = $("chat-log");
    if (!log || !log.querySelectorAll) return;
    var saved = [];
    Array.prototype.forEach.call(
      log.querySelectorAll(".chat-edit-box[data-edit-id]"),
      function (box) {
        var id = box.getAttribute("data-edit-id");
        var state = openEditBoxes[id] || {};
        saved.push({ id: id, text: box.value,
          base: state.base, warned: state.warned,
          focus: document.activeElement === box,
          selStart: box.selectionStart,
          selEnd: box.selectionEnd });
      });
    if (!saved.length) return;
    var plan = editBoxPlan(saved, chatTranscript);
    var byId = {};
    saved.forEach(function (s) { byId[s.id] = s; });
    plan.keep.forEach(function (k) {
      var s = byId[k.id];
      k.focus = !!(s && s.focus);
      k.selStart = s ? s.selStart : null;
      k.selEnd = s ? s.selEnd : null;
      if (k.changed && k.text === k.base) {
        /* Nothing typed yet: follow the newer text
         * instead of offering the stale words back. */
        k.text = k.current;
        k.base = k.current;
        k.changed = false;
      }
      if (k.changed && !k.warned &&
          k.text !== k.current) {
        k.warned = true;
        toast("That message changed on another device " +
          "while you were editing — your unsaved words " +
          "are kept here; saving will replace the " +
          "newer text.", "err");
      }
      editBoxStash.push(k);
    });
    plan.drop.forEach(function (d) {
      delete openEditBoxes[d.id];
      if (d.text !== d.base) {
        var restored = deleteEditPlan(d.text, d.base)
          .restore && restorePendingWords(d.text);
        toast(editDropNote(d.reason, restored), "err");
      }
    });
  }
  function restoreEditBoxes() {
    var stash = editBoxStash;
    editBoxStash = [];
    stash.forEach(function (k) {
      var entry = null;
      chatTranscript.forEach(function (e) {
        if (e.id === k.id) entry = e;
      });
      if (entry && entry._bubble) {
        startEdit(entry, entry._bubble, k);
      }
    });
  }

  function refreshPinButtons() {
    document.querySelectorAll("button.chat-pin-btn")
      .forEach(function (b) {
        b.textContent = isPinned(
          chatPins, b.getAttribute("data-pin-id"))
          ? "Unpin" : "Pin";
      });
  }
  function jumpToPin(pin) {
    var entry = null;
    chatTranscript.forEach(function (e) {
      if (e.id === pin.id) entry = e;
    });
    if (!entry || !entry._node) {
      toast("That pinned message is not in this browser's " +
        "retained window — it is still pinned on Devon and " +
        "shows on devices that kept it.", "err");
      return;
    }
    chatTranscript.forEach(function (e) {
      if (e._node) e._node.classList.remove("chat-pin-current");
    });
    entry._node.classList.add("chat-pin-current");
    if (entry._node.scrollIntoView) {
      entry._node.scrollIntoView({ block: "center",
        behavior: jumpBehavior() });
    }
  }
  var markToggleInFlight = [];
  var markListMutations = { pin: 0, react: 0,
    saved: 0, remind: 0 };
  function setPin(id, want) {
    var begin = markToggleBeginPlan(markToggleInFlight,
      "pin", id);
    if (!begin.send) { toast(begin.note, "err"); return; }
    markToggleInFlight = begin.inFlight;
    markListMutations =
      markListBumpPlan(markListMutations, "pin");
    var mutation = markListMutations.pin;
    return api("/console/transcript/pin", {
      method: "POST", body: { id: id, pinned: want,
        device: placeDevice() },
    }).then(function (d) {
      markToggleInFlight = markToggleSettlePlan(
        markToggleInFlight, "pin", id);
      if (markListMutationSettlePlan(
          markListMutations, "pin", mutation).apply) {
        chatPins = cleanPins(d && d.pins);
        renderPins();
        refreshPinButtons();
      } else syncTranscript();
      toast(want
        ? "Pinned — it now shows on every synced device."
        : "Unpinned everywhere the synced transcript shows.");
    }).catch(function (err) {
      markToggleInFlight = markToggleSettlePlan(
        markToggleInFlight, "pin", id);
      toast("Could not " + (want ? "pin" : "unpin") +
        ": " + err.message, "err");
    });
  }
  var markFocusStash = {};
  function stashMarkFocus(panel, bar) {
    markFocusStash[panel] = null;
    var a = document.activeElement;
    if (!bar || !a || !bar.contains(a) ||
        !a.getAttribute) return;
    markFocusStash[panel] =
      a.getAttribute("data-mark-focus");
  }
  function restoreMarkFocus(panel, bar, ids) {
    var plan = markFocusPlan(
      markFocusStash[panel], panel, ids);
    markFocusStash[panel] = null;
    if (!plan || !bar) return;
    var buttons =
      bar.querySelectorAll("[data-mark-focus]");
    for (var i = 0; i < buttons.length; i++) {
      if (buttons[i].getAttribute("data-mark-focus") ===
          plan) {
        buttons[i].focus();
        return;
      }
    }
  }
  function renderPins() {
    renderMarksOverview();
    var bar = $("chat-pin-bar");
    var filters = $("chat-pin-filters");
    var shown = visiblePins(chatPins, chatSyncFloor);
    if (filters) filters.hidden = !shown.length;
    if (!bar) return;
    stashMarkFocus("pin", bar);
    bar.innerHTML = "";
    bar.hidden = !shown.length;
    if (!shown.length) {
      restoreMarkFocus("pin", bar, []);
      return;
    }
    var search = $("chat-pin-search");
    var role = $("chat-pin-role");
    var media = $("chat-pin-media");
    var retainedIds = chatTranscript.filter(function (e) {
      return e && e.id && !(typeof e.seq === "number" &&
        chatSyncFloor > 0 && e.seq <= chatSyncFloor);
    }).map(function (e) { return e.id; });
    var panel = filterPins(chatPins, chatSyncFloor,
      search ? search.value : "",
      role ? role.value : "all",
      media ? media.value : "all", retainedIds,
      presenceSynced);
    var status = $("chat-pin-status");
    if (status) {
      status.textContent = pinnedSearchHeader(panel);
    }
    if (!panel.items.length) {
      bar.appendChild(el("div", "chat-pin-empty",
        "No pinned message matches those filters."));
      restoreMarkFocus("pin", bar, []);
      return;
    }
    panel.items.forEach(function (pin) {
      var item = el("div", "chat-pin-item");
      var jump = el("button", "chat-pin-jump",
        pinLabel(pin, presenceSynced) +
        (pin.retained ? ""
          : " · outside this browser's retained window"));
      applyFramedDir(jump, (pin.deleted || pin.unavailable) ? "" : (pin.text || pin.attachment_name), jump.textContent);
      jump.type = "button";
      jump.setAttribute("data-mark-focus",
        markFocusKey("pin", pin.id, "jump"));
      jump.addEventListener("click", function () {
        jumpToPin(pin);
      });
      item.appendChild(jump);
      var un = el("button",
        "btn btn-ghost chat-pin-unpin", "Unpin");
      un.type = "button";
      un.setAttribute("data-mark-focus",
        markFocusKey("pin", pin.id, "unpin"));
      un.addEventListener("click", function () {
        setPin(pin.id, false);
      });
      item.appendChild(un);
      bar.appendChild(item);
    });
    restoreMarkFocus("pin", bar,
      panel.items.map(function (pin) { return pin.id; }));
  }
  function pinButton(entry) {
    if (!canPinEntry(entry)) return null;
    var btn = el("button", "btn btn-ghost chat-pin-btn",
      isPinned(chatPins, entry.id) ? "Unpin" : "Pin");
    btn.type = "button";
    btn.setAttribute("data-pin-id", entry.id);
    btn.addEventListener("click", function () {
      setPin(entry.id, !isPinned(chatPins, entry.id));
    });
    return btn;
  }

  function refreshSaveButtons() {
    document.querySelectorAll("button.chat-save-btn")
      .forEach(function (b) {
        b.textContent = isSaved(
          chatSaved, b.getAttribute("data-save-id"))
          ? "Unsave" : "Save";
      });
  }
  function jumpToSaved(item) {
    var entry = null;
    chatTranscript.forEach(function (e) {
      if (e.id === item.id) entry = e;
    });
    if (!entry || !entry._node) {
      toast("That saved message is not in this browser's " +
        "retained window — it is still saved on Devon and " +
        "shows on devices that kept it.", "err");
      return;
    }
    chatTranscript.forEach(function (e) {
      if (e._node) e._node.classList.remove("chat-saved-current");
    });
    entry._node.classList.add("chat-saved-current");
    if (entry._node.scrollIntoView) {
      entry._node.scrollIntoView({ block: "center",
        behavior: jumpBehavior() });
    }
  }
  favouritesPost = function (op) {
    return api("/console/favourites", {
      method: "POST",
      body: { hash: op.hash, pinned: op.pinned },
    });
  };
  recentsPost = function (op) {
    return api("/console/recents", {
      method: "POST",
      body: { hash: op.hash, clear: op.clear },
    });
  };
  placePost = function (op) {
    return api("/console/current-place", {
      method: "POST",
      body: { hash: op.hash, device: op.device },
    });
  };
  presencePost = function (op) {
    return api("/console/presence", {
      method: "POST",
      body: { device: op.device, ui: "web",
        label: op.label || "" },
    });
  };
  ownerTypingPost = function (op) {
    return api("/console/owner-typing", {
      method: "POST",
      body: { device: op.device, ui: "web",
        typing: op.typing },
    });
  };
  ownerRecordingPost = function (op) {
    return api("/console/owner-recording", {
      method: "POST",
      body: { device: op.device, ui: "web",
        recording: op.recording },
    });
  };
  ownerDictatingPost = function (op) {
    return api("/console/owner-dictating", {
      method: "POST",
      body: { device: op.device, ui: "web",
        dictating: op.dictating },
    });
  };
  emojiRecentsPost = function (op) {
    return api("/console/emoji-recents", {
      method: "POST",
      body: { emoji: op.emoji },
    });
  };
  preferencesPost = function (op) {
    return api("/console/preferences", {
      method: "POST",
      body: op,
    });
  };
  notifyWantPost = function (op) {
    return api("/console/notify-preference", {
      method: "POST",
      body: { notify: op.notify },
    });
  };
  readSeqPost = function (op) {
    return api("/console/read-state", {
      method: "POST",
      body: { read_seq: op.read_seq },
    });
  };
  draftSyncPost = function (op) {
    return api("/console/draft", {
      method: "POST",
      body: { draft: op.draft,
        base_rev: op.base_rev,
        device: op.device || "" },
    });
  };
  outboxSyncPost = function (op) {
    return api("/console/outbox", {
      method: "POST", body: op,
    });
  };
  outboxSyncLocal = function () { return outbox; };
  outboxSyncRender = function () {
    renderOutboxPanel();
  };
  scheduledNameRender = function () {
    renderScheduled();
  };
  reminderNameRender = function () {
    renderReminders();
  };
  savedNameRender = function () {
    renderSaved();
  };
  pinNameRender = function () {
    renderPins();
  };
  reactionNameRender = function () {
    renderReactionsPanel();
  };
  editedNameRender = function () {
    renderEditedPanel();
    renderConversationOverview();
  };
  outboxSyncDrop = function (ids) {
    var before = outbox.length;
    outbox = outbox.filter(function (q) {
      return ids.indexOf(q.client_id) < 0;
    });
    saveOutbox();
    chatTranscript = chatTranscript.filter(
      function (e) {
        return !e.client_id ||
          ids.indexOf(e.client_id) < 0;
      });
    saveChatState();
    renderChatAll();
    if (outbox.length !== before) {
      $("chat-meta").textContent =
        "Queued message cancelled on your " +
        "other device — it was not sent.";
    }
    scheduleOutbox(0);
  };
  undeliveredSyncPost = function (op) {
    return api("/console/undelivered", {
      method: "POST", body: op,
    });
  };
  undeliveredSyncLocal = function () {
    var changed = false;
    chatTranscript.forEach(function (e) {
      if (isUndeliveredOwn(e) && !e.client_id) {
        e.client_id = mintClientId();
        changed = true;
      }
    });
    if (changed) saveChatState();
    return chatTranscript;
  };
  undeliveredSyncRender = function () {
    renderUndeliveredPanel();
  };
  undeliveredSyncDrop = function (ids) {
    var dropIdx = {};
    chatTranscript.forEach(function (e, i) {
      if (isUndeliveredOwn(e) && e.client_id &&
          ids.indexOf(e.client_id) >= 0) {
        undeliveredDismissIndexes(
          chatTranscript, i).forEach(
          function (j) { dropIdx[j] = true; });
      }
    });
    if (!Object.keys(dropIdx).length) return;
    chatTranscript = chatTranscript.filter(
      function (e, i) { return !dropIdx[i]; });
    saveChatState();
    renderChatAll();
    $("chat-meta").textContent =
      "Undelivered message dismissed or resent " +
      "on your other device.";
  };
  function setSaved(id, want) {
    var begin = markToggleBeginPlan(markToggleInFlight,
      "saved", id);
    if (!begin.send) { toast(begin.note, "err"); return; }
    markToggleInFlight = begin.inFlight;
    markListMutations =
      markListBumpPlan(markListMutations, "saved");
    var mutation = markListMutations.saved;
    return api("/console/transcript/save", {
      method: "POST", body: { id: id, saved: want,
        device: placeDevice() },
    }).then(function (d) {
      markToggleInFlight = markToggleSettlePlan(
        markToggleInFlight, "saved", id);
      if (markListMutationSettlePlan(
          markListMutations, "saved", mutation).apply) {
        chatSaved = cleanSaved(d && d.saved_list);
        renderSaved();
        refreshSaveButtons();
      } else syncTranscript();
      toast(want
        ? "Saved — find it under Saved on every synced device."
        : "Unsaved everywhere the synced transcript shows.");
    }).catch(function (err) {
      markToggleInFlight = markToggleSettlePlan(
        markToggleInFlight, "saved", id);
      toast("Could not " + (want ? "save" : "unsave") +
        ": " + err.message, "err");
    });
  }
  function renderSaved() {
    renderMarksOverview();
    var bar = $("chat-saved-bar");
    var toggle = $("chat-saved-toggle");
    var filters = $("chat-saved-filters");
    var shown = visibleSaved(chatSaved, chatSyncFloor);
    if (toggle) {
      toggle.textContent = savedToggleLabel(
        shown.length, chatSavedOpen);
      toggle.setAttribute("aria-expanded",
        chatSavedOpen ? "true" : "false");
    }
    if (filters) filters.hidden = !chatSavedOpen;
    if (!bar) return;
    stashMarkFocus("saved", bar);
    bar.innerHTML = "";
    bar.hidden = !chatSavedOpen;
    if (!chatSavedOpen) {
      restoreMarkFocus("saved", bar, []);
      return;
    }
    var search = $("chat-saved-search");
    var role = $("chat-saved-role");
    var media = $("chat-saved-media");
    var retainedIds = chatTranscript.filter(function (e) {
      return e && e.id && !(typeof e.seq === "number" &&
        chatSyncFloor > 0 && e.seq <= chatSyncFloor);
    }).map(function (e) { return e.id; });
    var panel = filterSaved(chatSaved, chatSyncFloor,
      search ? search.value : "",
      role ? role.value : "all",
      media ? media.value : "all", retainedIds,
      presenceSynced);
    var status = $("chat-saved-status");
    if (status) {
      status.textContent = savedSearchHeader(panel);
    }
    if (!panel.items.length) {
      var empty = el("div", "chat-saved-empty",
        panel.total
          ? "No saved message matches those filters."
          : "No saved messages here yet — Save on any " +
            "message keeps it in this list on every " +
            "synced device.");
      bar.appendChild(empty);
      restoreMarkFocus("saved", bar, []);
      return;
    }
    panel.items.forEach(function (item) {
      var row = el("div", "chat-saved-item");
      var jump = el("button", "chat-saved-jump",
        savedLabel(item, presenceSynced) +
        (item.retained ? ""
          : " · outside this browser's retained window"));
      applyFramedDir(jump, (item.deleted || item.unavailable) ? "" : (item.text || item.attachment_name), jump.textContent);
      jump.type = "button";
      jump.setAttribute("data-mark-focus",
        markFocusKey("saved", item.id, "jump"));
      jump.addEventListener("click", function () {
        jumpToSaved(item);
      });
      row.appendChild(jump);
      var un = el("button",
        "btn btn-ghost chat-saved-unsave", "Unsave");
      un.type = "button";
      un.setAttribute("data-mark-focus",
        markFocusKey("saved", item.id, "unsave"));
      un.addEventListener("click", function () {
        setSaved(item.id, false);
      });
      row.appendChild(un);
      bar.appendChild(row);
    });
    restoreMarkFocus("saved", bar,
      panel.items.map(function (item) {
        return item.id;
      }));
  }
  function saveButton(entry) {
    if (!canSaveEntry(entry)) return null;
    var btn = el("button", "btn btn-ghost chat-save-btn",
      isSaved(chatSaved, entry.id) ? "Unsave" : "Save");
    btn.type = "button";
    btn.setAttribute("data-save-id", entry.id);
    btn.addEventListener("click", function () {
      setSaved(entry.id, !isSaved(chatSaved, entry.id));
    });
    return btn;
  }
  var chatSavedToggle = $("chat-saved-toggle");
  if (chatSavedToggle) {
    chatSavedToggle.addEventListener("click", function () {
      chatSavedOpen = !chatSavedOpen;
      renderSaved();
    });
  }
  ["chat-pin-search", "chat-pin-role",
   "chat-pin-media"].forEach(function (id) {
    var control = $(id);
    if (control) {
      control.addEventListener("input", renderPins);
      control.addEventListener("change", renderPins);
    }
  });
  ["chat-saved-search", "chat-saved-role",
   "chat-saved-media"].forEach(function (id) {
    var control = $(id);
    if (control) {
      control.addEventListener("input", renderSaved);
      control.addEventListener("change", renderSaved);
    }
  });

  function jumpToReminder(item) {
    var entry = null;
    chatTranscript.forEach(function (e) {
      if (e.id === item.id) entry = e;
    });
    if (!entry || !entry._node) {
      toast("That message is not in this browser's " +
        "retained window — the reminder is still set on " +
        "Devon and shows on devices that kept it.", "err");
      return;
    }
    chatTranscript.forEach(function (e) {
      if (e._node) e._node.classList.remove("chat-saved-current");
    });
    entry._node.classList.add("chat-saved-current");
    if (entry._node.scrollIntoView) {
      entry._node.scrollIntoView({ block: "center",
        behavior: jumpBehavior() });
    }
  }
  function renderReminders() {
    renderPendingOverview();
    var bar = $("chat-remind-bar");
    var toggle = $("chat-remind-toggle");
    var filters = $("chat-remind-filters");
    var shown = visibleReminders(chatReminders, chatSyncFloor);
    if (toggle) {
      toggle.textContent = reminderToggleLabel(
        shown.length, chatRemindersOpen);
      toggle.setAttribute("aria-expanded",
        chatRemindersOpen ? "true" : "false");
    }
    if (filters) filters.hidden = !chatRemindersOpen;
    if (!bar) return;
    stashMarkFocus("remind", bar);
    bar.innerHTML = "";
    bar.hidden = !chatRemindersOpen;
    if (!chatRemindersOpen) {
      restoreMarkFocus("remind", bar, []);
      return;
    }
    var search = $("chat-remind-search");
    var role = $("chat-remind-role");
    var media = $("chat-remind-media");
    var retainedIds = chatTranscript.filter(function (e) {
      return e && e.id && !(typeof e.seq === "number" &&
        chatSyncFloor > 0 && e.seq <= chatSyncFloor);
    }).map(function (e) { return e.id; });
    var panel = filterReminders(chatReminders,
      chatSyncFloor, search ? search.value : "",
      role ? role.value : "all",
      media ? media.value : "all", retainedIds,
      presenceSynced);
    var status = $("chat-remind-status");
    if (status) {
      status.textContent = reminderSearchHeader(panel);
    }
    var undoRow = remindUndoRow();
    if (undoRow) bar.appendChild(undoRow);
    var snoozeUndoRow = remindSnoozeUndoRow();
    if (snoozeUndoRow) bar.appendChild(snoozeUndoRow);
    if (!panel.items.length) {
      var empty = el("div", "chat-remind-empty",
        panel.total
          ? "No pending reminder matches those filters."
          : "No reminders pending — Remind on any " +
            "message and Devon will surface it again at " +
            "the time you pick, on every synced device.");
      bar.appendChild(empty);
      restoreMarkFocus("remind", bar,
        (lastCancelledReminder
          ? [lastCancelledReminder.reminder_id] : [])
        .concat(lastSnoozedReminder
          ? [lastSnoozedReminder.reminder_id] : []));
      return;
    }
    panel.items.forEach(function (item) {
      var row = el("div", "chat-remind-item");
      var jump = el("button", "chat-remind-jump",
        reminderLabel(item, Date.now(),
          presenceSynced) +
        (item.retained ? ""
          : " · outside this browser's retained window"));
      applyFramedDir(jump, (item.deleted || item.unavailable) ? "" : (item.text || item.attachment_name), jump.textContent);
      jump.type = "button";
      jump.setAttribute("data-mark-focus",
        markFocusKey("remind", item.reminder_id,
          "jump"));
      jump.addEventListener("click", function () {
        jumpToReminder(item);
      });
      row.appendChild(jump);
      [["1h", "Snooze +1h"],
       ["tomorrow", "Snooze tomorrow 9am"]
      ].forEach(function (pair) {
        var sn = el("button",
          "btn btn-ghost chat-remind-snooze", pair[1]);
        sn.type = "button";
        sn.setAttribute("data-mark-focus",
          markFocusKey("remind", item.reminder_id,
            pair[0]));
        sn.addEventListener("click", function () {
          snoozeReminder(item, pair[0]);
        });
        row.appendChild(sn);
      });
      var un = el("button",
        "btn btn-ghost chat-remind-cancel",
        "Cancel reminder");
      un.type = "button";
      un.setAttribute("data-mark-focus",
        markFocusKey("remind", item.reminder_id,
          "cancel"));
      un.addEventListener("click", function () {
        cancelReminder(item);
      });
      row.appendChild(un);
      bar.appendChild(row);
    });
    restoreMarkFocus("remind", bar,
      panel.items.map(function (item) {
        return item.reminder_id;
      }).concat(lastCancelledReminder
        ? [lastCancelledReminder.reminder_id] : [])
        .concat(lastSnoozedReminder
          ? [lastSnoozedReminder.reminder_id] : []));
  }
  var remindRowInFlight = [];
  function snoozeReminder(item, kind) {
    var atMs = snoozeReminderAt(kind, item, Date.now());
    var check = remindValidate(atMs, Date.now());
    if (!check.ok) {
      toast(check.error, "err");
      return;
    }
    var begin = remindRowBeginPlan(remindRowInFlight,
      item && item.reminder_id);
    if (!begin.send) { toast(begin.note, "err"); return; }
    remindRowInFlight = begin.inFlight;
    markListMutations =
      markListBumpPlan(markListMutations, "remind");
    var mutation = markListMutations.remind;
    api("/console/reminders/snooze", {
      method: "POST",
      body: { id: item.reminder_id,
        remind_at: atMs / 1000 },
    }).then(function (d) {
      remindRowInFlight = remindRowSettlePlan(
        remindRowInFlight, item && item.reminder_id);
      lastSnoozedReminder =
        remindSnoozeUndoPlan(item, atMs,
          Date.now()).undo;
      if (markListMutationSettlePlan(
          markListMutations, "remind", mutation).apply) {
        chatReminders =
          cleanReminders(d && d.reminders);
        renderReminders();
      } else syncTranscript();
      toast("Reminder snoozed — Devon will surface " +
        "that message " +
        reminderWhenText(atMs, Date.now()) +
        ", on every synced device." +
        (lastSnoozedReminder
          ? " Undo in this panel moves it back to " +
            "exactly the original time." : ""));
    }).catch(function (err) {
      remindRowInFlight = remindRowSettlePlan(
        remindRowInFlight, item && item.reminder_id);
      toast("Could not snooze the reminder: " +
        err.message, "err");
    });
  }
  function closeRemindChooser() {
    remindTarget = null;
    var box = $("chat-remind-chooser");
    if (box) box.hidden = true;
  }
  function openRemindChooser(entry) {
    var target = remindChooserTarget(entry);
    if (!target) return;
    remindTarget = target;
    var box = $("chat-remind-chooser");
    var label = $("chat-remind-chooser-label");
    if (label) {
      label.textContent = remindChooserLabel(remindTarget);
    }
    if (box) {
      box.hidden = false;
      if (box.scrollIntoView) {
        box.scrollIntoView({ block: "center" });
      }
    }
  }
  /* The open chooser follows every rebuild: edited words
   * follow, a deleted or cleared target closes it with
   * the discard named instead of leaving a dead target
   * retryable against a server refusal. */
  function refreshRemindChooser() {
    if (!remindTarget) return;
    var plan = remindChooserPlan(remindTarget,
      chatTranscript, chatSyncFloor);
    if (plan.action === "close") {
      closeRemindChooser();
      toast(remindChooserCloseText(plan.reason), "err");
      return;
    }
    if (plan.action === "keep") {
      remindTarget = plan.target;
      var label = $("chat-remind-chooser-label");
      if (label) {
        label.textContent =
          remindChooserLabel(remindTarget);
      }
    }
  }
  function setRemindChooserBusy(busy) {
    ["chat-remind-1h", "chat-remind-tomorrow",
     "chat-remind-custom", "chat-remind-custom-set"
    ].forEach(function (id) {
      var control = $(id);
      if (control) control.disabled = !!busy;
    });
  }
  function setReminder(atMs) {
    if (!remindTarget) return;
    var clearPlan =
      clearFlightRemindSetPlan(clearFlightInFlight);
    if (!clearPlan.send) {
      toast(clearPlan.note, "err");
      return;
    }
    var begin = remindSetBeginPlan(remindSetInFlight);
    if (!begin.send) {
      toast(begin.note, "err");
      return;
    }
    var check = remindValidate(atMs, Date.now());
    if (!check.ok) {
      toast(check.error, "err");
      return;
    }
    var id = remindTarget.id;
    remindSetInFlight = true;
    setRemindChooserBusy(true);
    markListMutations =
      markListBumpPlan(markListMutations, "remind");
    var mutation = markListMutations.remind;
    api("/console/reminders", {
      method: "POST",
      body: { id: id, remind_at: atMs / 1000,
        device: placeDevice() },
    }).then(function (d) {
      remindSetInFlight = false;
      setRemindChooserBusy(false);
      if (markListMutationSettlePlan(
          markListMutations, "remind", mutation).apply) {
        chatReminders =
          cleanReminders(d && d.reminders);
        renderReminders();
      } else syncTranscript();
      if (remindSetDonePlan(id,
          remindTarget && remindTarget.id).closeChooser)
        closeRemindChooser();
      toast("Reminder set — Devon will surface that " +
        "message " + reminderWhenText(atMs, Date.now()) +
        ", on every synced device.");
    }).catch(function (err) {
      remindSetInFlight = false;
      setRemindChooserBusy(false);
      if (err && (err.code === "entry_deleted" ||
          err.code === "entry_unknown") &&
          remindSetDonePlan(id,
            remindTarget && remindTarget.id).closeChooser) {
        closeRemindChooser();
      }
      toast("Could not set the reminder: " + err.message,
        "err");
    });
  }
  var lastCancelledReminder = null;
  var lastSnoozedReminder = null;
  function remindSnoozeUndoRow() {
    if (!lastSnoozedReminder) return null;
    if (!remindSnoozeUndoPlan(lastSnoozedReminder,
        lastSnoozedReminder.snoozed_at * 1000,
        Date.now()).undo) {
      lastSnoozedReminder = null;
      return null;
    }
    var row = el("div", "chat-remind-item");
    var undo = el("button",
      "btn btn-ghost chat-remind-undo",
      "Undo snooze — move that reminder back to " +
      "exactly the original time");
    undo.type = "button";
    undo.setAttribute("data-mark-focus",
      markFocusKey("remind",
        lastSnoozedReminder.reminder_id,
        "undosnooze"));
    undo.addEventListener("click", function () {
      undoSnoozeReminder();
    });
    row.appendChild(undo);
    return row;
  }
  function undoSnoozeReminder() {
    var plan = lastSnoozedReminder
      ? remindSnoozeUndoPlan(lastSnoozedReminder,
          lastSnoozedReminder.snoozed_at * 1000,
          Date.now())
      : { undo: null };
    if (!plan.undo) {
      lastSnoozedReminder = null;
      renderReminders();
      toast("That reminder can no longer be moved " +
        "back to its original time.", "err");
      return;
    }
    var begin = remindRowBeginPlan(remindRowInFlight,
      plan.undo.reminder_id);
    if (!begin.send) { toast(begin.note, "err"); return; }
    remindRowInFlight = begin.inFlight;
    markListMutations =
      markListBumpPlan(markListMutations, "remind");
    var mutation = markListMutations.remind;
    api("/console/reminders/snooze", {
      method: "POST",
      body: { id: plan.undo.reminder_id,
        remind_at: plan.undo.remind_at },
    }).then(function (d) {
      remindRowInFlight = remindRowSettlePlan(
        remindRowInFlight, plan.undo.reminder_id);
      lastSnoozedReminder = null;
      if (markListMutationSettlePlan(
          markListMutations, "remind", mutation).apply) {
        chatReminders =
          cleanReminders(d && d.reminders);
        renderReminders();
      } else syncTranscript();
      toast("Reminder moved back — Devon will surface " +
        "that message " +
        reminderWhenText(plan.undo.remind_at * 1000,
          Date.now()) +
        ", on every synced device.");
    }).catch(function (err) {
      remindRowInFlight = remindRowSettlePlan(
        remindRowInFlight, plan.undo.reminder_id);
      lastSnoozedReminder = null;
      renderReminders();
      toast("Could not move that reminder back: " +
        err.message, "err");
    });
  }
  function remindUndoRow() {
    if (!lastCancelledReminder) return null;
    if (!remindCancelUndoPlan(lastCancelledReminder,
        Date.now()).undo) {
      lastCancelledReminder = null;
      return null;
    }
    var row = el("div", "chat-remind-item");
    var undo = el("button",
      "btn btn-ghost chat-remind-undo",
      "Undo cancel — set that reminder again for " +
      "exactly the same time");
    undo.type = "button";
    undo.setAttribute("data-mark-focus",
      markFocusKey("remind",
        lastCancelledReminder.reminder_id, "undo"));
    undo.addEventListener("click", function () {
      undoCancelReminder();
    });
    row.appendChild(undo);
    return row;
  }
  function undoCancelReminder() {
    var plan = remindCancelUndoPlan(
      lastCancelledReminder, Date.now());
    if (!plan.undo) {
      lastCancelledReminder = null;
      renderReminders();
      toast("That reminder can no longer be set " +
        "again for the same time.", "err");
      return;
    }
    var begin = remindRowBeginPlan(remindRowInFlight,
      plan.undo.reminder_id);
    if (!begin.send) { toast(begin.note, "err"); return; }
    remindRowInFlight = begin.inFlight;
    markListMutations =
      markListBumpPlan(markListMutations, "remind");
    var mutation = markListMutations.remind;
    api("/console/reminders", {
      method: "POST",
      body: { id: plan.undo.id,
        remind_at: plan.undo.remind_at,
        device: placeDevice() },
    }).then(function (d) {
      remindRowInFlight = remindRowSettlePlan(
        remindRowInFlight, plan.undo.reminder_id);
      lastCancelledReminder = null;
      if (markListMutationSettlePlan(
          markListMutations, "remind", mutation).apply) {
        chatReminders =
          cleanReminders(d && d.reminders);
        renderReminders();
      } else syncTranscript();
      toast("Reminder set again — Devon will surface " +
        "that message " +
        reminderWhenText(plan.undo.remind_at * 1000,
          Date.now()) +
        ", on every synced device.");
    }).catch(function (err) {
      remindRowInFlight = remindRowSettlePlan(
        remindRowInFlight, plan.undo.reminder_id);
      lastCancelledReminder = null;
      renderReminders();
      toast("Could not set that reminder again: " +
        err.message, "err");
    });
  }
  function cancelReminder(item) {
    var reminderId = item && item.reminder_id;
    var begin = remindRowBeginPlan(remindRowInFlight,
      reminderId);
    if (!begin.send) { toast(begin.note, "err"); return; }
    if (!confirm(remindCancelConfirmText(item,
        Date.now()))) return;
    remindRowInFlight = begin.inFlight;
    markListMutations =
      markListBumpPlan(markListMutations, "remind");
    var mutation = markListMutations.remind;
    api("/console/reminders/cancel", {
      method: "POST", body: { id: reminderId },
    }).then(function (d) {
      remindRowInFlight = remindRowSettlePlan(
        remindRowInFlight, reminderId);
      lastCancelledReminder =
        remindCancelUndoPlan(item, Date.now()).undo;
      if (lastSnoozedReminder &&
          lastSnoozedReminder.reminder_id ===
            reminderId)
        lastSnoozedReminder = null;
      if (markListMutationSettlePlan(
          markListMutations, "remind", mutation).apply) {
        chatReminders =
          cleanReminders(d && d.reminders);
        renderReminders();
      } else syncTranscript();
      toast("Reminder cancelled everywhere the synced " +
        "transcript shows." +
        (lastCancelledReminder
          ? " Undo in this panel sets it again for " +
            "exactly the same time." : ""));
    }).catch(function (err) {
      remindRowInFlight = remindRowSettlePlan(
        remindRowInFlight, reminderId);
      toast("Could not cancel the reminder: " +
        err.message, "err");
    });
  }
  function remindButton(entry) {
    if (!canRemindEntry(entry)) return null;
    var btn = el("button", "btn btn-ghost chat-remind-btn",
      "Remind");
    btn.type = "button";
    btn.setAttribute("data-remind-id", entry.id);
    btn.addEventListener("click", function () {
      openRemindChooser(entry);
    });
    return btn;
  }
  ["chat-remind-search", "chat-remind-role",
   "chat-remind-media"].forEach(function (id) {
    var control = $(id);
    if (control) {
      control.addEventListener("input", renderReminders);
      control.addEventListener("change", renderReminders);
    }
  });
  var chatRemindToggle = $("chat-remind-toggle");
  if (chatRemindToggle) {
    chatRemindToggle.addEventListener("click", function () {
      chatRemindersOpen = !chatRemindersOpen;
      renderReminders();
    });
  }
  var chatRemind1h = $("chat-remind-1h");
  if (chatRemind1h) {
    chatRemind1h.addEventListener("click", function () {
      setReminder(remindPresetAt("1h", Date.now()));
    });
  }
  var chatRemindTomorrow = $("chat-remind-tomorrow");
  if (chatRemindTomorrow) {
    chatRemindTomorrow.addEventListener("click", function () {
      setReminder(remindPresetAt("tomorrow", Date.now()));
    });
  }
  var chatRemindCustomSet = $("chat-remind-custom-set");
  if (chatRemindCustomSet) {
    chatRemindCustomSet.addEventListener("click", function () {
      var input = $("chat-remind-custom");
      setReminder(input
        ? new Date(input.value).getTime() : NaN);
    });
  }
  var chatRemindChooserCancel = $("chat-remind-chooser-cancel");
  if (chatRemindChooserCancel) {
    chatRemindChooserCancel.addEventListener("click",
      function () {
        closeRemindChooser();
      });
  }

  function jumpToThreadItem(item) {
    var entry = null;
    chatTranscript.forEach(function (e) {
      if (e.id === item.id) entry = e;
    });
    if (!entry || !entry._node) {
      toast("That message is not in this browser's " +
        "retained window.", "err");
      return;
    }
    chatTranscript.forEach(function (e) {
      if (e._node) e._node.classList.remove("chat-saved-current");
    });
    entry._node.classList.add("chat-saved-current");
    if (entry._node.scrollIntoView) {
      entry._node.scrollIntoView({ block: "center",
        behavior: jumpBehavior() });
    }
  }
  var threadBarSignature = null;
  function closeThread() {
    var bar = $("chat-thread-bar");
    threadBarSignature = null;
    if (bar) { bar.innerHTML = ""; bar.hidden = true; }
    if (typeof threadDeepLinkId === "string" &&
        threadDeepLinkId) {
      threadDeepLinkId = "";
      threadDeepLinkPending = "";
      panelDeepLinkSync();
    }
  }
  function openThread(entry, keepScroll) {
    var bar = $("chat-thread-bar");
    if (!bar || !entry) return;
    threadDeepLinkId = threadDeepLinkEntryId(entry) ||
      threadDeepLinkCleanId(entry.id);
    if (threadDeepLinkPending !== threadDeepLinkId) {
      threadDeepLinkPending = "";
    }
    var thread = buildThread(chatTranscript, entry.id,
      presenceSynced);
    threadBarSignature = threadRefreshSignature(thread);
    bar.innerHTML = "";
    if (!thread) {
      bar.hidden = false;
      bar.appendChild(el("div", "chat-thread-empty",
        "That message is not in this browser's " +
        "retained window, so its thread cannot be shown."));
      panelDeepLinkSync();
      return;
    }
    var head = el("div", "chat-thread-head");
    head.appendChild(el("span", "chat-thread-title",
      threadTitle(thread)));
    var close = el("button",
      "btn btn-ghost chat-thread-close", "Close thread");
    close.type = "button";
    close.addEventListener("click", closeThread);
    head.appendChild(close);
    var threadLink = el("button",
      "btn btn-ghost chat-thread-copy-link",
      "Copy thread link");
    threadLink.type = "button";
    threadLink.setAttribute("aria-label",
      "Copy link to this thread");
    threadLink.addEventListener("click", function () {
      var url = threadDeepLinkUrl(location.origin,
        location.pathname, panelNavStack,
        msgDeepLinkId, threadDeepLinkId);
      copyTextToClipboard(url, threadLink,
        threadDeepLinkFeedback, "Copy thread link");
    });
    head.appendChild(threadLink);
    bar.appendChild(head);
    thread.items.forEach(function (item) {
      var row = el("div", "chat-thread-item" +
        (item.relation === "focus"
          ? " chat-thread-focus" : ""));
      if (item.relation === "missing") {
        var miss = el("span", "chat-thread-missing",
          threadLabel(item));
        applyFramedDir(miss, "", miss.textContent);
        row.appendChild(miss);
      } else {
        var jump = el("button", "chat-thread-jump",
          threadLabel(item));
        applyFramedDir(jump, (item.deleted || item.relation === "missing") ? "" : (item.text || item.attachment_name), jump.textContent);
        jump.type = "button";
        jump.addEventListener("click", function () {
          jumpToThreadItem(item);
        });
        row.appendChild(jump);
      }
      bar.appendChild(row);
    });
    bar.hidden = false;
    if (bar.scrollIntoView && !keepScroll) {
      bar.scrollIntoView({ block: "center" });
    }
    panelDeepLinkSync();
  }
  /* The open thread bar must follow sync: an edit, delete,
   * clear or new reply on another device changes what it
   * shows, so rebuild it whenever its signature moved -
   * and only then, so unchanged syncs keep focus/scroll. */
  function refreshOpenThread() {
    var bar = $("chat-thread-bar");
    if (!bar || bar.hidden ||
        typeof threadDeepLinkId !== "string" ||
        !threadDeepLinkId) return;
    var thread = buildThread(chatTranscript,
      threadDeepLinkId, presenceSynced);
    if (threadRefreshSignature(thread) ===
        threadBarSignature) return;
    var entry = null;
    chatTranscript.forEach(function (e) {
      if (e.id === threadDeepLinkId) entry = e;
    });
    openThread(entry || { id: threadDeepLinkId }, true);
  }
  function threadButton(entry) {
    if (!hasThread(chatTranscript, entry)) return null;
    var btn = el("button", "btn btn-ghost chat-thread-btn",
      "Thread");
    btn.type = "button";
    btn.setAttribute("data-thread-id", entry.id);
    btn.addEventListener("click", function () {
      openThread(entry);
    });
    return btn;
  }

  function refreshReactions() {
    if (!document.querySelectorAll) return;
    var shown = visibleReactions(chatReactions, chatSyncFloor);
    document.querySelectorAll(".chat-react-bar")
      .forEach(function (bar) {
        var cur = reactionFor(
          shown, bar.getAttribute("data-react-id"));
        bar.querySelectorAll("button.chat-react-btn")
          .forEach(function (b) {
            var on = b.getAttribute("data-emoji") === cur;
            b.className = "btn btn-ghost chat-react-btn" +
              (on ? " chat-react-on" : "");
            b.setAttribute("aria-pressed",
              on ? "true" : "false");
          });
      });
    renderReactionsPanel();
  }
  function setReaction(id, emoji) {
    var begin = markToggleBeginPlan(markToggleInFlight,
      "react", id);
    if (!begin.send) { toast(begin.note, "err"); return; }
    markToggleInFlight = begin.inFlight;
    markListMutations =
      markListBumpPlan(markListMutations, "react");
    var mutation = markListMutations.react;
    return api("/console/transcript/react", {
      method: "POST", body: { id: id, emoji: emoji,
        device: placeDevice() },
    }).then(function (d) {
      markToggleInFlight = markToggleSettlePlan(
        markToggleInFlight, "react", id);
      if (markListMutationSettlePlan(
          markListMutations, "react", mutation).apply) {
        chatReactions =
          cleanReactions(d && d.reactions);
        refreshReactions();
      } else syncTranscript();
      toast(d && d.emoji
        ? "Reacted " + d.emoji +
          " — it now shows on every synced device."
        : "Reaction removed everywhere the synced " +
          "transcript shows.");
    }).catch(function (err) {
      markToggleInFlight = markToggleSettlePlan(
        markToggleInFlight, "react", id);
      toast("Could not react: " + err.message, "err");
    });
  }
  function reactionBar(entry) {
    if (!canReactEntry(entry)) return null;
    var bar = el("div", "chat-react-bar");
    bar.setAttribute("data-react-id", entry.id);
    bar.setAttribute("aria-label", "React to this message");
    REACTION_EMOJIS.forEach(function (emoji) {
      var btn = el("button", "btn btn-ghost chat-react-btn",
        emoji);
      btn.type = "button";
      btn.setAttribute("data-emoji", emoji);
      btn.setAttribute("aria-pressed", "false");
      btn.setAttribute("aria-label", "React " + emoji);
      btn.addEventListener("click", function () {
        setReaction(entry.id, nextReaction(
          reactionFor(visibleReactions(
            chatReactions, chatSyncFloor), entry.id), emoji));
      });
      bar.appendChild(btn);
    });
    return bar;
  }

  function cleanChatEntry(r) {
    if (!r || typeof r.text !== "string") return null;
    var role = r.role === "you" ? "user" : r.role;
    if (role !== "user" && role !== "devon") return null;
    if (r.deleted === true) {
      var t = { role: role, text: "", deleted: true };
      if (typeof r.id === "string" &&
          /^[A-Za-z0-9_-]{1,128}$/.test(r.id)) t.id = r.id;
      if (typeof r.seq === "number" && r.seq > 0 && isFinite(r.seq) && r.seq <= 9007199254740991) {
        t.seq = Math.floor(r.seq);
      }
      if (exportTs(r.ts)) t.ts = exportTs(r.ts);
      if (typeof r.deleted_device === "string" &&
          /^[A-Za-z0-9_-]{8,64}$/.test(
            r.deleted_device)) {
        t.deleted_device = r.deleted_device;
      }
      return t.id ? t : null;
    }
    var e = { role: role, text: r.text.slice(0, 20000).replace(/[\uD800-\uDBFF]$/, "") };
    if (role === "user" &&
        typeof r.sent_device === "string" &&
        /^[A-Za-z0-9_-]{8,64}$/.test(r.sent_device)) {
      e.sent_device = r.sent_device;
    }
    if (r.edited === true) {
      e.edited = true;
      if (typeof r.edited_device === "string" &&
          /^[A-Za-z0-9_-]{8,64}$/.test(
            r.edited_device)) {
        e.edited_device = r.edited_device;
      }
    }
    var cleanMedia = function (m) {
      if (!m || typeof m !== "object" ||
          typeof m.id !== "string" ||
          !/^[A-Za-z0-9_-]{1,128}$/.test(m.id)) return null;
      var kind = ["image", "audio", "video", "document"]
        .indexOf(m.kind) >= 0 ? m.kind : "document";
      var d = { id: m.id, kind: kind,
        name: String(m.name || "file").slice(0, 200),
        caption: String(m.caption || "").slice(0, 2000),
        mime: String(m.mime || "").slice(0, 100) };
      if (m.voice === true && kind === "audio") d.voice = true;
      return d;
    };
    var list = entryAttachmentList(r);
    if (list.length) { e.media = list[0]; e.attachments = list; }
    if (r.undelivered === true) e.undelivered = true;
    if ((r.queued === true ||
        r.undelivered === true ||
        r.sending === true) &&
        typeof r.client_id === "string" &&
        /^[A-Za-z0-9_-]{1,128}$/.test(r.client_id)) {
      if (r.queued === true) e.queued = true;
      else if (r.sending === true &&
          r.undelivered !== true && !r.id && !r.seq &&
          role === "user") e.sending = true;
      e.client_id = r.client_id;
    }
    if ((e.sending || e.undelivered) &&
        typeof cleanSendingFiles === "function") {
      var lostFiles = cleanSendingFiles(r.lost_files);
      if (lostFiles.length) e.lost_files = lostFiles;
    }
    if (!e.queued && !e.undelivered && !e.sending &&
        (r.text_truncated === true ||
         r.text.length > 20000)) {
      e.text_truncated = true;
    }
    if (typeof r.id === "string" &&
        /^[A-Za-z0-9_-]{1,128}$/.test(r.id)) e.id = r.id;
    if (typeof r.seq === "number" && r.seq > 0 && isFinite(r.seq) && r.seq <= 9007199254740991) {
      e.seq = Math.floor(r.seq);
    }
    if (exportTs(r.ts)) e.ts = exportTs(r.ts);
    var q = cleanQuote(r.quote);
    if (q && q.id !== e.id) e.quote = q;
    return e;
  }
  function chatMaxSeq() {
    var m = Math.max(chatSyncFloor, chatSyncCursor);
    chatTranscript.forEach(function (e) {
      if (e.seq && e.seq > m) m = e.seq;
    });
    return m;
  }
  function noteChatCursor(d) {
    if (d && typeof d.latest_seq === "number" &&
        d.latest_seq > chatSyncCursor) {
      chatSyncCursor = d.latest_seq;
      try {
        localStorage.setItem(CHAT_CURSOR_KEY,
          String(chatSyncCursor));
      } catch (e) { /* ignore */ }
    }
  }
  function noteChatTimezone(d) {
    if (!d || typeof d.timezone !== "string") return;
    var zone = cleanTimezone(d.timezone);
    if (zone === chatTimezone) return;
    chatTimezone = zone;
    try {
      if (zone) localStorage.setItem(CHAT_TZ_KEY, zone);
      else localStorage.removeItem(CHAT_TZ_KEY);
    } catch (e) { /* render still uses it this session */ }
    if (chatTranscript.length) renderChatAll();
  }
  /* Timestamp DOM: a date divider whenever the recorded day
   * changes (legacy entries with no recorded time get an
   * honest "time not recorded" divider, never an invented
   * date), and a per-entry stamp in the chat timezone. */
  function stampLike(opts, persist) {
    var entry = (opts && opts.entry) || {};
    var ts = stampTs(opts && opts.ts) || stampTs(entry.ts) ||
      (persist === false ? Date.now() / 1000 : 0);
    return { ts: ts, queued: !!entry.queued,
      sending: !!entry.sending,
      sent_device: entry.role === "user"
        ? entry.sent_device : undefined,
      undelivered: !!(opts && opts.undelivered) ||
        !!entry.undelivered,
      edited: !!entry.edited,
      text_truncated: entry.text_truncated === true,
      deleted: !!(opts && opts.deleted) || !!entry.deleted };
  }
  function appendStampDivider(log, like) {
    var div = stampDivider(lastStampDay, like, chatTimezone,
      Date.now() / 1000);
    lastStampDay = div.day;
    if (!div.label) return;
    var node = el("div", "chat-date-divider", div.label);
    node.title = timezoneNote(chatTimezone);
    log.appendChild(node);
  }
  var sentNameSig = null;
  function sentNameRender() {
    var sig = chatTranscript.map(function (e) {
      var q = e.quote && e.quote.device
        ? e.quote.device : "";
      return (e.sent_device || q)
        ? (e.sent_device || "") + ":" + q + ":" +
          (typeof deviceLabelFor === "function"
            ? deviceLabelFor(e.sent_device || q,
                presenceSynced) + "/" +
              deviceLabelFor(q, presenceSynced)
            : "") : "";
    }).join("|");
    if (sig === sentNameSig) return;
    sentNameSig = sig;
    if (chatTranscript.length) renderChatAll();
    if (typeof refreshLightboxCaption === "function")
      refreshLightboxCaption();
    refreshOpenThread();
    refreshReplyBar();
  }
  function stampNode(like) {
    var stamp = entryStamp(like, chatTimezone,
      like && like.sent_device &&
        typeof deviceLabelFor === "function"
        ? deviceLabelFor(like.sent_device,
            presenceSynced) : "");
    var node = el("div", "chat-stamp", stamp.text);
    node.title = stamp.title;
    node.setAttribute("aria-label", stamp.title);
    return node;
  }
  function renderChatEntry(e) {
    if (e.deleted) {
      chatAdd(e.role, deletedEntryText(), false,
        { id: e.id, seq: e.seq, ts: e.ts, deleted: true,
          entry: e });
      return;
    }
    var list = e.attachments && e.attachments.length
      ? e.attachments : (e.media ? [e.media] : []);
    if (list.length) {
      list.forEach(function (m, i) {
        chatAddMedia(m, false, { role: e.role,
          id: e.id, seq: e.seq, ts: e.ts,
          quote: i === 0 ? e.quote : undefined,
          originEntry: e,
          entry: i === 0 ? e : undefined });
      });
    } else {
      chatAdd(e.role,
        e.queued ? queuedEntryText(e.text)
          : (e.undelivered ? "Undelivered — "
            : e.sending ? "Sending — " : "") + e.text,
        false,
        { id: e.id, seq: e.seq, ts: e.ts, quote: e.quote,
          undelivered: e.undelivered, entry: e });
    }
  }

  /* Panel blob caches (gallery/voice/documents/images/
   * video) prune against live retained media on every
   * rebuild: deleting a message or clearing (this browser
   * or everywhere) revokes and drops its cached bytes
   * instead of holding deleted media in page memory. */
  function prunePanelCaches() {
    [typeof chatGalleryUrls !== "undefined" && chatGalleryUrls,
     typeof chatVoiceUrls !== "undefined" && chatVoiceUrls,
     typeof chatDocumentsUrls !== "undefined" &&
       chatDocumentsUrls,
     typeof chatImagesUrls !== "undefined" && chatImagesUrls,
     typeof chatVideoUrls !== "undefined" && chatVideoUrls]
    .forEach(function (cache) {
      if (!cache) return;
      panelCachePlan(Object.keys(cache), chatTranscript,
        chatSyncFloor).prune.forEach(function (id) {
        try { URL.revokeObjectURL(cache[id]); }
        catch (e) { /* already gone */ }
        delete cache[id];
      });
    });
  }
  function renderChatAll() {
    var log = $("chat-log");
    var wasNear = unreadNear();
    var prevTop = log ? log.scrollTop : 0;
    stashInlinePlayers();
    stashEditBoxes();
    stashEntryFocus();
    log.innerHTML = "";
    lastStampDay = "";
    readAloudState.adopted = false;
    chatTranscript.forEach(renderChatEntry);
    dropInlinePlayers();
    restoreEditBoxes();
    restoreEntryFocus();
    if (readAloudState.btn && !readAloudState.adopted) {
      stopReadAloud();
    }
    renderPins();
    renderSaved();
    renderReminders();
    refreshReactions();
    renderStats();
    prunePanelCaches();
    renderGallery();
    renderLinks();
    renderCode();
    renderReactionsPanel();
    renderThreadsPanel();
    renderOutboxPanel();
    renderUndeliveredPanel();
    renderEditedPanel();
    renderQuotedPanel();
    renderVoicePanel();
    renderDocumentsPanel();
    renderImagesPanel();
    renderVideoPanel();
    renderAttachmentsOverview();
    renderActivityOverview();
    renderPendingOverview();
    renderMarksOverview();
    renderConversationOverview();
    renderContentOverview();
    renderHomeOverview();
    refreshOpenThread();
    refreshReplyBar();
    refreshRemindChooser();
    if (typeof refreshLightboxCaption === "function")
      refreshLightboxCaption();
    var input = $("chat-search");
    if (input && (searchQuery(input.value) ||
        searchFiltersActive(currentSearchFilters()))) {
      applyTranscriptSearch(false);
    }
    if (log && !wasNear) log.scrollTop = prevTop;
    else if (log) log.scrollTop = log.scrollHeight;
    restoreScrollAnchor();
    refreshUnread(true);
    msgDeepLinkPaint();
    threadDeepLinkPaint();
  }
  function chatAdd(role, text, persist, opts) {
    var log = $("chat-log");
    var row = el("div", "chat-row " + role);
    var who = el("div", "chat-who", role === "user" ? "You" : "Devon");
    var bubble = el("div", "chat-bubble");
    var qb = opts && quoteBlock(opts.quote);
    if (qb) bubble.appendChild(qb);
    var body = el("div", "");
    renderRichText(body, text);
    bubble.appendChild(body);
    var longBtn = longMsgToggle(
      (opts && opts.entry) || opts, body, text);
    if (longBtn) bubble.appendChild(longBtn);
    if (opts && opts.entry && opts.entry.edited &&
        !opts.entry.deleted) {
      bubble.appendChild(el("div", "chat-edited-mark",
        "(edited)"));
    }
    var like = stampLike(opts, persist);
    bubble.appendChild(stampNode(like));
    if (opts && opts.deleted) row.classList.add("chat-deleted");
    var rb = opts && replyButton(opts.entry || opts);
    if (rb) bubble.appendChild(rb);
    attachSwipeReply(bubble, opts && (opts.entry || opts));
    attachDoubleTapHeart(bubble,
      opts && (opts.entry || opts));
    var actionEntry = (opts && opts.entry) ||
      { text: text, role: role === "user" ? "you" : "devon",
        deleted: !!(opts && opts.deleted) };
    bubble.appendChild(copyButton(actionEntry));
    var shareBtn = shareButton(actionEntry);
    if (shareBtn) bubble.appendChild(shareBtn);
    var linkBtn = copyLinkButton(actionEntry);
    if (linkBtn) bubble.appendChild(linkBtn);
    var listenBtn = listenButton(actionEntry);
    if (listenBtn) bubble.appendChild(listenBtn);
    if (opts && opts.entry && opts.entry.queued &&
        opts.entry.client_id) {
      row.classList.add("chat-queued");
      var cb = el("button", "chat-cancel-queued",
        "Cancel queued");
      cb.type = "button";
      (function (cid) {
        cb.addEventListener("click", function () {
          cancelQueued(cid);
        });
      })(opts.entry.client_id);
      bubble.appendChild(cb);
    }
    if (opts && opts.entry) {
      editDeleteButtons(opts.entry, bubble);
      var pb = pinButton(opts.entry);
      if (pb) bubble.appendChild(pb);
      var svb = saveButton(opts.entry);
      if (svb) bubble.appendChild(svb);
      var rmb = remindButton(opts.entry);
      if (rmb) bubble.appendChild(rmb);
      var thb = threadButton(opts.entry);
      if (thb) bubble.appendChild(thb);
      var xb = reactionBar(opts.entry);
      if (xb) bubble.appendChild(xb);
    }
    if (opts && opts.entry && opts.entry.id) {
      tagEntryFocus(bubble, opts.entry.id);
    }
    row.appendChild(who);
    row.appendChild(bubble);
    var wasNearAdd = unreadNear();
    appendStampDivider(log, like);
    log.appendChild(row);
    if (wasNearAdd || role === "user") {
      log.scrollTop = log.scrollHeight;
    }
    var entry = { role: role, text: text };
    Object.defineProperty(entry, "_bubble", { value: bubble });
    if (opts && opts.id) entry.id = opts.id;
    if (opts && opts.seq) entry.seq = opts.seq;
    if (stampTs(like.ts)) entry.ts = like.ts;
    if (opts && opts.undelivered) entry.undelivered = true;
    if (opts && opts.sending) entry.sending = true;
    if (opts && typeof opts.client_id === "string" &&
        /^[A-Za-z0-9_-]{1,128}$/.test(opts.client_id)) {
      entry.client_id = opts.client_id;
    }
    if (opts && opts.lost_files &&
        typeof cleanSendingFiles === "function") {
      var lost = cleanSendingFiles(opts.lost_files);
      if (lost.length) entry.lost_files = lost;
    }
    if (opts && opts.quote) {
      var q = cleanQuote(opts.quote);
      if (q) entry.quote = q;
    }
    Object.defineProperty(entry, "_body", { value: body });
    Object.defineProperty(entry, "_replyBtn",
      { value: rb, configurable: true });
    linkEntryNode(entry, row, bubble, body, text);
    if (opts && opts.entry) {
      linkEntryNode(opts.entry, row, bubble, body, text);
    }
    if (persist !== false) {
      chatTranscript.push(entry);
      saveChatState();
    }
    refreshUnread(true);
    return entry;
  }

/* medialabel:start — pure logic, identical in both UIs */
function mediaOriginLabel(entry,presenceRaw){
  if(!entry||entry.deleted===true)return "";
  var role=entry.role==="user"?"you":entry.role;
  if(role!=="you"&&role!=="devon")return "";
  if(role==="devon")return "from Devon";
  var name=(!entry.queued&&!entry.undelivered&&
      typeof deviceLabelFor==="function")
    ?deviceLabelFor(entry.sent_device,presenceRaw):"";
  return "from You"+(name?" (sent on "+name+")":"");}
function mediaNodeLabel(m,entry,presenceRaw){
  m=m||{};
  var kind=m.kind==="image"?"Image":
    m.voice===true&&m.kind==="audio"?"Voice note":
    m.kind==="audio"?"Audio":
    m.kind==="video"?"Video":"Document";
  var caption=String(m.caption||"");
  var cut=caption.length>2000||
    (caption.length===2000&&m.caption_truncated===true);
  /* Edited owner entry, first attachment: the caption
   * mirrors the edited words, never the stale cut. */
  var role=entry&&entry.role==="user"?"you":
    entry&&entry.role;
  var atts=entry&&Array.isArray(entry.attachments)?
    entry.attachments:(entry&&entry.media?[entry.media]:[]);
  if(entry&&entry.edited===true&&role==="you"&&
      atts.length&&m.id&&atts[0]&&atts[0].id===m.id&&
      typeof entry.text==="string"){
    var text=entry.text;
    var label="["+kind.toLowerCase()+": "+
      String(m.name||"file").slice(0,200)+"]";
    if(text===label)text="";
    caption=text;cut=text.length>2000;}
  var base=caption.slice(0,2000).replace(/[\uD800-\uDBFF]$/, "")||
    String(m.name||"").slice(0,200)||kind;
  if(cut&&caption)base+=" (first 2000 characters kept)";
  var origin=mediaOriginLabel(entry,presenceRaw);
  return origin?base+" \u00b7 "+origin:base;}
/* medialabel:end */

/* lightbox:start — pure logic, identical in both UIs */
function lightboxImages(entries,presenceRaw){
  var out=[];var seen={};
  (Array.isArray(entries)?entries:[]).forEach(function(e){
    if(!e||e.deleted===true)return;
    var role=e.role==="user"?"you":e.role;
    if(role!=="you"&&role!=="devon")role="";
    var deviceName=(role==="you"&&!e.queued&&
        !e.undelivered&&
        typeof deviceLabelFor==="function")
      ?deviceLabelFor(e.sent_device,presenceRaw):"";
    var list=Array.isArray(e.attachments)&&e.attachments.length?
      e.attachments:(e.media?[e.media]:[]);
    list.forEach(function(m,idx){
      if(!m||m.kind!=="image"||!m.id)return;
      var id=String(m.id);if(seen[id])return;seen[id]=true;
      var caption=String(m.caption||"");
      var cut=caption.length>2000||
        (caption.length===2000&&
         m.caption_truncated===true);
      if(idx===0&&e.edited===true&&role==="you"&&
          typeof e.text==="string"){
        var text=e.text;
        var label="[image: "+
          String(m.name||"image").slice(0,200)+"]";
        if(text===label)text="";
        caption=text;cut=text.length>2000;}
      var item={id:id,kind:"image",
        name:String(m.name||"image").slice(0,200),
        caption:caption.slice(0,2000).replace(/[\uD800-\uDBFF]$/, ""),
        mime:String(m.mime||"").slice(0,100),
        role:role,deviceName:deviceName};
      if(cut&&caption)item.caption_truncated=true;
      out.push(item);});});
  return out;}
function lightboxStep(index,delta,count){
  if(!count||count<1)return -1;
  var n=((index+delta)%count+count)%count;return n;}
function lightboxCaption(m){
  if(!m)return "";
  var cap=String(m.caption||"");
  var base=cap.slice(0,2000).replace(/[\uD800-\uDBFF]$/, "")||String(m.name||"")||"Image";
  if(cap&&(cap.length>2000||m.caption_truncated===true))
    base+=" (first 2000 characters kept)";
  if(m.role!=="you"&&m.role!=="devon")return base;
  var sentName=(m.role==="you"&&
      typeof m.deviceName==="string"&&
      m.deviceName.length>=1&&m.deviceName.length<=24&&
      m.deviceName.indexOf("@")<0&&
      m.deviceName.indexOf("<")<0&&
      m.deviceName.indexOf(">")<0&&
      m.deviceName.indexOf("://")<0)
    ?m.deviceName:"";
  return base+" \u00b7 from "+
    (m.role==="you"?"You":"Devon")+
    (sentName?" (sent on "+sentName+")":"");}
function lightboxDownloadName(m){
  var name=String((m&&m.name)||"image")
    .replace(/[\\/\u0000-\u001f\u007f]+/g,"-")
    .replace(/^\.+$/,"image").slice(0,200);
  return name||"image";}
function lightboxRefreshPlan(curId,curIndex,list,cachedIds){
  var items=Array.isArray(list)?list:[];
  var ids={};var idx=-1;
  items.forEach(function(m,i){
    if(!m||!m.id)return;ids[String(m.id)]=true;
    if(String(m.id)===String(curId))idx=i;});
  var prune=(Array.isArray(cachedIds)?cachedIds:[])
    .filter(function(id){return !ids[String(id)];})
    .map(function(id){return String(id);});
  if(idx>=0)return {action:"keep",index:idx,prune:prune};
  if(!items.length)
    return {action:"close",index:-1,prune:prune};
  var at=typeof curIndex==="number"&&isFinite(curIndex)
    ?Math.floor(curIndex):0;
  at=Math.max(0,Math.min(at,items.length-1));
  return {action:"move",index:at,prune:prune};}
function lightboxZoomPlan(current,action){
  var level=(current===2||current===3)?current:1;
  if(action==="in")return Math.min(3,level+1);
  if(action==="out")return Math.max(1,level-1);
  if(action==="toggle")return level>1?1:2;
  if(action==="reset")return 1;
  return level;}
function lightboxZoomWidth(fitWidth,level){
  if(level!==2&&level!==3)return "";
  if(typeof fitWidth!=="number"||!isFinite(fitWidth)||
      fitWidth<=0)return "";
  return Math.round(fitWidth*level)+"px";}
function lightboxZoomLabel(level){
  if(level===2)return "Zoom 2×";
  if(level===3)return "Zoom 3×";
  return "Zoom";}
/* lightbox:end */

/* inlineplayer:start — pure logic, identical in both UIs */
function inlinePlayerKey(id,kind){
  if(kind!=="audio"&&kind!=="video")return "";
  if(typeof id!=="string"||
      !/^[A-Za-z0-9_-]{1,128}$/.test(id))return "";
  return kind+":"+id;}
function inlinePlayerAdoptPlan(savedKeys,entries){
  var live={};
  (Array.isArray(entries)?entries:[]).forEach(function(e){
    if(!e||e.deleted===true)return;
    var list=Array.isArray(e.attachments)&&e.attachments.length?
      e.attachments:(e.media?[e.media]:[]);
    list.forEach(function(m){
      if(!m)return;
      var key=inlinePlayerKey(
        typeof m.id==="string"?m.id:"",m.kind);
      if(key)live[key]=true;});});
  var keep=[],drop=[],seen={};
  (Array.isArray(savedKeys)?savedKeys:[]).forEach(
    function(key){
      if(typeof key!=="string"||seen[key])return;
      seen[key]=true;
      if(live[key])keep.push(key);else drop.push(key);});
  return {keep:keep,drop:drop};}
/* inlineplayer:end */

/* editbox:start — pure logic, identical in both UIs */
function editBoxPlan(saved,entries){
  var byId={};
  (Array.isArray(entries)?entries:[]).forEach(function(e){
    if(e&&typeof e.id==="string"&&
        /^[A-Za-z0-9_-]{1,128}$/.test(e.id)&&!byId[e.id])
      byId[e.id]=e;});
  var keep=[],drop=[],seen={};
  (Array.isArray(saved)?saved:[]).forEach(function(s){
    if(!s||typeof s.id!=="string"||
        !/^[A-Za-z0-9_-]{1,128}$/.test(s.id)||
        typeof s.text!=="string"||seen[s.id])return;
    seen[s.id]=true;
    var e=byId[s.id];
    var base=typeof s.base==="string"?s.base:
      (e&&typeof e.text==="string"?e.text:"");
    if(e&&(e.role==="you"||e.role==="user")&&
        e.deleted!==true&&e.undelivered!==true)
      keep.push({id:s.id,text:s.text,base:base,
        current:typeof e.text==="string"?e.text:"",
        changed:typeof e.text==="string"&&e.text!==base,
        warned:s.warned===true});
    else drop.push({id:s.id,text:s.text,base:base,
      reason:e&&e.deleted===true?"deleted":"gone"});});
  return {keep:keep,drop:drop};}
/* editbox:end */

/* editsave:start — pure edit-save race logic,
 * node-tested by extraction; identical in both UIs.
 * Save captures the box words but the box stays editable
 * in flight, so success may only close a box still holding
 * exactly the saved words; anything typed since is newer
 * unsaved work and stays open. Junk never closes a box
 * it cannot read. */
function editSavePlan(sentText, currentText) {
  if (typeof sentText !== "string" ||
      typeof currentText !== "string")
    return { keepBox: true };
  return { keepBox: currentText !== sentText };
}
function editSaveKeptNote(plan) {
  if (!plan || plan.keepBox !== true) return "";
  return " Your newer words typed while saving are " +
    "kept in the edit box, unsaved — Save edit again " +
    "to apply them.";
}
/* editsave:end */
/* recoverdraft:start — pure boot-recovery draft logic,
 * node-tested by extraction; identical in both UIs.
 * Send capture already emptied the composer and cleared
 * the draft, so a draft restored at boot is newer work
 * typed after that send started. Equal text cannot prove
 * it is the recovered message, so recovery never clears
 * the composer or deletes the draft (quote and attachment
 * count included); it only names the kept draft. */
function recoverDraftPlan(entryText, composerText,
                          hasQuote, attachCount) {
  var same = typeof entryText === "string" &&
    entryText !== "" &&
    typeof composerText === "string" &&
    composerText === entryText;
  return { keepDraft: true, clearComposer: false,
    sameText: same,
    hasQuote: same && hasQuote === true,
    attachCount: same &&
      typeof attachCount === "number" &&
      attachCount > 0 && isFinite(attachCount)
      ? Math.floor(attachCount) : 0 };
}
function recoverDraftKeptNote(plan) {
  if (!plan || plan.sameText !== true) return "";
  var extra = plan.hasQuote === true
    ? " with its reply quote" : "";
  if (plan.attachCount > 0)
    extra += (extra ? " and" : " with") + " its " +
      plan.attachCount + " attachment note(s)";
  return " Your newer draft with the same words" + extra +
    " is kept in the composer, unsent.";
}
/* recoverdraft:end */
/* deleteedit:start — pure delete-with-open-edit logic,
 * node-tested by extraction; identical in both UIs.
 * Deleting a message whose edit box holds unsaved words
 * must not destroy them: they go back to the message box,
 * unsent, appended after any draft. An untyped box holds
 * only the message being deleted, so it restores nothing.
 * Junk never restores. */
function deleteEditPlan(boxText, baseText) {
  var unsaved = typeof boxText === "string" &&
    typeof baseText === "string" &&
    boxText !== baseText && !!boxText.trim();
  return { restore: unsaved,
    words: unsaved ? boxText : "" };
}
function deleteMessageConfirmText(plan) {
  var text = "Delete this message from the synced " +
    "transcript on every device? Devon already " +
    "received it; this removes the shared record.";
  if (plan && plan.restore === true)
    text += " Your unsaved edit in the open box will " +
      "be put back in the message box, unsent, so it " +
      "is not lost.";
  return text;
}
function editDropNote(reason, restored) {
  var head = reason === "deleted"
    ? "The message you were editing was deleted"
    : "The message you were editing is no longer " +
      "in this transcript";
  return head + (restored === true
    ? " — your unsaved edit is back in the message " +
      "box, unsent."
    : " — your unsaved edit could not be kept.");
}
/* deleteedit:end */


/* panelcache:start — pure logic, identical in both UIs */
function panelCacheLiveIds(entries,floor){
  var fl=(typeof floor==="number"&&floor>0&&isFinite(floor)&&
    floor<=9007199254740991)?Math.floor(floor):0;
  var live={};
  (Array.isArray(entries)?entries:[]).forEach(function(e){
    if(!e||typeof e!=="object"||e.deleted===true||
       e.undelivered===true||e.queued===true)return;
    var role=e.role==="user"?"you":e.role;
    if(role!=="you"&&role!=="devon")return;
    var seq=(typeof e.seq==="number"&&e.seq>0&&isFinite(e.seq)&&
      e.seq<=9007199254740991)?Math.floor(e.seq):0;
    if(seq&&fl&&seq<=fl)return;
    var found=[],seenIds={};
    /* Clean before cap: junk, bad-id or duplicate
     * rows must never evict the honest id and get
     * its cached panel pruned. */
    (Array.isArray(e.attachments)?e.attachments:[])
      .forEach(function(m){
        if(found.length>=10)return;
        if(m&&typeof m.id==="string"&&
           /^[A-Za-z0-9_-]{1,128}$/.test(m.id)&&
           !seenIds[m.id]){seenIds[m.id]=true;
           found.push(m.id);}});
    if(!found.length&&e.media&&typeof e.media.id==="string"&&
       /^[A-Za-z0-9_-]{1,128}$/.test(e.media.id))
      found.push(e.media.id);
    found.forEach(function(id){live[id]=true;});});
  return live;}
function panelCachePlan(cachedIds,entries,floor){
  var live=panelCacheLiveIds(entries,floor);
  var keep=[],prune=[],seen={};
  (Array.isArray(cachedIds)?cachedIds:[]).forEach(function(id){
    var key=typeof id==="string"?id:"junk:"+String(id);
    if(seen[key])return;seen[key]=true;
    if(typeof id==="string"&&live[id])keep.push(id);
    else prune.push(id);});
  return {keep:keep,prune:prune};}
function panelCacheLive(id,entries,floor){
  return typeof id==="string"&&
    panelCacheLiveIds(entries,floor)[id]===true;}
/* panelcache:end */



  /* Image lightbox: tapping a transcript image opens a full-screen
   * viewer over every image in the retained transcript (deleted
   * entries excluded). Bytes are re-fetched with the owner header
   * (apiBlob) into a blob object URL — no credential in any URL —
   * so an expired image says so honestly instead of showing a
   * broken frame, and Download saves those same bytes. */

  /* Inline player adoption: a transcript rebuild (any sync
   * change) must not stop a playing voice note/video whose
   * entry survives, nor keep one whose entry was deleted or
   * cleared. Active players are stashed before the log
   * clears, reattached as the same node on render, and any
   * unadopted player is stopped and dropped. */
  var inlinePlayerStash = {};
  function stopInlinePlayer(saved) {
    var node = saved && saved.node;
    if (!node) return;
    try { node.pause(); } catch (e) { /* already stopped */ }
    var src = node.getAttribute && node.getAttribute("src");
    if (src && src.indexOf("blob:") === 0) {
      try { URL.revokeObjectURL(src); }
      catch (e) { /* already gone */ }
    }
    if (node.removeAttribute) node.removeAttribute("src");
    try { node.load(); } catch (e) { /* no source now */ }
  }
  function stashInlinePlayers() {
    inlinePlayerStash = {};
    var log = $("chat-log");
    if (!log || !log.querySelectorAll) return;
    var nodes = log.querySelectorAll(
      "audio[data-inline-player]," +
      "video[data-inline-player]");
    Array.prototype.forEach.call(nodes, function (node) {
      var key = node.getAttribute("data-inline-player");
      if (!key || inlinePlayerStash[key]) return;
      var active = !node.paused ||
        (node.currentTime > 0 && !node.ended);
      if (!active) return;
      var speed = null;
      var pip = null;
      if (node.parentNode &&
          node.parentNode.querySelector) {
        speed = node.parentNode.querySelector(
          '[data-inline-speed="' + key + '"]');
        pip = node.parentNode.querySelector(
          '[data-inline-pip="' + key + '"]');
      }
      inlinePlayerStash[key] = { node: node, speed: speed,
        pip: pip, playing: !node.paused };
    });
    var plan = inlinePlayerAdoptPlan(
      Object.keys(inlinePlayerStash), chatTranscript);
    plan.drop.forEach(function (key) {
      stopInlinePlayer(inlinePlayerStash[key]);
      delete inlinePlayerStash[key];
    });
  }
  function adoptInlinePlayer(key) {
    var saved = key && inlinePlayerStash[key];
    if (!saved) return null;
    delete inlinePlayerStash[key];
    return saved;
  }
  function dropInlinePlayers() {
    Object.keys(inlinePlayerStash).forEach(function (key) {
      stopInlinePlayer(inlinePlayerStash[key]);
    });
    inlinePlayerStash = {};
  }
  var lightboxState = { list: [], index: -1, urls: {},
    returnFocus: null, seq: 0, zoom: 1, zoomFit: 0 };
  function lightboxEl() { return $("chat-lightbox"); }
  function ensureLightbox() {
    var box = lightboxEl();
    if (box) return box;
    box = el("div", "chat-lightbox");
    box.id = "chat-lightbox";
    box.hidden = true;
    box.setAttribute("role", "dialog");
    box.setAttribute("aria-modal", "true");
    box.setAttribute("aria-label", "Image viewer");
    var stage = el("div", "chat-lightbox-stage");
    stage.id = "chat-lightbox-stage";
    var img = el("img", "chat-lightbox-img");
    img.id = "chat-lightbox-img";
    img.title = "Click to zoom";
    stage.appendChild(img);
    img.addEventListener("click", function () {
      setLightboxZoom("toggle"); });
    stage.addEventListener("click", function (ev) {
      if (ev.target === stage) closeLightbox(); });
    var status = el("div", "chat-lightbox-status");
    status.id = "chat-lightbox-status";
    var bar = el("div", "chat-lightbox-bar");
    function btn(id, text, label) {
      var b = el("button", "chat-lightbox-btn", text);
      b.type = "button"; b.id = id;
      b.setAttribute("aria-label", label);
      bar.appendChild(b); return b;
    }
    btn("chat-lightbox-prev", "‹ Prev", "Previous image")
      .addEventListener("click", function () {
        lightboxShow(lightboxStep(lightboxState.index, -1,
          lightboxState.list.length)); });
    var counter = el("span", "chat-lightbox-counter");
    counter.id = "chat-lightbox-counter";
    bar.appendChild(counter);
    btn("chat-lightbox-next", "Next ›", "Next image")
      .addEventListener("click", function () {
        lightboxShow(lightboxStep(lightboxState.index, 1,
          lightboxState.list.length)); });
    btn("chat-lightbox-zoom", "Zoom", "Zoom this image")
      .addEventListener("click", function () {
        setLightboxZoom("toggle"); });
    var dl = el("a", "chat-lightbox-btn", "Download");
    dl.id = "chat-lightbox-download";
    dl.setAttribute("aria-label", "Download this image");
    bar.appendChild(dl);
    btn("chat-lightbox-close", "Close ✕", "Close image viewer")
      .addEventListener("click", closeLightbox);
    var caption = el("div", "chat-lightbox-caption");
    caption.id = "chat-lightbox-caption";
    box.appendChild(stage); box.appendChild(status);
    box.appendChild(caption); box.appendChild(bar);
    box.addEventListener("click", function (ev) {
      if (ev.target === box) closeLightbox(); });
    box.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape") { ev.preventDefault(); closeLightbox(); }
      else if (ev.key === "ArrowLeft") { ev.preventDefault();
        lightboxShow(lightboxStep(lightboxState.index, -1,
          lightboxState.list.length)); }
      else if (ev.key === "ArrowRight") { ev.preventDefault();
        lightboxShow(lightboxStep(lightboxState.index, 1,
          lightboxState.list.length)); }
      else if (ev.key === "+" || ev.key === "=") {
        ev.preventDefault(); setLightboxZoom("in"); }
      else if (ev.key === "-" || ev.key === "_") {
        ev.preventDefault(); setLightboxZoom("out"); }
      else if (ev.key === "0") {
        ev.preventDefault(); setLightboxZoom("reset"); }
      else if (ev.key === "Tab") {
        var focusables = box.querySelectorAll(
          "button, a[href]");
        if (!focusables.length) return;
        var first = focusables[0];
        var last = focusables[focusables.length - 1];
        if (ev.shiftKey && document.activeElement === first) {
          ev.preventDefault(); last.focus();
        } else if (!ev.shiftKey &&
                   document.activeElement === last) {
          ev.preventDefault(); first.focus(); } } });
    document.body.appendChild(box);
    return box;
  }
  function paintLightboxZoom() {
    var img = $("chat-lightbox-img");
    var btn = $("chat-lightbox-zoom");
    if (!img || !btn) return;
    var level = lightboxState.zoom;
    img.classList.toggle(
      "chat-lightbox-img-zoomed", level > 1);
    img.style.width = lightboxZoomWidth(
      lightboxState.zoomFit, level);
    btn.textContent = lightboxZoomLabel(level);
    btn.setAttribute("aria-pressed",
      level > 1 ? "true" : "false");
    btn.disabled = !!img.hidden;
  }
  function resetLightboxZoom() {
    lightboxState.zoom = 1;
    lightboxState.zoomFit = 0;
    var stage = $("chat-lightbox-stage");
    if (stage) {
      stage.scrollLeft = 0; stage.scrollTop = 0; }
    paintLightboxZoom();
  }
  function setLightboxZoom(action) {
    var img = $("chat-lightbox-img");
    if (!img || img.hidden) return;
    if (lightboxState.zoom === 1)
      lightboxState.zoomFit = img.clientWidth;
    lightboxState.zoom = lightboxZoomPlan(
      lightboxState.zoom, action);
    paintLightboxZoom();
    var stage = $("chat-lightbox-stage");
    if (stage && lightboxState.zoom > 1) {
      stage.scrollLeft = Math.max(0,
        (img.clientWidth - stage.clientWidth) / 2);
      stage.scrollTop = Math.max(0,
        (img.clientHeight - stage.clientHeight) / 2);
    } else if (stage) {
      stage.scrollLeft = 0; stage.scrollTop = 0; }
  }
  function lightboxShow(index) {
    var list = lightboxState.list;
    if (index < 0 || index >= list.length) return;
    lightboxState.index = index;
    var m = list[index];
    resetLightboxZoom();
    var seq = ++lightboxState.seq;
    var img = $("chat-lightbox-img");
    var status = $("chat-lightbox-status");
    var dl = $("chat-lightbox-download");
    paintLightboxCaption(m);
    $("chat-lightbox-counter").textContent =
      (index + 1) + " / " + list.length;
    $("chat-lightbox-prev").disabled = list.length < 2;
    $("chat-lightbox-next").disabled = list.length < 2;
    img.alt = lightboxCaption(m);
    dl.removeAttribute("href");
    dl.download = lightboxDownloadName(m);
    var cached = lightboxState.urls[m.id];
    if (cached) {
      img.src = cached; img.hidden = false;
      status.textContent = ""; dl.href = cached;
      paintLightboxZoom(); return;
    }
    img.hidden = true; img.removeAttribute("src");
    paintLightboxZoom();
    status.textContent = "Loading " + m.name + "…";
    apiBlob("/console/media?id=" + encodeURIComponent(m.id))
      .then(function (blob) {
        if (seq !== lightboxState.seq) return;
        var url = URL.createObjectURL(blob);
        lightboxState.urls[m.id] = url;
        img.src = url; img.hidden = false;
        status.textContent = ""; dl.href = url;
        paintLightboxZoom();
      })
      .catch(function (err) {
        if (seq !== lightboxState.seq) return;
        img.hidden = true;
        paintLightboxZoom();
        status.textContent = "Image unavailable: " + err.message;
      });
  }
  function openLightbox(mediaId, opener) {
    var list = lightboxImages(chatTranscript, presenceSynced);
    var index = -1;
    list.forEach(function (m, i) {
      if (m.id === String(mediaId)) index = i; });
    if (index < 0) return;
    pruneLightboxUrls(list);
    lightboxState.list = list;
    lightboxState.returnFocus = opener || document.activeElement;
    var box = ensureLightbox();
    box.hidden = false;
    lightboxShow(index);
    $("chat-lightbox-close").focus();
  }
  function pruneLightboxUrls(list) {
    var plan = lightboxRefreshPlan(null, -1, list,
      Object.keys(lightboxState.urls));
    plan.prune.forEach(function (id) {
      try {
        URL.revokeObjectURL(lightboxState.urls[id]);
      } catch (e) { /* already gone */ }
      delete lightboxState.urls[id];
    });
  }
  function refreshLightboxCaption() {
    var box = lightboxEl();
    if (!box || box.hidden || lightboxState.index < 0)
      return;
    var cur = lightboxState.list[lightboxState.index];
    if (!cur) return;
    var list = lightboxImages(chatTranscript,
      presenceSynced);
    var plan = lightboxRefreshPlan(cur.id,
      lightboxState.index, list,
      Object.keys(lightboxState.urls));
    plan.prune.forEach(function (id) {
      try {
        URL.revokeObjectURL(lightboxState.urls[id]);
      } catch (e) { /* already gone */ }
      delete lightboxState.urls[id];
    });
    if (plan.action === "close") {
      lightboxState.list = [];
      lightboxState.index = -1;
      var img = $("chat-lightbox-img");
      img.removeAttribute("src");
      img.alt = "";
      paintLightboxCaption(null);
      $("chat-lightbox-download")
        .removeAttribute("href");
      closeLightbox();
      return;
    }
    lightboxState.list = list;
    if (plan.action === "move") {
      lightboxShow(plan.index);
      $("chat-lightbox-status").textContent =
        "That image is no longer in the transcript " +
        "(deleted, cleared, or trimmed).";
      return;
    }
    lightboxState.index = plan.index;
    var m = list[plan.index];
    paintLightboxCaption(m);
    $("chat-lightbox-img").alt = lightboxCaption(m);
    $("chat-lightbox-counter").textContent =
      (plan.index + 1) + " / " + list.length;
    $("chat-lightbox-prev").disabled = list.length < 2;
    $("chat-lightbox-next").disabled = list.length < 2;
  }
  function closeLightbox() {
    var box = lightboxEl();
    if (!box || box.hidden) return;
    box.hidden = true;
    lightboxState.seq += 1;
    resetLightboxZoom();
    var back = lightboxState.returnFocus;
    lightboxState.returnFocus = null;
    if (back && back.focus && back.isConnected !== false)
      back.focus();
    else {
      var composer = $("chat-input");
      if (composer && composer.focus) composer.focus();
    }
  }

  /* A media reply part: fetch the bytes with the owner header and
   * render by kind — image inline, audio/video playable, anything
   * else a download link. Expired/unavailable media says so in the
   * bubble instead of leaving a blank or a bare [media] line. The
   * transcript keeps the media descriptor (opaque id only), so a
   * reload re-fetches while it is still within its server TTL. */
  function chatAddMedia(media, persist, opts) {
    media = media || {};
    var kind = media.kind || media.media_kind || "document";
    var name = String(media.name || "file");
    var caption = String(media.caption || "");
    var log = $("chat-log");
    var role = opts && opts.role === "user" ? "user" : "devon";
    var row = el("div", "chat-row " + role);
    row.appendChild(el("div", "chat-who",
      role === "user" ? "You" : "Devon"));
    var bubble = el("div", "chat-bubble chat-media");
    var qb = opts && quoteBlock(opts.quote);
    if (qb) bubble.appendChild(qb);
    var label = el("div", "chat-media-label", caption);
    applyFramedDir(label, caption, caption);
    bubble.appendChild(label);
    var capBtn = longMsgToggle(
      (opts && opts.entry) || (opts && opts.originEntry) || opts,
      label, caption, media.id);
    if (capBtn) bubble.appendChild(capBtn);
    var status = el("div", "chat-media-status",
      "Loading " + name + "…");
    bubble.appendChild(status);
    if (opts && opts.entry && opts.entry.edited) {
      bubble.appendChild(el("div", "chat-edited-mark",
        "(edited)"));
    }
    var mediaLike = stampLike(opts, persist);
    bubble.appendChild(stampNode(mediaLike));
    var rb = opts && replyButton(opts.entry || opts);
    if (rb) bubble.appendChild(rb);
    attachSwipeReply(bubble, opts && (opts.entry || opts));
    attachDoubleTapHeart(bubble,
      opts && (opts.entry || opts));
    if (opts && opts.entry) {
      bubble.appendChild(copyButton(opts.entry));
      var mediaShareBtn = shareButton(opts.entry);
      if (mediaShareBtn) bubble.appendChild(mediaShareBtn);
      var mediaLinkBtn = copyLinkButton(opts.entry);
      if (mediaLinkBtn) bubble.appendChild(mediaLinkBtn);
      var mediaListen = listenButton(opts.entry);
      if (mediaListen) bubble.appendChild(mediaListen);
    } else if (opts && opts.copyEntry) {
      var copyOnly = { text: "", attachments: [media],
        role: role === "user" ? "you" : "devon" };
      bubble.appendChild(copyButton(copyOnly));
      var copyShareBtn = shareButton(copyOnly);
      if (copyShareBtn) bubble.appendChild(copyShareBtn);
      var copyListen = listenButton(copyOnly);
      if (copyListen) bubble.appendChild(copyListen);
    }
    if (opts && opts.entry) {
      editDeleteButtons(opts.entry, bubble);
      var pb = pinButton(opts.entry);
      if (pb) bubble.appendChild(pb);
      var svb = saveButton(opts.entry);
      if (svb) bubble.appendChild(svb);
      var rmb = remindButton(opts.entry);
      if (rmb) bubble.appendChild(rmb);
      var thb = threadButton(opts.entry);
      if (thb) bubble.appendChild(thb);
      var xb = reactionBar(opts.entry);
      if (xb) bubble.appendChild(xb);
    }
    if (opts && opts.entry && opts.entry.id) {
      tagEntryFocus(bubble, opts.entry.id);
    }
    row.appendChild(bubble);
    var wasNearMedia = unreadNear();
    appendStampDivider(log, mediaLike);
    log.appendChild(row);
    if (wasNearMedia || role === "user") {
      log.scrollTop = log.scrollHeight;
    }
    if (persist !== false) {
      var descriptor = { id: String(media.id || ""), kind: kind,
        name: name, caption: caption.slice(0, 2000).replace(/[\uD800-\uDBFF]$/, ""),
        mime: String(media.mime || "") };
      if (caption.length > 2000 ||
          (caption.length === 2000 &&
           media.caption_truncated === true)) {
        descriptor.caption_truncated = true;
      }
      if (media.voice === true && kind === "audio") {
        descriptor.voice = true;
      }
      var mediaEntry = {
        role: role,
        text: (opts && opts.text) || ((caption ? caption + " " : "") +
          "[" + kind + ": " + name + "]"),
        media: descriptor,
      };
      if (opts && opts.attachments) {
        mediaEntry.attachments = opts.attachments;
      }
      if (opts && opts.id) mediaEntry.id = opts.id;
      if (opts && opts.seq) mediaEntry.seq = opts.seq;
      if (stampTs(mediaLike.ts)) mediaEntry.ts = mediaLike.ts;
      if (opts && opts.quote) {
        var q = cleanQuote(opts.quote);
        if (q) mediaEntry.quote = q;
      }
      linkEntryNode(mediaEntry, row, bubble, null, null);
      chatTranscript.push(mediaEntry);
      saveChatState();
    }
    refreshUnread(true);
    if (opts && opts.entry) {
      linkEntryNode(opts.entry, row, bubble, null, null);
    }
    if (!media.id) {
      status.textContent =
        "Media unavailable: no media id was supplied.";
      return;
    }
    var adoptedPlayer = adoptInlinePlayer(
      inlinePlayerKey(String(media.id), kind));
    if (adoptedPlayer) {
      var adoptedOrigin = (opts && opts.originEntry) ||
        (opts && opts.entry) || { role: role };
      adoptedPlayer.node.setAttribute("aria-label",
        mediaNodeLabel(
          { id: media.id, kind: kind, name: name,
            caption: caption, voice: media.voice,
            caption_truncated:
              media.caption_truncated === true },
          adoptedOrigin, presenceSynced));
      status.textContent = "";
      bubble.appendChild(adoptedPlayer.node);
      if (adoptedPlayer.speed) {
        bubble.appendChild(adoptedPlayer.speed);
      }
      if (adoptedPlayer.pip) {
        bubble.appendChild(adoptedPlayer.pip);
      }
      if (opts && opts.entry && opts.entry.id) {
        tagEntryFocus(bubble, opts.entry.id);
      }
      if (adoptedPlayer.playing &&
          adoptedPlayer.node.paused &&
          adoptedPlayer.node.play) {
        var resumed = adoptedPlayer.node.play();
        if (resumed && resumed.catch) {
          resumed.catch(function () { /* tap to resume */ });
        }
      }
      return;
    }
    var streamable = kind === "image" || kind === "audio" ||
      kind === "video";
    var mediaReady = streamable && settings.mode === "proxy"
      ? ensureMediaWorker().then(function (ready) {
          if (!ready) {
            return apiBlob("/console/media?id=" +
              encodeURIComponent(media.id));
          }
          return probeMedia(media.id).then(function () {
            postMediaToken();
            return { streamUrl: "/api/console/media?id=" +
              encodeURIComponent(media.id) };
          });
        })
      : apiBlob("/console/media?id=" + encodeURIComponent(media.id));
    mediaReady
      .then(function (blob) {
        var url = blob && blob.streamUrl
          ? blob.streamUrl : URL.createObjectURL(blob);
        var node;
        var speedBtn = null;
        var pipBtn = null;
        var originEntry = (opts && opts.originEntry) ||
          (opts && opts.entry) || { role: role };
        var mediaLabel = mediaNodeLabel(
          { id: media.id, kind: kind, name: name,
            caption: caption, voice: media.voice,
            caption_truncated:
              media.caption_truncated === true },
          originEntry, presenceSynced);
        if (kind === "image") {
          node = el("button", "chat-media-open");
          node.type = "button";
          node.setAttribute("aria-label",
            "View image full screen: " + mediaLabel);
          var thumb = el("img", "chat-media-img");
          thumb.alt = mediaLabel;
          if (devonMediaFrugality().lazyImages) {
            thumb.loading = "lazy";
          }
          thumb.decoding = "async";
          thumb.src = url;
          node.appendChild(thumb);
          (function (btn, mid) {
            btn.addEventListener("click", function () {
              openLightbox(mid, btn); });
          })(node, media.id);
        } else if (kind === "audio") {
          node = el("audio", "chat-media-audio");
          node.setAttribute("data-inline-player",
            inlinePlayerKey(String(media.id), kind));
          node.setAttribute("aria-label", mediaLabel);
          node.controls = true;
          node.preload = devonMediaFrugality().preload;
          speedBtn = wireAudioPlayer(node);
        } else if (kind === "video") {
          node = el("video", "chat-media-video");
          node.setAttribute("data-inline-player",
            inlinePlayerKey(String(media.id), kind));
          node.setAttribute("aria-label", mediaLabel);
          node.controls = true;
          node.preload = devonMediaFrugality().preload;
          markInlineVideo(node);
          pipBtn = makePipButton(node);
        } else {
          node = el("a", "chat-media-download",
            "Download " + name);
          node.setAttribute("aria-label",
            "Download " + mediaLabel);
          node.download = name;
        }
        if (node.tagName !== "BUTTON") node.src = url;
        if (node.tagName === "A") node.href = url;
        status.textContent = "";
        bubble.appendChild(node);
        if (speedBtn) speedBtn.setAttribute(
          "data-inline-speed",
          inlinePlayerKey(String(media.id), kind));
        if (speedBtn) bubble.appendChild(speedBtn);
        if (pipBtn) pipBtn.setAttribute(
          "data-inline-pip",
          inlinePlayerKey(String(media.id), kind));
        if (pipBtn) bubble.appendChild(pipBtn);
        if (opts && opts.entry && opts.entry.id) {
          tagEntryFocus(bubble, opts.entry.id);
        }
        if (unreadNear()) log.scrollTop = log.scrollHeight;
      })
      .catch(function (err) {
        status.textContent =
          "Media unavailable: " + err.message;
      });
  }

  /* Server-side transcript sync: the adapter records every owner
   * message and reply part, so another device shows the same
   * conversation. Merge by stable entry id (no duplication, parts
   * still drain per tab — sync never steals one); pre-sync local
   * entries import once under client ids, undelivered never
   * imports (it never reached Devon, so it stays local, labelled);
   * an epoch bump (clear everywhere) drops this browser's synced
   * copy; the local floor keeps a this-browser clear cleared. */
  function mergeServerTranscript(entries, updates, pinList,
                                 reactionList, savedRaw,
                                 remindersRaw,
                                 favouritesRaw,
                                 recentsRaw,
                                 emojiRecentsRaw,
                                 preferencesRaw,
                                 notifyRaw,
                                 readRaw,
                                 draftRaw,
                                 outboxRaw,
                                 outboxCancelledRaw,
                                 undeliveredRaw,
                                 undeliveredResolvedRaw,
                                 currentPlaceRaw,
                                 presenceRaw,
                                 ownerTypingRaw,
                                 ownerRecordingRaw,
                                 ownerDictatingRaw,
                                 markSnap, syncSnap) {
    favouritesNoteSync(favouritesRaw, syncSnap);
    recentsNoteSync(recentsRaw, syncSnap);
    emojiRecentsNoteSync(emojiRecentsRaw, syncSnap);
    preferencesNoteSync(preferencesRaw, syncSnap);
    notifyWantNoteSync(notifyRaw, syncSnap);
    readSeqNoteSync(readRaw, syncSnap);
    draftSyncNoteSync(draftRaw);
    outboxSyncNoteSync(outboxRaw,
      outboxCancelledRaw, syncSnap);
    undeliveredSyncNoteSync(undeliveredRaw,
      undeliveredResolvedRaw, syncSnap);
    placeNoteSync(currentPlaceRaw, syncSnap);
    presenceNoteSync(presenceRaw, syncSnap);
    ownerTypingNoteSync(ownerTypingRaw, syncSnap);
    ownerRecordingNoteSync(ownerRecordingRaw,
      syncSnap);
    ownerDictatingNoteSync(ownerDictatingRaw,
      syncSnap);
    if (Array.isArray(pinList) &&
        markListSyncApplyPlan(markListMutations,
          markSnap, "pin").apply) {
      var cleanedPins = cleanPins(pinList);
      if (JSON.stringify(cleanedPins) !==
          JSON.stringify(chatPins)) {
        chatPins = cleanedPins;
        renderPins();
        refreshPinButtons();
      }
    }
    if (Array.isArray(reactionList) &&
        markListSyncApplyPlan(markListMutations,
          markSnap, "react").apply) {
      var cleanedReactions = cleanReactions(reactionList);
      if (JSON.stringify(cleanedReactions) !==
          JSON.stringify(chatReactions)) {
        chatReactions = cleanedReactions;
        refreshReactions();
      }
    }
    if (Array.isArray(savedRaw) &&
        markListSyncApplyPlan(markListMutations,
          markSnap, "saved").apply) {
      var cleanedSaved = cleanSaved(savedRaw);
      if (JSON.stringify(cleanedSaved) !==
          JSON.stringify(chatSaved)) {
        chatSaved = cleanedSaved;
        renderSaved();
        refreshSaveButtons();
      }
    }
    if (Array.isArray(remindersRaw) &&
        markListSyncApplyPlan(markListMutations,
          markSnap, "remind").apply) {
      var cleanedReminders = cleanReminders(remindersRaw);
      if (JSON.stringify(cleanedReminders) !==
          JSON.stringify(chatReminders)) {
        chatReminders = cleanedReminders;
        renderReminders();
      }
    }
    var known = Object.create(null), changed = false;
    chatTranscript.forEach(function (e) {
      if (e.id) known[e.id] = true;
    });
    (entries || []).forEach(function (raw) {
      var e = cleanChatEntry(raw);
      if (!e || !e.id || known[e.id]) return;
      if (e.seq && e.seq <= chatSyncFloor) return;
      known[e.id] = true;
      chatTranscript.push(e);
      changed = true;
    });
    (updates || []).forEach(function (u) {
      var e = cleanChatEntry(u && u.entry);
      if (!e || !e.id) return;
      if (e.seq && e.seq <= chatSyncFloor) return;
      var before = JSON.stringify(chatTranscript.filter(
        function (x) { return x.id === e.id; })[0] || null);
      chatTranscript = applyTranscriptUpdate(chatTranscript, e);
      if (JSON.stringify(e) !== before) changed = true;
      if (pendingReply && pendingReply.id === e.id &&
          e.deleted) clearReply();
    });
    if (changed) {
      chatTranscript.sort(function (a, b) {
        return (a.seq || 1e15) - (b.seq || 1e15);
      });
      chatTranscript = chatTranscript.slice(-100);
      saveChatState();
      renderChatAll();
    }
    return changed;
  }
  function dropRefusedLegacy(legacy) {
    var ids = {};
    legacy.forEach(function (e) { ids[e.id] = true; });
    chatTranscript = chatTranscript.filter(function (e) {
      return !ids[e.id];
    });
    saveChatState();
    renderChatAll();
  }
  function importLegacyTranscript() {
    var legacy = chatTranscript.filter(function (e) {
      return isLegacyImportable(e);
    });
    if (!legacy.length) return Promise.resolve();
    legacy.forEach(function (e) {
      var oldId = e.id;
      e.id = "c-" + Math.random().toString(36).slice(2) +
        Date.now().toString(36);
      if (pendingReply && pendingReply.id === oldId) {
        pendingReply.id = e.id;
        saveDraft();
      }
    });
    saveChatState();
    var chain = Promise.resolve();
    for (var i = 0; i < legacy.length; i += 10) {
      (function (batch) {
        chain = chain.then(function () {
          return api("/console/transcript/import", {
            method: "POST",
            body: { epoch: chatSyncEpoch,
                    entries: batch.map(function (e) {
              return { id: e.id, role: e.role, text: e.text,
                       media: e.media,
                       attachments: e.attachments,
                       quote: e.quote };
            }) },
          }).catch(function (err) {
            if (err && err.code === "transcript_cleared") {
              /* Pre-clear legacy history: drop it here too
               * and let sync adopt the new epoch. */
              dropRefusedLegacy(legacy);
              return null;
            }
            throw err;
          });
        });
      })(legacy.slice(i, i + 10));
    }
    return chain;
  }
  /* One sync page holds 200; the retained window holds
   * more. Follow has_more/next_after until whole — noting
   * latest_seq after a cut page would skip the rest
   * forever. */
  function fetchTranscriptPages(after) {
    var pages = [];
    function step(cursor, left) {
      return api("/console/transcript?after=" + cursor +
        "&limit=200").then(function (d) {
        pages.push(d);
        if (d && d.has_more === true &&
            typeof d.next_after === "number" &&
            d.next_after > cursor && left > 1) {
          return step(d.next_after, left - 1);
        }
        return pages;
      });
    }
    return step(after, 50);
  }
  function mergeTranscriptPages(pages, markSnap,
                                syncSnap) {
    pages.forEach(function (d) {
      noteChatTimezone(d);
      mergeServerTranscript(d && d.entries, d && d.updates,
        d && d.pins, d && d.reactions, d && d.saved,
        d && d.reminders, d && d.favourites,
        d && d.recents, d && d.emoji_recents,
        d ? d.preferences : undefined,
          d ? d.notify_want : undefined,
          d ? d.read_seq : undefined,
          d ? d.composer_draft : undefined,
          d ? d.outbox_items : undefined,
          d ? d.outbox_cancelled : undefined,
          d ? d.undelivered_items : undefined,
          d ? d.undelivered_resolved : undefined,
          d ? d.current_place : undefined,
          d ? d.presence : undefined,
          d ? d.owner_typing : undefined,
          d ? d.owner_recording : undefined,
          d ? d.owner_dictating : undefined, markSnap,
          syncSnap);
    });
    var last = pages[pages.length - 1];
    if (last && last.has_more !== true) noteChatCursor(last);
  }
  function syncTranscript() {
    if (chatSyncBusy) return Promise.resolve();
    if (settings.mode === "direct" && !settings.apiBase) {
      return Promise.resolve();
    }
    chatSyncBusy = true;
    var markSnap =
      markListSnapshotPlan(markListMutations);
    var syncSnap =
      syncSnapSnapshotPlan(syncSnapMutations);
    return importLegacyTranscript().then(function () {
      return fetchTranscriptPages(chatMaxSeq());
    }).then(function (pages) {
      var d = pages[0];
      if (d && typeof d.epoch === "number" &&
          d.epoch !== chatSyncEpoch) {
        var firstSync = !chatSyncEpoch && !chatSyncFloor;
        chatSyncEpoch = d.epoch;
        try {
          localStorage.setItem(CHAT_EPOCH_KEY, String(chatSyncEpoch));
        } catch (e) { /* ignore */ }
        if (!firstSync) {
          chatTranscript = chatTranscript.filter(function (e) {
            return e.undelivered || !e.seq;
          });
          /* Cleared everywhere: the parent is gone
           * server-side, so its words leave the reply
           * bar and the saved draft too. */
          clearReply();
          closeRemindChooser();
          chatSyncFloor = 0;
          unreadReadSeq = 0;
          saveUnreadRead();
          try { localStorage.setItem(CHAT_FLOOR_KEY, "0"); }
          catch (e) { /* ignore */ }
          saveChatState();
          renderChatAll();
        }
        chatSyncCursor = 0;
        var markSnap2 =
          markListSnapshotPlan(markListMutations);
        var syncSnap2 =
          syncSnapSnapshotPlan(syncSnapMutations);
        return fetchTranscriptPages(0)
          .then(function (pages2) {
            mergeTranscriptPages(pages2, markSnap2,
              syncSnap2);
          });
      }
      mergeTranscriptPages(pages, markSnap, syncSnap);
    }).catch(function () {
      /* Sync failure keeps local history; send/poll surface the
       * real connection error where the user is looking. */
    }).then(function () { chatSyncBusy = false; });
  }

  /* One poll drains this tab's reply parts + typing. The session id
   * selects this tab's own cursor server-side, so another tab
   * polling at the same time receives its own complete stream and
   * neither steals parts from the other; late replies after the
   * wait window still render instead of being lost. */
  function pollConsole() {
    chatPollCount++;
    chatPollInFlight++;
    if (chatPollCount % 10 === 1) syncTranscript();
    var q = "?session_id=" + encodeURIComponent(chatSessionId);
    return api("/console/parts" + q).then(function (resp) {
      var parts = (resp && resp.parts) || [];
      if (resp && resp.dropped) {
        chatAdd("devon", "(" + resp.dropped + " earlier reply part(s) " +
          "expired before this tab read them.)", false);
      }
      var entryIds = (resp && resp.entry_ids) || [];
      var entrySeqs = (resp && resp.entry_seqs) || [];
      var entryTss = (resp && resp.entry_ts) || [];
      parts.forEach(function (part, i) {
        if (!partFloorShow(entrySeqs[i], chatSyncFloor))
          return; /* cleared in this browser — no resurrect */
        if (entryIds[i] && chatTranscript.some(function (e) {
          return e.id === entryIds[i];
        })) return; /* already merged from sync — never twice */
        var tag = { id: entryIds[i], seq: entrySeqs[i],
          ts: entryTss[i] };
        if (part && typeof part === "object" && part.kind === "media") {
          tag.copyEntry = true;
          chatAddMedia(part.media || {}, true, tag);
        } else {
          chatAdd("devon", String(part), true, tag);
        }
      });
      if (parts.length) chatWaitingSince = 0;
      return api("/console/typing" + q).then(function (t) {
        if (t && t.typing) {
          $("chat-meta").textContent = "Devon is typing…";
        } else if (chatWaitingSince &&
                   Date.now() - chatWaitingSince > 180000) {
          $("chat-meta").textContent =
            "No reply yet after 3 minutes — Devon may still be working. " +
            "This page keeps checking; a late reply will appear here.";
          chatWaitingSince = Date.now(); /* re-warn at most every 3 min */
        } else if (!chatWaitingSince) {
          $("chat-meta").textContent = "";
        }
        return parts.length;
      });
    }).then(function (v) {
      chatPollInFlight--; return v;
    }, function (e) {
      chatPollInFlight--; throw e;
    });
  }
  function chatPollPlan() {
    return pollTickPlan(chatPollInFlight > 0,
      typeof document !== "undefined" ?
        document.hidden : undefined,
      typeof navigator !== "undefined" ?
        navigator.onLine : undefined);
  }
  function scheduleConsolePoll(delayMs) {
    if (!chatPollWired) {
      chatPollWired = true;
      /* Backoff is never felt by a person looking at
       * Devon: returning to the tab or regaining the
       * connection polls and syncs immediately. */
      document.addEventListener("visibilitychange",
        function () {
          if (!document.hidden) runConsolePollTick(true);
        });
      window.addEventListener("online", function () {
        chatPollFailStreak = 0;
        runConsolePollTick(true);
      });
    }
    if (chatPollTimer) clearTimeout(chatPollTimer);
    var delay = (typeof delayMs === "number" &&
      isFinite(delayMs) && delayMs >= 0) ? delayMs :
      pollCadencePlan(
        typeof document !== "undefined" ?
          document.hidden : undefined,
        typeof navigator !== "undefined" ?
          navigator.onLine : undefined).delayMs;
    chatPollTimer = setTimeout(function () {
      runConsolePollTick(false);
    }, delay);
  }
  function runConsolePollTick(immediate) {
    if (chatPollTimer) {
      clearTimeout(chatPollTimer);
      chatPollTimer = null;
    }
    var plan = chatPollPlan();
    if (plan.run) {
      Promise.resolve().then(pollConsole).then(function () {
        chatPollFailStreak =
          pollHealthNext(chatPollFailStreak, true);
        if (chatPollHealthShown) {
          chatPollHealthShown = false;
          testConnection(false);
        }
      }, function (err) {
        /* A dead server or revoked token must not leave
         * the bar claiming Connected: count consecutive
         * failures and name it (pollHealthPlan). Only a
         * configured tab can cry unreachable -- with no
         * API address the bar already says so. */
        if (!(settings.mode === "proxy" || settings.apiBase))
          return;
        chatPollFailStreak =
          pollHealthNext(chatPollFailStreak, false);
        var health = pollHealthPlan(chatPollFailStreak,
          err && err.status,
          typeof navigator !== "undefined" ?
            navigator.onLine : undefined);
        if (health.show) {
          chatPollHealthShown = true;
          setConn("bad", health.text);
        }
      });
    }
    if (immediate === true) syncTranscript();
    scheduleConsolePoll(plan.delayMs);
  }

  function fileToB64(file) {
    return file.arrayBuffer().then(function (buf) {
      var bytes = new Uint8Array(buf), out = "", CH = 32768;
      for (var i = 0; i < bytes.length; i += CH) {
        out += String.fromCharCode.apply(
          null, bytes.subarray(i, i + CH));
      }
      return btoa(out);
    });
  }

  /* Multi-attachment picks: up to 10 files, 20 MB each, 50 MB
   * total, each removable, audio flaggable voice per file. A
   * recording rides alongside picks. The server batch is atomic:
   * one bad file refuses the whole message naming it and picks
   * stay here so it can be removed and resent. */
/* pickremove:start — pure pasted-pick removal logic,
 * node-tested by extraction; identical in both UIs.
 * A pasted file's only copy lives in this browser: the
 * clipboard may no longer hold it, so Remove must ask
 * first and name that fate. Files chosen from disk or
 * dropped exist on disk and can be attached again, so
 * they stay one-click; junk source never asks. */
function pickRemoveConfirmText(item) {
  if (!item || typeof item !== "object" ||
      item.source !== "paste") return "";
  var name = typeof item.name === "string" && item.name.trim()
    ? item.name.trim()
    : (item.file && typeof item.file.name === "string" &&
       item.file.name.trim() && item.file.name !== "blob"
       ? item.file.name.trim() : "pasted file");
  var size = item.file && typeof item.file.size === "number" &&
    isFinite(item.file.size) && item.file.size > 0
    ? " (" + Math.max(1,
        Math.round(item.file.size / 1024)) + " KB)" : "";
  return "Remove " + name + size + "? It was pasted, so " +
    "the only copy is in this browser and the clipboard " +
    "may no longer hold it. This cannot be undone.";
}
/* pickremove:end */
  var pickedFiles = [];
  var MAX_ATTACHMENTS = 10;
  var MAX_TOTAL_BYTES = 50000000;
  function renderPicked() {
    var box = $("chat-attach-list");
    if (!box) return;
    box.innerHTML = "";
    pickedFiles.forEach(function (item, i) {
      var row = el("span", "field-hint",
        (item.name || item.file.name) + " (" +
        Math.max(1, Math.round(item.file.size / 1024)) + " KB) ");
      if (item.file.type.indexOf("audio/") === 0) {
        var lab = el("label", "field-hint");
        var cb = document.createElement("input");
        cb.type = "checkbox";
        cb.checked = !!item.voice;
        cb.addEventListener("change", function () {
          item.voice = cb.checked;
        });
        lab.appendChild(cb);
        lab.appendChild(document.createTextNode(" voice note "));
        row.appendChild(lab);
      }
      var rm = el("button", "btn btn-ghost", "Remove");
      rm.type = "button";
      rm.addEventListener("click", function () {
        var ask = pickRemoveConfirmText(item);
        if (ask && !confirm(ask)) return;
        pickedFiles.splice(i, 1);
        renderPicked();
      });
      row.appendChild(rm);
      box.appendChild(row);
    });
    var name = $("chat-attach-name");
    if (name) {
      name.textContent = pickedFiles.length
        ? pickedFiles.length + " file(s) attached" : "";
    }
    saveDraft();
  }


  /* paste-drop:start — pure planning, node-tested by extraction.
   * Paste/drop/pick all feed the same picks; every file is either
   * accepted or refused in words naming it — never silently
   * dropped. Caps mirror the server batch (10 / 20 MB / 50 MB). */
  function pickedDisplayName(file, source) {
    var name = (file && file.name ? String(file.name) : "").trim();
    if (name && name !== "blob") return name;
    var ext = { "image/png": "png", "image/jpeg": "jpg",
      "image/gif": "gif", "image/webp": "webp",
      "audio/ogg": "ogg", "audio/mpeg": "mp3",
      "audio/mp4": "m4a", "audio/webm": "webm",
      "video/mp4": "mp4", "video/webm": "webm",
      "application/pdf": "pdf" }[file && file.type] || "bin";
    return (source === "paste" ? "pasted" : "dropped") +
      "-file." + ext;
  }
  function planPickedAdd(count, totalBytes, files, source, caps) {
    var accept = [], refused = [];
    Array.prototype.forEach.call(files || [], function (file) {
      var name = pickedDisplayName(file, source);
      var size = file && typeof file.size === "number"
        ? file.size : -1;
      if (size < 0) {
        refused.push(name + " could not be read as a file — " +
          "it was not attached.");
      } else if (size === 0) {
        refused.push(name + " is empty (0 bytes) — " +
          "it was not attached.");
      } else if (size > caps.maxEach) {
        refused.push(name + " is over the 20 MB upload limit — " +
          "it was not attached.");
      } else if (count + accept.length >= caps.maxCount) {
        refused.push(name + " was not attached — at most " +
          caps.maxCount + " attachments per message; remove a " +
          "file first.");
      } else if (totalBytes + size > caps.maxTotal) {
        refused.push(name + " was not attached — attachments " +
          "together would pass the 50 MB total limit; remove a " +
          "file first.");
      } else {
        totalBytes += size;
        accept.push({ file: file, name: name });
      }
    });
    return { accept: accept, refused: refused };
  }
  /* paste-drop:end */

  function addPickedFiles(files, source) {
    var list = Array.prototype.slice.call(files || []);
    if (!list.length) {
      toast("No file in that " + source + " — nothing was " +
        "attached. Copy or drag a file, or use Attach.", "err");
      return;
    }
    var count = pickedFiles.length + (recordedFile ? 1 : 0);
    var total = recordedFile ? recordedFile.size : 0;
    pickedFiles.forEach(function (it) { total += it.file.size; });
    var plan = planPickedAdd(count, total, list, source, {
      maxCount: MAX_ATTACHMENTS, maxEach: MAX_UPLOAD_BYTES,
      maxTotal: MAX_TOTAL_BYTES });
    plan.accept.forEach(function (a) {
      pickedFiles.push({ file: a.file, name: a.name, voice: false,
        source: source });
    });
    if (plan.accept.length) {
      renderPicked();
      $("chat-meta").textContent = "Attached " +
        plan.accept.length + " file(s) from " + source +
        " — review below, then Send.";
    }
    if (plan.refused.length) toast(plan.refused.join(" "), "err");
  }
  function transferFiles(dt) {
    if (!dt) return null;
    if (dt.files && dt.files.length) {
      return Array.prototype.slice.call(dt.files);
    }
    var out = [];
    if (dt.items) {
      Array.prototype.forEach.call(dt.items, function (item) {
        if (item && item.kind === "file" && item.getAsFile) {
          var f = item.getAsFile();
          if (f) out.push(f);
        }
      });
    }
    return out;
  }

  /* Offline outbox DOM: queued sends persist in localStorage
   * (payload included, bounds in the pure block), render as
   * queued transcript entries with a Cancel button, and flush
   * head-first with backoff on load / online / timer. The
   * server dedupes client_id, so a retry after a lost
   * response delivers exactly once. */
  var CHAT_OUTBOX_KEY = "devon.web.outbox.v1";
  var outbox = [], outboxTimer = null, outboxBusy = false;
  var outboxFlushId = null, outboxFlushController = null,
    outboxFlushCancelled = false;
  function loadOutbox() {
    try {
      outbox = cleanOutbox(JSON.parse(
        localStorage.getItem(CHAT_OUTBOX_KEY) || "[]"));
    } catch (e) { outbox = []; }
  }
  function saveOutbox() {
    try {
      localStorage.setItem(CHAT_OUTBOX_KEY,
        JSON.stringify(outbox));
      if (outbox.length) protectDevonStorage(true);
      return true;
    } catch (e) { return false; }
  }
  function mintClientId() {
    return "c-" + Math.random().toString(36).slice(2) +
      Date.now().toString(36);
  }
  function queuedEntry(item) {
    return chatTranscript.filter(function (e) {
      return e.client_id === item.client_id;
    })[0] || null;
  }
  function ensureQueuedEntries() {
    var changed = false;
    outbox.forEach(function (item) {
      if (!queuedEntry(item)) {
        var e = { role: "user", text: item.label,
          queued: true, client_id: item.client_id };
        if (item.queued_ts) e.ts = item.queued_ts / 1000;
        if (item.quote) e.quote = item.quote;
        chatTranscript.push(e);
        changed = true;
      }
    });
    if (changed) saveChatState();
  }
  function restorePendingWords(words) {
    var box = $("chat-input");
    if (!box || typeof words !== "string" ||
        !words.trim()) return false;
    box.value = pendingRestoreText(box.value, words);
    saveDraft();
    if (box.focus) box.focus();
    slashComposerWritten();
    return true;
  }
  function cancelQueued(clientId) {
    var mine = outbox.some(function (q) {
      return q.client_id === clientId;
    });
    var heldItem = outbox.filter(function (q) {
      return q.client_id === clientId;
    })[0];
    var flushPlan = flushCancelPlan(outboxFlushId,
      clientId, !!(heldItem && heldItem.payload &&
        heldItem.payload.attachments &&
        heldItem.payload.attachments.length));
    if (flushPlan.action === "unconfirmed") {
      if (!confirm(flushPlan.confirm)) return;
      outboxFlushCancelled = true;
      if (outboxFlushController)
        outboxFlushController.abort();
      outbox = outbox.filter(function (q) {
        return q.client_id !== clientId;
      });
      saveOutbox();
      outboxSyncRecord("remove", clientId);
      var entry = heldItem ? queuedEntry(heldItem) : null;
      if (entry) {
        delete entry.queued;
        entry.undelivered = true;
        if (heldItem.payload.attachments &&
            heldItem.payload.attachments.length) {
          entry.lost_files =
            heldItem.payload.attachments.map(
              function (a) {
                return { name: a.name, mime: a.mime,
                  voice: !!a.voice };
              });
        }
        if (!entry.ts) entry.ts = Date.now() / 1000;
        saveChatState();
        renderChatAll();
        undeliveredSyncRecord("register", entry);
      }
      renderOutboxPanel();
      $("chat-meta").textContent = flushPlan.note;
      return;
    }
    if (!confirm(pendingCancelConfirmText("queued", mine)))
      return;
    if (!mine) {
      outboxSyncRecord("cancel", clientId);
      $("chat-meta").textContent =
        "Cancelling that queued message on " +
        "your other device — it will not " +
        "be sent.";
      renderOutboxPanel();
      return;
    }
    var held = outbox.filter(function (q) {
      return q.client_id === clientId;
    })[0];
    var words = held && held.payload &&
      typeof held.payload.text === "string"
      ? held.payload.text
      : (held ? held.label : "");
    outbox = outbox.filter(function (q) {
      return q.client_id !== clientId;
    });
    saveOutbox();
    outboxSyncRecord("remove", clientId);
    chatTranscript = chatTranscript.filter(function (e) {
      return e.client_id !== clientId;
    });
    saveChatState();
    renderChatAll();
    $("chat-meta").textContent =
      "Queued message cancelled — it was not sent." +
      (restorePendingWords(words)
        ? " Its words are back in the message box."
        : "");
    scheduleOutbox(0);
  }
  function queueSend(item, mine) {
    var plan = planOutboxAdd(outbox, item);
    if (!plan.ok) return plan;
    var before = outbox;
    outbox = plan.items;
    if (!saveOutbox()) {
      outbox = before;
      return { ok: false, error:
        "this browser would not store the queued message " +
        "(storage full or blocked) — it stays undelivered " +
        "here; reconnect and resend" };
    }
    mine.queued = true;
    delete mine.sending;
    delete mine.lost_files;
    mine.client_id = item.client_id;
    if (item.queued_ts) mine.ts = item.queued_ts / 1000;
    delete mine.undelivered;
    saveChatState();
    renderChatAll();
    outboxSyncRecord("register", item);
    scheduleOutbox(outboxBackoffMs(item.attempts));
    return { ok: true };
  }
  function scheduleOutbox(ms) {
    refreshOfflineBanner();
    if (outboxTimer) clearTimeout(outboxTimer);
    if (!outbox.length) return;
    outboxTimer = setTimeout(flushOutbox,
      Math.max(0, ms || 0));
  }
  /* Boot recovery for a send interrupted by reload/close:
   * the entry persisted as sending with its client_id, so
   * plain text re-queues under that same id (server dedupe
   * makes it exactly once) and an attachment send lands
   * undelivered naming its lost files. Runs before the
   * outbox flush and transcript sync, so legacy import
   * never sees a sending entry as history. */
  function recoverSending() {
    var recovered = 0;
    var keptNote = "";
    chatTranscript.slice().forEach(function (entry) {
      var plan = sendingRecoveryPlan(entry);
      if (plan.action === "queue") {
        var stored = { text: plan.text };
        stored.device = placeDevice();
        if (plan.reply_to) stored.reply_to = plan.reply_to;
        var item = { client_id: plan.client_id,
          label: entry.text, attempts: 0,
          queued_ts: entry.ts ? entry.ts * 1000 : Date.now(),
          payload: stored };
        if (entry.quote) item.quote = entry.quote;
        var queued = queueSend(item, entry);
        if (!queued.ok) {
          delete entry.sending;
          entry.undelivered = true;
          saveChatState();
          undeliveredSyncRecord("register", entry);
        }
        recovered += 1;
      } else if (plan.action === "undelivered") {
        delete entry.sending;
        entry.undelivered = true;
        entry.lost_files = plan.lost_files;
        saveChatState();
        undeliveredSyncRecord("register", entry);
        recovered += 1;
      }
      if (plan.action !== "none" && !keptNote) {
        /* Never clear the composer here: send capture
         * already did, so a restored draft is newer
         * work even when its words match. */
        var input = $("chat-input");
        keptNote = recoverDraftKeptNote(
          recoverDraftPlan(entry.text,
            input ? input.value : "",
            !!pendingReply, draftAttachCount()));
      }
    });
    if (recovered) {
      renderChatAll();
      $("chat-meta").textContent =
        "Recovered " + recovered + " interrupted send(s) " +
        "from before the reload — plain text is queued " +
        "under its original id so Devon gets it exactly " +
        "once; attachment sends are undelivered below." +
        keptNote;
    }
    return recovered;
  }
  function applySendSuccess(mine, resp, text, replyTarget) {
    delete mine.queued;
    delete mine.sending;
    delete mine.undelivered;
    delete mine.lost_files;
    delete mine.client_id;
    if (resp && resp.entry_id && chatTranscript.some(
        function (e) {
          return e !== mine && e.id === resp.entry_id;
        })) {
      chatTranscript = chatTranscript.filter(function (e) {
        return e !== mine;
      });
      saveChatState();
      renderChatAll();
      return;
    }
    var list = resp && resp.attachments &&
        resp.attachments.length
      ? resp.attachments
      : (resp && resp.media ? [resp.media] : []);
    if (list.length) {
      var at = chatTranscript.indexOf(mine);
      if (at >= 0) chatTranscript.splice(at, 1);
      saveChatState();
      list.forEach(function (media, i) {
        chatAddMedia(media, i === 0,
          { id: resp.entry_id, seq: resp.seq, ts: resp.ts,
            role: "user",
            text: text || undefined,
            quote: i === 0
              ? (resp.quote || replyTarget) : undefined,
            attachments: i === 0 ? list : undefined,
            entry: i === 0 ? { id: resp.entry_id,
              seq: resp.seq, ts: resp.ts, role: "user",
              text: mine.text } : undefined });
      });
      renderChatAll();
    } else {
      if (resp && resp.entry_id) mine.id = resp.entry_id;
      if (resp && resp.seq) mine.seq = resp.seq;
      if (resp && stampTs(resp.ts)) mine.ts = resp.ts;
      var sq = cleanQuote(resp && resp.quote);
      if (sq) mine.quote = sq;
      saveChatState();
      renderChatAll();
    }
  }
  function flushOutbox() {
    if (outboxBusy || !outbox.length) return;
    if (settings.mode === "direct" && !settings.apiBase) {
      scheduleOutbox(60000);
      return;
    }
    ensureQueuedEntries();
    var item = outbox[0];
    outboxBusy = true;
    outboxFlushId = item.client_id;
    outboxFlushCancelled = false;
    outboxFlushController =
      typeof AbortController !== "undefined"
        ? new AbortController() : null;
    renderOutboxPanel();
    var payload = { text: item.payload.text,
      session_id: chatSessionId, client_id: item.client_id,
      device: item.payload.device || placeDevice() };
    if (item.payload.reply_to) {
      payload.reply_to = item.payload.reply_to;
    }
    if (item.payload.attachments) {
      payload.attachments = item.payload.attachments;
    }
    var proceed = false;
    api("/console/message",
      { method: "POST", body: payload,
        signal: outboxFlushController
          ? outboxFlushController.signal : undefined
      }).then(function (resp) {
      var settle = flushCancelSettlePlan(
        outboxFlushCancelled, "success");
      outbox = removeOutboxItem(outbox, item.client_id);
      saveOutbox();
      outboxSyncRecord("remove", item.client_id);
      proceed = true;
      var mine = queuedEntry(item);
      if (mine) {
        applySendSuccess(mine, resp, item.payload.text,
          item.quote);
      }
      if (settle.action === "delivered")
        undeliveredSyncRecord("resolve", item.client_id);
      chatWaitingSince = Date.now();
      $("chat-meta").textContent =
        settle.action === "delivered" ? settle.note
          : "Devon is working…";
      scheduleConsolePoll();
      return pollConsole();
    }).catch(function (err) {
      var outcome = err && err.code === "outbox_cancelled"
        ? "outbox_cancelled"
        : sendCancelIsAbort(err && err.name,
            outboxFlushCancelled) ? "abort"
        : isRetryableSendError(err) ? "retryable"
        : "fatal";
      var settle = flushCancelSettlePlan(
        outboxFlushCancelled, outcome);
      if (settle.action === "unconfirmed") {
        outbox = removeOutboxItem(outbox,
          item.client_id);
        saveOutbox();
        proceed = true;
        $("chat-meta").textContent = settle.note;
      } else if (err && err.code === "outbox_cancelled") {
        outbox = removeOutboxItem(outbox,
          item.client_id);
        saveOutbox();
        outboxSyncRecord("ack", item.client_id);
        proceed = true;
        chatTranscript = chatTranscript.filter(
          function (e) {
            return e.client_id !== item.client_id;
          });
        saveChatState();
        renderChatAll();
        if (settle.action === "notsent") {
          undeliveredSyncRecord("resolve",
            item.client_id);
          $("chat-meta").textContent = settle.note +
            (restorePendingWords(item.payload.text)
              ? " Its words are back in the " +
                "message box."
              : "");
        } else {
          $("chat-meta").textContent =
            "Queued message cancelled on your " +
            "other device — it was not sent.";
        }
      } else if (isRetryableSendError(err)) {
        item.attempts = (item.attempts || 0) + 1;
        saveOutbox();
        outboxSyncRecord("register", item);
        $("chat-meta").textContent =
          "Queued — Devon unreachable, retrying " +
          "automatically (" + outbox.length + " queued).";
        scheduleOutbox(outboxBackoffMs(item.attempts));
      } else {
        outbox = removeOutboxItem(outbox, item.client_id);
        saveOutbox();
        outboxSyncRecord("remove", item.client_id);
        proceed = true;
        var mine = queuedEntry(item);
        if (mine) {
          delete mine.queued;
          mine.undelivered = true;
          if (!mine.ts) mine.ts = Date.now() / 1000;
          saveChatState();
          renderChatAll();
          undeliveredSyncRecord("register", mine);
        }
        chatAdd("devon",
          "That queued message did not reach Devon: " +
          err.message, true, { undelivered: true,
            ts: Date.now() / 1000 });
      }
    }).then(function () {
      outboxBusy = false;
      if (outboxFlushId === item.client_id) {
        outboxFlushId = null;
        outboxFlushController = null;
        outboxFlushCancelled = false;
      }
      renderOutboxPanel();
      if (proceed && outbox.length) flushOutbox();
    });
  }
  window.addEventListener("online", function () {
    refreshOfflineBanner();
    scheduleOutbox(0);
  });
  refreshOfflineBanner();

  function sendChat(text, items) {
    var input = $("chat-input");
    var sendBtn = $("chat-send");
    var label = text || items.map(function (it) {
      return "[" + ((it.file.type.split("/")[0]) || "file") +
        ": " + (it.name || it.file.name) + "]";
    }).join(" ");
    var replyTarget = pendingReply;
    var sentPicks = pickedFiles.slice();
    var sentRecorded = recordedFile;
    var clientId = mintClientId();
    var mine = chatAdd("user", label, true,
      { ts: Date.now() / 1000, sending: true,
        client_id: clientId,
        lost_files: items.map(function (it) {
          return { name: it.name || it.file.name,
            mime: it.file.type ||
              "application/octet-stream",
            voice: !!it.voice };
        }),
        quote: replyTarget || undefined });
    input.value = "";
    slashComposerWritten();
    input.disabled = true;
    sendBtn.disabled = true;
    $("chat-meta").textContent =
      items.length ? "Uploading to Devon…" : "Sending to Devon…";
    /* Stop send door: preparing is a true not-sent,
     * dispatched abort is honest unconfirmed (pure
     * sendcancel plan). The button is created once
     * and re-armed per send; a stale settle never
     * hides a newer send's door. */
    var sendPhase = "preparing";
    var sendCancelled = false;
    var sendController =
      typeof AbortController !== "undefined"
        ? new AbortController() : null;
    var cancelBtn = $("chat-send-cancel");
    if (!cancelBtn) {
      cancelBtn = document.createElement("button");
      cancelBtn.id = "chat-send-cancel";
      cancelBtn.type = "button";
      cancelBtn.className = "btn btn-ghost";
      cancelBtn.textContent = "Stop send";
      sendBtn.parentNode.insertBefore(
        cancelBtn, sendBtn.nextSibling);
    }
    var cancelHandler = function () {
      var plan = sendCancelPlan(
        sendPhase, items.length > 0);
      if (plan.action === "none") return;
      if (!confirm(plan.confirm)) return;
      sendCancelled = true;
      cancelBtn.disabled = true;
      if (plan.action === "notsent") {
        stoppedBeforeSend(plan);
      } else if (sendController) {
        sendController.abort();
      }
    };
    cancelBtn.onclick = cancelHandler;
    cancelBtn.disabled = false;
    cancelBtn.hidden = false;
    function hideCancel() {
      if (cancelBtn.onclick === cancelHandler) {
        cancelBtn.hidden = true;
        cancelBtn.onclick = null;
      }
    }
    function stoppedBeforeSend(plan) {
      sendPhase = "done";
      hideCancel();
      chatTranscript = chatTranscript.filter(
        function (e) { return e !== mine; });
      saveChatState();
      renderChatAll();
      input.value = pendingRestoreText(input.value, text);
      saveDraft();
      input.disabled = false;
      sendBtn.disabled = false;
      input.focus();
      slashComposerWritten();
      $("chat-meta").textContent = plan.note;
    }
    var prepare = Promise.all(items.map(function (it) {
      return fileToB64(it.file).then(function (b64) {
        return { name: it.name || it.file.name,
          mime: it.file.type || "application/octet-stream",
          data_b64: b64, voice: !!it.voice };
      });
    })).then(function (attachments) {
      var payload = { text: text, session_id: chatSessionId,
        client_id: clientId, device: placeDevice() };
      if (replyTarget) payload.reply_to = replyTarget.id;
      if (attachments.length) payload.attachments = attachments;
      return payload;
    });
    function captured() {
      /* Clear only what was sent: reply/paste/record doors
       * stayed live in flight, so anything added since is
       * for the next message and survives as the draft. */
      var plan = sendCapturedPlan(
        { reply: replyTarget, picks: sentPicks,
          recorded: sentRecorded },
        { reply: pendingReply, picks: pickedFiles,
          recorded: recordedFile, text: input.value });
      if (plan.clearReply) clearReply();
      pickedFiles = plan.keepPicks;
      renderPicked();
      var attach = $("chat-attach");
      if (attach) attach.value = "";
      var voiceLabel = $("chat-voice-label");
      if (voiceLabel) voiceLabel.hidden = true;
      var voiceBox = $("chat-voice");
      if (voiceBox) voiceBox.checked = false;
      if (plan.clearRecorded) clearRecording();
      if (plan.saveDraft) saveDraft(); else clearDraft();
      return plan;
    }
    function undelivered(err, note) {
      /* Honest final failure: visible, labelled
       * undelivered; words sync for resend/dismiss
       * elsewhere, never imports as a message. */
      delete mine.sending;
      mine.undelivered = true;
      mine.client_id = clientId;
      if (!mine.ts) mine.ts = Date.now() / 1000;
      saveChatState();
      renderChatAll();
      undeliveredSyncRecord("register", mine);
      chatAdd("devon", note ||
        ("That did not reach Devon: " + err.message),
        true, { undelivered: true, ts: Date.now() / 1000 });
      $("chat-meta").textContent = "";
    }
    function tryQueue(payload, attempts, cause) {
      var stored = { text: payload.text };
      if (payload.device) stored.device = payload.device;
      if (payload.reply_to) stored.reply_to = payload.reply_to;
      if (payload.attachments) {
        stored.attachments = payload.attachments;
      }
      var item = { client_id: clientId, label: label,
        attempts: attempts, queued_ts: Date.now(),
        payload: stored };
      if (replyTarget) item.quote = replyTarget;
      var plan = queueSend(item, mine);
      if (plan.ok) {
        var keptPlan = captured();
        $("chat-meta").textContent =
          "Queued — Devon unreachable; this will send " +
          "automatically when the connection returns (" +
          outbox.length + " queued)." +
          sendCapturedKeptNote(keptPlan);
      } else {
        undelivered(cause, "That did not reach Devon: " +
          cause.message + " — and " + plan.error + ".");
      }
    }
    return prepare.then(function (payload) {
      if (sendCancelled) return null;
      if (outbox.length) {
        /* Order preserved: never leapfrog a queued send. */
        sendPhase = "done";
        hideCancel();
        tryQueue(payload, 0,
          new Error("earlier messages are still queued"));
        return null;
      }
      sendPhase = "sending";
      return api("/console/message",
        { method: "POST", body: payload,
          signal: sendController
            ? sendController.signal : undefined }
      ).then(function (resp) {
        sendPhase = "done";
        hideCancel();
        var keptPlan = captured();
        applySendSuccess(mine, resp, text, replyTarget);
        chatWaitingSince = Date.now();
        $("chat-meta").textContent = "Devon is working…" +
          sendCapturedKeptNote(keptPlan);
        scheduleConsolePoll();
        return pollConsole();
      }).catch(function (err) {
        sendPhase = "done";
        hideCancel();
        if (sendCancelIsAbort(
            err && err.name, sendCancelled)) {
          captured();
          undelivered(err, sendCancelPlan(
            "sending", items.length > 0).note);
        } else if (isRetryableSendError(err)) {
          tryQueue(payload, 1, err);
        } else {
          undelivered(err);
        }
      });
    }).catch(function (err) {
      if (sendCancelled) return;
      sendPhase = "done";
      hideCancel();
      undelivered(err);
    }).finally(function () {
      /* A send stopped before dispatch frees the
       * composer at once; if a newer send is already
       * in flight, this stale settle must not
       * re-enable the composer under it. */
      if (cancelBtn.onclick &&
          cancelBtn.onclick !== cancelHandler) return;
      hideCancel();
      input.disabled = false;
      sendBtn.disabled = false;
      input.focus();
    });
  }


  /* ── voice recording ────────────────────────────────────────
   * Record a voice note in the browser and send it through the
   * landed upload path flagged voice, so Devon receives the same
   * MediaRef shape a Telegram voice note takes and the synced
   * transcript renders it playable on other devices. Bounds match
   * the upload contract: at most 5 minutes and never over the
   * 20 MB decoded cap (checked while recording, not after).
   * Unsupported browsers and denied microphone permission are
   * said in words; nothing is sent until Send, and a failed send
   * keeps the preview so it can be retried. */
  var MAX_RECORD_MS = 300000;
  var MAX_UPLOAD_BYTES = 20000000;
  var recorder = null, recordStream = null, recordChunks = [],
      recordBytes = 0, recordStarted = 0, recordTimer = null,
      recordedFile = null, recordedUrl = "", recordedMs = 0,
      recordDiscard = false,
      recordDiscardMsg = "";

  function recordSupported() {
    return !!(navigator.mediaDevices &&
      navigator.mediaDevices.getUserMedia &&
      typeof MediaRecorder !== "undefined");
  }
  function pickRecordMime() {
    var candidates = ["audio/webm;codecs=opus", "audio/webm",
      "audio/mp4", "audio/ogg;codecs=opus", "audio/ogg",
      "audio/mpeg", "audio/aac"];
    for (var i = 0; i < candidates.length; i++) {
      if (MediaRecorder.isTypeSupported &&
          MediaRecorder.isTypeSupported(candidates[i])) {
        return candidates[i];
      }
    }
    return "";
  }
  function extForRecordMime(mime) {
    if (mime.indexOf("webm") >= 0) return "webm";
    if (mime.indexOf("mp4") >= 0) return "m4a";
    if (mime.indexOf("ogg") >= 0) return "ogg";
    if (mime.indexOf("mpeg") >= 0) return "mp3";
    if (mime.indexOf("aac") >= 0) return "aac";
    if (mime.indexOf("wav") >= 0) return "wav";
    return "webm";
  }
  function fmtRecordTime(ms) {
    var total = Math.floor(ms / 1000);
    var mins = Math.floor(total / 60), secs = total % 60;
    return mins + ":" + (secs < 10 ? "0" : "") + secs;
  }
  function setRecordState(msg) {
    var el = $("chat-record-state");
    if (el) el.textContent = msg || "";
  }
  function clearRecording() {
    recordedFile = null;
    recordedMs = 0;
    if (recordedUrl) URL.revokeObjectURL(recordedUrl);
    recordedUrl = "";
    var preview = $("chat-record-preview");
    if (preview) preview.hidden = true;
    var audio = $("chat-record-audio");
    if (audio) { audio.removeAttribute("src"); }
    setRecordState("");
    saveDraft();
  }
  function confirmRecordDiscard(action) {
    if (!recordedFile) return true;
    return confirm(recordDiscardConfirmText(action,
      recordedMs, recordedFile.size));
  }
  function stopRecordTracks() {
    ownerRecordingActivity(false);
    syncWakeLock();
    if (recordStream) {
      recordStream.getTracks().forEach(function (t) { t.stop(); });
      recordStream = null;
    }
    if (recordTimer) { clearInterval(recordTimer); recordTimer = null; }
    var btn = $("chat-record");
    if (btn) {
      btn.textContent = "Record voice";
      btn.setAttribute("aria-pressed", "false");
    }
  }
  function finishRecording() {
    var discard = recordDiscard;
    recordDiscard = false;
    var mime = (recorder && recorder.mimeType) || "";
    recorder = null;
    stopRecordTracks();
    if (discard) {
      recordChunks = [];
      clearRecording();
      if (recordDiscardMsg) setRecordState(recordDiscardMsg);
      recordDiscardMsg = "";
      return;
    }
    var blob = new Blob(recordChunks,
      { type: mime || "audio/webm" });
    recordChunks = [];
    var cleanMime = (blob.type || "audio/webm").split(";")[0];
    if (blob.size < 512) {
      clearRecording();
      setRecordState("That recording was empty — nothing to send. " +
        "Try recording again.");
      return;
    }
    if (blob.size > MAX_UPLOAD_BYTES) {
      clearRecording();
      setRecordState("That recording is over the 20 MB upload " +
        "limit — nothing was sent.");
      return;
    }
    var name = "voice-note." + extForRecordMime(cleanMime);
    recordedFile = (typeof File !== "undefined")
      ? new File([blob], name, { type: cleanMime })
      : blob;
    if (!recordedFile.name) recordedFile.name = name;
    /* A recording rides alongside picked files as one more
     * attachment flagged voice. */
    var voiceLabel = $("chat-voice-label");
    if (voiceLabel) voiceLabel.hidden = true;
    if (recordedUrl) URL.revokeObjectURL(recordedUrl);
    recordedUrl = URL.createObjectURL(blob);
    var audio = $("chat-record-audio");
    if (audio) audio.src = recordedUrl;
    var preview = $("chat-record-preview");
    if (preview) preview.hidden = false;
    recordedMs = Date.now() - recordStarted;
    saveDraft();
    setRecordState("Voice note ready (" +
      fmtRecordTime(recordedMs) + ", " +
      Math.max(1, Math.round(blob.size / 1024)) +
      " KB) — preview it, then Send.");
  }
  function startRecording(action) {
    if (!recordSupported()) {
      setRecordState("Voice recording isn't supported in this " +
        "browser — attach an audio file instead and flag it as " +
        "a voice note.");
      return;
    }
    if (!confirmRecordDiscard(action || "record")) return;
    if (typeof stopDictation === "function") stopDictation();
    navigator.mediaDevices.getUserMedia({ audio: true })
      .then(function (stream) {
        clearRecording();
        recordStream = stream;
        recordChunks = [];
        recordBytes = 0;
        recordDiscard = false;
        var mime = pickRecordMime();
        try {
          recorder = mime ? new MediaRecorder(stream,
            { mimeType: mime }) : new MediaRecorder(stream);
        } catch (e) {
          recorder = new MediaRecorder(stream);
        }
        recorder.ondataavailable = function (ev) {
          if (!ev.data || !ev.data.size) return;
          recordChunks.push(ev.data);
          recordBytes += ev.data.size;
          if (recordBytes > MAX_UPLOAD_BYTES &&
              recorder && recorder.state === "recording") {
            recordDiscard = true;
            recordDiscardMsg = "Recording stopped: over the " +
              "20 MB upload limit — nothing was sent.";
            recorder.stop();
          }
        };
        recorder.onstop = finishRecording;
        recorder.onerror = function () {
          recordDiscard = true;
          stopRecordTracks();
          recorder = null;
          syncWakeLock();
          setRecordState("Recording failed in this browser — " +
            "nothing was sent. Attach an audio file instead.");
        };
        recordStarted = Date.now();
        recorder.start(1000);
        ownerRecordingActivity(true);
        syncWakeLock();
        var btn = $("chat-record");
        if (btn) {
          btn.textContent = "Stop recording";
          btn.setAttribute("aria-pressed", "true");
        }
        setRecordState("Recording… 0:00 (max 5:00)");
        recordTimer = setInterval(function () {
          var elapsed = Date.now() - recordStarted;
          if (elapsed >= MAX_RECORD_MS) {
            if (recorder && recorder.state === "recording") {
              recorder.stop();
            }
            setRecordState("Recording stopped at the 5:00 " +
              "limit — preview it, then Send.");
            return;
          }
          setRecordState("Recording… " + fmtRecordTime(elapsed) +
            " (max 5:00)");
        }, 500);
      })
      .catch(function (err) {
        stopRecordTracks();
        if (err && (err.name === "NotAllowedError" ||
                    err.name === "SecurityError")) {
          setRecordState("Microphone permission was denied — " +
            "allow it in the browser to record, or attach an " +
            "audio file instead.");
        } else if (err && err.name === "NotFoundError") {
          setRecordState("No microphone was found on this " +
            "device — attach an audio file instead.");
        } else {
          setRecordState("Could not start recording: " +
            ((err && err.message) || err) +
            " — attach an audio file instead.");
        }
      });
  }

  /* Screen wake lock while capturing: syncWakeLock is
   * called on every recording/dictation start, stop,
   * error and end path, and again when the page
   * becomes visible (the browser releases the lock
   * on hide). Unsupported or refused is silent and
   * never breaks capture. */
  var wakeLockSentinel = null;
  var wakeLockPending = false;
  function syncWakeLock() {
    var plan = wakeLockPlan({
      recording: !!(typeof recorder !== "undefined" &&
        recorder && recorder.state === "recording"),
      dictating: !!(typeof dictationState !==
        "undefined" && dictationState &&
        dictationState.listening),
      supported: !!(typeof navigator !== "undefined" &&
        navigator.wakeLock &&
        navigator.wakeLock.request),
      visible: typeof document === "undefined" ||
        document.visibilityState !== "hidden"
    });
    var action = wakeLockAction(
      plan, !!wakeLockSentinel);
    if (action === "release") {
      var held = wakeLockSentinel;
      wakeLockSentinel = null;
      try { held.release(); } catch (e) { /* gone */ }
      return;
    }
    if (action !== "acquire" || wakeLockPending) return;
    wakeLockPending = true;
    navigator.wakeLock.request("screen")
      .then(function (sentinel) {
        wakeLockPending = false;
        wakeLockSentinel = sentinel;
        if (sentinel && sentinel.addEventListener) {
          sentinel.addEventListener("release",
            function () {
              if (wakeLockSentinel === sentinel)
                wakeLockSentinel = null;
            });
        }
        syncWakeLock();
      })
      .catch(function () { wakeLockPending = false; });
  }
  if (typeof document !== "undefined" &&
      document.addEventListener) {
    document.addEventListener("visibilitychange",
      function () {
        if (document.visibilityState === "visible")
          syncWakeLock();
      });
  }
  function toggleRecording() {
    if (recorder && recorder.state === "recording") {
      recorder.stop();
    } else {
      startRecording();
    }
  }


  /* Dictation: mic speech-to-text into the composer via the
   * browser SpeechRecognition where available. Interim words
   * show live at the caret anchor and final words replace
   * them; dictation never sends, the draft autosave picks
   * the words up, and Send / navigation / pagehide stop it.
   * Unsupported or denied is said in words. */
  var dictationState = { rec: null, listening: false,
    base: "", start: 0, end: 0, note: "", heard: false };
  function setDictateState(note) {
    var elx = $("chat-dictate-state");
    if (elx) elx.textContent = note || "";
  }
  function syncDictateButton() {
    var btn = $("chat-dictate");
    if (!btn) return;
    var supported = dictationSupported(window);
    btn.textContent = dictationLabel(
      dictationState.listening, supported);
    btn.setAttribute("aria-pressed",
      dictationState.listening ? "true" : "false");
    if (!supported) {
      btn.disabled = true;
      btn.title = "Dictation is not supported in this " +
        "browser - type, or record a voice note instead";
      btn.setAttribute("aria-label", btn.title);
    } else {
      btn.disabled = false;
      btn.title = dictationState.listening ?
        "Stop dictating into the message box" :
        "Dictate into the message box (never sends)";
      btn.setAttribute("aria-label", btn.title);
    }
  }
  function stopDictation(note) {
    ownerDictatingActivity(false);
    var rec = dictationState.rec;
    dictationState.rec = null;
    var was = dictationState.listening;
    dictationState.listening = false;
    syncWakeLock();
    if (note) dictationState.note = note;
    syncDictateButton();
    if (rec) {
      try { rec.stop(); } catch (e) { /* already stopped */ }
    }
    return was;
  }
  function startDictation() {
    var Ctor = dictationCtor(window);
    if (!Ctor) {
      setDictateState("Dictation is not supported in this " +
        "browser - type, or record a voice note instead.");
      syncDictateButton();
      return;
    }
    if (typeof recorder !== "undefined" && recorder &&
        recorder.state === "recording") {
      setDictateState("Stop the voice recording first - " +
        "the microphone is busy.");
      return;
    }
    if (typeof stopReadAloud === "function") stopReadAloud();
    var input = $("chat-input");
    if (!input) return;
    var rec;
    try { rec = new Ctor(); } catch (e) {
      setDictateState(dictationErrorNote(""));
      return;
    }
    dictationState.base = input.value;
    dictationState.written = input.value;
    dictationState.start = typeof input.selectionStart ===
      "number" ? input.selectionStart : input.value.length;
    dictationState.end = typeof input.selectionEnd ===
      "number" ? input.selectionEnd : dictationState.start;
    dictationState.note = "";
    dictationState.heard = false;
    rec.continuous = true;
    rec.interimResults = true;
    rec.maxAlternatives = 1;
    if (navigator.language) rec.lang = navigator.language;
    rec.onresult = function (ev) {
      if (dictationState.rec !== rec) return;
      var rebase = dictationRebasePlan(dictationState.base,
        dictationState.start, dictationState.end,
        dictationState.written, input.value);
      if (rebase.stop) {
        stopDictation(rebase.note);
        setDictateState(rebase.note);
        saveDraft();
        return;
      }
      dictationState.base = rebase.base;
      var parts = dictationResultText(ev && ev.results);
      var done = dictationCompose(dictationState.base,
        dictationState.start, dictationState.end,
        parts.finalText, parts.interimText);
      if (!done.spoken) return;
      dictationState.heard = true;
      input.value = done.text;
      dictationState.written = done.text;
      try { input.setSelectionRange(done.caret, done.caret); }
      catch (e) { /* caret is best-effort */ }
      slashComposerWritten();
      saveDraft();
      setDictateState(parts.interimText ?
        "Listening... interim words show in the box; " +
          "nothing sends until you tap Send." :
        "Listening... words are in the box; nothing " +
          "sends until you tap Send.");
    };
    rec.onerror = function (ev) {
      if (dictationState.rec !== rec) return;
      var note = dictationErrorNote(ev && ev.error);
      if (note) {
        dictationState.note = note;
        setDictateState(note);
      }
    };
    rec.onend = function () {
      if (dictationState.rec !== rec) return;
      dictationState.rec = null;
      dictationState.listening = false;
      syncWakeLock();
      ownerDictatingActivity(false);
      syncDictateButton();
      if (dictationState.note) {
        setDictateState(dictationState.note);
      } else if (dictationState.heard) {
        setDictateState("Dictation stopped - the words " +
          "are in the box and saved as a draft. Tap " +
          "Dictate to add more, or Send when ready.");
      } else {
        setDictateState("Dictation stopped - tap Dictate " +
          "to try again, or type instead.");
      }
      saveDraft();
    };
    dictationState.rec = rec;
    dictationState.listening = true;
    syncDictateButton();
    setDictateState("Listening... speak now; interim " +
      "words show in the box and nothing sends itself.");
    input.focus();
    try { rec.start();
      ownerDictatingActivity(true);
      syncWakeLock();
    } catch (e) {
      dictationState.rec = null;
      dictationState.listening = false;
      syncWakeLock();
      syncDictateButton();
      setDictateState(dictationErrorNote(""));
    }
  }
  function toggleDictation() {
    if (dictationState.listening) {
      var heard = dictationState.heard;
      stopDictation();
      setDictateState(heard ?
        "Dictation stopped - the words are in the box " +
          "and saved as a draft. Send when ready." :
        "Dictation stopped - nothing was added.");
      saveDraft();
    } else {
      startDictation();
    }
  }
  var dictateBtn = $("chat-dictate");
  if (dictateBtn) {
    dictateBtn.addEventListener("click", toggleDictation);
  }
  syncDictateButton();
  window.addEventListener("pagehide", function () {
    stopDictation();
  });


  /* Scheduled send: composer text held server-side until the
   * chosen time, then fired through the same runtime intake.
   * Text-only (media TTL would expire first) - attachments
   * refuse in words. List/cancel ride the owner header. */
  function setSchedState(note) {
    var elx = $("chat-sched-state");
    if (elx) elx.textContent = note || "";
  }
  var schedItems = [];
  var schedRowInFlight = [];
  var schedListGen = 0;
  var schedListMutation = 0;
  var schedFocusStash = null;
  function stashSchedFocus(box) {
    schedFocusStash = null;
    var a = document.activeElement;
    if (!box || !a || !box.contains(a) ||
        !a.getAttribute) return;
    schedFocusStash = a.getAttribute("data-sched-focus");
  }
  function restoreSchedFocus(box, items) {
    var plan = scheduledFocusPlan(schedFocusStash, items);
    schedFocusStash = null;
    if (!plan || !box) return;
    var buttons =
      box.querySelectorAll("[data-sched-focus]");
    for (var i = 0; i < buttons.length; i++) {
      if (buttons[i].getAttribute("data-sched-focus") ===
          plan) {
        buttons[i].focus();
        return;
      }
    }
  }
  function renderScheduled(items) {
    if (items !== undefined) schedItems = items;
    renderPendingOverview();
    var box = $("chat-sched-list");
    if (!box) return;
    var search = $("chat-sched-search");
    var whenF = $("chat-sched-whenfilter");
    var filters = $("chat-sched-filters");
    var panel = filterScheduled(schedItems,
      search ? search.value : "",
      whenF ? whenF.value : "all", Date.now(),
      presenceSynced);
    if (filters) filters.hidden = !panel.total;
    var status = $("chat-sched-status");
    if (status) {
      status.textContent = scheduledSearchHeader(panel);
    }
    stashSchedFocus(box);
    box.textContent = "";
    if (panel.total && !panel.items.length) {
      var empty = document.createElement("div");
      empty.textContent = "No pending scheduled " +
        "message matches those filters.";
      box.appendChild(empty);
      restoreSchedFocus(box, panel.items);
      return;
    }
    panel.items.forEach(function (item) {
      var row = document.createElement("div");
      var label = document.createElement("span");
      label.textContent = "Scheduled: " +
        scheduledLabel(item, Date.now(),
          presenceSynced) + " ";
      applyFramedDir(label, item.text, label.textContent);
      row.appendChild(label);
      [["1h", "Reschedule +1h"],
       ["tomorrow", "Reschedule tomorrow 9am"]]
        .forEach(function (pair) {
          var sn = document.createElement("button");
          sn.type = "button";
          sn.className = "btn btn-ghost";
          sn.textContent = pair[1];
          sn.setAttribute("data-sched-focus",
            scheduledFocusKey(item.id, pair[0]));
          sn.addEventListener("click", function () {
            rescheduleScheduled(item, pair[0]);
          });
          row.appendChild(sn);
        });
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-ghost";
      btn.textContent = "Cancel";
      btn.setAttribute("data-sched-focus",
        scheduledFocusKey(item.id, "cancel"));
      btn.addEventListener("click", function () {
        var begin = schedRowBeginPlan(schedRowInFlight,
          item.id);
        if (!begin.send) {
          setSchedState(begin.note); return;
        }
        if (!confirm(pendingCancelConfirmText(
            "scheduled", true))) return;
        schedRowInFlight = begin.inFlight;
        schedListMutation =
          schedListNextGen(schedListMutation);
        api("/console/scheduled/cancel", { method: "POST",
          body: { id: item.id } }).then(function () {
          schedRowInFlight = schedRowSettlePlan(
            schedRowInFlight, item.id);
          setSchedState("Scheduled message cancelled - " +
            "it will not be sent." +
            (restorePendingWords(item.text)
              ? " Its words are back in the message box."
              : ""));
          refreshScheduled();
        }).catch(function (e) {
          schedRowInFlight = schedRowSettlePlan(
            schedRowInFlight, item.id);
          setSchedState("Could not cancel: " + e.message);
        });
      });
      row.appendChild(btn);
      box.appendChild(row);
    });
    restoreSchedFocus(box, panel.items);
  }
  function rescheduleScheduled(item, kind) {
    var atMs = rescheduleScheduledAt(kind, item,
      Date.now());
    var check = scheduledValidate(item.text, atMs,
      Date.now(), 0);
    if (!check.ok) { setSchedState(check.error); return; }
    var begin = schedRowBeginPlan(schedRowInFlight,
      item.id);
    if (!begin.send) { setSchedState(begin.note); return; }
    schedRowInFlight = begin.inFlight;
    schedListMutation =
      schedListNextGen(schedListMutation);
    var mutation = schedListMutation;
    api("/console/scheduled/reschedule", { method: "POST",
      body: { id: item.id, send_at: atMs / 1000 } })
      .then(function (d) {
        schedRowInFlight = schedRowSettlePlan(
          schedRowInFlight, item.id);
        if (schedListMutationSettlePlan(
            schedListMutation, mutation).apply) {
          schedListGen = schedListNextGen(schedListGen);
          renderScheduled((d && d.scheduled) || []);
        } else refreshScheduled();
        setSchedState("Rescheduled - Devon will get it " +
          scheduledWhenText(atMs, Date.now()) +
          ". Cancel it below any time before then.");
      }).catch(function (e) {
        schedRowInFlight = schedRowSettlePlan(
          schedRowInFlight, item.id);
        setSchedState("Could not reschedule: " +
          e.message);
      });
  }
  ["chat-sched-search", "chat-sched-whenfilter"]
    .forEach(function (id) {
      var control = $(id);
      if (control) {
        control.addEventListener("input", function () {
          renderScheduled();
        });
        control.addEventListener("change", function () {
          renderScheduled();
        });
      }
    });
  function refreshScheduled() {
    schedListGen = schedListNextGen(schedListGen);
    var gen = schedListGen;
    return api("/console/scheduled", { method: "GET" })
      .then(function (d) {
        if (schedListApplyPlan(schedListGen, gen).apply)
          renderScheduled((d && d.scheduled) || []);
      }).catch(function () {});
  }
  var schedBtn = $("chat-sched-btn");
  if (schedBtn) schedBtn.addEventListener("click",
    function () {
      var box = $("chat-input");
      var when = $("chat-sched-when");
      var text = box ? box.value : "";
      var sendAtMs = when && when.value ?
        new Date(when.value).getTime() : NaN;
      var attachCount =
        (typeof pickedFiles !== "undefined" && pickedFiles ?
          pickedFiles.length : 0) +
        (typeof recordedFile !== "undefined" && recordedFile ?
          1 : 0);
      var check = scheduledValidate(text, sendAtMs,
        Date.now(), attachCount);
      if (!check.ok) { setSchedState(check.error); return; }
      var payload = { text: text,
        send_at: sendAtMs / 1000,
        device: placeDevice() };
      var scheduledReplyId =
        (typeof pendingReply !== "undefined" &&
          pendingReply && pendingReply.id)
          ? pendingReply.id : "";
      if (scheduledReplyId)
        payload.reply_to = scheduledReplyId;
      schedBtn.disabled = true;
      schedListMutation =
        schedListNextGen(schedListMutation);
      var mutation = schedListMutation;
      api("/console/scheduled", { method: "POST",
        body: payload }).then(function (d) {
        schedBtn.disabled = false;
        var plan = scheduledComposerPlan(
          box ? box.value : "", text,
          (typeof pendingReply !== "undefined" &&
            pendingReply && pendingReply.id)
            ? pendingReply.id : "",
          scheduledReplyId);
        if (plan.clearText && box) box.value = "";
        if (plan.clearText) slashComposerWritten();
        if (plan.clearReply &&
            typeof clearReply === "function") clearReply();
        if (plan.saveDraft) saveDraft(); else clearDraft();
        setSchedState("Scheduled - Devon will get it " +
          scheduledWhenText(sendAtMs, Date.now()) +
          ". Cancel it below any time before then." +
          (plan.clearText ? "" :
            " Anything you changed in the box while it " +
            "was scheduling is still there, saved as " +
            "your draft."));
        if (schedListMutationSettlePlan(
            schedListMutation, mutation).apply) {
          schedListGen = schedListNextGen(schedListGen);
          renderScheduled((d && d.scheduled) || []);
        } else refreshScheduled();
      }).catch(function (e) {
        schedBtn.disabled = false;
        setSchedState("Not scheduled: " + e.message +
          " Your words are still in the box.");
      });
    });
  refreshScheduled();
  setInterval(refreshScheduled, 30000);
  var timeLabelAgeSignature = null;
  var deviceAgeSignature = null;
  var dayAgeDay = null;
  function timeLabelAgeTick() {
    var now = Date.now();
    var dayParts = stampParts(now / 1000, chatTimezone);
    var dayPlan = dayAgePlan(dayAgeDay,
      dayParts ? dayParts.day : "");
    dayAgeDay = dayPlan.day;
    if (dayPlan.render) {
      if (chatTranscript.length) renderChatAll();
      renderScheduled();
    }
    var elsewhere = elsewherePlace(placeSynced,
      placeDevice(), location.hash || "",
      now / 1000, presenceSynced);
    var deviceTexts = [
      presenceSynced === undefined ? ""
        : presenceSummaryText(presenceSynced,
            placeDevice(), now / 1000),
      elsewhere ? elsewhere.label + " · " +
        elsewhere.age + " · " +
        (elsewhere.deviceName || "") : "",
      ownerTypingSynced === undefined ? ""
        : ownerTypingSummaryText(ownerTypingSynced,
            placeDevice(), now / 1000, presenceSynced),
      ownerRecordingSynced === undefined ? ""
        : ownerRecordingSummaryText(
            ownerRecordingSynced, placeDevice(),
            now / 1000, presenceSynced),
      ownerDictatingSynced === undefined ? ""
        : ownerDictatingSummaryText(
            ownerDictatingSynced, placeDevice(),
            now / 1000, presenceSynced)];
    var devicePlan = timeLabelAgePlan(
      deviceAgeSignature, deviceTexts);
    deviceAgeSignature = devicePlan.signature;
    if (devicePlan.render) {
      presenceRender();
      placeRender();
      ownerTypingRender();
      ownerRecordingRender();
      ownerDictatingRender();
    }
    var labels = visibleReminders(chatReminders,
      chatSyncFloor).map(function (item) {
        return reminderLabel(item, now, presenceSynced);
      }).concat(scheduledCleanList(schedItems)
        .map(function (item) {
          return scheduledLabel(item, now,
            presenceSynced);
        }));
    var plan = timeLabelAgePlan(
      timeLabelAgeSignature, labels);
    timeLabelAgeSignature = plan.signature;
    if (!plan.render) return;
    renderReminders();
    renderScheduled();
  }
  setInterval(timeLabelAgeTick, 30000);

  /* ── status ───────────────────────────────────────────────── */

  var statusTimer = null;

  function statusDeepLinkButton(part) {
    var btn = el("button", "btn btn-small",
      "Copy status link");
    btn.type = "button";
    btn.title = "Copies a link that reopens " +
      "Status on this section. It carries only " +
      "the section name — never any status " +
      "detail or token.";
    btn.addEventListener("click", function () {
      statusDeepLinkPart = part;
      statusDeepLinkPending = false;
      settingsDeepLinkSync();
      applyStatusDeepLink();
      var url = statusDeepLinkUrl(
        location.origin, location.pathname,
        settingsDeepLinkHash(
          "#/status", settingsDeepLinkSection),
        part);
      copyTextToClipboard(url, btn,
        statusDeepLinkFeedback,
        "Copy status link");
    });
    return btn;
  }

  function applyStatusDeepLink() {
    var nodes = document.querySelectorAll(
      "[data-status-part]");
    var found = null;
    nodes.forEach(function (node) {
      var on = !!statusDeepLinkPart &&
        node.getAttribute("data-status-part") ===
          statusDeepLinkPart;
      node.classList.toggle("linked", on);
      if (on) {
        node.setAttribute("aria-current", "true");
        found = node;
      } else {
        node.removeAttribute("aria-current");
      }
    });
    if (found && statusDeepLinkPending) {
      statusDeepLinkPending = false;
      found.tabIndex = -1;
      if (found.scrollIntoView) {
        found.scrollIntoView({block: "center"});
      }
      found.focus();
    }
  }

  function refreshStatus() {
    var cards = $("status-cards");
    var eventsEl = $("events-list");
    var toolsEl = $("tools-list");
    var apiBase = settings.mode === "proxy" ? location.origin : settings.apiBase;
    var devonLink = $("link-devon");
    var rulesLink = $("link-rules");
    if (apiBase) {
      devonLink.href = apiBase.replace(/\/+$/, "") + "/devon";
      rulesLink.href = apiBase.replace(/\/+$/, "") + "/rules";
    } else {
      devonLink.href = "#";
      rulesLink.href = "#";
    }
    cards.innerHTML = "";
    eventsEl.innerHTML = "";
    toolsEl.innerHTML = "";
    document.querySelectorAll(
      "[data-status-copy]").forEach(function (btn) {
      if (btn.getAttribute("data-wired")) return;
      btn.setAttribute("data-wired", "1");
      btn.addEventListener("click", function () {
        var part = btn.getAttribute(
          "data-status-copy");
        statusDeepLinkPart = part;
        statusDeepLinkPending = false;
        settingsDeepLinkSync();
        applyStatusDeepLink();
        var url = statusDeepLinkUrl(
          location.origin, location.pathname,
          settingsDeepLinkHash(
            "#/status", settingsDeepLinkSection),
          part);
        copyTextToClipboard(url, btn,
          statusDeepLinkFeedback,
          "Copy status link");
      });
    });
    applyStatusDeepLink();
    var card = function (title, body, tone, part) {
      var c = el("div", "status-card" + (tone ? " " + tone : ""));
      if (part) c.setAttribute("data-status-part", part);
      c.appendChild(el("h3", "", title));
      if (typeof body === "string") {
        c.appendChild(el("p", "", body));
      } else {
        c.appendChild(body);
      }
      if (part) {
        var linkRow = el("p", "");
        linkRow.appendChild(statusDeepLinkButton(part));
        c.appendChild(linkRow);
      }
      cards.appendChild(c);
      if (part) applyStatusDeepLink();
      return c;
    };
    var kv = function (obj) {
      var dl = el("dl", "kv");
      Object.keys(obj).forEach(function (k) {
        var dt = el("dt", "", k);
        var dd = el("dd", "", obj[k]);
        dl.appendChild(dt);
        dl.appendChild(dd);
      });
      return dl;
    };
    var busy = card("Checking…", "Asking Devon's API.");
    var jobs = [];
    jobs.push(api("/health").then(function (h) {
      busy.remove();
      var rt = (h && h.runtime) || {};
      var tone = rt.state === "alive" ? "ok" : (rt.state === "stale" || rt.state === "stopped" ? "warn" : "");
      card("Health", kv({
        "Version": h.version || "—",
        "Schema": "v" + (h.schema_version === undefined ? "?" : h.schema_version),
        "Uptime": fmtSecs(h.uptime_s),
        "Process": h.pid ? "pid " + h.pid : "—",
        "Providers": (h.providers && h.providers.length) ? h.providers.join(", ") : "none listed",
        "Runtime": rt.state || "unknown",
        "Runtime uptime": fmtSecs(rt.uptime_s),
        "Beacon age": rt.beacon_age_s !== undefined ? rt.beacon_age_s + "s" : "—",
        "Last error": rt.last_error || "—",
      }), tone, "health");
    }).catch(function (err) {
      busy.remove();
      card("Health", "Could not read health: " + err.message, "err", "health");
    }));
    jobs.push(api("/ready").then(function () {
      card("Database", "Ready — the database answers.", "ok", "database");
    }).catch(function (err) {
      card("Database", "Not ready: " + err.message, "err", "database");
    }));
    jobs.push(api("/events").then(function (r) {
      var evs = (r && r.events) || [];
      if (!evs.length) {
        eventsEl.appendChild(el("p", "panel-note", "No recent events."));
        return;
      }
      evs.slice(-20).reverse().forEach(function (ev) {
        var row = el("div", "event-row");
        var topic = ev.topic || ev.type || "(event)";
        var when = ev.ts ? fmtTime(ev.ts) : "";
        row.appendChild(el("span", "event-topic", topic));
        if (when) row.appendChild(el("span", "event-time", when));
        var data = ev.data !== undefined ? ev.data : ev;
        var detail = "";
        if (data && typeof data === "object") {
          var keys = Object.keys(data);
          detail = keys.slice(0, 4).map(function (k) {
            return k + ": " + JSON.stringify(data[k]);
          }).join(" · ");
        } else if (data !== undefined) {
          detail = String(data);
        }
        if (detail) row.appendChild(el("span", "event-data", detail));
        eventsEl.appendChild(row);
      });
    }).catch(function (err) {
      eventsEl.appendChild(el("p", "panel-note", "Could not read events: " + err.message));
    }));
    jobs.push(api("/tools").then(function (r) {
      var tools = (r && r.tools) || [];
      if (!tools.length) {
        toolsEl.appendChild(el("p", "panel-note", "No tools listed for this token."));
        return;
      }
      tools.forEach(function (t) {
        var name = (t && (t.name || t.id)) || "tool";
        var desc = (t && (t.description || t.summary)) || "";
        var chip = el("span", "tool-chip", name + (desc ? " — " + desc : ""));
        toolsEl.appendChild(chip);
      });
    }).catch(function (err) {
      toolsEl.appendChild(el("p", "panel-note", "Could not list tools: " + err.message));
    }));
    return Promise.all(jobs.map(function (p) { return p.catch(function () {}); }));
  }

  function scheduleStatus() {
    clearInterval(statusTimer);
    statusTimer = setInterval(function () {
      if (currentView === "status") refreshStatus();
    }, 15000);
  }


  /* ── browser/pairing auto-refresh ─────────────────────────── */

  /* Status auto-refreshes every 15s; Browser and Pairing
   * only refreshed on route entry or manual Refresh, so
   * pairing-code age, Telegram expiry, linked status and
   * browser session age froze exactly while the user was
   * waiting on them. The same cadence now refreshes the
   * current one, guarded: a tick never wipes a typed
   * Telegram code/password, never races a pairing action
   * or an in-flight refresh, and never runs behind the
   * settings modal or in a hidden tab. */
/* viewrefresh:start — pure auto-refresh plan,
 * node-tested by extraction. Browser/Pairing views
 * exist only in this UI, so the block lives here. */
var VIEW_REFRESH_VIEWS = ["browser", "pair"];
var VIEW_FOCUS_ACTIONS = ["link", "copy", "copy-link",
  "toggle", "start", "stop", "restart", "remove", "use"];
function viewRefreshPlan(view, guard) {
  if (VIEW_REFRESH_VIEWS.indexOf(view) < 0 ||
      !guard || typeof guard !== "object")
    return {refresh: "", reason: "view"};
  var fields = ["hidden", "settingsOpen", "dirtyInput",
    "actionBusy", "refreshBusy"];
  for (var i = 0; i < fields.length; i++) {
    if (typeof guard[fields[i]] !== "boolean")
      return {refresh: "", reason: "guard"};
  }
  if (guard.hidden)
    return {refresh: "", reason: "hidden"};
  if (guard.settingsOpen)
    return {refresh: "", reason: "settings"};
  if (view === "pair" && guard.dirtyInput)
    return {refresh: "", reason: "input"};
  if (guard.actionBusy)
    return {refresh: "", reason: "action"};
  if (guard.refreshBusy)
    return {refresh: "", reason: "refresh"};
  return {refresh: view, reason: ""};
}
function viewFocusKey(view, action, id) {
  if (VIEW_REFRESH_VIEWS.indexOf(view) < 0 ||
      VIEW_FOCUS_ACTIONS.indexOf(action) < 0)
    return "";
  if (typeof id !== "string" || !id ||
      id.length > 300 || id.indexOf("|") >= 0)
    return "";
  return view + "|" + action + "|" + id;
}
function viewFocusPlan(savedKey, view, keys) {
  if (typeof savedKey !== "string" ||
      !Array.isArray(keys)) return null;
  var parts = savedKey.split("|");
  if (parts.length !== 3 || parts[0] !== view)
    return null;
  if (viewFocusKey(parts[0], parts[1], parts[2]) !==
      savedKey) return null;
  return keys.indexOf(savedKey) >= 0 ? savedKey : null;
}
/* viewrefresh:end */
  var viewRefreshTimer = null;
  var viewRefreshBusy = false;
  var viewRefreshGen = 0;
  var pairActionBusy = 0;
  var viewFocusStashKey = "";
  function viewFocusTag(elm, view, action, id) {
    var key = viewFocusKey(view, action, id);
    if (key && elm && elm.setAttribute)
      elm.setAttribute("data-view-focus", key);
  }
  function viewFocusStash(container) {
    viewFocusStashKey = "";
    var a = document.activeElement;
    if (!a || !a.getAttribute || !container ||
        (container.contains && !container.contains(a)))
      return;
    viewFocusStashKey =
      a.getAttribute("data-view-focus") || "";
  }
  function viewFocusRestore(view, container) {
    var saved = viewFocusStashKey;
    viewFocusStashKey = "";
    if (!saved || !container ||
        !container.querySelectorAll) return;
    var els = container.querySelectorAll(
      "[data-view-focus]");
    var keys = [];
    Array.prototype.forEach.call(els, function (elm) {
      keys.push(elm.getAttribute("data-view-focus"));
    });
    var plan = viewFocusPlan(saved, view, keys);
    if (!plan) return;
    Array.prototype.forEach.call(els, function (elm) {
      if (elm.getAttribute("data-view-focus") !== plan ||
          !elm.focus) return;
      try { elm.focus({preventScroll: true}); }
      catch (e) { elm.focus(); }
    });
  }
  function viewRefreshGuard() {
    var dirty = false;
    var forms = document.querySelectorAll(
      "#pair-accounts .tg-form input");
    Array.prototype.forEach.call(forms, function (inp) {
      if (inp.value || document.activeElement === inp)
        dirty = true;
    });
    var modal = $("settings-modal");
    return {hidden: !!document.hidden,
      settingsOpen: !!(modal && !modal.hidden),
      dirtyInput: dirty,
      actionBusy: pairActionBusy > 0,
      refreshBusy: !!viewRefreshBusy};
  }
  function scheduleViewRefresh() {
    clearInterval(viewRefreshTimer);
    viewRefreshTimer = setInterval(function () {
      var plan = viewRefreshPlan(currentView,
        viewRefreshGuard());
      if (plan.refresh === "browser") refreshBrowser();
      else if (plan.refresh === "pair") refreshPair();
    }, 15000);
  }

  /* ── browser card ─────────────────────────────────────────── */

  /* Only http(s) session URLs become links; anything else the
   * registry reports (about:, file:, a hostile scheme) renders
   * as plain text, never a tappable door. */
  function safeBrowserUrl(url) {
    var u = String(url || "").trim();
    return /^https?:\/\//i.test(u) ? u : "";
  }

  function refreshBrowser() {
    var cards = $("browser-cards");
    var gen = ++viewRefreshGen;
    viewRefreshBusy = true;
    viewFocusStash(cards);
    if (!cards.children.length) cards.innerHTML = "";
    var note = function (text, tone) {
      var c = el("div", "status-card" + (tone ? " " + tone : ""));
      c.appendChild(el("p", "", text));
      cards.appendChild(c);
    };
    if (!cards.children.length)
      note("Asking Devon's API for live browser sessions…");
    return api("/browser/sessions").then(function (r) {
      if (gen !== viewRefreshGen) return;
      cards.innerHTML = "";
      var sessions = (r && r.sessions) || [];
      var linkedAt = browserDeepLinkMatch(
        sessions, browserDeepLinkSession);
      if (browserDeepLinkSession && linkedAt < 0) {
        note(browserDeepLinkMissingText(), "warn");
      }
      if (!sessions.length) {
        note("No live browser sessions right now" +
          (r && r.scope === "cross-process"
            ? " in any fresh process sharing her home." 
            : " in her API process. Runtime tabs are watched " +
              "from chat with /browser watch."));
        browserDeepLinkPending = false;
        return;
      }
      sessions.forEach(function (sess, sessAt) {
        var c = el("div", "status-card" +
          (sessAt === linkedAt ? " linked" : ""));
        c.appendChild(el("h3", "", sess.display || sess.session || "browser"));
        var meta = [sess.kind, sess.service, sess.remote ? (sess.process + " · " + Math.round(sess.age_s || 0) + "s ago") : sess.process].filter(Boolean).join(" · ");
        if (meta) c.appendChild(el("p", "", meta));
        if (sess.title) c.appendChild(el("p", "", sess.title));
        var url = safeBrowserUrl(sess.url);
        if (url) {
          var a = el("a", "", url);
          a.href = url; a.target = "_blank"; a.rel = "noopener noreferrer";
          viewFocusTag(a, "browser", "link",
            browserDeepLinkKey(sess) ||
            String(sess.session || sessAt));
          var row = el("p", ""); row.appendChild(a); c.appendChild(row);
        } else if (sess.url) {
          c.appendChild(el("p", "", String(sess.url)));
        } else {
          c.appendChild(el("p", "", "(no page yet)"));
        }
        var linkKey = browserDeepLinkKey(sess);
        if (linkKey) {
          var linkBtn = el("button",
            "btn btn-small", "Copy browser link");
          linkBtn.type = "button";
          viewFocusTag(linkBtn, "browser", "copy-link",
            linkKey);
          linkBtn.title = "Copies a link that " +
            "reopens Browser on this session card. " +
            "It carries only the session name — " +
            "never the page address, title or token.";
          linkBtn.addEventListener("click",
            function () {
              browserDeepLinkSession = linkKey;
              browserDeepLinkPending = false;
              settingsDeepLinkSync();
              refreshBrowser();
              var url = browserDeepLinkUrl(
                location.origin, location.pathname,
                settingsDeepLinkHash(
                  "#/browser",
                  settingsDeepLinkSection),
                linkKey);
              copyTextToClipboard(url, linkBtn,
                browserDeepLinkFeedback,
                "Copy browser link");
            });
          var linkRow = el("p", "");
          linkRow.appendChild(linkBtn);
          c.appendChild(linkRow);
        }
        if (sessAt === linkedAt) {
          c.tabIndex = -1;
          c.setAttribute("aria-current", "true");
        }
        cards.appendChild(c);
        if (sessAt === linkedAt &&
            browserDeepLinkPending) {
          browserDeepLinkPending = false;
          if (c.scrollIntoView) {
            c.scrollIntoView({block: "center"});
          }
          c.focus();
        }
      });
      viewFocusRestore("browser", cards);
    }).catch(function (err) {
      if (gen !== viewRefreshGen) return;
      cards.innerHTML = "";
      note("Could not list browser sessions: " + err.message +
        (err.status === 403
          ? " (this card needs the owner token — check Settings.)" : ""), "err");
    }).finally(function () {
      if (gen === viewRefreshGen) viewRefreshBusy = false;
    });
  }

  /* ── pairing ──────────────────────────────────────────────── */

  var pairState = null;

  function pairAction(action, fields) {
    var body = Object.assign({ action: action }, fields || {});
    pairActionBusy++;
    viewRefreshGen++;
    return api("/pair/action", { method: "POST", body: body }).then(function (resp) {
      resp = resp || {};
      if (resp.state) {
        pairState = resp.state;
        renderPair(pairState);
      }
      if (resp.ok === false) {
        toast("Pairing: " + (resp.error || "failed"), "err");
        return resp;
      }
      if (resp.note) toast(resp.note, "ok");
      return resp;
    }).catch(function (err) {
      toast("Pairing action failed: " + err.message, "err");
      throw err;
    }).finally(function () { pairActionBusy--; });
  }

  function toggleLabel(name) {
    return name.replace(/_/g, " ");
  }

  function renderPair(state) {
    var countsEl = $("pair-counts");
    var listEl = $("pair-accounts");
    viewFocusStash(listEl);
    countsEl.innerHTML = "";
    listEl.innerHTML = "";
    if (!state) return;
    var c = state.counts || {};
    countsEl.appendChild(el("span", "count-chip",
      "Registered: " + (c.registered === undefined ? "?" : c.registered)));
    countsEl.appendChild(el("span", "count-chip",
      "Connected: " + (c.connected === undefined ? "?" : c.connected)));
    countsEl.appendChild(el("span", "count-chip",
      "Dropped: " + (c.dropped === undefined ? "?" : c.dropped)));
    if (state.owner_stopped) {
      if (state.owner_stopped.whatsapp) {
        countsEl.appendChild(el("span", "count-chip warn", "WhatsApp stopped by owner"));
      }
      if (state.owner_stopped.telegram) {
        countsEl.appendChild(el("span", "count-chip warn", "Telegram stopped by owner"));
      }
    }
    var accounts = state.accounts || [];
    var linkedAt = pairDeepLinkMatch(
      accounts, pairDeepLinkAccount);
    if (pairDeepLinkAccount && linkedAt === -2) {
      listEl.appendChild(el("p", "panel-note",
        pairDeepLinkAmbiguousText()));
    } else if (pairDeepLinkAccount &&
        linkedAt < 0) {
      listEl.appendChild(el("p", "panel-note",
        pairDeepLinkMissingText()));
    }
    if (!accounts.length) {
      listEl.appendChild(el("p", "panel-note", "No accounts yet — pair one below."));
      viewFocusRestore("pair", listEl);
      return;
    }
    accounts.forEach(function (a, accountAt) {
      var card = el("div", "account-card" +
        (accountAt === linkedAt ? " linked" : ""));
      var head = el("div", "account-head");
      head.appendChild(el("strong", "", (a.platform || "?") + " · " + (a.label || a.identity || a.id)));
      if (a.primary) head.appendChild(el("span", "chip on", "primary"));
      head.appendChild(el("span", "chip " + (a.status === "linked" ? "on" : (a.status === "down" ? "warn" : "")), a.status || "?"));
      head.appendChild(el("span", "chip", a.process || "—"));
      card.appendChild(head);
      var meta = el("div", "account-meta");
      meta.textContent = "id " + a.id +
        (a.identity ? " · " + a.identity : "") +
        (a.port ? " · port " + a.port : "") +
        (a.last_seen ? " · last seen " + fmtTime(a.last_seen) : "") +
        (a.last_error ? " · error: " + a.last_error : "");
      card.appendChild(meta);
      /* WhatsApp pairing code — a live code is a credential while it
       * lives; it is shown only here, never stored or logged. */
      if (a.pairing_code && a.pairing_code.code) {
        var codeBox = el("div", "pair-code");
        codeBox.appendChild(el("span", "pair-code-label", "Pairing code — approve it on the phone:"));
        var codeVal = el("code", "pair-code-value", a.pairing_code.code);
        codeBox.appendChild(codeVal);
        var age = el("span", "pair-code-age",
          a.pairing_code.age_s !== undefined ? "issued " + a.pairing_code.age_s + "s ago" : "");
        codeBox.appendChild(age);
        var copyBtn = el("button", "btn btn-small", "Copy");
        copyBtn.type = "button";
        viewFocusTag(copyBtn, "pair", "copy",
          pairDeepLinkKey(a) || String(a.id));
        copyBtn.addEventListener("click", function () {
          var done = function () { toast("Pairing code copied.", "ok"); };
          if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(a.pairing_code.code).then(done, function () {
              toast("Copy failed — select the code and copy it by hand.", "err");
            });
          } else {
            toast("Copy not available — select the code and copy it by hand.", "err");
          }
        });
        codeBox.appendChild(copyBtn);
        card.appendChild(codeBox);
      }
      if (a.pairing_error) {
        card.appendChild(el("p", "account-error", "Pairing error: " + a.pairing_error));
      }
      /* Telegram pending flow: login code / 2FA password. */
      if (a.tg_flow) {
        var tg = el("div", "tg-flow");
        tg.appendChild(el("p", "", "Telegram login in progress: " + (a.tg_flow.state || "?") +
          (a.tg_flow.expires_in_s ? " — expires in " + a.tg_flow.expires_in_s + "s" : "")));
        var codeForm = el("form", "tg-form");
        codeForm.autocomplete = "off";
        var codeInput = el("input", "");
        codeInput.type = "text";
        codeInput.placeholder = "Login code";
        codeInput.setAttribute("autocomplete", "one-time-code");
        codeInput.required = true;
        var codeBtn = el("button", "btn btn-small", "Send code");
        codeBtn.type = "submit";
        codeForm.appendChild(codeInput);
        codeForm.appendChild(codeBtn);
        codeForm.addEventListener("submit", function (ev) {
          ev.preventDefault();
          if (!codeInput.value) return;
          pairAction("tgcode", { id: a.id, code: codeInput.value });
          codeInput.value = "";
        });
        tg.appendChild(codeForm);
        var passForm = el("form", "tg-form");
        passForm.autocomplete = "off";
        var passInput = el("input", "");
        passInput.type = "password";
        passInput.placeholder = "2FA password (only if asked)";
        passInput.setAttribute("autocomplete", "current-password");
        var passBtn = el("button", "btn btn-small", "Send password");
        passBtn.type = "submit";
        passForm.appendChild(passInput);
        passForm.appendChild(passBtn);
        passForm.addEventListener("submit", function (ev) {
          ev.preventDefault();
          if (!passInput.value) return;
          pairAction("tgpass", { id: a.id, password: passInput.value });
          passInput.value = "";
        });
        tg.appendChild(passForm);
        card.appendChild(tg);
      }
      /* Live toggle verdicts + set-state toggles. */
      if (a.live && Object.keys(a.live).length) {
        var liveLine = el("p", "live-line");
        Object.keys(a.live).forEach(function (name) {
          var v = a.live[name];
          var ok = typeof v === "string" && v.indexOf("✓") === 0;
          liveLine.appendChild(el("span", "chip " + (ok ? "on" : "warn"), name + ": " + v));
        });
        card.appendChild(liveLine);
      }
      if (a.toggles) {
        var togRow = el("div", "row toggle-row");
        Object.keys(a.toggles).forEach(function (name) {
          var on = !!a.toggles[name];
          var btn = el("button", "switch" + (on ? " on" : ""), toggleLabel(name));
          btn.type = "button";
          btn.setAttribute("role", "switch");
          btn.setAttribute("aria-checked", on ? "true" : "false");
          viewFocusTag(btn, "pair", "toggle",
            (pairDeepLinkKey(a) || String(a.id)) +
            "~" + name);
          btn.title = "turn " + toggleLabel(name) + " " + (on ? "off" : "on");
          btn.addEventListener("click", function () {
            btn.disabled = true;
            pairAction("toggle", { id: a.id, name: name, on: !on })
              .finally(function () { btn.disabled = false; });
          });
          togRow.appendChild(btn);
        });
        card.appendChild(togRow);
      }
      /* Lifecycle. */
      var lifeRow = el("div", "row");
      ["start", "stop", "restart", "remove", "use"].forEach(function (verb) {
        var btn = el("button", "btn btn-small", verb);
        btn.type = "button";
        viewFocusTag(btn, "pair", verb,
            pairDeepLinkKey(a) || String(a.id));
        if (verb === "remove") btn.classList.add("btn-danger");
        btn.addEventListener("click", function () {
          if (verb === "remove" &&
              !confirm("Remove " + (a.label || a.id) + " from the pool? Its saved session stays on disk.")) {
            return;
          }
          btn.disabled = true;
          pairAction(verb, { id: a.id }).finally(function () { btn.disabled = false; });
        });
        lifeRow.appendChild(btn);
      });
      card.appendChild(lifeRow);
      var linkKey = pairDeepLinkKey(a);
      if (linkKey) {
        var linkBtn = el("button",
          "btn btn-small", "Copy pairing link");
        linkBtn.type = "button";
        viewFocusTag(linkBtn, "pair", "copy-link",
          linkKey);
        linkBtn.title = "Copies a link that " +
          "reopens Pairing on this account card. " +
          "It carries only the platform and label " +
          "— never the number, pairing code or " +
          "token.";
        linkBtn.addEventListener("click",
          function () {
            pairDeepLinkAccount = linkKey;
            pairDeepLinkPending = false;
            settingsDeepLinkSync();
            renderPair(pairState);
            var url = pairDeepLinkUrl(
              location.origin, location.pathname,
              settingsDeepLinkHash(
                "#/pair", settingsDeepLinkSection),
              linkKey);
            copyTextToClipboard(url, linkBtn,
              pairDeepLinkFeedback,
              "Copy pairing link");
          });
        var linkRow = el("div", "row");
        linkRow.appendChild(linkBtn);
        card.appendChild(linkRow);
      }
      if (accountAt === linkedAt) {
        card.tabIndex = -1;
        card.setAttribute("aria-current", "true");
      }
      listEl.appendChild(card);
      if (accountAt === linkedAt &&
          pairDeepLinkPending) {
        pairDeepLinkPending = false;
        if (card.scrollIntoView) {
          card.scrollIntoView({block: "center"});
        }
        card.focus();
      }
    });
    viewFocusRestore("pair", listEl);
  }

  function refreshPair() {
    var listEl = $("pair-accounts");
    var gen = ++viewRefreshGen;
    viewRefreshBusy = true;
    if (!pairState) {
      listEl.innerHTML = "";
      listEl.appendChild(el("p", "panel-note", "Loading pairing state…"));
    }
    return api("/pair/state").then(function (state) {
      if (gen !== viewRefreshGen) return;
      pairState = state;
      renderPair(state);
    }).catch(function (err) {
      if (gen !== viewRefreshGen) return;
      listEl.innerHTML = "";
      listEl.appendChild(el("p", "panel-note",
        "Could not read pairing state: " + err.message +
        (err.status === 403 ? " (pairing needs the owner token — check Settings.)" : "")));
    }).finally(function () {
      if (gen === viewRefreshGen) viewRefreshBusy = false;
    });
  }

  /* ── settings modal ───────────────────────────────────────── */

  function selectedMode() {
    var mode = "direct";
    document.querySelectorAll('input[name="set-mode"]').forEach(function (r) {
      if (r.checked) mode = r.value;
    });
    return mode === "proxy" ? "proxy" : "direct";
  }

  /* Required follows the mode, never the other way round: Direct cannot
   * work without an address + token, while proxy's whole point is that
   * the browser needs neither address (the site forwards /api/...) nor
   * a token just to save the choice. Static `required` attributes made
   * proxy unsavable — browser validation fired before this JS ran. */
  function syncSettingsMode() {
    var proxy = selectedMode() === "proxy";
    $("set-api-base").required = !proxy;
    $("set-token").required = !proxy;
    $("set-api-hint").textContent = proxy
      ? "Not needed in proxy mode — this site forwards /api/… to her API. " +
        "Leave it blank, or keep an address saved for Direct fallback."
      : "Her API on the server she runs on, with the port. No trailing slash.";
    $("set-token-hint").textContent = proxy
      ? "Needed for health, chat and pairing \u2014 you can save proxy mode " +
        "first and add it after. In proxy mode the token transits this " +
        "site's Vercel edge on its way to her API, so only use proxy " +
        "mode on a deployment you trust and control."
      : "The owner token gives full control. Anyone holding it runs " +
        "Devon — keep it to yourself and do not share this browser profile.";
    return proxy ? "proxy" : "direct";
  }

  var settingsDeepLinkSection = "";
  function settingsDeepLinkBaseHash() {
    if (currentView === "chat") {
      return searchDeepLinkHash(panelNavStack,
          msgDeepLinkId, threadDeepLinkId,
          searchDeepLinkQuery, searchDeepLinkFilters);
    }
    return statusDeepLinkHash(
      pairDeepLinkHash(
        browserDeepLinkHash(
          viewDeepLinkHash(currentView),
          currentView === "browser"
            ? browserDeepLinkSession : ""),
        currentView === "pair"
          ? pairDeepLinkAccount : ""),
      currentView === "status"
        ? statusDeepLinkPart : "");
  }
  function settingsDeepLinkSync(mode) {
    var want = settingsDeepLinkHash(
      settingsDeepLinkBaseHash(),
      settingsDeepLinkSection);
    hashHistoryWrite(want, mode || "navigate");
  }
  function settingsDeepLinkFocus(section) {
    var id = settingsDeepLinkFocusId(section);
    var el = null;
    if (id === "set-mode") {
      el = document.querySelector(
        'input[name="set-mode"]:checked') ||
        document.querySelector(
          'input[name="set-mode"]');
    } else if (id) {
      el = $(id);
    }
    if (el) {
      if (el.scrollIntoView) {
        el.scrollIntoView({ block: "center" });
      }
      el.focus();
    }
  }
  function trapModalTab(modal) {
    if (!modal || modal._modalTrapWired) return;
    modal._modalTrapWired = true;
    modal.addEventListener("keydown", function (ev) {
      if (ev.key !== "Tab" || modal.hidden) return;
      var nodes = modal.querySelectorAll(
        "button:not([disabled])," +
        "input:not([disabled])," +
        "select:not([disabled])," +
        "textarea:not([disabled])," +
        "a[href],[tabindex]:not([tabindex='-1'])");
      var list = [];
      Array.prototype.forEach.call(nodes, function (n) {
        if (n.offsetParent !== null ||
            n === document.activeElement)
          list.push(n);
      });
      var index = list.indexOf(document.activeElement);
      var target = modalTabPlan(list.length, index,
        !!ev.shiftKey);
      if (target >= 0 && list[target]) {
        ev.preventDefault();
        list[target].focus();
      }
    });
  }
  var settingsReturnFocus = null;
  function openSettings(section) {
    var wasHidden = $("settings-modal").hidden;
    if (wasHidden) {
      var opener = document.activeElement;
      settingsReturnFocus =
        (opener && opener !== document.body &&
         !$("settings-modal").contains(opener))
          ? opener : null;
    $("set-api-base").value = settings.apiBase;
    $("set-token").value = settings.token;
    var radios = document.querySelectorAll('input[name="set-mode"]');
    radios.forEach(function (r) { r.checked = (r.value === settings.mode); });
    }
    var mode = syncSettingsMode();
    if (wasHidden) $("settings-result").textContent = "";
    $("settings-modal").hidden = false;
    settingsDeepLinkSection =
      settingsDeepLinkClean(section) ||
      (mode === "proxy" ? "token" : "connection");
    settingsDeepLinkSync();
    settingsDeepLinkFocus(settingsDeepLinkSection);
  }
  function closeSettings() {
    var modal = $("settings-modal");
    if (modal.hidden) {
      if (settingsDeepLinkSection) {
        settingsDeepLinkSection = "";
        settingsDeepLinkSync();
      }
      return;
    }
    var active = document.activeElement;
    var where = (active && modal.contains(active))
      ? "inside"
      : (!active || active === document.body)
        ? "body" : "elsewhere";
    var opener = settingsReturnFocus;
    settingsReturnFocus = null;
    modal.hidden = true;
    if (settingsDeepLinkSection) {
      settingsDeepLinkSection = "";
      settingsDeepLinkSync();
    }
    var plan = modalReturnPlan(
      !!(opener && opener.focus &&
         document.contains(opener)), where);
    var back = plan === "opener" ? opener
      : plan === "fallback" ? $("settings-btn") : null;
    if (back && back.focus) back.focus();
  }

  /* ── wire up ──────────────────────────────────────────────── */

  window.addEventListener("hashchange", route);

  $("chat-form").addEventListener("submit", function (ev) {
    ev.preventDefault();
    if (typeof stopDictation === "function") stopDictation();
    var input = $("chat-input");
    var text = input.value.trim();
    if (recorder && recorder.state === "recording") {
      toast("Stop the recording first — preview it, then Send.",
        "err");
      return;
    }
    var items = pickedFiles.slice();
    if (recordedFile) items.push({ file: recordedFile, voice: true });
    if (!text && !items.length) return;
    if (items.length > MAX_ATTACHMENTS) {
      toast("At most " + MAX_ATTACHMENTS + " attachments per " +
        "message — remove " + (items.length - MAX_ATTACHMENTS) +
        " file(s); nothing was sent.", "err");
      return;
    }
    var total = 0, bad = null;
    items.forEach(function (it) {
      total += it.file.size;
      if (it.file.size > MAX_UPLOAD_BYTES && !bad) {
        bad = it.name || it.file.name;
      }
    });
    if (bad) {
      toast(bad + " is over the 20 MB upload limit — remove it; " +
        "nothing was sent.", "err");
      return;
    }
    if (total > MAX_TOTAL_BYTES) {
      toast("Attachments together are over the 50 MB total limit " +
        "— remove a file; nothing was sent.", "err");
      return;
    }
    if (settings.mode === "direct" && !settings.apiBase) {
      toast("No API address saved — open Settings first.", "err");
      openSettings();
      return;
    }
    sendChat(text, items);
  });
  var chatAttach = $("chat-attach");
  if (chatAttach) chatAttach.addEventListener("change", function () {
    addPickedFiles(chatAttach.files, "selection");
    chatAttach.value = "";
  });
  /* Paste a screenshot/file anywhere except another field (text
   * paste stays untouched — only a clipboard carrying files is
   * intercepted), and drag files onto the composer. Dropping a
   * file elsewhere must not navigate the browser away to it. */
  document.addEventListener("paste", function (ev) {
    var composer = $("chat-input");
    var t = ev.target;
    if (t && t !== composer && (t.tagName === "INPUT" ||
        t.tagName === "TEXTAREA" || t.isContentEditable)) return;
    var files = transferFiles(ev.clipboardData);
    if (!files || !files.length) return;
    ev.preventDefault();
    addPickedFiles(files, "paste");
    if (composer) composer.focus();
  });
  var chatForm = $("chat-form");
  if (chatForm) {
    chatForm.addEventListener("dragover", function (ev) {
      ev.preventDefault();
      if (ev.dataTransfer) ev.dataTransfer.dropEffect = "copy";
      chatForm.classList.add("drag-over");
    });
    chatForm.addEventListener("dragleave", function (ev) {
      if (!chatForm.contains(ev.relatedTarget)) {
        chatForm.classList.remove("drag-over");
      }
    });
    chatForm.addEventListener("drop", function (ev) {
      chatForm.classList.remove("drag-over");
      var files = transferFiles(ev.dataTransfer);
      if (files && files.length) {
        ev.preventDefault();
        addPickedFiles(files, "drop");
      } else if (ev.target !== $("chat-input")) {
        ev.preventDefault();
        toast("No file in that drop — nothing was attached. " +
          "Drag a file onto the message box, or use Attach.",
          "err");
      }
    });
  }
  window.addEventListener("dragover", function (ev) {
    ev.preventDefault();
  });
  window.addEventListener("drop", function (ev) {
    if (chatForm && chatForm.contains(ev.target)) return;
    ev.preventDefault();
    var files = transferFiles(ev.dataTransfer);
    if (files && files.length) {
      toast("Drop files on the message box to attach them — " +
        "nothing was attached.", "err");
    }
  });
  var chatRecord = $("chat-record");
  if (chatRecord) chatRecord.addEventListener("click",
    toggleRecording);
  var chatRecordDiscard = $("chat-record-discard");
  if (chatRecordDiscard) {
    chatRecordDiscard.addEventListener("click", function () {
      if (recorder && recorder.state === "recording") {
        recordDiscard = true;
        recorder.stop();
      } else if (confirmRecordDiscard("discard")) {
        clearRecording();
      }
    });
  }
  var chatRecordAgain = $("chat-record-again");
  if (chatRecordAgain) {
    chatRecordAgain.addEventListener("click", function () {
      startRecording("rerecord");
    });
  }
  function downloadTranscriptExport(ext) {
    var at = new Date().toISOString();
    var exp = buildTranscriptExport(chatTranscript, chatPins,
      chatReactions, chatSyncFloor, at, chatSaved,
      chatReminders, presenceSynced);
    if (!exp.entries.length) {
      toast("Nothing to export yet — the retained transcript " +
        "window in this browser is empty.", "err");
      return;
    }
    var body = ext === "json"
      ? JSON.stringify(exp, null, 2) + "\n"
      : transcriptExportMarkdown(exp);
    var blob = new Blob([body], { type: ext === "json"
      ? "application/json" : "text/markdown" });
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url;
    a.download = transcriptExportFilename(ext, at);
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
    toast("Exported " + exp.entries.length +
      " message(s) from this browser's retained window — " +
      "attachment descriptors only, no bytes.");
  }
  var chatExportMd = $("chat-export-md");
  if (chatExportMd) {
    chatExportMd.addEventListener("click", function () {
      downloadTranscriptExport("md");
    });
  }
  var chatExportJson = $("chat-export-json");
  if (chatExportJson) {
    chatExportJson.addEventListener("click", function () {
      downloadTranscriptExport("json");
    });
  }

  var chatGalleryOpen = false;
  var chatGalleryFilter = "all";
  var chatGalleryUrls = Object.create(null);
  function jumpToGalleryItem(item) {
    var entry = null;
    chatTranscript.forEach(function (e) {
      if (item.entryId && e.id === item.entryId) entry = e;
    });
    if (!entry || !entry._node) {
      toast("That message is not in this browser's retained " +
        "window — the media shows on devices that kept it.",
        "err");
      return;
    }
    chatTranscript.forEach(function (e) {
      if (e._node) e._node.classList.remove("chat-pin-current");
    });
    entry._node.classList.add("chat-pin-current");
    if (entry._node.scrollIntoView) {
      entry._node.scrollIntoView({ block: "center",
        behavior: jumpBehavior() });
    }
  }
  function renderGallery() {
    var bar = $("chat-gallery-bar");
    if (!bar) return;
    bar.hidden = !chatGalleryOpen;
    var toggle = $("chat-gallery-toggle");
    if (toggle) {
      toggle.setAttribute("aria-expanded",
        chatGalleryOpen ? "true" : "false");
    }
    if (!chatGalleryOpen) return;
    var gallery = buildMediaGallery(chatTranscript,
      chatSyncFloor, chatGalleryFilter,
      presenceSynced);
    $("chat-gallery-head").textContent =
      galleryHeader(gallery);
    var grid = $("chat-gallery-grid");
    var list = $("chat-gallery-list");
    grid.textContent = "";
    list.textContent = "";
    gallery.items.forEach(function (item) {
      if (item.kind === "image") {
        var cell = document.createElement("span");
        var btn = document.createElement("button");
        btn.type = "button";
        btn.setAttribute("aria-label",
          "View image full screen: " +
          galleryItemLabel(item));
        var img = document.createElement("img");
        img.alt = item.caption || item.name || "image";
        if (devonMediaFrugality().lazyImages) {
          img.loading = "lazy";
        }
        img.decoding = "async";
        img.style.maxWidth = "120px";
        btn.appendChild(img);
        (function (it, b, im) {
          b.addEventListener("click", function () {
            openLightbox(it.id, b);
          });
          if (chatGalleryUrls[it.id]) {
            im.src = chatGalleryUrls[it.id];
          } else {
            apiBlob("/console/media?id=" +
              encodeURIComponent(it.id))
              .then(function (blob) {
                var url = URL.createObjectURL(blob);
                if (!panelCacheLive(it.id, chatTranscript, chatSyncFloor)) {
                  URL.revokeObjectURL(url);
                  throw new Error(
                    "that media is no longer in this browser's " +
                    "retained window");
                }
                chatGalleryUrls[it.id] = url;
                im.src = url;
              })
              .catch(function (err) {
                im.alt = "Image unavailable: " + err.message;
                b.textContent = "Image unavailable: " +
                  err.message;
              });
          }
        })(item, btn, img);
        cell.appendChild(btn);
        var jumpImg = document.createElement("button");
        jumpImg.type = "button";
        jumpImg.textContent = "Jump to message";
        (function (it) {
          jumpImg.addEventListener("click", function () {
            jumpToGalleryItem(it);
          });
        })(item);
        cell.appendChild(jumpImg);
        grid.appendChild(cell);
      } else {
        var row = document.createElement("div");
        var label = document.createElement("span");
        label.textContent = galleryItemLabel(item);
        applyFramedDir(label, item.caption || item.name, label.textContent);
        row.appendChild(label);
        var jump = document.createElement("button");
        jump.type = "button";
        jump.textContent = "Jump to message";
        (function (it) {
          jump.addEventListener("click", function () {
            jumpToGalleryItem(it);
          });
        })(item);
        row.appendChild(jump);
        list.appendChild(row);
      }
    });
  }
  var chatGalleryToggle = $("chat-gallery-toggle");
  if (chatGalleryToggle) {
    chatGalleryToggle.addEventListener("click", function () {
      chatGalleryOpen = !chatGalleryOpen;
      renderGallery();
    });
  }
  var chatGalleryClose = $("chat-gallery-close");
  if (chatGalleryClose) {
    chatGalleryClose.addEventListener("click", function () {
      chatGalleryOpen = false;
      renderGallery();
    });
  }
  var chatGallerySelect = $("chat-gallery-filter");
  if (chatGallerySelect) {
    chatGallerySelect.addEventListener("change", function () {
      chatGalleryFilter = galleryFilter(chatGallerySelect.value);
      renderGallery();
    });
  }

  var chatLinksOpen = false;
  function renderLinks() {
    var bar = $("chat-links-bar");
    if (!bar) return;
    bar.hidden = !chatLinksOpen;
    var toggle = $("chat-links-toggle");
    if (toggle) {
      toggle.setAttribute("aria-expanded",
        chatLinksOpen ? "true" : "false");
    }
    if (!chatLinksOpen) return;
    var search = $("chat-links-search");
    var panel = buildLinksPanel(chatTranscript, chatSyncFloor,
      search ? search.value : "", chatTimezone,
      presenceSynced);
    $("chat-links-head").textContent = linksHeader(panel);
    var list = $("chat-links-list");
    list.textContent = "";
    panel.items.forEach(function (item) {
      var row = document.createElement("div");
      var a = document.createElement("a");
      a.href = item.href;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.textContent = linkItemLabel(item);
      applyFramedDir(a, item.label, a.textContent);
      row.appendChild(a);
      var jump = document.createElement("button");
      jump.type = "button";
      jump.textContent = "Jump to message";
      (function (it) {
        jump.addEventListener("click", function () {
          jumpToGalleryItem(it);
        });
      })(item);
      row.appendChild(jump);
      list.appendChild(row);
    });
  }
  var chatLinksToggle = $("chat-links-toggle");
  if (chatLinksToggle) {
    chatLinksToggle.addEventListener("click", function () {
      chatLinksOpen = !chatLinksOpen;
      renderLinks();
    });
  }
  var chatLinksClose = $("chat-links-close");
  if (chatLinksClose) {
    chatLinksClose.addEventListener("click", function () {
      chatLinksOpen = false;
      renderLinks();
    });
  }
  var chatLinksSearch = $("chat-links-search");
  if (chatLinksSearch) {
    chatLinksSearch.addEventListener("input", renderLinks);
  }

  var chatCodeOpen = false;
  function renderCode() {
    var bar = $("chat-code-bar");
    if (!bar) return;
    bar.hidden = !chatCodeOpen;
    var toggle = $("chat-code-toggle");
    if (toggle) {
      toggle.setAttribute("aria-expanded",
        chatCodeOpen ? "true" : "false");
    }
    if (!chatCodeOpen) return;
    var search = $("chat-code-search");
    var panel = buildCodePanel(chatTranscript, chatSyncFloor,
      search ? search.value : "", chatTimezone,
      presenceSynced);
    $("chat-code-head").textContent = codeHeader(panel);
    var list = $("chat-code-list");
    list.textContent = "";
    panel.items.forEach(function (item) {
      var row = document.createElement("div");
      var head = document.createElement("div");
      head.textContent = codeItemLabel(item);
      row.appendChild(head);
      var pre = document.createElement("pre");
      pre.textContent = item.code;
      row.appendChild(pre);
      var copy = document.createElement("button");
      copy.type = "button";
      copy.textContent = "Copy";
      (function (it, btn) {
        copy.addEventListener("click", function () {
          copyCodeText(it.code, btn);
        });
      })(item, copy);
      row.appendChild(copy);
      var jump = document.createElement("button");
      jump.type = "button";
      jump.textContent = "Jump to message";
      (function (it) {
        jump.addEventListener("click", function () {
          jumpToGalleryItem(it);
        });
      })(item);
      row.appendChild(jump);
      list.appendChild(row);
    });
  }
  var chatCodeToggle = $("chat-code-toggle");
  if (chatCodeToggle) {
    chatCodeToggle.addEventListener("click", function () {
      chatCodeOpen = !chatCodeOpen;
      renderCode();
    });
  }
  var chatCodeClose = $("chat-code-close");
  if (chatCodeClose) {
    chatCodeClose.addEventListener("click", function () {
      chatCodeOpen = false;
      renderCode();
    });
  }
  var chatCodeSearch = $("chat-code-search");
  if (chatCodeSearch) {
    chatCodeSearch.addEventListener("input", renderCode);
  }

  var chatReactionsOpen = false;
  function renderReactionsPanel() {
    renderMarksOverview();
    var bar = $("chat-reactions-bar");
    if (!bar) return;
    bar.hidden = !chatReactionsOpen;
    var toggle = $("chat-reactions-toggle");
    if (toggle) {
      toggle.setAttribute("aria-expanded",
        chatReactionsOpen ? "true" : "false");
    }
    if (!chatReactionsOpen) return;
    var search = $("chat-reactions-search");
    var panel = buildReactionsPanel(chatTranscript,
      chatReactions, chatSyncFloor,
      search ? search.value : "", chatTimezone,
      presenceSynced);
    $("chat-reactions-head").textContent =
      reactionsHeader(panel);
    var list = $("chat-reactions-list");
    list.textContent = "";
    panel.groups.forEach(function (group) {
      var head = document.createElement("div");
      head.textContent = group.emoji + " ×" + group.count;
      list.appendChild(head);
      group.items.forEach(function (item) {
        var row = document.createElement("div");
        var label = document.createElement("div");
        label.textContent = reactionItemLabel(item);
        applyFramedDir(label, item.preview, label.textContent);
        row.appendChild(label);
        REACTION_EMOJIS.forEach(function (emoji) {
          var btn = document.createElement("button");
          btn.type = "button";
          btn.textContent = emoji;
          btn.setAttribute("aria-label",
            "React " + emoji + " (same again removes it)");
          btn.setAttribute("aria-pressed",
            emoji === item.emoji ? "true" : "false");
          (function (it, em) {
            btn.addEventListener("click", function () {
              setReaction(it.entryId,
                nextReaction(it.emoji, em))
                .then(renderReactionsPanel);
            });
          })(item, emoji);
          row.appendChild(btn);
        });
        var jump = document.createElement("button");
        jump.type = "button";
        jump.textContent = "Jump to message";
        (function (it) {
          jump.addEventListener("click", function () {
            jumpToGalleryItem(it);
          });
        })(item);
        row.appendChild(jump);
        list.appendChild(row);
      });
    });
  }
  var chatReactionsToggle = $("chat-reactions-toggle");
  if (chatReactionsToggle) {
    chatReactionsToggle.addEventListener("click", function () {
      chatReactionsOpen = !chatReactionsOpen;
      renderReactionsPanel();
    });
  }
  var chatReactionsClose = $("chat-reactions-close");
  if (chatReactionsClose) {
    chatReactionsClose.addEventListener("click", function () {
      chatReactionsOpen = false;
      renderReactionsPanel();
    });
  }
  var chatReactionsSearch = $("chat-reactions-search");
  if (chatReactionsSearch) {
    chatReactionsSearch.addEventListener("input",
      renderReactionsPanel);
  }

  var chatThreadsOpen = false;
  function renderThreadsPanel() {
    var bar = $("chat-threads-bar");
    if (!bar) return;
    bar.hidden = !chatThreadsOpen;
    var toggle = $("chat-threads-toggle");
    if (toggle) {
      toggle.setAttribute("aria-expanded",
        chatThreadsOpen ? "true" : "false");
    }
    if (!chatThreadsOpen) return;
    var search = $("chat-threads-search");
    var panel = buildThreadsPanel(chatTranscript,
      chatSyncFloor, search ? search.value : "",
      chatTimezone, presenceSynced);
    $("chat-threads-head").textContent =
      threadsHeader(panel);
    var list = $("chat-threads-list");
    list.textContent = "";
    panel.threads.forEach(function (item) {
      var row = document.createElement("div");
      var label = document.createElement("div");
      label.textContent = threadItemLabel(item);
      applyFramedDir(label, item.rootPreview, label.textContent);
      row.appendChild(label);
      var open = document.createElement("button");
      open.type = "button";
      open.textContent = "Open thread";
      (function (it) {
        open.addEventListener("click", function () {
          var entry = null;
          chatTranscript.forEach(function (e) {
            if (e.id === it.rootId) entry = e;
          });
          openThread(entry || { id: it.rootId });
        });
      })(item);
      row.appendChild(open);
      var jump = document.createElement("button");
      jump.type = "button";
      jump.textContent = "Jump to message";
      (function (it) {
        jump.addEventListener("click", function () {
          jumpToGalleryItem(it);
        });
      })(item);
      row.appendChild(jump);
      list.appendChild(row);
    });
  }
  var chatThreadsToggle = $("chat-threads-toggle");
  if (chatThreadsToggle) {
    chatThreadsToggle.addEventListener("click", function () {
      chatThreadsOpen = !chatThreadsOpen;
      renderThreadsPanel();
    });
  }
  var chatThreadsClose = $("chat-threads-close");
  if (chatThreadsClose) {
    chatThreadsClose.addEventListener("click", function () {
      chatThreadsOpen = false;
      renderThreadsPanel();
    });
  }
  var chatThreadsSearch = $("chat-threads-search");
  if (chatThreadsSearch) {
    chatThreadsSearch.addEventListener("input",
      renderThreadsPanel);
  }

  var chatOutboxOpen = false;
  function renderOutboxPanel() {
    renderPendingOverview();
    var toggle = $("chat-outbox-toggle");
    var panelTotal = buildOutboxPanel(outbox, "",
      outboxBusy, outboxSyncItems()).total;
    if (toggle) {
      toggle.textContent = panelTotal
        ? "Outbox (" + panelTotal + ")" : "Outbox";
      toggle.setAttribute("aria-expanded",
        chatOutboxOpen ? "true" : "false");
    }
    var bar = $("chat-outbox-bar");
    if (!bar) return;
    bar.hidden = !chatOutboxOpen;
    if (!chatOutboxOpen) return;
    var search = $("chat-outbox-search");
    var panel = buildOutboxPanel(outbox,
      search ? search.value : "", outboxBusy,
      outboxSyncItems(), presenceSynced);
    $("chat-outbox-head").textContent =
      outboxPanelHeader(panel) +
      (outboxSyncError ? " " + outboxSyncError : "");
    var retry = $("chat-outbox-retry");
    if (retry) {
      retry.disabled = !panel.mine || panel.busy;
      retry.textContent = panel.busy
        ? "Sending…" : "Retry now";
    }
    var list = $("chat-outbox-list");
    stashMarkFocus("outbox", bar);
    list.textContent = "";
    panel.items.forEach(function (row) {
      var div = document.createElement("div");
      var label = document.createElement("div");
      label.textContent = outboxItemLabel(row);
        applyFramedDir(label, row.preview, label.textContent);
      div.appendChild(label);
      if (row.head && !row.sending) {
        var rb = document.createElement("button");
        rb.type = "button";
        rb.textContent = "Retry now";
        rb.setAttribute("data-mark-focus",
          markFocusKey("outbox", row.client_id,
            "retry"));
        rb.addEventListener("click", function () {
          scheduleOutbox(0);
        });
        div.appendChild(rb);
      }
      var cb = document.createElement("button");
      cb.type = "button";
      cb.textContent = "Cancel queued";
      cb.setAttribute("data-mark-focus",
        markFocusKey("outbox", row.client_id,
          "cancel"));
      cb.disabled = row.sending;
      if (row.sending) {
        cb.title = "This message is sending now and " +
          "cannot be cancelled";
      }
      (function (cid) {
        cb.addEventListener("click", function () {
          cancelQueued(cid);
        });
      })(row.client_id);
      div.appendChild(cb);
      list.appendChild(div);
    });
    restoreMarkFocus("outbox", bar,
      panel.items.map(function (row) {
        return row.client_id;
      }));
  }
  var chatOutboxToggle = $("chat-outbox-toggle");
  if (chatOutboxToggle) {
    chatOutboxToggle.addEventListener("click", function () {
      chatOutboxOpen = !chatOutboxOpen;
      renderOutboxPanel();
    });
  }
  var chatOutboxClose = $("chat-outbox-close");
  if (chatOutboxClose) {
    chatOutboxClose.addEventListener("click", function () {
      chatOutboxOpen = false;
      renderOutboxPanel();
    });
  }
  var chatOutboxSearch = $("chat-outbox-search");
  if (chatOutboxSearch) {
    chatOutboxSearch.addEventListener("input",
      renderOutboxPanel);
  }
  var chatOutboxRetry = $("chat-outbox-retry");
  if (chatOutboxRetry) {
    chatOutboxRetry.addEventListener("click", function () {
      scheduleOutbox(0);
    });
  }

  var chatUndeliveredOpen = false;
  function dismissUndelivered(index) {
    var drop = undeliveredDismissIndexes(
      chatTranscript, index);
    if (!drop.length) return;
    if (!confirm(pendingCancelConfirmText(
        "undelivered", true))) return;
    var gone = chatTranscript[index];
    if (gone && gone.client_id) {
      undeliveredSyncRecord("resolve",
        gone.client_id);
    }
    chatTranscript = chatTranscript.filter(
      function (e, i) { return drop.indexOf(i) < 0; });
    saveChatState();
    renderChatAll();
    $("chat-meta").textContent =
      "Undelivered message dismissed — it was not sent." +
      (restorePendingWords(gone && gone.text)
        ? " Its words are back in the message box."
        : "");
  }
  function resendUndelivered(index) {
    var entry = chatTranscript[index];
    var row = buildUndeliveredPanel(chatTranscript, "")
      .items.filter(function (r) {
        return r.index === index;
      })[0];
    if (!entry || !row || !row.resendable ||
        entry._resending) return;
    entry._resending = true;
    renderUndeliveredPanel();
    /* Reuse the original client_id: if the first attempt
     * actually landed (interrupted send), the server
     * dedupes this resend instead of delivering twice. */
    var clientId = (typeof entry.client_id === "string" &&
        /^[A-Za-z0-9_-]{1,128}$/.test(entry.client_id))
      ? entry.client_id : mintClientId();
    var replyTarget = entry.quote || null;
    function queueIt(attempts, cause) {
      var oldId = entry.client_id;
      var stored = { text: entry.text };
      stored.device = placeDevice();
      if (replyTarget) stored.reply_to = replyTarget.id;
      var item = { client_id: clientId,
        label: entry.text, attempts: attempts,
        queued_ts: Date.now(), payload: stored };
      if (replyTarget) item.quote = replyTarget;
      var plan = queueSend(item, entry);
      if (plan.ok && oldId) {
        undeliveredSyncRecord("resolve", oldId);
      }
      $("chat-meta").textContent = plan.ok
        ? "Queued — this will send automatically when " +
          "the connection returns (" + outbox.length +
          " queued)."
        : "Still undelivered: " + cause.message +
          " — and " + plan.error + ".";
    }
    function done() {
      delete entry._resending;
      renderUndeliveredPanel();
    }
    if (outbox.length) {
      queueIt(0, new Error(
        "earlier messages are still queued"));
      done();
      return;
    }
    var payload = { text: entry.text,
      session_id: chatSessionId, client_id: clientId,
      device: placeDevice() };
    if (replyTarget) payload.reply_to = replyTarget.id;
    api("/console/message",
      { method: "POST", body: payload }).then(
      function (resp) {
        var oldId = entry.client_id;
        delete entry.undelivered;
        if (oldId) {
          undeliveredSyncRecord("resolve", oldId);
        }
        applySendSuccess(entry, resp, entry.text,
          replyTarget);
        chatWaitingSince = Date.now();
        $("chat-meta").textContent = "Devon is working…";
        scheduleConsolePoll();
        return pollConsole();
      }).catch(function (err) {
        if (isRetryableSendError(err)) {
          queueIt(1, err);
        } else {
          $("chat-meta").textContent =
            "Still undelivered — that did not reach " +
            "Devon: " + err.message;
        }
      }).then(done);
  }
  function renderUndeliveredPanel() {
    renderPendingOverview();
    var total = buildUndeliveredPanel(
      chatTranscript, "",
      undeliveredSyncItems()).total;
    var toggle = $("chat-undelivered-toggle");
    if (toggle) {
      toggle.textContent = total
        ? "Undelivered (" + total + ")" : "Undelivered";
      toggle.setAttribute("aria-expanded",
        chatUndeliveredOpen ? "true" : "false");
    }
    var bar = $("chat-undelivered-bar");
    if (!bar) return;
    bar.hidden = !chatUndeliveredOpen;
    if (!chatUndeliveredOpen) return;
    var search = $("chat-undelivered-search");
    var panel = buildUndeliveredPanel(chatTranscript,
      search ? search.value : "",
      undeliveredSyncItems(), presenceSynced);
    if (undeliveredSyncError) {
      panel = { total: panel.total,
        items: panel.items, query: panel.query };
    }
    $("chat-undelivered-head").textContent =
      undeliveredPanelHeader(panel) +
      (undeliveredSyncError
        ? " " + undeliveredSyncError : "");
    var list = $("chat-undelivered-list");
    stashMarkFocus("undelivered", bar);
    list.textContent = "";
    panel.items.forEach(function (row) {
      var div = document.createElement("div");
      var label = document.createElement("div");
      label.textContent = undeliveredItemLabel(row);
        applyFramedDir(label, row.preview, label.textContent);
      div.appendChild(label);
      var entry = chatTranscript[row.index];
      var rb = document.createElement("button");
      rb.type = "button";
      rb.textContent = entry && entry._resending
        ? "Resending…" : "Resend";
      rb.setAttribute("data-mark-focus",
        markFocusKey("undelivered", row.client_id,
          "resend"));
      rb.disabled = !row.resendable ||
        !!(entry && entry._resending);
      if (!row.resendable) rb.title = row.reason;
      (function (idx, r) {
        rb.addEventListener("click", function () {
          if (r.mine === false) {
            var e2 = chatAdd("user", r.text, true,
              { ts: r.ts || Date.now() / 1000 });
            e2.undelivered = true;
            e2.client_id = r.client_id;
            if (r.quote_id) {
              e2.quote = { id: r.quote_id,
                role: "devon", text: "" };
            }
            saveChatState();
            renderChatAll();
            resendUndelivered(
              chatTranscript.indexOf(e2));
          } else {
            resendUndelivered(idx);
          }
        });
      })(row.index, row);
      div.appendChild(rb);
      var db = document.createElement("button");
      db.type = "button";
      db.textContent = "Dismiss";
      db.setAttribute("data-mark-focus",
        markFocusKey("undelivered", row.client_id,
          "dismiss"));
      db.disabled = !!(entry && entry._resending);
      (function (idx, r) {
        db.addEventListener("click", function () {
          if (r.mine === false) {
            if (!confirm(pendingCancelConfirmText(
                "undelivered", false))) return;
            undeliveredSyncRecord("resolve",
              r.client_id);
            renderUndeliveredPanel();
          } else {
            dismissUndelivered(idx);
          }
        });
      })(row.index, row);
      div.appendChild(db);
      list.appendChild(div);
    });
    restoreMarkFocus("undelivered", bar,
      panel.items.map(function (row) {
        return row.client_id;
      }));
  }
  var chatUndeliveredToggle =
    $("chat-undelivered-toggle");
  if (chatUndeliveredToggle) {
    chatUndeliveredToggle.addEventListener("click",
      function () {
        chatUndeliveredOpen = !chatUndeliveredOpen;
        renderUndeliveredPanel();
      });
  }
  var chatUndeliveredClose = $("chat-undelivered-close");
  if (chatUndeliveredClose) {
    chatUndeliveredClose.addEventListener("click",
      function () {
        chatUndeliveredOpen = false;
        renderUndeliveredPanel();
      });
  }
  var chatUndeliveredSearch =
    $("chat-undelivered-search");
  if (chatUndeliveredSearch) {
    chatUndeliveredSearch.addEventListener("input",
      renderUndeliveredPanel);
  }

  var chatEditedOpen = false;
  function jumpToEditedItem(row) {
    var entry = chatTranscript[row.index];
    if (!entry || !entry._node ||
        editedPanelKind(entry) !== row.kind) {
      toast("That message is no longer in this " +
        "browser's retained window.", "err");
      return;
    }
    chatTranscript.forEach(function (e) {
      if (e._node) e._node.classList.remove(
        "chat-pin-current");
    });
    entry._node.classList.add("chat-pin-current");
    if (entry._node.scrollIntoView) {
      entry._node.scrollIntoView({ block: "center",
        behavior: jumpBehavior() });
    }
  }
  function renderEditedPanel() {
    var total = buildEditedPanel(
      chatTranscript, "", "all",
      presenceSynced).total;
    var toggle = $("chat-edited-toggle");
    if (toggle) {
      toggle.textContent = total
        ? "Edited & deleted (" + total + ")"
        : "Edited & deleted";
      toggle.setAttribute("aria-expanded",
        chatEditedOpen ? "true" : "false");
    }
    var bar = $("chat-edited-bar");
    if (!bar) return;
    bar.hidden = !chatEditedOpen;
    if (!chatEditedOpen) return;
    var search = $("chat-edited-search");
    var filter = $("chat-edited-filter");
    var panel = buildEditedPanel(chatTranscript,
      search ? search.value : "",
      filter ? filter.value : "all",
      presenceSynced);
    $("chat-edited-head").textContent =
      editedPanelHeader(panel);
    var list = $("chat-edited-list");
    list.textContent = "";
    panel.items.forEach(function (row) {
      var div = document.createElement("div");
      var label = document.createElement("div");
      label.textContent = editedItemLabel(row);
        applyFramedDir(label, row.preview, label.textContent);
      div.appendChild(label);
      var jb = document.createElement("button");
      jb.type = "button";
      jb.textContent = "Jump to message";
      (function (r) {
        jb.addEventListener("click", function () {
          jumpToEditedItem(r);
        });
      })(row);
      div.appendChild(jb);
      list.appendChild(div);
    });
  }
  var chatEditedToggle = $("chat-edited-toggle");
  if (chatEditedToggle) {
    chatEditedToggle.addEventListener("click",
      function () {
        chatEditedOpen = !chatEditedOpen;
        renderEditedPanel();
      });
  }
  var chatEditedClose = $("chat-edited-close");
  if (chatEditedClose) {
    chatEditedClose.addEventListener("click",
      function () {
        chatEditedOpen = false;
        renderEditedPanel();
      });
  }
  var chatEditedSearch = $("chat-edited-search");
  if (chatEditedSearch) {
    chatEditedSearch.addEventListener("input",
      renderEditedPanel);
  }
  var chatEditedFilter = $("chat-edited-filter");
  if (chatEditedFilter) {
    chatEditedFilter.addEventListener("change",
      renderEditedPanel);
  }

  var chatQuotedOpen = false;
  function jumpToQuotedIndex(index, check, missing) {
    var entry = chatTranscript[index];
    if (!entry || !entry._node || !check(entry)) {
      toast(missing, "err");
      return;
    }
    chatTranscript.forEach(function (e) {
      if (e._node) e._node.classList.remove(
        "chat-pin-current");
    });
    entry._node.classList.add("chat-pin-current");
    if (entry._node.scrollIntoView) {
      entry._node.scrollIntoView({ block: "center",
        behavior: jumpBehavior() });
    }
  }
  function jumpToQuotedReply(row) {
    jumpToQuotedIndex(row.index, function (entry) {
      var q = cleanQuote(entry.quote);
      return !!q && q.id === row.quoteId;
    }, "That reply is no longer in this browser's " +
      "retained window.");
  }
  function jumpToQuotedParent(row) {
    jumpToQuotedIndex(row.parentIndex,
      function (entry) {
        return entry.id === row.quoteId;
      }, "The quoted message is not in this " +
        "browser's retained window.");
  }
  function renderQuotedPanel() {
    var total = buildQuotedPanel(
      chatTranscript, "", "all", presenceSynced).total;
    var toggle = $("chat-quoted-toggle");
    if (toggle) {
      toggle.textContent = total
        ? "Quoted (" + total + ")" : "Quoted";
      toggle.setAttribute("aria-expanded",
        chatQuotedOpen ? "true" : "false");
    }
    var bar = $("chat-quoted-bar");
    if (!bar) return;
    bar.hidden = !chatQuotedOpen;
    if (!chatQuotedOpen) return;
    var search = $("chat-quoted-search");
    var filter = $("chat-quoted-filter");
    var panel = buildQuotedPanel(chatTranscript,
      search ? search.value : "",
      filter ? filter.value : "all", presenceSynced);
    $("chat-quoted-head").textContent =
      quotedPanelHeader(panel);
    var list = $("chat-quoted-list");
    list.textContent = "";
    panel.items.forEach(function (row) {
      var div = document.createElement("div");
      var label = document.createElement("div");
      label.textContent = quotedItemLabel(row);
        applyFramedDir(label, row.preview, label.textContent);
      div.appendChild(label);
      var rb = document.createElement("button");
      rb.type = "button";
      rb.textContent = "Jump to reply";
      (function (r) {
        rb.addEventListener("click", function () {
          jumpToQuotedReply(r);
        });
      })(row);
      div.appendChild(rb);
      if (row.parentState === "in-window" &&
          row.parentIndex >= 0) {
        var pb = document.createElement("button");
        pb.type = "button";
        pb.textContent = "Jump to quoted";
        (function (r) {
          pb.addEventListener("click", function () {
            jumpToQuotedParent(r);
          });
        })(row);
        div.appendChild(pb);
      }
      list.appendChild(div);
    });
  }
  var chatQuotedToggle = $("chat-quoted-toggle");
  if (chatQuotedToggle) {
    chatQuotedToggle.addEventListener("click",
      function () {
        chatQuotedOpen = !chatQuotedOpen;
        renderQuotedPanel();
      });
  }
  var chatQuotedClose = $("chat-quoted-close");
  if (chatQuotedClose) {
    chatQuotedClose.addEventListener("click",
      function () {
        chatQuotedOpen = false;
        renderQuotedPanel();
      });
  }
  var chatQuotedSearch = $("chat-quoted-search");
  if (chatQuotedSearch) {
    chatQuotedSearch.addEventListener("input",
      renderQuotedPanel);
  }
  var chatQuotedFilter = $("chat-quoted-filter");
  if (chatQuotedFilter) {
    chatQuotedFilter.addEventListener("change",
      renderQuotedPanel);
  }

  var chatVoiceOpen = false;
  var chatVoiceUrls = Object.create(null);
  var chatVoiceSignature = "";
  var chatVoiceRows = [];
  function jumpToVoiceRow(row) {
    var entry = chatTranscript[row.index];
    var ok = false;
    if (entry && entry._node) {
      var list = Array.isArray(entry.attachments)
        ? entry.attachments
        : (entry.media ? [entry.media] : []);
      list.forEach(function (m) {
        var d = exportAttachment(m);
        if (d && d.id === row.mediaId &&
            d.kind === "audio") ok = true;
      });
    }
    if (!ok) {
      toast("That voice note is no longer in this " +
        "browser's retained window.", "err");
      return;
    }
    chatTranscript.forEach(function (e) {
      if (e._node) e._node.classList.remove(
        "chat-pin-current");
    });
    entry._node.classList.add("chat-pin-current");
    if (entry._node.scrollIntoView) {
      entry._node.scrollIntoView({ block: "center",
        behavior: jumpBehavior() });
    }
  }
  function renderVoicePanel() {
    var total = buildVoicePanel(
      chatTranscript, chatSyncFloor, "", "all").total;
    var toggle = $("chat-voice-toggle");
    if (toggle) {
      toggle.textContent = total
        ? "Voice (" + total + ")" : "Voice";
      toggle.setAttribute("aria-expanded",
        chatVoiceOpen ? "true" : "false");
    }
    var bar = $("chat-voice-bar");
    if (!bar) return;
    bar.hidden = !chatVoiceOpen;
    if (!chatVoiceOpen) { chatVoiceSignature = ""; return; }
    var search = $("chat-voice-search");
    var filter = $("chat-voice-filter");
    var panel = buildVoicePanel(chatTranscript,
      chatSyncFloor, search ? search.value : "",
      filter ? filter.value : "all", presenceSynced);
    /* Rebuilding the list would kill a playing player, so
     * an unchanged panel (same rows, search and filter)
     * is left exactly as it is. */
    var signature = panel.query + "|" + panel.filter +
      "|" + panel.items.map(function (r) {
        return r.mediaId + ":" +
          (r.deviceName || "");
      }).join(",");
    if (signature === chatVoiceSignature) {
      $("chat-voice-head").textContent =
        voicePanelHeader(panel);
      var refresh = panelRowRefreshPlan(
        chatVoiceRows, panel.items);
      if (refresh) {
        var labels = $("chat-voice-list")
          .querySelectorAll("[data-voice-label]");
        refresh.forEach(function (u) {
          var row = chatVoiceRows[u.at];
          row.index = u.index; row.caption = u.caption;
          row.preview = u.preview; row.name = u.name;
          row.sender = u.sender;
          row.deviceName = u.deviceName;
          row.ts = u.ts; row.voice = u.voice;
          row.mime = u.mime;
          if (labels[u.at]) {
            labels[u.at].textContent =
              voiceItemLabel(row);
            applyFramedDir(labels[u.at], row.caption || row.preview, labels[u.at].textContent);
          }
        });
      }
      return;
    }
    chatVoiceSignature = signature;
    chatVoiceRows = panel.items;
    $("chat-voice-head").textContent =
      voicePanelHeader(panel);
    var list = $("chat-voice-list");
    list.textContent = "";
    panel.items.forEach(function (row) {
      var div = document.createElement("div");
      var label = document.createElement("div");
      label.setAttribute("data-voice-label", "1");
      label.textContent = voiceItemLabel(row);
      applyFramedDir(label, row.caption || row.preview, label.textContent);
      div.appendChild(label);
      var state = document.createElement("span");
      state.textContent = voicePlayStateLabel("idle");
      var player = document.createElement("audio");
      player.controls = true;
      player.preload = "none";
      var play = document.createElement("button");
      play.type = "button";
      play.textContent = "Play";
      (function (r, p, st, btn) {
        ["play", "pause", "ended", "error"]
          .forEach(function (ev) {
            p.addEventListener(ev, function () {
              st.textContent = voicePlayStateLabel(
                ev === "play" ? "playing"
                : ev === "pause"
                  ? (p.ended ? "ended" : "paused")
                : ev === "ended" ? "ended"
                : "unavailable");
            });
          });
        btn.addEventListener("click", function () {
          if (p.src) { p.play(); return; }
          st.textContent = voicePlayStateLabel("loading");
          if (chatVoiceUrls[r.mediaId]) {
            p.src = chatVoiceUrls[r.mediaId];
            p.play();
            return;
          }
          apiBlob("/console/media?id=" +
            encodeURIComponent(r.mediaId))
            .then(function (blob) {
              var url = URL.createObjectURL(blob);
              if (!panelCacheLive(r.mediaId, chatTranscript, chatSyncFloor)) {
                URL.revokeObjectURL(url);
                throw new Error(
                  "that media is no longer in this browser's " +
                  "retained window");
              }
              chatVoiceUrls[r.mediaId] = url;
              p.src = url;
              p.play();
            })
            .catch(function (err) {
              st.textContent =
                voicePlayStateLabel("unavailable") +
                ": " + err.message;
            });
        });
      })(row, player, state, play);
      div.appendChild(play);
      div.appendChild(player);
      var speedBtn = wireAudioPlayer(player);
      if (speedBtn) div.appendChild(speedBtn);
      div.appendChild(state);
      var jump = document.createElement("button");
      jump.type = "button";
      jump.textContent = "Jump to message";
      (function (r) {
        jump.addEventListener("click", function () {
          jumpToVoiceRow(r);
        });
      })(row);
      div.appendChild(jump);
      list.appendChild(div);
    });
  }
  var chatVoiceToggle = $("chat-voice-toggle");
  if (chatVoiceToggle) {
    chatVoiceToggle.addEventListener("click",
      function () {
        chatVoiceOpen = !chatVoiceOpen;
        renderVoicePanel();
      });
  }
  var chatVoiceClose = $("chat-voice-close");
  if (chatVoiceClose) {
    chatVoiceClose.addEventListener("click",
      function () {
        chatVoiceOpen = false;
        renderVoicePanel();
      });
  }
  var chatVoiceSearch = $("chat-voice-search");
  if (chatVoiceSearch) {
    chatVoiceSearch.addEventListener("input",
      renderVoicePanel);
  }
  var chatVoiceFilter = $("chat-voice-filter");
  if (chatVoiceFilter) {
    chatVoiceFilter.addEventListener("change",
      renderVoicePanel);
  }

  var chatDocumentsOpen = false;
  var chatDocumentsUrls = Object.create(null);
  function jumpToDocumentRow(row) {
    var entry = chatTranscript[row.index];
    var ok = false;
    if (entry && entry._node) {
      var list = Array.isArray(entry.attachments)
        ? entry.attachments
        : (entry.media ? [entry.media] : []);
      list.forEach(function (m) {
        var d = exportAttachment(m);
        if (d && d.id === row.mediaId &&
            d.kind === "document") ok = true;
      });
    }
    if (!ok) {
      toast("That document is no longer in this " +
        "browser's retained window.", "err");
      return;
    }
    chatTranscript.forEach(function (e) {
      if (e._node) e._node.classList.remove(
        "chat-pin-current");
    });
    entry._node.classList.add("chat-pin-current");
    if (entry._node.scrollIntoView) {
      entry._node.scrollIntoView({ block: "center",
        behavior: jumpBehavior() });
    }
  }
  function renderDocumentsPanel() {
    var total = buildDocumentsPanel(
      chatTranscript, chatSyncFloor, "", "all").total;
    var toggle = $("chat-documents-toggle");
    if (toggle) {
      toggle.textContent = total
        ? "Documents (" + total + ")" : "Documents";
      toggle.setAttribute("aria-expanded",
        chatDocumentsOpen ? "true" : "false");
    }
    var bar = $("chat-documents-bar");
    if (!bar) return;
    bar.hidden = !chatDocumentsOpen;
    if (!chatDocumentsOpen) return;
    var search = $("chat-documents-search");
    var filter = $("chat-documents-filter");
    var panel = buildDocumentsPanel(chatTranscript,
      chatSyncFloor, search ? search.value : "",
      filter ? filter.value : "all", presenceSynced);
    $("chat-documents-head").textContent =
      documentsPanelHeader(panel);
    var list = $("chat-documents-list");
    list.textContent = "";
    panel.items.forEach(function (row) {
      var div = document.createElement("div");
      var label = document.createElement("div");
      label.textContent = documentItemLabel(row);
      applyFramedDir(label, row.caption || row.preview, label.textContent);
      div.appendChild(label);
      var state = document.createElement("span");
      state.textContent =
        documentDownloadStateLabel("idle");
      var download = document.createElement("button");
      download.type = "button";
      download.textContent = "Download";
      (function (r, st, btn) {
        btn.addEventListener("click", function () {
          function save(url) {
            var a = document.createElement("a");
            a.href = url;
            a.download = documentDownloadName(r);
            document.body.appendChild(a);
            a.click();
            a.remove();
            st.textContent =
              documentDownloadStateLabel("ready");
          }
          if (chatDocumentsUrls[r.mediaId]) {
            save(chatDocumentsUrls[r.mediaId]);
            return;
          }
          st.textContent =
            documentDownloadStateLabel("loading");
          apiBlob("/console/media?id=" +
            encodeURIComponent(r.mediaId))
            .then(function (blob) {
              var url = URL.createObjectURL(blob);
              if (!panelCacheLive(r.mediaId, chatTranscript, chatSyncFloor)) {
                URL.revokeObjectURL(url);
                throw new Error(
                  "that media is no longer in this browser's " +
                  "retained window");
              }
              chatDocumentsUrls[r.mediaId] = url;
              save(url);
            })
            .catch(function (err) {
              st.textContent =
                documentDownloadStateLabel("unavailable") +
                ": " + err.message;
            });
        });
      })(row, state, download);
      div.appendChild(download);
      div.appendChild(state);
      var jump = document.createElement("button");
      jump.type = "button";
      jump.textContent = "Jump to message";
      (function (r) {
        jump.addEventListener("click", function () {
          jumpToDocumentRow(r);
        });
      })(row);
      div.appendChild(jump);
      list.appendChild(div);
    });
  }
  var chatDocumentsToggle = $("chat-documents-toggle");
  if (chatDocumentsToggle) {
    chatDocumentsToggle.addEventListener("click",
      function () {
        chatDocumentsOpen = !chatDocumentsOpen;
        renderDocumentsPanel();
      });
  }
  var chatDocumentsClose = $("chat-documents-close");
  if (chatDocumentsClose) {
    chatDocumentsClose.addEventListener("click",
      function () {
        chatDocumentsOpen = false;
        renderDocumentsPanel();
      });
  }
  var chatDocumentsSearch = $("chat-documents-search");
  if (chatDocumentsSearch) {
    chatDocumentsSearch.addEventListener("input",
      renderDocumentsPanel);
  }
  var chatDocumentsFilter = $("chat-documents-filter");
  if (chatDocumentsFilter) {
    chatDocumentsFilter.addEventListener("change",
      renderDocumentsPanel);
  }

  var chatImagesOpen = false;
  var chatImagesUrls = Object.create(null);
  function jumpToImageRow(row) {
    var entry = chatTranscript[row.index];
    var ok = false;
    if (entry && entry._node) {
      var list = Array.isArray(entry.attachments)
        ? entry.attachments
        : (entry.media ? [entry.media] : []);
      list.forEach(function (m) {
        var d = exportAttachment(m);
        if (d && d.id === row.mediaId &&
            d.kind === "image") ok = true;
      });
    }
    if (!ok) {
      toast("That image is no longer in this " +
        "browser's retained window.", "err");
      return;
    }
    chatTranscript.forEach(function (e) {
      if (e._node) e._node.classList.remove(
        "chat-pin-current");
    });
    entry._node.classList.add("chat-pin-current");
    if (entry._node.scrollIntoView) {
      entry._node.scrollIntoView({ block: "center",
        behavior: jumpBehavior() });
    }
  }
  function renderImagesPanel() {
    var total = buildImagesPanel(
      chatTranscript, chatSyncFloor, "", "all").total;
    var toggle = $("chat-images-toggle");
    if (toggle) {
      toggle.textContent = total
        ? "Images (" + total + ")" : "Images";
      toggle.setAttribute("aria-expanded",
        chatImagesOpen ? "true" : "false");
    }
    var bar = $("chat-images-bar");
    if (!bar) return;
    bar.hidden = !chatImagesOpen;
    if (!chatImagesOpen) return;
    var search = $("chat-images-search");
    var filter = $("chat-images-filter");
    var panel = buildImagesPanel(chatTranscript,
      chatSyncFloor, search ? search.value : "",
      filter ? filter.value : "all", presenceSynced);
    $("chat-images-head").textContent =
      imagesPanelHeader(panel);
    var list = $("chat-images-list");
    list.textContent = "";
    panel.items.forEach(function (row) {
      var div = document.createElement("div");
      var label = document.createElement("div");
      label.textContent = imageItemLabel(row);
      applyFramedDir(label, row.caption || row.preview, label.textContent);
      div.appendChild(label);
      var state = document.createElement("span");
      state.textContent =
        imageDownloadStateLabel("idle");
      var download = document.createElement("button");
      download.type = "button";
      download.textContent = "Download";
      (function (r, st, btn) {
        btn.addEventListener("click", function () {
          function save(url) {
            var a = document.createElement("a");
            a.href = url;
            a.download = imageDownloadName(r);
            document.body.appendChild(a);
            a.click();
            a.remove();
            st.textContent =
              imageDownloadStateLabel("ready");
          }
          if (chatImagesUrls[r.mediaId]) {
            save(chatImagesUrls[r.mediaId]);
            return;
          }
          st.textContent =
            imageDownloadStateLabel("loading");
          apiBlob("/console/media?id=" +
            encodeURIComponent(r.mediaId))
            .then(function (blob) {
              var url = URL.createObjectURL(blob);
              if (!panelCacheLive(r.mediaId, chatTranscript, chatSyncFloor)) {
                URL.revokeObjectURL(url);
                throw new Error(
                  "that media is no longer in this browser's " +
                  "retained window");
              }
              chatImagesUrls[r.mediaId] = url;
              save(url);
            })
            .catch(function (err) {
              st.textContent =
                imageDownloadStateLabel("unavailable") +
                ": " + err.message;
            });
        });
      })(row, state, download);
      div.appendChild(download);
      div.appendChild(state);
      var view = document.createElement("img");
      view.alt = row.caption || row.name || "image";
      view.hidden = true;
      view.style.maxWidth = "100%";
      var open = document.createElement("button");
      open.type = "button";
      open.textContent = "Open";
      (function (r, st, vw, btn) {
        btn.addEventListener("click", function () {
          if (!vw.hidden) {
            vw.hidden = true;
            btn.textContent = "Open";
            return;
          }
          function show(url) {
            vw.src = url;
            vw.hidden = false;
            btn.textContent = "Hide";
            st.textContent = "Image open";
          }
          if (chatImagesUrls[r.mediaId]) {
            show(chatImagesUrls[r.mediaId]);
            return;
          }
          st.textContent =
            imageDownloadStateLabel("loading");
          apiBlob("/console/media?id=" +
            encodeURIComponent(r.mediaId))
            .then(function (blob) {
              var url = URL.createObjectURL(blob);
              if (!panelCacheLive(r.mediaId, chatTranscript, chatSyncFloor)) {
                URL.revokeObjectURL(url);
                throw new Error(
                  "that media is no longer in this browser's " +
                  "retained window");
              }
              chatImagesUrls[r.mediaId] = url;
              show(url);
            })
            .catch(function (err) {
              st.textContent =
                imageDownloadStateLabel("unavailable") +
                ": " + err.message;
            });
        });
      })(row, state, view, open);
      div.appendChild(open);
      div.appendChild(view);
      var jump = document.createElement("button");
      jump.type = "button";
      jump.textContent = "Jump to message";
      (function (r) {
        jump.addEventListener("click", function () {
          jumpToImageRow(r);
        });
      })(row);
      div.appendChild(jump);
      list.appendChild(div);
    });
  }
  var chatImagesToggle = $("chat-images-toggle");
  if (chatImagesToggle) {
    chatImagesToggle.addEventListener("click",
      function () {
        chatImagesOpen = !chatImagesOpen;
        renderImagesPanel();
      });
  }
  var chatImagesClose = $("chat-images-close");
  if (chatImagesClose) {
    chatImagesClose.addEventListener("click",
      function () {
        chatImagesOpen = false;
        renderImagesPanel();
      });
  }
  var chatImagesSearch = $("chat-images-search");
  if (chatImagesSearch) {
    chatImagesSearch.addEventListener("input",
      renderImagesPanel);
  }
  var chatImagesFilter = $("chat-images-filter");
  if (chatImagesFilter) {
    chatImagesFilter.addEventListener("change",
      renderImagesPanel);
  }

  var chatVideoOpen = false;
  var chatVideoUrls = Object.create(null);
  var chatVideoSignature = "";
  var chatVideoRows = [];
  function jumpToVideoRow(row) {
    var entry = chatTranscript[row.index];
    var ok = false;
    if (entry && entry._node) {
      var list = Array.isArray(entry.attachments)
        ? entry.attachments
        : (entry.media ? [entry.media] : []);
      list.forEach(function (m) {
        var d = exportAttachment(m);
        if (d && d.id === row.mediaId &&
            d.kind === "video") ok = true;
      });
    }
    if (!ok) {
      toast("That video is no longer in this " +
        "browser's retained window.", "err");
      return;
    }
    chatTranscript.forEach(function (e) {
      if (e._node) e._node.classList.remove(
        "chat-pin-current");
    });
    entry._node.classList.add("chat-pin-current");
    if (entry._node.scrollIntoView) {
      entry._node.scrollIntoView({ block: "center",
        behavior: jumpBehavior() });
    }
  }
  function renderVideoPanel() {
    var total = buildVideoPanel(
      chatTranscript, chatSyncFloor, "", "all").total;
    var toggle = $("chat-video-toggle");
    if (toggle) {
      toggle.textContent = total
        ? "Video (" + total + ")" : "Video";
      toggle.setAttribute("aria-expanded",
        chatVideoOpen ? "true" : "false");
    }
    var bar = $("chat-video-bar");
    if (!bar) return;
    bar.hidden = !chatVideoOpen;
    if (!chatVideoOpen) { chatVideoSignature = ""; return; }
    var search = $("chat-video-search");
    var filter = $("chat-video-filter");
    var panel = buildVideoPanel(chatTranscript,
      chatSyncFloor, search ? search.value : "",
      filter ? filter.value : "all", presenceSynced);
    /* Rebuilding the list would kill a playing player, so
     * an unchanged panel (same rows, search and filter)
     * is left exactly as it is. */
    var signature = panel.query + "|" + panel.filter +
      "|" + panel.items.map(function (r) {
        return r.mediaId + ":" +
          (r.deviceName || "");
      }).join(",");
    if (signature === chatVideoSignature) {
      $("chat-video-head").textContent =
        videoPanelHeader(panel);
      var refresh = panelRowRefreshPlan(
        chatVideoRows, panel.items);
      if (refresh) {
        var labels = $("chat-video-list")
          .querySelectorAll("[data-video-label]");
        refresh.forEach(function (u) {
          var row = chatVideoRows[u.at];
          row.index = u.index; row.caption = u.caption;
          row.preview = u.preview; row.name = u.name;
          row.sender = u.sender;
          row.deviceName = u.deviceName;
          row.ts = u.ts; row.voice = u.voice;
          row.mime = u.mime;
          if (labels[u.at]) {
            labels[u.at].textContent =
              videoItemLabel(row);
            applyFramedDir(labels[u.at], row.caption || row.preview, labels[u.at].textContent);
          }
        });
      }
      return;
    }
    chatVideoSignature = signature;
    chatVideoRows = panel.items;
    $("chat-video-head").textContent =
      videoPanelHeader(panel);
    var list = $("chat-video-list");
    list.textContent = "";
    panel.items.forEach(function (row) {
      var div = document.createElement("div");
      var label = document.createElement("div");
      label.setAttribute("data-video-label", "1");
      label.textContent = videoItemLabel(row);
      applyFramedDir(label, row.caption || row.preview, label.textContent);
      div.appendChild(label);
      var state = document.createElement("span");
      state.textContent = videoPlayStateLabel("idle");
      var player = document.createElement("video");
      player.controls = true;
      player.preload = "none";
      markInlineVideo(player);
      player.style.maxWidth = "100%";
      var play = document.createElement("button");
      play.type = "button";
      play.textContent = "Play";
      (function (r, p, st, btn) {
        ["play", "pause", "ended", "error"]
          .forEach(function (ev) {
            p.addEventListener(ev, function () {
              st.textContent = videoPlayStateLabel(
                ev === "play" ? "playing"
                : ev === "pause"
                  ? (p.ended ? "ended" : "paused")
                : ev === "ended" ? "ended"
                : "unavailable");
            });
          });
        btn.addEventListener("click", function () {
          if (p.src) { p.play(); return; }
          st.textContent = videoPlayStateLabel("loading");
          if (chatVideoUrls[r.mediaId]) {
            p.src = chatVideoUrls[r.mediaId];
            p.play();
            return;
          }
          apiBlob("/console/media?id=" +
            encodeURIComponent(r.mediaId))
            .then(function (blob) {
              var url = URL.createObjectURL(blob);
              if (!panelCacheLive(r.mediaId, chatTranscript, chatSyncFloor)) {
                URL.revokeObjectURL(url);
                throw new Error(
                  "that media is no longer in this browser's " +
                  "retained window");
              }
              chatVideoUrls[r.mediaId] = url;
              p.src = url;
              p.play();
            })
            .catch(function (err) {
              st.textContent =
                videoPlayStateLabel("unavailable") +
                ": " + err.message;
            });
        });
      })(row, player, state, play);
      div.appendChild(play);
      div.appendChild(player);
      var pipBtn = makePipButton(player);
      if (pipBtn) div.appendChild(pipBtn);
      div.appendChild(state);
      var dlState = document.createElement("span");
      dlState.textContent =
        videoDownloadStateLabel("idle");
      var download = document.createElement("button");
      download.type = "button";
      download.textContent = "Download";
      (function (r, st, btn) {
        btn.addEventListener("click", function () {
          function save(url) {
            var a = document.createElement("a");
            a.href = url;
            a.download = videoDownloadName(r);
            document.body.appendChild(a);
            a.click();
            a.remove();
            st.textContent =
              videoDownloadStateLabel("ready");
          }
          if (chatVideoUrls[r.mediaId]) {
            save(chatVideoUrls[r.mediaId]);
            return;
          }
          st.textContent =
            videoDownloadStateLabel("loading");
          apiBlob("/console/media?id=" +
            encodeURIComponent(r.mediaId))
            .then(function (blob) {
              var url = URL.createObjectURL(blob);
              if (!panelCacheLive(r.mediaId, chatTranscript, chatSyncFloor)) {
                URL.revokeObjectURL(url);
                throw new Error(
                  "that media is no longer in this browser's " +
                  "retained window");
              }
              chatVideoUrls[r.mediaId] = url;
              save(url);
            })
            .catch(function (err) {
              st.textContent =
                videoDownloadStateLabel("unavailable") +
                ": " + err.message;
            });
        });
      })(row, dlState, download);
      div.appendChild(download);
      div.appendChild(dlState);
      var jump = document.createElement("button");
      jump.type = "button";
      jump.textContent = "Jump to message";
      (function (r) {
        jump.addEventListener("click", function () {
          jumpToVideoRow(r);
        });
      })(row);
      div.appendChild(jump);
      list.appendChild(div);
    });
  }
  var chatVideoToggle = $("chat-video-toggle");
  if (chatVideoToggle) {
    chatVideoToggle.addEventListener("click",
      function () {
        chatVideoOpen = !chatVideoOpen;
        renderVideoPanel();
      });
  }
  var chatVideoClose = $("chat-video-close");
  if (chatVideoClose) {
    chatVideoClose.addEventListener("click",
      function () {
        chatVideoOpen = false;
        renderVideoPanel();
      });
  }
  var chatVideoSearch = $("chat-video-search");
  if (chatVideoSearch) {
    chatVideoSearch.addEventListener("input",
      renderVideoPanel);
  }
  var chatVideoFilter = $("chat-video-filter");
  if (chatVideoFilter) {
    chatVideoFilter.addEventListener("change",
      renderVideoPanel);
  }

  var chatAttachmentsOpen = false;
  function jumpToAttachmentRow(row) {
    var entry = chatTranscript[row.index];
    var ok = false;
    if (entry && entry._node &&
        entry.queued !== true &&
        entry.undelivered !== true &&
        entry.deleted !== true) {
      var list = Array.isArray(entry.attachments)
        ? entry.attachments
        : (entry.media ? [entry.media] : []);
      list.forEach(function (m) {
        var d = exportAttachment(m);
        if (d && d.id === row.mediaId &&
            d.kind === row.kind) ok = true;
      });
    }
    if (!ok) {
      toast("That attachment is no longer in this " +
        "browser's retained window.", "err");
      return;
    }
    chatTranscript.forEach(function (e) {
      if (e._node) e._node.classList.remove(
        "chat-pin-current");
    });
    entry._node.classList.add("chat-pin-current");
    if (entry._node.scrollIntoView) {
      entry._node.scrollIntoView({ block: "center",
        behavior: jumpBehavior() });
    }
  }
  function renderAttachmentsOverview() {
    var total = buildAttachmentsOverview(
      chatTranscript, chatSyncFloor, "", "all",
      "all", presenceSynced).total;
    var toggle = $("chat-attachments-toggle");
    if (toggle) {
      toggle.textContent = total
        ? "Attachments (" + total + ")"
        : "Attachments";
      toggle.setAttribute("aria-expanded",
        chatAttachmentsOpen ? "true" : "false");
    }
    var bar = $("chat-attachments-bar");
    if (!bar) return;
    bar.hidden = !chatAttachmentsOpen;
    if (!chatAttachmentsOpen) return;
    var search = $("chat-attachments-search");
    var kind = $("chat-attachments-kind");
    var sender = $("chat-attachments-sender");
    var ov = buildAttachmentsOverview(chatTranscript,
      chatSyncFloor, search ? search.value : "",
      kind ? kind.value : "all",
      sender ? sender.value : "all",
      presenceSynced);
    var head = $("chat-attachments-head");
    head.textContent = "";
    attachmentsOverviewLines(ov).forEach(
      function (line) {
        var div = document.createElement("div");
        div.textContent = line;
        head.appendChild(div);
      });
    var latest = $("chat-attachments-latest");
    latest.textContent = "";
    ["image", "audio", "video", "document"]
      .forEach(function (k) {
        var row = ov.latest[k];
        if (!row) return;
        var btn = document.createElement("button");
        btn.type = "button";
        btn.textContent = "Jump to latest " + k +
          ": " + (row.caption || row.name) +
          (row.deviceName
            ? " (sent on " + row.deviceName + ")"
            : "");
        (function (r) {
          btn.addEventListener("click", function () {
            jumpToAttachmentRow(r);
          });
        })(row);
        latest.appendChild(btn);
      });
    var list = $("chat-attachments-list");
    list.textContent = "";
    ov.items.forEach(function (row) {
      var div = document.createElement("div");
      var label = document.createElement("div");
      label.textContent =
        attachmentOverviewLabel(row);
      div.appendChild(label);
      var jump = document.createElement("button");
      jump.type = "button";
      jump.textContent = "Jump to message";
      (function (r) {
        jump.addEventListener("click", function () {
          jumpToAttachmentRow(r);
        });
      })(row);
      div.appendChild(jump);
      list.appendChild(div);
    });
  }
  var chatAttachmentsToggle =
    $("chat-attachments-toggle");
  if (chatAttachmentsToggle) {
    chatAttachmentsToggle.addEventListener("click",
      function () {
        chatAttachmentsOpen = !chatAttachmentsOpen;
        renderAttachmentsOverview();
      });
  }
  var chatAttachmentsClose =
    $("chat-attachments-close");
  if (chatAttachmentsClose) {
    chatAttachmentsClose.addEventListener("click",
      function () {
        chatAttachmentsOpen = false;
        renderAttachmentsOverview();
      });
  }
  var chatAttachmentsSearch =
    $("chat-attachments-search");
  if (chatAttachmentsSearch) {
    chatAttachmentsSearch.addEventListener("input",
      renderAttachmentsOverview);
  }
  var chatAttachmentsKind = $("chat-attachments-kind");
  if (chatAttachmentsKind) {
    chatAttachmentsKind.addEventListener("change",
      renderAttachmentsOverview);
  }
  var chatAttachmentsSender =
    $("chat-attachments-sender");
  if (chatAttachmentsSender) {
    chatAttachmentsSender.addEventListener("change",
      renderAttachmentsOverview);
  }

  var chatActivityOpen = false;
  function jumpToActivityRow(row) {
    var entry = chatTranscript[row.index];
    var role = entry && entry.role === "user" ? "you"
      : entry && entry.role;
    var ok = !!(entry && entry._node &&
      entry.queued !== true &&
      entry.undelivered !== true &&
      entry.deleted !== true && role === row.role &&
      (!row.id || entry.id === row.id));
    if (!ok) {
      toast("That message is no longer in this " +
        "browser's retained window.", "err");
      return;
    }
    chatTranscript.forEach(function (e) {
      if (e._node) e._node.classList.remove(
        "chat-pin-current");
    });
    entry._node.classList.add("chat-pin-current");
    if (entry._node.scrollIntoView) {
      entry._node.scrollIntoView({ block: "center",
        behavior: jumpBehavior() });
    }
  }
  function renderActivityOverview() {
    var today = buildActivityOverview(chatTranscript,
      chatSyncFloor, chatTimezone, Date.now() / 1000,
      "", "all", "all", presenceSynced)
      .buckets.today.total;
    var toggle = $("chat-activity-toggle");
    if (toggle) {
      toggle.textContent = today
        ? "Activity (" + today + " today)"
        : "Activity";
      toggle.setAttribute("aria-expanded",
        chatActivityOpen ? "true" : "false");
    }
    var bar = $("chat-activity-bar");
    if (!bar) return;
    bar.hidden = !chatActivityOpen;
    if (!chatActivityOpen) return;
    var search = $("chat-activity-search");
    var day = $("chat-activity-day");
    var sender = $("chat-activity-sender");
    var ov = buildActivityOverview(chatTranscript,
      chatSyncFloor, chatTimezone, Date.now() / 1000,
      search ? search.value : "",
      day ? day.value : "all",
      sender ? sender.value : "all", presenceSynced);
    var head = $("chat-activity-head");
    head.textContent = "";
    activityOverviewLines(ov).forEach(function (line) {
      var div = document.createElement("div");
      div.textContent = line;
      head.appendChild(div);
    });
    var latest = $("chat-activity-latest");
    latest.textContent = "";
    [["today", "Jump to latest today"],
     ["yesterday", "Jump to latest yesterday"],
     ["you", "Jump to your latest"],
     ["devon", "Jump to Devon's latest"],
     ["overall", "Jump to latest overall"]]
      .forEach(function (pair) {
        var row = ov.latest[pair[0]];
        if (!row) return;
        var btn = document.createElement("button");
        btn.type = "button";
        btn.textContent = pair[1] + ": " +
          (row.preview || row.kinds.join(", ") ||
           row.sender) +
          (row.deviceName
            ? " (sent on " + row.deviceName + ")"
            : "");
        (function (r) {
          btn.addEventListener("click", function () {
            jumpToActivityRow(r);
          });
        })(row);
        latest.appendChild(btn);
      });
    var list = $("chat-activity-list");
    list.textContent = "";
    ov.items.forEach(function (row) {
      var div = document.createElement("div");
      var label = document.createElement("div");
      label.textContent = activityRowLabel(row);
        applyFramedDir(label, row.preview, label.textContent);
      div.appendChild(label);
      var jump = document.createElement("button");
      jump.type = "button";
      jump.textContent = "Jump to message";
      (function (r) {
        jump.addEventListener("click", function () {
          jumpToActivityRow(r);
        });
      })(row);
      div.appendChild(jump);
      list.appendChild(div);
    });
  }
  var chatActivityToggle = $("chat-activity-toggle");
  if (chatActivityToggle) {
    chatActivityToggle.addEventListener("click",
      function () {
        chatActivityOpen = !chatActivityOpen;
        renderActivityOverview();
      });
  }
  var chatActivityClose = $("chat-activity-close");
  if (chatActivityClose) {
    chatActivityClose.addEventListener("click",
      function () {
        chatActivityOpen = false;
        renderActivityOverview();
      });
  }
  var chatActivitySearch = $("chat-activity-search");
  if (chatActivitySearch) {
    chatActivitySearch.addEventListener("input",
      renderActivityOverview);
  }
  var chatActivityDay = $("chat-activity-day");
  if (chatActivityDay) {
    chatActivityDay.addEventListener("change",
      renderActivityOverview);
  }
  var chatActivitySender = $("chat-activity-sender");
  if (chatActivitySender) {
    chatActivitySender.addEventListener("change",
      renderActivityOverview);
  }

  var chatPendingOpen = false;
  function pendingJumpToEntry(entry) {
    if (!entry || !entry._node) {
      toast("That message is no longer in this " +
        "browser's retained window.", "err");
      return;
    }
    chatTranscript.forEach(function (e) {
      if (e._node) e._node.classList.remove(
        "chat-pin-current");
    });
    entry._node.classList.add("chat-pin-current");
    if (entry._node.scrollIntoView) {
      entry._node.scrollIntoView({ block: "center",
        behavior: jumpBehavior() });
    }
  }
  function pendingRowAction(row) {
    if (row.kind === "undelivered") {
      var entry = chatTranscript[row.index];
      if (entry && isUndeliveredOwn(entry)) {
        pendingJumpToEntry(entry);
      } else {
        toast("That undelivered message is no " +
          "longer in this browser.", "err");
      }
      return;
    }
    if (row.kind === "reminder" && row.retained) {
      var found = null;
      chatTranscript.forEach(function (e) {
        if (!found && e && e.id === row.entryId &&
            e.queued !== true &&
            e.undelivered !== true &&
            e.deleted !== true) found = e;
      });
      pendingJumpToEntry(found);
      return;
    }
    if (row.kind === "reminder") {
      chatRemindersOpen = true;
      renderReminders();
      var bar = $("chat-remind-bar");
      if (bar && bar.scrollIntoView) {
        bar.scrollIntoView({ block: "center",
          behavior: jumpBehavior() });
      }
      return;
    }
    if (row.kind === "queued") {
      chatOutboxOpen = true;
      renderOutboxPanel();
      var obar = $("chat-outbox-bar");
      if (obar && obar.scrollIntoView) {
        obar.scrollIntoView({ block: "center",
          behavior: jumpBehavior() });
      }
      return;
    }
    var list = $("chat-sched-list");
    if (list && list.scrollIntoView) {
      list.scrollIntoView({ block: "center",
        behavior: jumpBehavior() });
    }
  }
  function pendingActionLabel(row) {
    if (row.kind === "undelivered" ||
        (row.kind === "reminder" && row.retained)) {
      return "Jump to message";
    }
    if (row.kind === "reminder") {
      return "Open reminders";
    }
    if (row.kind === "queued") return "Open outbox";
    return "Open scheduled list";
  }
  function renderPendingOverview() {
    renderHomeOverview();
    var ov0 = buildPendingOverview(schedItems,
      chatReminders, chatSyncFloor, outbox,
      chatTranscript, Date.now(), "", "all",
      outboxBusy, outboxSyncItems(),
      undeliveredSyncItems(), presenceSynced);
    var toggle = $("chat-pending-toggle");
    if (toggle) {
      toggle.textContent = ov0.total
        ? "Pending (" + ov0.total + ")" : "Pending";
      toggle.setAttribute("aria-expanded",
        chatPendingOpen ? "true" : "false");
    }
    var bar = $("chat-pending-bar");
    if (!bar) return;
    bar.hidden = !chatPendingOpen;
    if (!chatPendingOpen) return;
    var search = $("chat-pending-search");
    var kind = $("chat-pending-kind");
    var ov = buildPendingOverview(schedItems,
      chatReminders, chatSyncFloor, outbox,
      chatTranscript, Date.now(),
      search ? search.value : "",
      kind ? kind.value : "all", outboxBusy,
      outboxSyncItems(), undeliveredSyncItems(),
      presenceSynced);
    var head = $("chat-pending-head");
    head.textContent = "";
    pendingOverviewLines(ov).forEach(function (line) {
      var div = document.createElement("div");
      div.textContent = line;
      head.appendChild(div);
    });
    var list = $("chat-pending-list");
    list.textContent = "";
    ov.items.forEach(function (row) {
      var div = document.createElement("div");
      var label = document.createElement("div");
      label.textContent = pendingRowLabel(row);
        applyFramedDir(label, row.preview, label.textContent);
      div.appendChild(label);
      var btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = pendingActionLabel(row);
      (function (r) {
        btn.addEventListener("click", function () {
          pendingRowAction(r);
        });
      })(row);
      div.appendChild(btn);
      list.appendChild(div);
    });
  }
  var chatPendingToggle = $("chat-pending-toggle");
  if (chatPendingToggle) {
    chatPendingToggle.addEventListener("click",
      function () {
        chatPendingOpen = !chatPendingOpen;
        renderPendingOverview();
      });
  }
  var chatPendingClose = $("chat-pending-close");
  if (chatPendingClose) {
    chatPendingClose.addEventListener("click",
      function () {
        chatPendingOpen = false;
        renderPendingOverview();
      });
  }
  var chatPendingSearch = $("chat-pending-search");
  if (chatPendingSearch) {
    chatPendingSearch.addEventListener("input",
      renderPendingOverview);
  }
  var chatPendingKind = $("chat-pending-kind");
  if (chatPendingKind) {
    chatPendingKind.addEventListener("change",
      renderPendingOverview);
  }

  var chatMarksOpen = false;
  function marksRowAction(row) {
    if (row.retained) {
      var found = null;
      chatTranscript.forEach(function (e) {
        if (!found && e && e.id === row.entryId &&
            e.queued !== true &&
            e.undelivered !== true &&
            e.deleted !== true) found = e;
      });
      pendingJumpToEntry(found);
      return;
    }
    if (row.kind === "saved") {
      chatSavedOpen = true;
      renderSaved();
      var sbar = $("chat-saved-bar");
      if (sbar && sbar.scrollIntoView) {
        sbar.scrollIntoView({ block: "center",
          behavior: jumpBehavior() });
      }
      return;
    }
    if (row.kind === "pinned") {
      var pbar = $("chat-pin-bar");
      if (pbar && pbar.scrollIntoView) {
        pbar.scrollIntoView({ block: "center",
          behavior: jumpBehavior() });
      }
      return;
    }
    chatReactionsOpen = true;
    renderReactionsPanel();
    var rbar = $("chat-reactions-bar");
    if (rbar && rbar.scrollIntoView) {
      rbar.scrollIntoView({ block: "center",
        behavior: jumpBehavior() });
    }
  }
  function marksActionLabel(row) {
    if (row.retained) return "Jump to message";
    if (row.kind === "saved") return "Open saved";
    if (row.kind === "pinned") return "Open pinned";
    return "Open reactions";
  }
  function renderMarksOverview() {
    renderHomeOverview();
    var ov0 = buildMarksOverview(chatTranscript,
      chatSaved, chatPins, chatReactions,
      chatSyncFloor, "", "all", chatTimezone,
      presenceSynced);
    var toggle = $("chat-marks-toggle");
    if (toggle) {
      toggle.textContent = ov0.total
        ? "Marks (" + ov0.total + ")" : "Marks";
      toggle.setAttribute("aria-expanded",
        chatMarksOpen ? "true" : "false");
    }
    var bar = $("chat-marks-bar");
    if (!bar) return;
    bar.hidden = !chatMarksOpen;
    if (!chatMarksOpen) return;
    var search = $("chat-marks-search");
    var kind = $("chat-marks-kind");
    var ov = buildMarksOverview(chatTranscript,
      chatSaved, chatPins, chatReactions,
      chatSyncFloor, search ? search.value : "",
      kind ? kind.value : "all", chatTimezone,
      presenceSynced);
    var head = $("chat-marks-head");
    head.textContent = "";
    marksOverviewLines(ov).forEach(function (line) {
      var div = document.createElement("div");
      div.textContent = line;
      head.appendChild(div);
    });
    var list = $("chat-marks-list");
    list.textContent = "";
    ov.items.forEach(function (row) {
      var div = document.createElement("div");
      var label = document.createElement("div");
      label.textContent = marksRowLabel(row);
        applyFramedDir(label, row.preview, label.textContent);
      div.appendChild(label);
      var btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = marksActionLabel(row);
      (function (r) {
        btn.addEventListener("click", function () {
          marksRowAction(r);
        });
      })(row);
      div.appendChild(btn);
      list.appendChild(div);
    });
  }
  var chatMarksToggle = $("chat-marks-toggle");
  if (chatMarksToggle) {
    chatMarksToggle.addEventListener("click",
      function () {
        chatMarksOpen = !chatMarksOpen;
        renderMarksOverview();
      });
  }
  var chatMarksClose = $("chat-marks-close");
  if (chatMarksClose) {
    chatMarksClose.addEventListener("click",
      function () {
        chatMarksOpen = false;
        renderMarksOverview();
      });
  }
  var chatMarksSearch = $("chat-marks-search");
  if (chatMarksSearch) {
    chatMarksSearch.addEventListener("input",
      renderMarksOverview);
  }
  var chatMarksKind = $("chat-marks-kind");
  if (chatMarksKind) {
    chatMarksKind.addEventListener("change",
      renderMarksOverview);
  }

  var chatConversationOpen = false;
  function conversationRowAction(row) {
    if (row.kind === "thread") {
      var entry = null;
      chatTranscript.forEach(function (e) {
        if (!entry && e && e.id === row.entryId) {
          entry = e;
        }
      });
      openThread(entry || { id: row.entryId });
      return;
    }
    if (row.kind === "quoted") {
      jumpToQuotedReply(row);
      return;
    }
    jumpToEditedItem(row);
  }
  function conversationActionLabel(row) {
    if (row.kind === "thread") return "Open thread";
    if (row.kind === "quoted") return "Jump to reply";
    return "Jump to message";
  }
  function renderConversationOverview() {
    var ov0 = buildConversationOverview(chatTranscript,
      chatSyncFloor, "", "all", chatTimezone,
      presenceSynced);
    var toggle = $("chat-conversation-toggle");
    if (toggle) {
      toggle.textContent = ov0.total
        ? "Conversation (" + ov0.total + ")"
        : "Conversation";
      toggle.setAttribute("aria-expanded",
        chatConversationOpen ? "true" : "false");
    }
    var bar = $("chat-conversation-bar");
    if (!bar) return;
    bar.hidden = !chatConversationOpen;
    if (!chatConversationOpen) return;
    var search = $("chat-conversation-search");
    var kind = $("chat-conversation-kind");
    var ov = buildConversationOverview(chatTranscript,
      chatSyncFloor, search ? search.value : "",
      kind ? kind.value : "all", chatTimezone,
      presenceSynced);
    var head = $("chat-conversation-head");
    head.textContent = "";
    conversationOverviewLines(ov).forEach(function (line) {
      var div = document.createElement("div");
      div.textContent = line;
      head.appendChild(div);
    });
    var list = $("chat-conversation-list");
    list.textContent = "";
    ov.items.forEach(function (row) {
      var div = document.createElement("div");
      var label = document.createElement("div");
      label.textContent = conversationRowLabel(row);
        applyFramedDir(label, row.preview, label.textContent);
      div.appendChild(label);
      var btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = conversationActionLabel(row);
      (function (r) {
        btn.addEventListener("click", function () {
          conversationRowAction(r);
        });
      })(row);
      div.appendChild(btn);
      list.appendChild(div);
    });
  }
  var chatConversationToggle =
    $("chat-conversation-toggle");
  if (chatConversationToggle) {
    chatConversationToggle.addEventListener("click",
      function () {
        chatConversationOpen = !chatConversationOpen;
        renderConversationOverview();
      });
  }
  var chatConversationClose =
    $("chat-conversation-close");
  if (chatConversationClose) {
    chatConversationClose.addEventListener("click",
      function () {
        chatConversationOpen = false;
        renderConversationOverview();
      });
  }
  var chatConversationSearch =
    $("chat-conversation-search");
  if (chatConversationSearch) {
    chatConversationSearch.addEventListener("input",
      renderConversationOverview);
  }
  var chatConversationKind = $("chat-conversation-kind");
  if (chatConversationKind) {
    chatConversationKind.addEventListener("change",
      renderConversationOverview);
  }

  var chatContentOpen = false;
  function renderContentOverview() {
    var ov0 = buildContentOverview(chatTranscript,
      chatSyncFloor, "", "all", chatTimezone,
      presenceSynced);
    var toggle = $("chat-content-toggle");
    if (toggle) {
      toggle.textContent = ov0.total
        ? "Content (" + ov0.total + ")"
        : "Content";
      toggle.setAttribute("aria-expanded",
        chatContentOpen ? "true" : "false");
    }
    var bar = $("chat-content-bar");
    if (!bar) return;
    bar.hidden = !chatContentOpen;
    if (!chatContentOpen) return;
    var search = $("chat-content-search");
    var kind = $("chat-content-kind");
    var ov = buildContentOverview(chatTranscript,
      chatSyncFloor, search ? search.value : "",
      kind ? kind.value : "all", chatTimezone,
      presenceSynced);
    var head = $("chat-content-head");
    head.textContent = "";
    contentOverviewLines(ov).forEach(function (line) {
      var div = document.createElement("div");
      div.textContent = line;
      head.appendChild(div);
    });
    var list = $("chat-content-list");
    list.textContent = "";
    ov.items.forEach(function (row) {
      var div = document.createElement("div");
      var label = document.createElement("div");
      label.textContent = contentRowLabel(row);
        applyFramedDir(label, row.preview, label.textContent);
      div.appendChild(label);
      var btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = "Jump to message";
      btn.disabled = !row.entryId;
      (function (r) {
        btn.addEventListener("click", function () {
          jumpToGalleryItem(r);
        });
      })(row);
      div.appendChild(btn);
      list.appendChild(div);
    });
  }
  var chatContentToggle = $("chat-content-toggle");
  if (chatContentToggle) {
    chatContentToggle.addEventListener("click",
      function () {
        chatContentOpen = !chatContentOpen;
        renderContentOverview();
      });
  }
  var chatContentClose = $("chat-content-close");
  if (chatContentClose) {
    chatContentClose.addEventListener("click",
      function () {
        chatContentOpen = false;
        renderContentOverview();
      });
  }
  var chatContentSearch = $("chat-content-search");
  if (chatContentSearch) {
    chatContentSearch.addEventListener("input",
      renderContentOverview);
  }
  var chatContentKind = $("chat-content-kind");
  if (chatContentKind) {
    chatContentKind.addEventListener("change",
      renderContentOverview);
  }

  var chatHomeOpen = false;
  function homeParts() {
    return {
      pending: buildPendingOverview(schedItems,
        chatReminders, chatSyncFloor, outbox,
        chatTranscript, Date.now(), "", "all",
        outboxBusy, outboxSyncItems(),
      undeliveredSyncItems(), presenceSynced),
      marks: buildMarksOverview(chatTranscript,
        chatSaved, chatPins, chatReactions,
        chatSyncFloor, "", "all", chatTimezone,
        presenceSynced),
      activity: buildActivityOverview(chatTranscript,
        chatSyncFloor, chatTimezone,
        Date.now() / 1000, "", "all", "all",
        presenceSynced),
      attachments: buildAttachmentsOverview(
        chatTranscript, chatSyncFloor, "", "all",
        "all", presenceSynced),
      conversation: buildConversationOverview(
        chatTranscript, chatSyncFloor, "", "all",
        chatTimezone, presenceSynced),
      content: buildContentOverview(chatTranscript,
        chatSyncFloor, "", "all", chatTimezone,
        presenceSynced)
    };
  }
  function homeCardAction(card) {
    var openers = {
      pending: [function () {
        chatPendingOpen = true;
        renderPendingOverview();
      }, "chat-pending-bar"],
      marks: [function () {
        chatMarksOpen = true;
        renderMarksOverview();
      }, "chat-marks-bar"],
      activity: [function () {
        chatActivityOpen = true;
        renderActivityOverview();
      }, "chat-activity-bar"],
      attachments: [function () {
        chatAttachmentsOpen = true;
        renderAttachmentsOverview();
      }, "chat-attachments-bar"],
      conversation: [function () {
        chatConversationOpen = true;
        renderConversationOverview();
      }, "chat-conversation-bar"],
      content: [function () {
        chatContentOpen = true;
        renderContentOverview();
      }, "chat-content-bar"]
    };
    var pair = openers[card.key];
    if (!pair) return;
    pair[0]();
    var bar = $(pair[1]);
    if (bar && bar.scrollIntoView) {
      bar.scrollIntoView({ block: "center",
        behavior: jumpBehavior() });
    }
  }
  function renderHomeOverview() {
    var ov0 = buildHomeOverview(homeParts(), "",
      "all");
    var toggle = $("chat-home-toggle");
    if (toggle) {
      toggle.textContent = ov0.attention
        ? "Home (" + ov0.attention + " attention)"
        : "Home";
      toggle.setAttribute("aria-expanded",
        chatHomeOpen ? "true" : "false");
    }
    var bar = $("chat-home-bar");
    if (!bar) return;
    bar.hidden = !chatHomeOpen;
    if (!chatHomeOpen) return;
    var search = $("chat-home-search");
    var scope = $("chat-home-scope");
    var ov = buildHomeOverview(homeParts(),
      search ? search.value : "",
      scope ? scope.value : "all");
    var head = $("chat-home-head");
    head.textContent = "";
    homeOverviewLines(ov).forEach(function (line) {
      var div = document.createElement("div");
      div.textContent = line;
      head.appendChild(div);
    });
    var list = $("chat-home-list");
    list.textContent = "";
    ov.items.forEach(function (card) {
      var div = document.createElement("div");
      var label = document.createElement("div");
      label.textContent = homeCardLabel(card);
      div.appendChild(label);
      var btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = "Open " +
        card.title.toLowerCase();
      (function (c) {
        btn.addEventListener("click", function () {
          homeCardAction(c);
        });
      })(card);
      div.appendChild(btn);
      list.appendChild(div);
    });
  }
  var chatHomeToggle = $("chat-home-toggle");
  if (chatHomeToggle) {
    chatHomeToggle.addEventListener("click",
      function () {
        chatHomeOpen = !chatHomeOpen;
        renderHomeOverview();
      });
  }
  var chatHomeClose = $("chat-home-close");
  if (chatHomeClose) {
    chatHomeClose.addEventListener("click",
      function () {
        chatHomeOpen = false;
        renderHomeOverview();
      });
  }
  var chatHomeSearch = $("chat-home-search");
  if (chatHomeSearch) {
    chatHomeSearch.addEventListener("input",
      renderHomeOverview);
  }
  var chatHomeScope = $("chat-home-scope");
  if (chatHomeScope) {
    chatHomeScope.addEventListener("change",
      renderHomeOverview);
  }

  var chatStatsOpen = false;
  function renderStats() {
    var bar = $("chat-stats-bar");
    if (!bar) return;
    bar.hidden = !chatStatsOpen;
    var toggle = $("chat-stats-toggle");
    if (toggle) {
      toggle.setAttribute("aria-expanded",
        chatStatsOpen ? "true" : "false");
    }
    if (!chatStatsOpen) return;
    var list = $("chat-stats-list");
    list.textContent = "";
    transcriptStatsLines(buildTranscriptStats(chatTranscript,
      chatPins, chatReactions, chatSyncFloor, chatTimezone,
      chatSaved, chatReminders, presenceSynced))
      .forEach(function (line) {
      var row = document.createElement("div");
      row.textContent = line;
      list.appendChild(row);
    });
  }
  var chatStatsToggle = $("chat-stats-toggle");
  if (chatStatsToggle) {
    chatStatsToggle.addEventListener("click", function () {
      chatStatsOpen = !chatStatsOpen;
      renderStats();
    });
  }
  var chatStatsClose = $("chat-stats-close");
  if (chatStatsClose) {
    chatStatsClose.addEventListener("click", function () {
      chatStatsOpen = false;
      renderStats();
    });
  }

  var chatImportPreview = null;
  var chatImportReadGen = 0;
  function renderImportPreview() {
    var bar = $("chat-import-bar");
    if (!bar) return;
    if (!chatImportPreview) { bar.hidden = true; return; }
    bar.hidden = false;
    $("chat-import-status").textContent =
      importPreviewSummaryLine(chatImportPreview);
    var hits = searchImportPreview(chatImportPreview,
      $("chat-import-search").value);
    var list = $("chat-import-list");
    list.textContent = "";
    hits.slice(0, 200).forEach(function (i) {
      var row = document.createElement("div");
      row.textContent =
        importPreviewLabel(chatImportPreview.entries[i]);
      list.appendChild(row);
    });
    var note = document.createElement("div");
    note.textContent = hits.length + " matching message(s)" +
      (hits.length > 200 ? " — showing first 200" : "") +
      " in this read-only preview.";
    list.appendChild(note);
  }
  var chatImportFile = $("chat-import-file");
  if (chatImportFile) {
    chatImportFile.addEventListener("change", function () {
      var file = chatImportFile.files && chatImportFile.files[0];
      chatImportFile.value = "";
      if (!file) return;
      chatImportReadGen =
        importReadBeginPlan(chatImportReadGen);
      var readGen = chatImportReadGen;
      if (file.size > 10000000) {
        toast("That file is over 10 MB — too large for a " +
          "transcript export preview.", "err");
        return;
      }
      file.text().then(function (text) {
        if (!importReadSettlePlan(chatImportReadGen,
            readGen).apply) return;
        var parsed = parseTranscriptImport(text);
        if (!parsed.ok) { toast(parsed.error, "err"); return; }
        chatImportPreview = parsed.preview;
        $("chat-import-search").value = "";
        renderImportPreview();
        toast("Previewing that export read-only — nothing " +
          "merged into this chat, nothing sent.");
      }).catch(function () {
        if (!importReadSettlePlan(chatImportReadGen,
            readGen).apply) return;
        toast("Could not read that file — choose the " +
          "exported JSON again.", "err");
      });
    });
  }
  var chatImportSearch = $("chat-import-search");
  if (chatImportSearch) {
    chatImportSearch.addEventListener("input", renderImportPreview);
  }
  var chatImportClose = $("chat-import-close");
  if (chatImportClose) {
    chatImportClose.addEventListener("click", function () {
      chatImportReadGen =
        importReadClosePlan(chatImportReadGen);
      chatImportPreview = null;
      renderImportPreview();
      toast("Import preview closed — this chat was never " +
        "changed.");
    });
  }
  function clearUnsavedEditBoxes() {
    var boxes = [];
    var log = $("chat-log");
    if (log && log.querySelectorAll)
      Array.prototype.forEach.call(
        log.querySelectorAll(
          ".chat-edit-box[data-edit-id]"),
        function (box) {
          var id = box.getAttribute("data-edit-id");
          var state = openEditBoxes[id] || {};
          boxes.push({ id: id, text: box.value,
            base: state.base });
        });
    return clearUnsavedEditCount(boxes, chatTranscript);
  }
  function clearRemindChooserState() {
    if (!remindTarget) return null;
    var input = $("chat-remind-custom");
    return { open: true,
      custom: input ? input.value : "" };
  }
  function clearLiveComposerState() {
    var box = $("chat-input");
    var when = $("chat-sched-when");
    return {
      recording: !!(typeof recorder !== "undefined" &&
        recorder && recorder.state === "recording"),
      recorded: !!(typeof recordedFile !== "undefined" &&
        recordedFile),
      dictating: !!(typeof dictationState !== "undefined" &&
        dictationState && dictationState.listening),
      scheduleWords: !!(box && box.value &&
        box.value.trim() && when && when.value) };
  }
  function clearComposerAttachState() {
    return {
      quote: clearQuoteFate(
        pendingReply ? pendingReply.id : null,
        chatTranscript),
      picks: (typeof pickedFiles !== "undefined" &&
        pickedFiles ? pickedFiles.length : 0),
      listening: !!(typeof readAloudState !==
        "undefined" && readAloudState &&
        readAloudState.btn) };
  }
  window.addEventListener("beforeunload", function (ev) {
    var live = clearLiveComposerState();
    var plan = leaveGuardPlan({
      unsavedEdits: clearUnsavedEditBoxes(),
      recording: live.recording,
      recorded: live.recorded,
      draftUnsaved: draftStorageRefused });
    if (!plan.warn) return;
    ev.preventDefault();
    ev.returnValue = "";
  });
  $("chat-clear").addEventListener("click", function () {
    if (!confirm(clearLocalConfirmText(
        chatTranscript.filter(function (e) {
          return !clearLocalKeep(e);
        }).length, clearUnsavedEditBoxes(),
        clearRemindChooserState(),
        clearLiveComposerState(),
        clearComposerAttachState()))) return;
    chatSyncFloor = chatMaxSeq();
    unreadReadSeq = Math.max(unreadReadSeq, chatSyncFloor);
    saveUnreadRead();
    chatSyncCursor = chatSyncFloor;
    try {
      localStorage.setItem(CHAT_FLOOR_KEY, String(chatSyncFloor));
      localStorage.setItem(CHAT_CURSOR_KEY,
        String(chatSyncCursor));
    } catch (e) { /* ignore */ }
    chatTranscript = chatTranscript.filter(function (e) {
      return clearLocalKeep(e);
    });
    if (!clearQuoteKept(
        pendingReply ? pendingReply.id : null,
        chatTranscript)) clearReply();
    clearTranscriptSearch();
    renderPins();
    renderSaved();
    renderReminders();
    refreshReactions();
    saveChatState();
    renderChatAll();
    $("chat-meta").textContent = "";
    chatAdd("devon", "Cleared in this browser only — the synced " +
      "transcript still exists on Devon and other devices, and new " +
      "messages will appear here. My memory and session are " +
      "untouched.", false);
  });
  var chatReplyCancel = $("chat-reply-cancel");
  if (chatReplyCancel) {
    chatReplyCancel.addEventListener("click", function () {
      clearReply();
    });
  }
  var chatSearch = $("chat-search");
  if (chatSearch) {
    chatSearch.addEventListener("input", function () {
      applyTranscriptSearch(true);
    });
    chatSearch.addEventListener("keydown", function (ev) {
      if (imeComposing(ev.isComposing, ev.keyCode)) return;
      if (ev.key === "Enter") {
        ev.preventDefault();
        jumpTranscriptSearch(ev.shiftKey ? -1 : 1);
      } else if (ev.key === "Escape") {
        ev.preventDefault();
        clearTranscriptSearch();
      }
    });
  }
  var chatSearchPrev = $("chat-search-prev");
  if (chatSearchPrev) {
    chatSearchPrev.addEventListener("click", function () {
      jumpTranscriptSearch(-1);
    });
  }
  var chatSearchNext = $("chat-search-next");
  if (chatSearchNext) {
    chatSearchNext.addEventListener("click", function () {
      jumpTranscriptSearch(1);
    });
  }
  var chatSearchClear = $("chat-search-clear");
  if (chatSearchClear) {
    chatSearchClear.addEventListener("click", clearTranscriptSearch);
  }
  var chatSearchLink = $("chat-search-link");
  if (chatSearchLink) {
    chatSearchLink.addEventListener("click", function () {
      var input = $("chat-search");
      var raw = input ? input.value : "";
      var excluded = !!raw.trim() &&
        !searchDeepLinkCleanQuery(raw);
      var url = searchDeepLinkUrl(location.origin,
        location.pathname, panelNavStack,
        msgDeepLinkId, threadDeepLinkId, raw,
        currentSearchFilters());
      copyTextToClipboard(url, chatSearchLink,
        function (ok) {
          return searchDeepLinkFeedback(ok, excluded);
        }, "Copy search link");
    });
  }
  ["chat-search-role", "chat-search-media",
   "chat-search-saved", "chat-search-pinned",
   "chat-search-date", "chat-search-from",
   "chat-search-to"]
    .forEach(function (id) {
      var control = $(id);
      if (control) {
        control.addEventListener("change", function () {
          applyTranscriptSearch(true);
        });
      }
    });
  var chatClearAll = $("chat-clear-all");
  if (chatClearAll) chatClearAll.addEventListener("click", function () {
    var begin = clearFlightBeginPlan(clearFlightInFlight);
    if (!begin.send) { toast(begin.note, "err"); return; }
    if (!confirm(clearEverywhereConfirmText(
        schedItems.length, chatReminders.length,
        clearUnsavedEditBoxes(),
        clearRemindChooserState(),
        clearLiveComposerState(),
        clearComposerAttachState()))) return;
    var capturedReplyId = pendingReply ? pendingReply.id : null;
    var capturedChooserId =
      remindTarget ? remindTarget.id : null;
    var capturedSearch = clearFlightSearchSnapshot();
    clearFlightInFlight = true;
    chatClearAll.disabled = true;
    markListMutations =
      markListBumpAllPlan(markListMutations);
    api("/console/transcript/clear", { method: "POST", body: {} })
      .then(function (d) {
        clearFlightInFlight = false;
        chatClearAll.disabled = false;
        chatSyncEpoch = (d && d.epoch) || chatSyncEpoch;
        chatSyncFloor = (d && d.latest_seq) || chatMaxSeq();
        unreadReadSeq = Math.max(unreadReadSeq, chatSyncFloor);
        saveUnreadRead();
        chatSyncCursor = chatSyncFloor;
        try {
          localStorage.setItem(CHAT_EPOCH_KEY, String(chatSyncEpoch));
          localStorage.setItem(CHAT_FLOOR_KEY, String(chatSyncFloor));
          localStorage.setItem(CHAT_CURSOR_KEY,
            String(chatSyncCursor));
        } catch (e) { /* ignore */ }
        chatTranscript = chatTranscript.filter(function (e) {
          return clearFlightKeepEntry(e, chatSyncFloor);
        });
        chatPins = [];
        chatSaved = [];
        chatReactions = [];
        chatReminders = [];
        if (clearFlightChooserPlan(capturedChooserId,
            remindTarget ? remindTarget.id : null)
            .closeChooser)
          closeRemindChooser();
        saveChatState();
        renderChatAll();
        var donePlan = clearFlightDonePlan(capturedReplyId,
          pendingReply ? pendingReply.id : null,
          capturedSearch, clearFlightSearchSnapshot());
        if (donePlan.clearReply && !clearQuoteKept(
            pendingReply ? pendingReply.id : null,
            chatTranscript)) clearReply();
        if (donePlan.clearSearch) clearTranscriptSearch();
        renderPins();
        renderSaved();
        renderReminders();
        chatAdd("devon", "Synced transcript cleared everywhere — " +
          "other devices drop their synced copy on next sync. " +
          "Undelivered notes stay on the device that wrote them. " +
          "My memory and session are untouched." +
          clearEverywhereDoneText(schedItems.length), false);
      })
      .catch(function (err) {
        clearFlightInFlight = false;
        chatClearAll.disabled = false;
        toast("Could not clear everywhere: " + err.message, "err");
      });
  });
  var slashState = { open: false, items: [], active: -1,
    info: null, seq: 0, timer: 0, dismissed: null,
    pending: false };
  function slashHide() {
    /* Invalidate the debounced fetch: hiding must not
     * be undone by a stale render. */
    slashState.seq += 1;
    clearTimeout(slashState.timer);
    slashState.pending = false;
    slashState.open = false; slashState.items = [];
    slashState.active = -1;
    var box = $("chat-slash");
    box.hidden = true; box.textContent = "";
    $("chat-input").setAttribute("aria-expanded", "false");
  }
  function slashRender(note) {
    var box = $("chat-slash");
    box.textContent = "";
    slashState.open = true; box.hidden = false;
    $("chat-input").setAttribute("aria-expanded", "true");
    if (note) {
      var n = document.createElement("div");
      n.className = "chat-slash-note";
      n.textContent = note;
      box.appendChild(n);
      return;
    }
    slashState.items.forEach(function (item, i) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "chat-slash-item" +
        (i === slashState.active ? " active" : "");
      b.setAttribute("role", "option");
      b.setAttribute("aria-selected",
        i === slashState.active ? "true" : "false");
      var nm = document.createElement("span");
      nm.className = "chat-slash-name";
      nm.textContent = "/" + item.name +
        (item.needs_args ? " …" : "");
      var ds = document.createElement("span");
      ds.className = "chat-slash-desc";
      ds.textContent = item.description || item.usage || "";
      b.appendChild(nm); b.appendChild(ds);
      b.addEventListener("mousedown", function (ev) {
        ev.preventDefault();
        slashPick(i);
      });
      box.appendChild(b);
    });
  }
  function slashPick(i) {
    var item = slashState.items[i];
    var input = $("chat-input");
    if (!item || !slashState.info) return;
    if (!slashPickPlan(input.value,
        typeof input.selectionStart === "number"
          ? input.selectionStart : null,
        slashState.info, item.name).complete) {
      slashUpdate(); return;
    }
    var done = slashComplete(input.value, slashState.info,
      item.name);
    slashHide();
    if (!done) return;
    input.value = done.text;
    input.focus();
    try { input.setSelectionRange(done.caret, done.caret); }
    catch (e) { /* caret is best-effort */ }
    growComposer();
    saveDraft();
  }
  /* Box autogrow DOM: measure at height auto, apply
   * the pure plan; a hidden box (scrollHeight 0) is
   * left to CSS rows until it is shown and regrown
   * (route/resize/input), never shrunk to the floor. */
  function growBox(box) {
    if (!box || !box.style) return;
    if (!box._growMin)
      box._growMin = box.offsetHeight || BOX_GROW_MIN;
    box.style.height = "auto";
    var content = box.scrollHeight;
    if (!content) { box.style.overflowY = ""; return; }
    var border = Math.max(0,
      (box.offsetHeight || 0) - (box.clientHeight || 0));
    var plan = boxGrowPlan(content + border,
      Math.max(BOX_GROW_MIN, box._growMin),
      BOX_GROW_MAX);
    if (!plan) { box.style.overflowY = ""; return; }
    box.style.height = plan.height + "px";
    box.style.overflowY = plan.overflowY;
  }
  function growComposer() { growBox($("chat-input")); }
  function growEditBoxes() {
    Array.prototype.forEach.call(
      document.querySelectorAll(".chat-edit-box"),
      growBox);
  }
  window.addEventListener("resize", function () {
    growComposer();
    growEditBoxes();
  });
  var previewOn = false;
  function refreshPreview() {
    var input = $("chat-input"), panel = $("chat-preview"),
      body = $("chat-preview-body"), btn = $("chat-preview-btn");
    if (!input || !panel || !body || !btn) return;
    btn.setAttribute("aria-pressed",
      previewOn ? "true" : "false");
    var plan = previewPlan(input.value, previewOn);
    panel.hidden = !plan.show;
    if (plan.show) renderRichText(body, plan.text);
    else body.textContent = "";
  }
  function refreshCharCount() {
    refreshPreview();
    var input = $("chat-input"), node = $("chat-char-count");
    if (!input || !node) return;
    var plan = charCapPlan(input.value);
    node.textContent = plan.label;
    node.hidden = !plan.show;
  }
  function slashComposerWritten() {
    growComposer();
    refreshCharCount();
    refreshTextDir();
    if (typeof slashState === "undefined" ||
        !slashState) return;
    if (slashWritePlan(slashState.open,
        slashState.pending).update) slashUpdate();
  }
  function slashUpdate() {
    var input = $("chat-input");
    var info = slashQuery(input.value,
      typeof input.selectionStart === "number"
        ? input.selectionStart : null);
    if (!info) { slashState.dismissed = null; slashHide(); return; }
    if (slashState.dismissed === info.query) {
      slashHide(); return;
    }
    slashState.info = info;
    var seq = ++slashState.seq;
    clearTimeout(slashState.timer);
    slashState.pending = true;
    slashState.timer = setTimeout(function () {
      api("/console/commands?q=" +
          encodeURIComponent(info.query) + "&limit=8")
        .then(function (d) {
          if (seq !== slashState.seq) return;
          slashState.pending = false;
          slashState.items = cleanSlashCommands(d && d.commands);
          slashState.active = slashState.items.length ? 0 : -1;
          if (slashState.items.length) slashRender("");
          else slashRender("No command matches /" + info.query +
            " — Enter sends it as typed.");
        })
        .catch(function () {
          if (seq !== slashState.seq) return;
          slashState.pending = false;
          slashState.items = []; slashState.active = -1;
          slashRender("Command suggestions unavailable — " +
            "typing and sending still work.");
        });
    }, 120);
  }
  var previewBtn = $("chat-preview-btn");
  if (previewBtn) previewBtn.addEventListener("click",
    function () {
      previewOn = !previewOn;
      refreshPreview();
      $("chat-input").focus();
    });
  function applyFormat(kind) {
    var input = $("chat-input");
    if (!input) return;
    var plan = formatWrapPlan(input.value,
      typeof input.selectionStart === "number"
        ? input.selectionStart : input.value.length,
      typeof input.selectionEnd === "number"
        ? input.selectionEnd : input.value.length,
      kind);
    if (plan) {
      input.value = plan.text;
      saveDraft();
      slashComposerWritten();
    }
    input.focus();
    if (plan) {
      try {
        input.setSelectionRange(plan.start, plan.end);
      } catch (e) { /* selection is a nicety */ }
    }
  }
  if (document.querySelectorAll)
  Array.prototype.forEach.call(
    document.querySelectorAll("[data-format]"),
    function (btn) {
      btn.addEventListener("click", function () {
        applyFormat(btn.getAttribute("data-format"));
      });
    });
  $("chat-input").addEventListener("keydown",
    function (ev) {
      if (!(ev.ctrlKey || ev.metaKey) || ev.altKey ||
          imeComposing(ev.isComposing, ev.keyCode))
        return;
      var key = String(ev.key || "").toLowerCase();
      if (key === "b" || key === "i") {
        ev.preventDefault();
        applyFormat(key === "b" ? "bold" : "italic");
      }
    });
  $("chat-input").addEventListener("input", function () {
    growComposer();
    refreshCharCount();
    refreshTextDir();
    saveDraft();
    slashUpdate();
  });
  $("chat-input").addEventListener("keydown", function (ev) {
    if (imeComposing(ev.isComposing, ev.keyCode)) return;
    var action = slashKeyAction(ev.key, slashState.open,
      slashState.items.length);
    if (action === "dismiss") {
      ev.preventDefault();
      slashState.dismissed = slashState.info
        ? slashState.info.query : "";
      slashHide();
      return;
    }
    if (action === "next" || action === "prev") {
      ev.preventDefault();
      slashState.active = slashMove(slashState.active,
        slashState.items.length, action === "next" ? 1 : -1);
      slashRender("");
      return;
    }
    if (action === "complete" && !ev.shiftKey) {
      ev.preventDefault();
      slashPick(slashState.active);
      return;
    }
    if (ev.key === "Enter" && !ev.shiftKey) {
      ev.preventDefault();
      slashHide();
      $("chat-form").requestSubmit();
    }
  });
  $("chat-input").addEventListener("blur", function () {
    setTimeout(slashHide, 150);
  });
  var emojiState = { open: false,
    recents: emojiRecentsList() };
  function emojiButton(item) {
    var b = document.createElement("button");
    b.type = "button";
    b.className = "chat-emoji-item";
    b.textContent = item.e;
    b.title = item.name;
    b.setAttribute("aria-label", "Insert " + item.name);
    b.addEventListener("mousedown", function (ev) {
      ev.preventDefault();
    });
    b.addEventListener("click", function () {
      emojiPick(item.e);
    });
    return b;
  }
  function emojiRender() {
    var query = $("chat-emoji-search").value;
    var recentBox = $("chat-emoji-recent");
    recentBox.textContent = "";
    if (!query.trim() && emojiState.recents.length) {
      var label = document.createElement("span");
      label.className = "chat-emoji-recent-label";
      label.textContent = "Recent";
      label.title = emojiRecentsNoteText();
      recentBox.appendChild(label);
      if (emojiRecentsSyncError) {
        var syncNote = document.createElement("span");
        syncNote.className = "chat-emoji-recent-label";
        syncNote.textContent = emojiRecentsSyncError;
        recentBox.appendChild(syncNote);
      }
      emojiState.recents.forEach(function (e) {
        recentBox.appendChild(
          emojiButton({ e: e, name: emojiName(e) }));
      });
    }
    var items = emojiSearch(query, 96);
    var grid = $("chat-emoji-grid");
    grid.textContent = "";
    items.forEach(function (item) {
      grid.appendChild(emojiButton(item));
    });
    $("chat-emoji-note").textContent = items.length ? "" :
      "No emoji matches \u201c" + query.trim() +
      "\u201d — try a shorter word.";
  }
  function emojiPick(e) {
    var input = $("chat-input");
    var done = emojiInsert(input.value,
      typeof input.selectionStart === "number"
        ? input.selectionStart : null,
      typeof input.selectionEnd === "number"
        ? input.selectionEnd : null, e);
    if (!done) return;
    input.value = done.text;
    emojiRecentsRecord(e);
    emojiState.recents = emojiRecentsList();
    saveDraft();
    emojiRender();
    input.focus();
    try { input.setSelectionRange(done.caret, done.caret); }
    catch (err) { /* caret is best-effort */ }
    slashComposerWritten();
  }
  function emojiSetOpen(open, refocus) {
    emojiState.open = open;
    $("chat-emoji").hidden = !open;
    $("chat-emoji-btn").setAttribute("aria-expanded",
      open ? "true" : "false");
    if (open) {
      emojiRender();
      $("chat-emoji-search").focus();
    } else if (refocus) {
      $("chat-emoji-btn").focus();
    }
  }
  $("chat-emoji-btn").addEventListener("click", function () {
    emojiSetOpen(!emojiState.open, false);
  });
  $("chat-emoji-search").addEventListener("input", emojiRender);
  $("chat-emoji").addEventListener("keydown", function (ev) {
    if (imeComposing(ev.isComposing, ev.keyCode)) return;
    if (ev.key === "Escape") {
      ev.preventDefault();
      emojiSetOpen(false, true);
      return;
    }
    var deltas = { ArrowRight: 1, ArrowLeft: -1,
      ArrowDown: 8, ArrowUp: -8 };
    if (!(ev.key in deltas)) return;
    var grid = $("chat-emoji-grid");
    var buttons = Array.prototype.slice.call(
      grid.querySelectorAll(".chat-emoji-item"));
    var index = buttons.indexOf(document.activeElement);
    if (index < 0) return;
    ev.preventDefault();
    var next = emojiMove(index, buttons.length,
      deltas[ev.key]);
    if (buttons[next]) buttons[next].focus();
  });
  document.addEventListener("click", function (ev) {
    if (!emojiState.open) return;
    var panel = $("chat-emoji");
    if (panel.contains(ev.target) ||
        $("chat-emoji-btn").contains(ev.target)) return;
    emojiSetOpen(false, false);
  });


  $("status-refresh").addEventListener("click", function () { refreshStatus(); });
  $("browser-refresh").addEventListener("click", function () { refreshBrowser(); });
  $("pair-refresh").addEventListener("click", function () { refreshPair(); });
  $("conn-test").addEventListener("click", function () { testConnection(true); });

  $("pair-new").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var platform = $("pair-platform").value;
    var number = $("pair-number").value.trim();
    var label = $("pair-label").value.trim();
    var note = $("pair-new-note");
    if (!number) { note.textContent = "Enter the number in international format."; return; }
    note.textContent = "Starting pairing…";
    var action = platform === "telegram" ? "pair_telegram" : "pair_whatsapp";
    pairAction(action, { number: number, label: label }).then(function (resp) {
      if (resp && resp.ok !== false) {
        note.textContent = resp.note || "Pairing started — watch the account card above.";
        $("pair-number").value = "";
        $("pair-label").value = "";
      } else {
        note.textContent = (resp && resp.error) || "Pairing failed.";
      }
    }).catch(function (err) {
      note.textContent = err.message;
    });
  });

  document.querySelectorAll('input[name="set-mode"]').forEach(function (r) {
    r.addEventListener("change", syncSettingsMode);
  });
  $("settings-btn").addEventListener("click", openSettings);
  [["set-api-base", "connection"],
   ["set-token", "token"]].forEach(function (pair) {
    $(pair[0]).addEventListener("focus", function () {
      if ($("settings-modal").hidden) return;
      settingsDeepLinkSection = pair[1];
      settingsDeepLinkSync("replace");
    });
  });
  document.querySelectorAll('input[name="set-mode"]')
    .forEach(function (r) {
      r.addEventListener("focus", function () {
        if ($("settings-modal").hidden) return;
        settingsDeepLinkSection = "mode";
        settingsDeepLinkSync("replace");
      });
    });
  var settingsLinkBtn = $("settings-link");
  if (settingsLinkBtn) {
    settingsLinkBtn.addEventListener("click",
      function () {
        var url = settingsDeepLinkUrl(location.origin,
          location.pathname, settingsDeepLinkBaseHash(),
          settingsDeepLinkSection);
        copyTextToClipboard(url, settingsLinkBtn,
          settingsDeepLinkFeedback,
          "Copy settings link");
      });
  }
  $("settings-close").addEventListener("click", closeSettings);
  $("settings-modal").addEventListener("click", function (ev) {
    if (ev.target === $("settings-modal")) closeSettings();
  });
  $("settings-form").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var apiBase = $("set-api-base").value.trim().replace(/\/+$/, "");
    var token = $("set-token").value;
    var mode = syncSettingsMode();
    if (mode === "direct" && !apiBase) {
      $("settings-result").textContent = "Enter the API address for Direct mode.";
      return;
    }
    if (mode === "direct" && !token) {
      $("settings-result").textContent =
        "Enter the API token for Direct mode — or switch to Vercel proxy to save without it.";
      return;
    }
    settings = { apiBase: apiBase, token: token, mode: mode };
    saveSettings(settings);
    $("settings-result").textContent = "Saved.";
    closeSettings();
    testConnection(true);
    if (currentView === "status") refreshStatus();
    if (currentView === "browser") refreshBrowser();
    if (currentView === "pair") refreshPair();
  });
  $("settings-test").addEventListener("click", function () {
    var apiBase = $("set-api-base").value.trim().replace(/\/+$/, "");
    var token = $("set-token").value;
    var mode = syncSettingsMode();
    var prev = settings;
    settings = { apiBase: apiBase, token: token, mode: mode };
    $("settings-result").textContent = "Testing\u2026";
    testConnection(true).then(function (ok) {
      /* Conn bar sits behind this modal; surface verdict (incl. proxy
       * 503) where the user actually is. */
      $("settings-result").textContent = ok ? "Connected \u2014 " + lastConnText : lastConnText;
    }).finally(function () { settings = prev; });
  });
  $("settings-clear").addEventListener("click", function () {
    clearSettings();
    settings = { apiBase: "", token: "", mode: "direct" };
    $("set-api-base").value = "";
    $("set-token").value = "";
    document.querySelectorAll('input[name="set-mode"]').forEach(function (r) {
      r.checked = (r.value === "direct");
    });
    syncSettingsMode();
    $("settings-result").textContent = "Saved settings forgotten.";
    setConn("bad", "Not connected — open Settings and enter Devon's API address and token.");
  });

  /* Theme DOM: light/dark/auto, persisted per browser under a
   * key shared with the console UI, applied before first paint
   * by the boot script in index.html (no flash of the wrong
   * theme), following the OS live while on Auto and syncing
   * across tabs via the storage event. */
  var THEME_KEY = "devon.theme.v1";
  function themeSystemDark() {
    return !!(window.matchMedia &&
      window.matchMedia("(prefers-color-scheme: dark)").matches);
  }
  function applyTheme(choice) {
    var resolved = themeResolve(choice, themeSystemDark());
    document.documentElement.dataset.theme = resolved;
    document.documentElement.style.colorScheme = resolved;
    var chrome = document.querySelector(
      'meta[name="theme-color"]');
    if (chrome) {
      chrome.content = themeChromeColor(
        resolved, "#0f1115", "#f4f5f8");
    }
    var btn = $("theme-btn");
    if (btn) {
      var label = themeLabel(choice, themeSystemDark());
      btn.textContent = label;
      btn.setAttribute("aria-label",
        label + ". Activate to change theme");
      btn.title = preferencesNoteText() +
        (preferencesSyncError
          ? " " + preferencesSyncError : "");
    }
    return resolved;
  }
  function storedTheme() {
    try { return themeChoice(localStorage.getItem(THEME_KEY)); }
    catch (e) { return "auto"; }
  }
  function wireTheme() {
    var btn = $("theme-btn");
    if (!btn) return;
    var choice = storedTheme();
    applyTheme(choice);
    btn.addEventListener("click", function () {
      choice = themeNext(choice);
      try { localStorage.setItem(THEME_KEY, choice); }
      catch (e) { /* applies for this tab; named in label */ }
      applyTheme(choice);
      preferencesRecord({theme: choice});
    });
    preferencesAppliers.push(function (prefs) {
      choice = prefs.theme;
      applyTheme(choice);
    });
    if (window.matchMedia) {
      var mq = window.matchMedia("(prefers-color-scheme: dark)");
      var onChange = function () {
        if (choice === "auto") applyTheme(choice);
      };
      if (mq.addEventListener) mq.addEventListener("change", onChange);
      else if (mq.addListener) mq.addListener(onChange);
    }
    window.addEventListener("storage", function (ev) {
      if (ev.key === THEME_KEY) {
        choice = themeChoice(ev.newValue);
        applyTheme(choice);
      }
    });
  }


  /* Text size DOM: stepped Small/Default/Large/Extra large,
   * persisted per browser under a key shared with the console
   * UI, applied before first paint by the boot script in
   * index.html (no flash of the wrong size) and syncing across
   * tabs via the storage event. The label always names the
   * current step and percentage; A\u2212/A+ disable at the ends
   * instead of wrapping. The middle button resets to Default. */
  var TEXTSIZE_KEY = "devon.textsize.v1";
  function applyTextSize(choice) {
    var c = textSizeChoice(choice);
    document.documentElement.dataset.textsize = c;
    document.documentElement.style.setProperty(
      "--text-scale", String(textSizeScale(c)));
    var reset = $("textsize-reset");
    if (reset) {
      var label = textSizeLabel(c);
      reset.textContent = label.replace(/ \(\d+%\)$/, "");
      reset.setAttribute("aria-label",
        label + ". Activate to reset text size");
      reset.title = label + " \u2014 reset. " +
        preferencesNoteText() +
        (preferencesSyncError
          ? " " + preferencesSyncError : "");
    }
    var down = $("textsize-down"), up = $("textsize-up");
    if (down) down.disabled = c === "small";
    if (up) up.disabled = c === "xlarge";
    if (typeof growComposer === "function") {
      growComposer();
      growEditBoxes();
    }
    return c;
  }
  function storedTextSize() {
    try { return textSizeChoice(localStorage.getItem(TEXTSIZE_KEY)); }
    catch (e) { return "default"; }
  }

  /* Audio speed DOM: one persisted speed for every audio /
   * voice player. The header button and the button beside
   * each player cycle the same shared value; changing it
   * re-rates players already on screen, and players created
   * later (or whose metadata loads later) pick it up. */
  var AUDIO_SPEED_KEY = "devon.audiospeed.v1";
  function storedAudioSpeed() {
    try {
      return audioSpeedChoice(
        localStorage.getItem(AUDIO_SPEED_KEY));
    } catch (e) { return 1; }
  }
  var audioSpeed = storedAudioSpeed();
  function refreshAudioSpeed() {
    if (typeof document.querySelectorAll !== "function") return;
    document.querySelectorAll("audio").forEach(function (node) {
      applyAudioSpeed(node, audioSpeed);
    });
    document.querySelectorAll("[data-audio-speed]")
      .forEach(function (btn) {
        btn.textContent = audioSpeedLabel(audioSpeed);
        btn.setAttribute("aria-label", audioSpeedLabel(audioSpeed) +
          ". Activate to change audio playback speed");
        btn.title = "Audio playback speed \u2014 activate to change. " +
          preferencesNoteText() +
          (preferencesSyncError
            ? " " + preferencesSyncError : "");
      });
  }
  function setAudioSpeed(next) {
    audioSpeed = audioSpeedChoice(next);
    try {
      localStorage.setItem(AUDIO_SPEED_KEY, String(audioSpeed));
    } catch (e) { /* applies for this tab; label stays honest */ }
    refreshAudioSpeed();
    preferencesRecord({audio_speed: audioSpeed});
  }
  preferencesAppliers.push(function (prefs) {
    audioSpeed = prefs.audio_speed;
    refreshAudioSpeed();
  });
  function cycleAudioSpeed() {
    setAudioSpeed(audioSpeedNext(audioSpeed));
  }
  function audioSpeedButton() {
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "audiospeedbtn";
    btn.setAttribute("data-audio-speed", "1");
    btn.textContent = audioSpeedLabel(audioSpeed);
    btn.setAttribute("aria-label", audioSpeedLabel(audioSpeed) +
      ". Activate to change audio playback speed");
    btn.title = "Audio playback speed \u2014 activate to change";
    btn.addEventListener("click", cycleAudioSpeed);
    return btn;
  }
  function wireAudioPlayer(node) {
    if (!node) return null;
    applyAudioSpeed(node, audioSpeed);
    if (typeof node.addEventListener === "function") {
      ["loadedmetadata", "play"].forEach(function (ev) {
        node.addEventListener(ev, function () {
          applyAudioSpeed(node, audioSpeed);
        });
      });
    }
    return audioSpeedButton();
  }
  function wireAudioSpeed() {
    var btn = $("audiospeed-btn");
    if (btn) btn.addEventListener("click", cycleAudioSpeed);
    var rec = $("chat-record-audio");
    if (rec) wireAudioPlayer(rec);
    refreshAudioSpeed();
    window.addEventListener("storage", function (ev) {
      if (ev.key === AUDIO_SPEED_KEY) {
        audioSpeed = audioSpeedChoice(ev.newValue);
        refreshAudioSpeed();
      }
    });
  }

  function wireTextSize() {
    var down = $("textsize-down"), up = $("textsize-up"),
      reset = $("textsize-reset");
    if (!down || !up || !reset) return;
    var choice = storedTextSize();
    applyTextSize(choice);
    function set(next) {
      choice = textSizeChoice(next);
      try { localStorage.setItem(TEXTSIZE_KEY, choice); }
      catch (e) { /* applies for this tab; label stays honest */ }
      applyTextSize(choice);
      preferencesRecord({text_size: choice});
    }
    preferencesAppliers.push(function (prefs) {
      choice = prefs.text_size;
      applyTextSize(choice);
    });
    down.addEventListener("click", function () {
      set(textSizeStep(choice, -1));
    });
    up.addEventListener("click", function () {
      set(textSizeStep(choice, 1));
    });
    reset.addEventListener("click", function () {
      set("default");
    });
    window.addEventListener("storage", function (ev) {
      if (ev.key === TEXTSIZE_KEY) {
        choice = textSizeChoice(ev.newValue);
        applyTextSize(choice);
      }
    });
  }

  /* Panel navigation: every panel joins one open stack.
     Opening a panel (toggle, Home card, overview Open)
     moves focus into it; closing the panel that held
     focus returns focus to its toggle; Escape closes
     the focused/topmost panel (see shortcuts wiring);
     Close panels empties the stack. The stack reconciles
     from the bars' real hidden state after every click,
     so no panel's own toggle/close handler changes. */
  var PANEL_NAV = [
  ["saved", "chat-saved-bar", "chat-saved-toggle", "chat-saved-search", function () { chatSavedOpen = false; renderSaved(); }],
    ["remind", "chat-remind-bar", "chat-remind-toggle", "chat-remind-search", function () { chatRemindersOpen = false; renderReminders(); }],
    ["gallery", "chat-gallery-bar", "chat-gallery-toggle", "chat-gallery-filter", function () { chatGalleryOpen = false; renderGallery(); }],
    ["links", "chat-links-bar", "chat-links-toggle", "chat-links-search", function () { chatLinksOpen = false; renderLinks(); }],
    ["code", "chat-code-bar", "chat-code-toggle", "chat-code-search", function () { chatCodeOpen = false; renderCode(); }],
    ["reactions", "chat-reactions-bar", "chat-reactions-toggle", "chat-reactions-search", function () { chatReactionsOpen = false; renderReactionsPanel(); }],
    ["threads", "chat-threads-bar", "chat-threads-toggle", "chat-threads-search", function () { chatThreadsOpen = false; renderThreadsPanel(); }],
    ["outbox", "chat-outbox-bar", "chat-outbox-toggle", "chat-outbox-search", function () { chatOutboxOpen = false; renderOutboxPanel(); }],
    ["undelivered", "chat-undelivered-bar", "chat-undelivered-toggle", "chat-undelivered-search", function () { chatUndeliveredOpen = false; renderUndeliveredPanel(); }],
    ["edited", "chat-edited-bar", "chat-edited-toggle", "chat-edited-search", function () { chatEditedOpen = false; renderEditedPanel(); }],
    ["quoted", "chat-quoted-bar", "chat-quoted-toggle", "chat-quoted-search", function () { chatQuotedOpen = false; renderQuotedPanel(); }],
    ["voice", "chat-voice-bar", "chat-voice-toggle", "chat-voice-search", function () { chatVoiceOpen = false; renderVoicePanel(); }],
    ["documents", "chat-documents-bar", "chat-documents-toggle", "chat-documents-search", function () { chatDocumentsOpen = false; renderDocumentsPanel(); }],
    ["images", "chat-images-bar", "chat-images-toggle", "chat-images-search", function () { chatImagesOpen = false; renderImagesPanel(); }],
    ["video", "chat-video-bar", "chat-video-toggle", "chat-video-search", function () { chatVideoOpen = false; renderVideoPanel(); }],
    ["home", "chat-home-bar", "chat-home-toggle", "chat-home-search", function () { chatHomeOpen = false; renderHomeOverview(); }],
    ["attachments", "chat-attachments-bar", "chat-attachments-toggle", "chat-attachments-search", function () { chatAttachmentsOpen = false; renderAttachmentsOverview(); }],
    ["activity", "chat-activity-bar", "chat-activity-toggle", "chat-activity-search", function () { chatActivityOpen = false; renderActivityOverview(); }],
    ["pending", "chat-pending-bar", "chat-pending-toggle", "chat-pending-search", function () { chatPendingOpen = false; renderPendingOverview(); }],
    ["marks", "chat-marks-bar", "chat-marks-toggle", "chat-marks-search", function () { chatMarksOpen = false; renderMarksOverview(); }],
    ["conversation", "chat-conversation-bar", "chat-conversation-toggle", "chat-conversation-search", function () { chatConversationOpen = false; renderConversationOverview(); }],
    ["content", "chat-content-bar", "chat-content-toggle", "chat-content-search", function () { chatContentOpen = false; renderContentOverview(); }],
    ["stats", "chat-stats-bar", "chat-stats-toggle", "chat-stats-close", function () { chatStatsOpen = false; renderStats(); }]];
  var panelNavStack = [];
  var panelNavFocusBefore = null;
  function panelNavEntry(key) {
    for (var i = 0; i < PANEL_NAV.length; i++) {
      if (PANEL_NAV[i][0] === key) return PANEL_NAV[i];
    }
    return null;
  }
  function panelNavOpenKeys() {
    var out = [];
    PANEL_NAV.forEach(function (e) {
      var bar = $(e[1]);
      if (bar && !bar.hidden) out.push(e[0]);
    });
    return out;
  }
  function panelNavFocusKey() {
    var a = document.activeElement;
    if (!a) return null;
    for (var i = 0; i < PANEL_NAV.length; i++) {
      var e = PANEL_NAV[i];
      var bar = $(e[1]);
      var focusEl = $(e[3]);
      if ((bar && bar.contains && bar.contains(a)) ||
          a === focusEl) return e[0];
    }
    return null;
  }
  function panelNavSyncButton() {
    var btn = $("chat-panel-close-all");
    if (!btn) return;
    btn.disabled = !panelNavStack.length;
    btn.textContent = panelNavStack.length
      ? "Close panels (" + panelNavStack.length + ")"
      : "Close panels";
    btn.title = panelNavLabel(panelNavStack);
  }
  function panelNavApplyFocus(focus) {
    if (!focus) return;
    var i = focus.indexOf(":");
    var e = panelNavEntry(focus.slice(i + 1));
    if (!e) return;
    var el = $(focus.slice(0, i) === "panel" ? e[3] : e[2]);
    if (el && el.focus) el.focus();
  }
  function panelNavEscape(typing) {
    var r = panelNavEscapeTarget(panelNavStack,
      {typing: typing, focusKey: panelNavFocusKey()});
    if (!r) return false;
    panelNavStack = r.stack;
    var e = panelNavEntry(r.key);
    if (e) e[4]();
    panelNavSyncButton();
    panelNavApplyFocus(r.focus);
    panelDeepLinkSync();
    return true;
  }
  function panelNavCloseAll() {
    if (!panelNavStack.length) return;
    panelNavOpenKeys().forEach(function (key) {
      var e = panelNavEntry(key);
      if (e) e[4]();
    });
    panelNavStack = [];
    panelNavSyncButton();
    panelNavApplyFocus("toggle:home");
    panelDeepLinkSync();
  }
  PANEL_NAV.forEach(function (e) {
    var bar = $(e[1]);
    if (bar && !bar.getAttribute("role")) {
      bar.setAttribute("role", "region");
    }
  });
  /* Panel deep links: the hash mirrors the open stack
     (#/chat/panel/home,pending) — a discrete toggle
     pushes a history entry so Back/Forward step
     through panels, search typing only replaces,
     applying a hash never pushes, and
     the query string is dropped so a credential can
     never ride along in a copied link. Loading or
     pasting such a link opens exactly those panels;
     unknown keys are dropped and the hash normalised.
     The plain Chat nav link (#/chat) closes panels:
     the URL is the truth. */
  var panelDeepLinkApplying = false;
  var msgDeepLinkId = "";
  var msgDeepLinkPending = "";
  var threadDeepLinkId = "";
  var threadDeepLinkPending = "";
  var searchDeepLinkQuery = "";
  var searchDeepLinkFilters = null;
  function searchDeepLinkMirror() {
    var input = $("chat-search");
    searchDeepLinkQuery = input ? input.value : "";
    searchDeepLinkFilters = currentSearchFilters();
    panelDeepLinkSync("replace");
  }
  function searchDeepLinkApplyControls(parsed) {
    var input = $("chat-search");
    if (input) input.value = parsed.query;
    var f = parsed.filters;
    var role = $("chat-search-role");
    if (role) role.value = f.role;
    var media = $("chat-search-media");
    if (media) media.checked = f.media;
    var saved = $("chat-search-saved");
    if (saved) saved.checked = f.saved;
    var pinned = $("chat-search-pinned");
    if (pinned) pinned.checked = f.pinned;
    var when = $("chat-search-date");
    if (when) when.value = f.date;
    var from = $("chat-search-from");
    if (from) from.value = f.from;
    var to = $("chat-search-to");
    if (to) to.value = f.to;
    searchDeepLinkQuery = parsed.query;
    searchDeepLinkFilters = f;
    searchPos = -1;
    applyTranscriptSearch(true);
  }
  function threadDeepLinkPaint() {
    if (typeof threadDeepLinkPending !== "string" ||
        !threadDeepLinkPending) return false;
    var found = null;
    chatTranscript.forEach(function (e) {
      if (e.id === threadDeepLinkPending) found = e;
    });
    if (!found) return false;
    threadDeepLinkPending = "";
    openThread(found);
    return found;
  }
  function msgDeepLinkPaint() {
    if (typeof msgDeepLinkId !== "string" ||
        !msgDeepLinkId) return false;
    var found = null;
    chatTranscript.forEach(function (e) {
      if (e._node) {
        e._node.classList.remove("chat-msg-current");
      }
      if (e.id === msgDeepLinkId && e._node) found = e;
    });
    if (!found) return false;
    expandLongMsg(found);
    found._node.classList.add("chat-msg-current");
    if (msgDeepLinkPending === msgDeepLinkId) {
      msgDeepLinkPending = "";
      if (found._node.scrollIntoView) {
        found._node.scrollIntoView({ block: "center",
          behavior: jumpBehavior() });
      }
    }
    return found;
  }
  function msgDeepLinkSet(id) {
    msgDeepLinkId = msgDeepLinkCleanId(id);
    msgDeepLinkPending = "";
    msgDeepLinkPaint();
    panelDeepLinkSync();
  }
  function panelDeepLinkSync(mode) {
    if (panelDeepLinkApplying) return;
    if (typeof location === "undefined" ||
        typeof history === "undefined") return;
    if (currentView !== "chat") return;
    var want = settingsDeepLinkHash(
      searchDeepLinkHash(panelNavStack,
        msgDeepLinkId, threadDeepLinkId,
        searchDeepLinkQuery, searchDeepLinkFilters),
      settingsDeepLinkSection);
    var chatLink = document.querySelector(
      '.nav-link[data-view="chat"]');
    if (chatLink) chatLink.setAttribute("href", want);
    hashHistoryWrite(want, mode || "navigate");
  }
  function panelDeepLinkApply() {
    var wasApplying = hashHistoryApplying;
    hashHistoryApplying = true;
    try { panelDeepLinkApplyHash(); }
    finally { hashHistoryApplying = wasApplying; }
  }
  function panelDeepLinkApplyHash() {
    if (typeof location === "undefined") return;
    var parsed = panelDeepLinkParse(location.hash);
    if (parsed.view !== "chat") return;
    var msgParsed = msgDeepLinkParse(location.hash);
    var threadParsed =
      threadDeepLinkParse(location.hash);
    var searchParsed =
      searchDeepLinkParse(location.hash);
    var target = parsed.panels;
    if (!(panelDeepLinkSame(target, panelNavOpenKeys()) &&
        panelDeepLinkSame(target, panelNavStack))) {
    panelDeepLinkApplying = true;
    try {
      panelNavOpenKeys().forEach(function (key) {
        if (target.indexOf(key) < 0) {
          var e = panelNavEntry(key);
          var t = e && $(e[2]);
          if (t) t.click();
        }
      });
      target.forEach(function (key) {
        if (panelNavOpenKeys().indexOf(key) < 0) {
          var e = panelNavEntry(key);
          var t = e && $(e[2]);
          if (t) t.click();
        }
      });
    } finally {
      panelDeepLinkApplying = false;
    }
    panelNavStack = panelNavSync(target,
      panelNavOpenKeys());
    panelNavSyncButton();
    if (panelNavStack.length) {
      panelNavApplyFocus("panel:" +
        panelNavStack[panelNavStack.length - 1]);
    }
    }
    msgDeepLinkId = msgParsed.msg;
    msgDeepLinkPending = msgParsed.msg;
    var msgFound = msgDeepLinkPaint();
    if (msgParsed.msgDropped) {
      toast(msgDeepLinkInvalidText(), "err");
    } else if (msgParsed.msg && !msgFound) {
      toast(msgDeepLinkMissingText(), "err");
    } else if (msgFound && msgFound.deleted) {
      toast("That message was deleted.", "err");
    }
    if (threadParsed.thread) {
      threadDeepLinkId = threadParsed.thread;
      threadDeepLinkPending = threadParsed.thread;
      if (!threadDeepLinkPaint()) {
        openThread({ id: threadParsed.thread });
        toast(threadDeepLinkMissingText(), "err");
      }
    } else {
      if (threadDeepLinkId) closeThread();
      threadDeepLinkId = "";
      threadDeepLinkPending = "";
      if (threadParsed.threadDropped) {
        toast(threadDeepLinkInvalidText(), "err");
      }
    }
    var searchInputNow = $("chat-search");
    if (!searchDeepLinkSame(
        searchInputNow ? searchInputNow.value : "",
        currentSearchFilters(),
        searchParsed.query, searchParsed.filters)) {
      panelDeepLinkApplying = true;
      try {
        searchDeepLinkApplyControls(searchParsed);
      } finally {
        panelDeepLinkApplying = false;
      }
    }
    if (searchParsed.searchDropped) {
      toast(searchDeepLinkInvalidText(), "err");
    }
    panelDeepLinkSync("replace");
  }
  panelNavStack = panelNavSync([], panelNavOpenKeys());
  panelNavSyncButton();
  var panelNavCloseAllBtn = $("chat-panel-close-all");
  if (panelNavCloseAllBtn) {
    panelNavCloseAllBtn.addEventListener("click",
      panelNavCloseAll);
  }
  document.addEventListener("click", function () {
    panelNavFocusBefore = panelNavFocusKey();
  }, true);
  document.addEventListener("click", function () {
    var r = panelNavReconcile(panelNavStack,
      panelNavOpenKeys(), panelNavFocusBefore);
    panelNavStack = r.stack;
    panelNavFocusBefore = null;
    panelNavSyncButton();
    panelNavApplyFocus(r.focus);
    panelDeepLinkSync();
  });
  /* Keyboard shortcuts: Ctrl/Cmd+K focuses transcript search,
   * Ctrl/Cmd+/ (or ? outside text fields) toggles the shortcuts
   * list, and Escape closes only the topmost open layer.
   * Local handlers (slash, emoji, lightbox, search) run first
   * and preventDefault, so this document listener never
   * double-closes. Enter sends / Shift+Enter newline in the
   * composer are untouched. */
  var shortcutsReturnFocus = null;
  function shortcutsOpen() {
    return !$("shortcuts-modal").hidden;
  }
  function renderShortcutsList() {
    var list = $("shortcuts-list");
    list.textContent = "";
    SHORTCUT_BINDINGS.forEach(function (pair) {
      var dt = document.createElement("dt");
      var kbd = document.createElement("kbd");
      kbd.textContent = pair[0];
      dt.appendChild(kbd);
      var dd = document.createElement("dd");
      dd.textContent = pair[1];
      list.appendChild(dt);
      list.appendChild(dd);
    });
  }
  function setShortcutsOpen(open) {
    var modal = $("shortcuts-modal");
    if (open === !modal.hidden) return;
    if (open) {
      renderShortcutsList();
      shortcutsReturnFocus = document.activeElement;
      modal.hidden = false;
      $("shortcuts-btn").setAttribute("aria-expanded", "true");
      $("shortcuts-close").focus();
    } else {
      modal.hidden = true;
      $("shortcuts-btn").setAttribute("aria-expanded", "false");
      if (shortcutsReturnFocus &&
          document.contains(shortcutsReturnFocus)) {
        shortcutsReturnFocus.focus();
      }
      shortcutsReturnFocus = null;
    }
  }
  function lightboxIsOpen() {
    var box = $("chat-lightbox");
    return !!(box && !box.hidden);
  }
  function wireShortcuts() {
    $("shortcuts-btn").addEventListener("click", function () {
      setShortcutsOpen(!shortcutsOpen());
    });
    $("shortcuts-close").addEventListener("click", function () {
      setShortcutsOpen(false);
    });
    $("shortcuts-modal").addEventListener("click", function (ev) {
      if (ev.target === $("shortcuts-modal")) {
        setShortcutsOpen(false);
      }
    });
    document.addEventListener("keydown", function (ev) {
      if (ev.defaultPrevented) return;
      var target = ev.target || {};
      var typing = shortcutTypingTarget(target.tagName,
        target.isContentEditable);
      var settingsOpen = !$("settings-modal").hidden;
      var overlay = shortcutsOpen() || settingsOpen ||
        lightboxIsOpen();
      var action = shortcutAction(ev, {
        typing: typing,
        composing: !!ev.isComposing,
        overlay: overlay,
        blocked: settingsOpen || lightboxIsOpen()
      });
      if (!action) return;
      if (action === "search") {
        ev.preventDefault();
        if (currentView !== "chat") {
          location.hash = searchDeepLinkHash(
            panelNavStack, msgDeepLinkId,
            threadDeepLinkId, searchDeepLinkQuery,
            searchDeepLinkFilters);
        }
        var search = $("chat-search");
        search.focus();
        search.select();
        return;
      }
      if (action === "help") {
        ev.preventDefault();
        setShortcutsOpen(!shortcutsOpen());
        return;
      }
      /* Escape: close only the topmost layer. Slash, emoji,
       * lightbox and search-input Escape already ran locally
       * and prevented default, so they never reach here. */
      if (shortcutsOpen()) {
        ev.preventDefault();
        setShortcutsOpen(false);
      } else if (settingsOpen) {
        ev.preventDefault();
        closeSettings();
      } else if (lightboxIsOpen()) {
        ev.preventDefault();
        closeLightbox();
      } else if (emojiState.open) {
        ev.preventDefault();
        emojiSetOpen(false, true);
      } else if (panelNavEscape(typing)) {
        ev.preventDefault();
      } else if (!$("chat-reply-bar").hidden) {
        ev.preventDefault();
        clearReply();
      } else if (!typing && $("chat-search").value) {
        ev.preventDefault();
        clearTranscriptSearch();
      }
    });
  }


  /* Install prompt: capture the browser's offer instead
   * of discarding it, show Install Devon only while the
   * offer is real, prompt on the user's click, name the
   * outcome, and hide for good once installed. */
  var installOffer = null;
  var installDone = false;
  var installPrompting = false;
  function syncInstallButton() {
    var btn = $("install-btn");
    if (!btn) return;
    var standalone = false;
    try {
      standalone = !!(
        (window.matchMedia &&
         window.matchMedia(
           "(display-mode: standalone)").matches) ||
        window.navigator.standalone === true);
    } catch (e) { standalone = false; }
    var plan = installPromptPlan({
      offered: !!installOffer,
      standalone: standalone,
      installed: installDone,
      prompting: installPrompting
    });
    btn.hidden = !plan.show;
  }
  function wireInstallPrompt() {
    window.addEventListener("beforeinstallprompt",
      function (ev) {
        ev.preventDefault();
        installOffer = ev;
        syncInstallButton();
      });
    window.addEventListener("appinstalled",
      function () {
        installDone = true;
        installOffer = null;
        syncInstallButton();
        toast(installOutcomePlan("accepted"), "ok");
      });
    var btn = $("install-btn");
    if (btn) btn.addEventListener("click", function () {
      if (!installOffer || installPrompting) {
        syncInstallButton();
        return;
      }
      var offer = installOffer;
      installPrompting = true;
      syncInstallButton();
      try {
        offer.prompt();
      } catch (e) {
        installPrompting = false;
        installOffer = null;
        syncInstallButton();
        return;
      }
      Promise.resolve(offer.userChoice)
        .then(function (choice) {
          installPrompting = false;
          installOffer = null;
          if (choice && choice.outcome === "accepted")
            installDone = true;
          syncInstallButton();
          var line = installOutcomePlan(
            choice && choice.outcome);
          if (line) toast(line,
            choice.outcome === "accepted" ? "ok" : "");
        })
        .catch(function () {
          installPrompting = false;
          installOffer = null;
          syncInstallButton();
        });
    });
    syncInstallButton();
  }

  /* ── boot ─────────────────────────────────────────────────── */

  wireTheme();
  wireTextSize();
  wireAudioSpeed();
  wireOnePlay();
  wireMediaSession();
  wireShortcuts();
  wireInstallPrompt();
  ensureMediaWorker();
  trapModalTab($("settings-modal"));
  trapModalTab($("shortcuts-modal"));
  loadChatState();
  announceNewMessages();
  restoreDraft();
  applyShareIn();
  growComposer();
  refreshCharCount();
  wireUnread();
  if (chatTranscript.length) {
    renderChatAll();
  } else {
    chatAdd("devon", "Hi — I'm Devon, the real one: same memory, settings " +
      "and commands as chat. Open Settings, enter my API address and " +
      "owner token, then say something — or try /menu.", false);
  }
  loadOutbox();
  ensureQueuedEntries();
  recoverSending();
  if (outbox.length) renderChatAll();
  scheduleOutbox(0);
  scheduleConsolePoll(); /* drain replies + sync other devices */
  syncTranscript();
  route();
  scheduleStatus();
  scheduleViewRefresh();
  if (settings.apiBase || settings.mode === "proxy") {
    testConnection(false);
  } else {
    setConn("bad", "Not connected — open Settings and enter Devon's API address and token.");
  }
})();
