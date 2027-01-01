"""Devon console transcript parity: console page matches Vercel UI.

Before: the console-port page kept only a tab-session text log
(sessionStorage ``devon.console.log``) with media reduced to a
``[kind: name]`` placeholder — a new tab or browser restart lost the
conversation, and restored media never re-fetched even inside its
TTL, while the Vercel UI persisted a validated transcript with media
descriptors in localStorage.

After: validated history persists in localStorage (text plus opaque
media descriptors only — never the token, never a server path; the
legacy tab log migrates once), reload/new tab restores and re-fetches
media header-only inside the TTL, expired media and undelivered
sends render honestly, locked media retries after token entry,
dropped parts stay transient, and clear is local-only. Per-tab
session cursor and header-only auth are unchanged.
"""
import json
import pathlib
import shutil
import subprocess
import tempfile
import time
import unittest
import urllib.error
import urllib.request

from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter

CONSOLE_SECRET = "console-" + "secret-value"

HARNESS = r"""
"use strict";
const fs = require("fs");
const scenario = process.argv[2];
const pageScript = fs.readFileSync(process.argv[3], "utf8");

function storage(seed) {
  const map = new Map(Object.entries(seed || {}));
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
    _map: map,
  };
}
class El {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase();
    this.children = []; this.className = ""; this._text = "";
    this.hidden = false; this.value = ""; this.controls = false;
  }
  set textContent(v) { this._text = String(v); this.children = []; }
  get textContent() {
    return this._text + this.children.map((c) => c.textContent).join("");
  }
  set innerHTML(v) { if (v === "") { this.children = []; this._text = ""; } }
  appendChild(c) { this.children.push(c); return c; }
  setAttribute(k, v) { (this._attrs = this._attrs || {})[k] = String(v); }
  removeAttribute(k) { if (this._attrs) delete this._attrs[k]; }
  querySelectorAll() { return []; }
  focus() {}
  addEventListener() {}
  requestSubmit() {}
}
const ids = {};
["log", "meta", "tokenbox", "token", "savetoken", "clear",
 "clearall", "f", "replybar", "replytext", "replycancel",
 "search", "searchprev", "searchnext", "searchclear",
 "searchstatus", "emojibtn", "emojibox", "emojisearch",
 "emojirecent", "emojigrid", "emojinote",
 "shortcutsbtn", "shortcutsmodal", "shortcutslist",
 "shortcutsclose",
 "text", "send"].forEach((id) => { ids[id] = new El("div"); });
ids.shortcutsmodal.hidden = true;
ids.replybar.hidden = true;
ids.tokenbox.hidden = true;
global.document = {
  getElementById: (id) => ids[id],
  createElement: (tag) => new El(tag),
  createTextNode: (t) => {
    const e = new El("#text"); e._text = String(t); return e;
  },
  addEventListener() {},
  body: { scrollHeight: 0 },
};
global.window = { scrollTo() {}, addEventListener() {} };
// Clear-this-browser/everywhere confirm first (audit30/32);
// harness scenarios that click clear mean to confirm.
global.confirm = () => true;
global.setInterval = () => 0;
const realSetTimeout = setTimeout;
global.setTimeout = (fn, ms, ...a) =>
  (ms > 100 ? 0 : realSetTimeout(fn, ms, ...a));
global.URL.createObjectURL = () => "blob:fake";

const calls = [];
let tokenForLocked = false;
global.fetch = (url, opts) => {
  opts = opts || {};
  calls.push({ url: String(url), headers: opts.headers || {} });
  const json = (status, body) => Promise.resolve({
    ok: status < 300, status,
    json: () => Promise.resolve(body),
    blob: () => Promise.resolve({}),
  });
  const u = String(url);
  if (u.startsWith("/console/media?id=good1")) return json(200, {});
  if (u.startsWith("/console/media?id=old1")) return json(410, {});
  if (u.startsWith("/console/media?id=locked1")) {
    return (opts.headers && opts.headers["X-Console-Token"])
      ? json(200, {}) : json(403, { error: "bad_token" });
  }
  if (u.startsWith("/console/parts")) return json(200, { parts: [], dropped: 2 });
  if (u.startsWith("/console/typing")) return json(200, { typing: false });
  if (u.startsWith("/console/message")) return json(500, { error: "boom" });
  return json(404, { error: "nope" });
};

if (scenario === "restore") {
  global.localStorage = storage({
    "devon.console.transcript.v1": JSON.stringify([
      { role: "you", text: "hi devon" },
      { role: "devon", text: "[image: a.png]",
        media: { id: "good1", kind: "image", name: "a.png",
                 caption: "cap", mime: "image/png",
                 path: "/secret/server/path.png", token: "leak-me" } },
      { role: "devon", text: "[document: b.pdf]",
        media: { id: "old1", kind: "document", name: "b.pdf",
                 caption: "", mime: "application/pdf" } },
      { role: "evil", text: "forged" },
      { role: "devon", text: 123 },
      { role: "devon", text: "bad media",
        media: { id: "../etc/passwd", kind: "image" } },
    ]),
  });
  global.sessionStorage = storage({ "devon.console.token": "tok123" });
} else if (scenario === "locked") {
  global.localStorage = storage({
    "devon.console.transcript.v1": JSON.stringify([
      { role: "devon", text: "[image: c.png]",
        media: { id: "locked1", kind: "image", name: "c.png",
                 caption: "", mime: "image/png" } },
    ]),
  });
  global.sessionStorage = storage({});
} else if (scenario === "migrate") {
  global.localStorage = storage({});
  global.sessionStorage = storage({
    "devon.console.log": JSON.stringify([["you", "old q"],
                                          ["devon", "old a"]]),
  });
}

eval(pageScript);

const tick = () => new Promise((r) => setTimeout(r, 30));
(async () => {
  await tick(); await tick();
  const out = { calls, logText: ids.log.textContent,
                tokenboxHidden: ids.tokenbox.hidden };
  if (scenario === "restore") {
    ids.text.value = "are you there";
    ids.f.onsubmit({ preventDefault() {} });
    await tick(); await tick();
    out.afterSendLog = ids.log.textContent;
    out.saved = global.localStorage.getItem("devon.console.transcript.v1");
    out.outbox = global.localStorage.getItem("devon.console.outbox.v1");
    ids.clear.onclick();
    out.afterClearSaved =
      global.localStorage.getItem("devon.console.transcript.v1");
    out.afterClearLog = ids.log.textContent;
    out.meta = ids.meta.textContent;
  }
  if (scenario === "locked") {
    out.lockedLog = ids.log.textContent;
    ids.token.value = "tok999";
    ids.savetoken.onclick();
    await tick(); await tick();
    out.afterTokenLog = ids.log.textContent;
    out.callsAfter = calls;
    out.tokenInLocal = JSON.stringify(
      [...global.localStorage._map.values()]).includes("tok999");
  }
  if (scenario === "migrate") {
    out.saved = global.localStorage.getItem("devon.console.transcript.v1");
  }
  console.log(JSON.stringify(out));
})();
"""


