"""Devon web favourite-places sync coherence.

Before: favourite pinned places lived in one
browser's localStorage only — a second device
started its own list, and unpinning on one
device changed nothing on the other.
After: places sync through Devon as canonical
hashes only (labels rebuilt per device from the
breadcrumb trail), ride every transcript sync,
pin/unpin via POST /console/favourites in both
UIs, queue offline in the browser and flush
when Devon answers, and merge a browser's
pre-sync local pins on first sync without
evicting a synced pin (overflow stays in that
browser, named). The server re-validates the
exact deep-link grammar, so search words,
claimed labels or credential-shaped segments
refuse and are never stored. Cap twelve with
honest refusal; clear-everywhere keeps places.
Landed not live.
"""
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import time
import types
import unittest
import urllib.error
import urllib.request
from unittest import mock

from nomorals.api.server import (
    DEFAULT_PRINCIPAL, OWNER_PRINCIPAL, APIServer)
from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
SECRET = "favsync-secret-token"

DEPS = ["panel-nav", "panel-deeplink",
        "msg-deeplink", "thread-deeplink",
        "search-deeplink", "view-deeplink",
        "settings-deeplink", "browser-deeplink",
        "pair-deeplink", "status-deeplink",
        "breadcrumbs", "recents", "favourites"]


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


def _http(method, url, body=None, headers=None):
    data = json.dumps(body).encode() \
        if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json",
                 **(headers or {})})
    try:
        with urllib.request.urlopen(
                req, timeout=5) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


