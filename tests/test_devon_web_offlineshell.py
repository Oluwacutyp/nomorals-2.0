"""Devon web offline app shell.

Before: both UIs were installable and queued sends/drafts offline,
but the service worker only proxied media and cached nothing, and
the Vercel UI only registered it in proxy mode when media streamed.
Opening installed Devon with no connection (or reloading on a
flaky one) gave the browser error page -- the offline outbox could
not even be reached.

After: both workers precache the secret-free app shell, serve it
network-first (fresh online, cached offline), register at boot in
both UIs, and never cache API/media/credentialed/cross-origin or
non-GET traffic; share-in words never ride a cache key.
"""
import json
import pathlib
import shutil
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
SW = (ROOT / "web/vercel/media-sw.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
CONSOLE_SW = web_mod._MEDIA_SW_JS

HARNESS = r"""
const configs = JSON.parse(process.argv[1]);
async function run(cfg) {
  const handlers = {};
  const stores = new Map();
  let online = true, fresh = "";
  const mediaSeen = [];
  function cacheFor(name) {
    if (!stores.has(name)) stores.set(name, new Map());
    const map = stores.get(name);
    return {
      put: async (key, resp) => {
        map.set(String(key.url || key), await resp.clone().text());
      },
      match: async (key) => {
        const body = map.get(String(key.url || key));
        return body === undefined ? undefined : new Response(body);
      },
    };
  }
  global.self = {
    location: { origin: cfg.origin },
    addEventListener: (name, fn) => { handlers[name] = fn; },
    skipWaiting: async () => {},
    clients: { claim: async () => {} },
  };
  global.caches = {
    open: async (name) => cacheFor(name),
    keys: async () => Array.from(stores.keys()),
    delete: async (name) => stores.delete(name),
    match: async (key) => {
      for (const name of stores.keys()) {
        const hit = await cacheFor(name).match(key);
        if (hit) return hit;
      }
      return undefined;
    },
  };
  global.fetch = async (input) => {
    const url = new URL(typeof input === "string" ? input : input.url,
                        cfg.origin);
    if (url.pathname === cfg.mediaPath) {
      mediaSeen.push(input.headers.get(cfg.tokenHeader));
      return new Response("media-bytes");
    }
    if (!online) throw new Error("offline");
    return new Response("body:" + url.pathname + fresh);
  };
  new Function(cfg.source)();
  async function fire(name, event) {
    let waited = Promise.resolve();
    handlers[name](Object.assign(
      { waitUntil: (p) => { waited = Promise.resolve(p); } }, event));
    await waited;
  }
  async function request(path, opts) {
    opts = opts || {};
    let responded = null;
    const url = path.startsWith("http") ? path : cfg.origin + path;
    const req = opts.mode === "navigate" ? {
      url, method: opts.method || "GET", mode: "navigate",
      headers: new Headers(opts.headers || {}),
    } : new Request(url, { method: opts.method || "GET",
                            headers: opts.headers || {} });
    handlers.fetch({ request: req,
                     respondWith: (p) => { responded = Promise.resolve(p); } });
    if (!responded) return { intercepted: false };
    const resp = await responded;
    return { intercepted: true, status: resp.status,
             body: await resp.text() };
  }
  stores.set("devon-shell-v0", new Map([["old", "old"]]));
  stores.set("someone-elses", new Map([["keep", "keep"]]));
  await fire("install", {});
  await fire("activate", {});
  const keysAfterActivate = Array.from(stores.keys()).sort();
  online = false;
  const offlineNav = await request(
    cfg.startPath + "?title=secretwords&text=hello",
    { mode: "navigate" });
  const offlineAsset = await request(cfg.assetPath);
  const offlineApi = await request(cfg.apiPath);
  const postShell = await request(cfg.startPath, { method: "POST" });
  const crossOrigin = await request("https://example.com" + cfg.startPath);
  const credentialed = await request(cfg.assetPath, {
    headers: { Authorization: "Bearer nope",
               "X-Console-Token": "nope" } });
  online = true; fresh = ":fresh";
  const onlineNav = await request(cfg.startPath, { mode: "navigate" });
  online = false; fresh = "";
  const offlineAfterFresh = await request(cfg.startPath,
                                          { mode: "navigate" });
  handlers.message({ data: { type: cfg.tokenType, token: "tok123" } });
  const media = await request(cfg.mediaPath + "?id=abc");
  const allKeys = [];
  for (const map of stores.values()) allKeys.push(...map.keys());
  return { keysAfterActivate, offlineNav, offlineAsset, offlineApi,
           postShell, crossOrigin, credentialed, onlineNav,
           offlineAfterFresh, media, mediaSeen,
           allKeys: allKeys.sort() };
}
(async () => {
  const out = [];
  for (const cfg of configs) out.push(await run(cfg));
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""

CONFIGS = [
    {
        "source": SW,
        "origin": "https://devon.example",
        "startPath": "/",
        "assetPath": "/app.js",
        "apiPath": "/api/console/poll",
        "mediaPath": "/api/console/media",
        "tokenType": "devon-media-token",
        "tokenHeader": "Authorization",
    },
    {
        "source": CONSOLE_SW,
        "origin": "https://console.example",
        "startPath": "/console",
        "assetPath": "/console/manifest.webmanifest",
        "apiPath": "/console/poll",
        "mediaPath": "/console/media",
        "tokenType": "devon-console-media-token",
        "tokenHeader": "X-Console-Token",
    },
]


@unittest.skipUnless(shutil.which("node"), "node required")
class OfflineShellTests(unittest.TestCase):
    def test_shell_served_offline_nothing_else_cached(self):
        proc = subprocess.run(
            ["node", "-e", HARNESS, json.dumps(CONFIGS)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(len(results), 2)
        for cfg, out in zip(CONFIGS, results):
            with self.subTest(start=cfg["startPath"]):
                # Old shell caches pruned, foreign caches kept.
                self.assertNotIn("devon-shell-v0",
                                 out["keysAfterActivate"])
                self.assertIn("someone-elses",
                              out["keysAfterActivate"])
                # Installed app opens offline, share words stripped.
                self.assertTrue(out["offlineNav"]["intercepted"])
                self.assertEqual(
                    out["offlineNav"]["body"],
                    "body:" + cfg["startPath"])
                self.assertEqual(
                    out["offlineAsset"]["body"],
                    "body:" + cfg["assetPath"])
                # Nothing but the shell is intercepted.
                for name in ("offlineApi", "postShell",
                             "crossOrigin", "credentialed"):
                    self.assertFalse(out[name]["intercepted"], name)
                # Network-first: fresh online wins, then is the
                # copy served offline.
                self.assertEqual(
                    out["onlineNav"]["body"],
                    "body:" + cfg["startPath"] + ":fresh")
                self.assertEqual(
                    out["offlineAfterFresh"]["body"],
                    "body:" + cfg["startPath"] + ":fresh")
                # Media proxy behaviour unchanged.
                self.assertEqual(out["media"]["body"], "media-bytes")
                expected = ("Bearer tok123"
                            if cfg["tokenHeader"] == "Authorization"
                            else "tok123")
                self.assertEqual(out["mediaSeen"], [expected])
                # Cache keys are bare shell paths: no query, no
                # shared words, no API/media entries.
                for key in out["allKeys"]:
                    self.assertNotIn("?", key)
                    self.assertNotIn("secretwords", key)
                    self.assertNotIn("media", key)
                    self.assertNotIn("poll", key)

    def test_worker_registered_at_boot_both_uis(self):
        # Vercel: boot registers regardless of direct/proxy mode.
        self.assertIn("ensureMediaWorker();", JS)
        self.assertNotIn('settings.mode !== "proxy"', JS)
        # Console: boot registers too, not only on first stream.
        self.assertIn("ensureMediaWorker();", CONSOLE)


if __name__ == "__main__":
    unittest.main()