def _run_page(scenario):
    page = web_mod._CONSOLE_PAGE
    script = page.split("<script>", 1)[1].split("</script>", 1)[0]
    with tempfile.TemporaryDirectory() as tmp:
        harness = pathlib.Path(tmp) / "harness.js"
        page_js = pathlib.Path(tmp) / "page.js"
        harness.write_text(HARNESS)
        page_js.write_text(script)
        proc = subprocess.run(
            ["node", str(harness), scenario, str(page_js)],
            capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        raise AssertionError(f"node harness failed: {proc.stderr[:2000]}")
    return json.loads(proc.stdout.strip().splitlines()[-1])


@unittest.skipUnless(shutil.which("node"), "node not available")
class ConsoleTranscriptPageTests(unittest.TestCase):
    def test_restore_refetches_media_and_drops_forged_entries(self):
        out = _run_page("restore")
        self.assertIn("hi devon", out["logText"])
        self.assertNotIn("forged", out["logText"])
        # Expired media is honest, dropped parts are transient text.
        self.assertIn("expired or is no longer available", out["logText"])
        self.assertIn("2 earlier reply part(s) expired", out["logText"])
        media_calls = [c for c in out["calls"]
                       if c["url"].startswith("/console/media")]
        self.assertEqual(len(media_calls), 2)  # good + old, not bad id
        for call in media_calls:
            self.assertEqual(call["headers"].get("X-Console-Token"),
                             "tok123")
            self.assertNotIn("tok123", call["url"])
            self.assertNotIn("token=", call["url"])

    def test_undelivered_send_persists_labelled_without_leaks(self):
        # A 500 is retryable: the send queues in the offline
        # outbox (visible, persisted) instead of dying
        # undelivered; final refusals still land undelivered.
        out = _run_page("restore")
        self.assertIn(
            "Queued — will send when Devon is reachable: "
            "are you there", out["afterSendLog"])
        self.assertIn("Cancel queued", out["afterSendLog"])
        outbox = json.loads(out["outbox"])
        self.assertEqual(len(outbox), 1)
        self.assertEqual(
            outbox[0]["payload"]["text"], "are you there")
        self.assertTrue(outbox[0]["client_id"])
        self.assertNotIn("tok123", out["outbox"])
        saved = out["saved"]
        self.assertIsNotNone(saved)
        self.assertNotIn("/secret/server/path.png", saved)
        self.assertNotIn("leak-me", saved)
        self.assertNotIn("tok123", saved)
        entries = json.loads(saved)
        self.assertTrue(any(e.get("queued") for e in entries))
        media = [e["media"] for e in entries if e.get("media")]
        self.assertEqual({m["id"] for m in media}, {"good1", "old1"})
        for descriptor in media:
            self.assertEqual(
                set(descriptor),
                {"id", "kind", "name", "caption", "mime"})
        # Dropped-parts note never persisted (would duplicate on reload).
        self.assertNotIn("earlier reply part", saved)

    def test_clear_is_local_only(self):
        out = _run_page("restore")
        # Synced history clears; a queued send is never
        # silently dropped by a clear — it stays queued.
        kept = json.loads(out["afterClearSaved"])
        self.assertEqual(
            [e["text"] for e in kept], ["are you there"])
        self.assertTrue(kept[0].get("queued"))
        self.assertIn("Queued —", out["afterClearLog"])
        self.assertNotIn("hi devon", out["afterClearLog"])
        self.assertIn("Cleared in this browser only", out["meta"])
        self.assertIn("memory and session are untouched", out["meta"])

    def test_locked_media_retries_after_token_entry(self):
        out = _run_page("locked")
        self.assertIn("Media locked", out["lockedLog"])
        self.assertFalse(out["tokenboxHidden"])
        self.assertNotIn("Media locked", out["afterTokenLog"])
        self.assertNotIn("Media unavailable", out["afterTokenLog"])
        media_calls = [c for c in out["callsAfter"]
                       if c["url"].startswith("/console/media")]
        self.assertEqual(len(media_calls), 2)
        self.assertNotIn("X-Console-Token", media_calls[0]["headers"])
        self.assertEqual(media_calls[1]["headers"].get("X-Console-Token"),
                         "tok999")
        self.assertFalse(out["tokenInLocal"])

    def test_legacy_tab_log_migrates_once(self):
        out = _run_page("migrate")
        self.assertIn("old q", out["logText"])
        self.assertIn("old a", out["logText"])
        entries = json.loads(out["saved"])
        self.assertEqual([e["text"] for e in entries], ["old q", "old a"])


class ConsoleTranscriptServeTests(unittest.TestCase):
    def setUp(self):
        self.adapter = WebAdapter(host="127.0.0.1", port=0,
                                  token=CONSOLE_SECRET)
        self.assertTrue(self.adapter.start(lambda message: None))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not self.adapter.port:
            time.sleep(0.05)
        self.addCleanup(self.adapter.stop)
        self.base = f"http://127.0.0.1:{self.adapter.port}"

    def test_page_serves_transcript_parity_secret_free(self):
        req = urllib.request.Request(f"{self.base}/console")
        with urllib.request.urlopen(req, timeout=5) as resp:
            body = resp.read().decode()
            headers = resp.headers
        self.assertIn("devon.console.transcript.v1", body)
        self.assertIn("localStorage", body)
        self.assertIn("Clear this browser", body)
        self.assertIn("Clear everywhere", body)
        self.assertIn("Undelivered", body)
        self.assertIn("devon.console.session", body)  # per-tab cursor
        self.assertIn("sessionStorage", body)
        self.assertNotIn(CONSOLE_SECRET, body)
        self.assertNotIn("?token=", body)
        self.assertIn("no-store", headers.get("Cache-Control", ""))


if __name__ == "__main__":
    unittest.main()