class FavouriteSyncHttpTests(unittest.TestCase):
    def _started(self, **kw):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token=SECRET,
            **kw)
        self.assertTrue(adapter.start(
            lambda m: adapter.send(m.chat, "ok")))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline \
                and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter

    def _fav(self, adapter, hash_, pinned=True,
             **extra):
        return _http(
            "POST",
            f"http://127.0.0.1:{adapter.port}"
            "/console/favourites",
            {"hash": hash_, "pinned": pinned, **extra},
            {"X-Console-Token": SECRET})

    def test_pin_syncs_newest_first_unpin_idempotent(
            self):
        adapter = self._started()
        for hash_ in ("#/chat/panel/home,pending",
                      "#/status/part/tools"):
            status, raw = self._fav(adapter, hash_)
            self.assertEqual(status, 200, raw)
            self.assertTrue(json.loads(raw)["pinned"])
        # Newest pinned first, hashes only, rides
        # every transcript sync from any cursor.
        self.assertEqual(
            adapter.transcript()["favourites"],
            ["#/status/part/tools",
             "#/chat/panel/home,pending"])
        self.assertEqual(
            adapter.transcript(after=99)["favourites"],
            adapter.transcript()["favourites"])
        # Re-pin idempotent, order kept.
        status, raw = self._fav(
            adapter, "#/chat/panel/home,pending")
        self.assertTrue(
            json.loads(raw)["already_pinned"])
        self.assertEqual(
            adapter.transcript()["favourites"][0],
            "#/status/part/tools")
        # Claimed label never rides along.
        status, raw = self._fav(
            adapter, "#/browser/session/My%20Session",
            label="Forged label")
        self.assertEqual(status, 200, raw)
        self.assertNotIn("Forged", raw.decode())
        # Unpin, then re-unpin idempotent.
        status, raw = self._fav(
            adapter, "#/status/part/tools",
            pinned=False)
        self.assertFalse(json.loads(raw)["pinned"])
        status, raw = self._fav(
            adapter, "#/status/part/tools",
            pinned=False)
        self.assertTrue(
            json.loads(raw)["already_unpinned"])
        self.assertEqual(
            adapter.transcript()["favourites"],
            ["#/browser/session/My%20Session",
             "#/chat/panel/home,pending"])

    def test_invalid_search_credential_and_cap(self):
        adapter = self._started()
        for bad in ("#/chat/search/secretwords",
                    "#/bogus",
                    "#/chat/panel/bogus",
                    "#/browser/session/token%3Aabc",
                    "#/pair/account/whatsapp~"
                    "%2B2348012345678",
                    "#/chat?token=" + SECRET,
                    "https://example.com/#/chat"):
            status, raw = self._fav(adapter, bad)
            self.assertEqual(
                (status, json.loads(raw)["code"]),
                (400, "invalid_favourite"), bad)
            self.assertNotIn(SECRET, raw.decode())
            self.assertNotIn("secretwords",
                             raw.decode())
        self.assertEqual(
            adapter.transcript()["favourites"], [])
        # Non-bool pinned / bad token refuse.
        status, raw = _http(
            "POST",
            f"http://127.0.0.1:{adapter.port}"
            "/console/favourites",
            {"hash": "#/chat", "pinned": "yes"},
            {"X-Console-Token": SECRET})
        self.assertEqual(
            (status, json.loads(raw)["code"]),
            (400, "invalid_pinned"))
        status, _raw = _http(
            "POST",
            f"http://127.0.0.1:{adapter.port}"
            "/console/favourites",
            {"hash": "#/chat", "pinned": True},
            {"X-Console-Token": "wrong"})
        self.assertEqual(status, 403)
        # Cap refusal names the bound, evicts none.
        with mock.patch.object(
                web_mod, "_MAX_FAVOURITES", 1):
            status, _raw = self._fav(adapter, "#/chat")
            self.assertEqual(status, 200)
            status, raw = self._fav(
                adapter, "#/status")
            self.assertEqual(
                (status, json.loads(raw)["code"]),
                (409, "favourites_limit_reached"))
            self.assertEqual(
                adapter.transcript()["favourites"],
                ["#/chat"])

    def test_persist_restart_and_clear_keeps(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(transcript_dir=tmp)
            status, _raw = self._fav(
                adapter, "#/pair/account/"
                         "whatsapp~personal")
            self.assertEqual(status, 200)
            adapter.stop()
            again = WebAdapter(
                host="127.0.0.1", port=0, token=SECRET,
                transcript_dir=tmp)
            self.assertEqual(
                again.transcript()["favourites"],
                ["#/pair/account/whatsapp~personal"])
            # Places are not messages: clearing the
            # transcript everywhere keeps them.
            again.clear_transcript()
            self.assertEqual(
                again.transcript()["favourites"],
                ["#/pair/account/whatsapp~personal"])
            third = WebAdapter(
                host="127.0.0.1", port=0, token=SECRET,
                transcript_dir=tmp)
            self.assertEqual(
                third.transcript()["favourites"],
                ["#/pair/account/whatsapp~personal"])


class BridgeTests(unittest.TestCase):
    def test_bridge_owner_only_and_known_fields(self):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token=SECRET)
        self.assertTrue(adapter.start(
            lambda m: adapter.send(m.chat, "ok")))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline \
                and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        api = APIServer(
            types.SimpleNamespace(), token="api-token",
            console_origin=(
                f"http://127.0.0.1:{adapter.port}"),
            console_token=SECRET)
        status, payload = api.dispatch(
            "POST", "/console/favourites",
            {"hash": "#/chat/panel/home",
             "pinned": True, "label": "Forged",
             "person_id": "forged"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["favourites"],
                         ["#/chat/panel/home"])
        self.assertNotIn("Forged", json.dumps(payload))
        # Search words refuse through the bridge too.
        status, payload = api.dispatch(
            "POST", "/console/favourites",
            {"hash": "#/chat/search/secretwords",
             "pinned": True}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(
            (status, payload["code"]),
            (400, "invalid_favourite"))
        self.assertNotIn("secretwords",
                         json.dumps(payload))
        status, _payload = api.dispatch(
            "POST", "/console/favourites",
            {"hash": "#/chat/panel/home",
             "pinned": False}, {},
            principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        self.assertEqual(
            adapter.transcript()["favourites"],
            ["#/chat/panel/home"])
        # Favourites ride the bridge transcript read.
        status, payload = api.dispatch(
            "GET", "/console/transcript", {},
            {"after": "0"}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["favourites"],
                         ["#/chat/panel/home"])


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class FavouriteSyncLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            "\n".join(_extract(JS, m) for m in DEPS),
            "\n".join(_extract(CONSOLE, m)
                      for m in DEPS)]
        self.assertEqual(
            _extract(JS, "favourites"),
            _extract(CONSOLE, "favourites"))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {hashes: cleanFavouriteHashes," +
    " ops: cleanFavouriteOps," +
    " apply: applyFavouriteOps," +
    " plan: favouriteMergePlan," +
    " note: favouritesNoteText};");
  const p = fn();
  const show = function (list) {
    return list.map(function (e) {
      return e.label + " @ " + e.hash;
    }).join(" | ");
  };
  const synced = p.hashes([
    "#/status/part/tools",
    "#/chat/search/secretwords",
    "#/bogus",
    "#/chat/panel/home,pending",
    "#/status/part/tools", 7, null]);
  const ops = p.ops([
    {hash: "#/chat/panel/home", pinned: true},
    {hash: "#/chat/search/secretwords",
     pinned: true},
    {hash: "#/chat/panel/home", pinned: false},
    {hash: "#/status", pinned: "yes"},
    "junk"]);
  const applied = p.apply(synced, [
    {hash: "#/status/part/tools", pinned: false},
    {hash: "#/browser/session/My%20Session",
     pinned: true}]);
  // Merge: synced near-full, local pins queue
  // oldest first, overflow stays local.
  const many = [];
  ["#/chat", "#/status", "#/browser", "#/pair",
   "#/chat/panel/home", "#/chat/panel/saved",
   "#/chat/panel/stats", "#/chat/panel/links",
   "#/status/part/health", "#/status/part/tools",
   "#/status/part/pages"
  ].forEach(function (h) {
    many.push({label: "", hash: h});
  });
  const local = p.hashes([
    "#/pair/account/whatsapp~personal",
    "#/browser/session/My%20Session",
    "#/chat/panel/home"]);
  const plan = p.plan(
    p.hashes(many.map(function (e) {
      return e.hash; })), local);
  return {
    synced: show(synced),
    ops: ops,
    applied: show(applied),
    queue: plan.queue,
    localOnly: show(plan.localOnly),
    note: p.note()
  };
});
process.stdout.write(JSON.stringify(out));
"""
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        web, console = json.loads(result.stdout)
        self.assertEqual(web, console)
        self.assertEqual(
            web["synced"],
            "Status › Tools @ #/status/part/tools | "
            "Chat › Home › Pending @ "
            "#/chat/panel/home,pending")
        self.assertNotIn("secretwords",
                         json.dumps(web))
        self.assertEqual(web["ops"], [{
            "hash": "#/chat/panel/home",
            "pinned": False}])
        self.assertEqual(
            web["applied"],
            "Browser › My Session @ "
            "#/browser/session/My%20Session | "
            "Chat › Home › Pending @ "
            "#/chat/panel/home,pending")
        # One room slot: most recent local pin
        # queues, the older overflow stays local,
        # the already-synced pin is not re-queued.
        self.assertEqual(web["queue"], [{
            "hash": "#/pair/account/whatsapp~personal",
            "pinned": True}])
        self.assertEqual(
            web["localOnly"],
            "Browser › My Session @ "
            "#/browser/session/My%20Session")
        self.assertIn("synced through Devon",
                      web["note"])
        self.assertIn("never stored", web["note"])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn(
                '"/console/favourites"', source)
            self.assertIn("favouritesNoteSync(",
                          source)
            self.assertIn("favouritesFlush()",
                          source)
            self.assertIn("favouritesToggle(",
                          source)
            self.assertIn(
                '"devon.web.favourites.ops.v1"',
                source)
            self.assertIn("(this browser)", source)
            self.assertIn(
                "Not synced yet", source)
        self.assertIn("d.favourites", JS)
        self.assertIn("fetchTranscriptPages(0)", JS)
        self.assertIn("d.favourites", CONSOLE)
        self.assertIn("fetchTranscriptPages(0)", CONSOLE)


if __name__ == "__main__":
    unittest.main()
