"""Devon web recent-places sync coherence.

Before: recent places lived in one browser's
localStorage only ("Recent places in this
browser") — a second device started its own
list, and Clear on one device forgot nothing
on the other.
After: places sync through Devon as canonical
hashes only (labels rebuilt per device from the
breadcrumb trail), ride every transcript sync,
visits and Clear go via POST /console/recents
in both UIs, queue offline in the browser and
flush when Devon answers, and a first sync
seeds an empty synced list from the browser's
local visits without a stale browser evicting
another device's recents. Recording happens
only when the place changes in a tab, so idle
devices never flip-flop recordings. The server
re-validates the exact deep-link grammar, so
search words, claimed labels or
credential-shaped segments refuse and are never
stored. Cap eight, oldest evicted;
clear-everywhere keeps places. Landed not live.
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
SECRET = "recentsync-secret"

DEPS = ["panel-nav", "panel-deeplink",
        "msg-deeplink", "thread-deeplink",
        "search-deeplink", "view-deeplink",
        "settings-deeplink", "browser-deeplink",
        "pair-deeplink", "status-deeplink",
        "breadcrumbs", "recents"]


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


class RecentSyncHttpTests(unittest.TestCase):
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

    def _recent(self, adapter, hash_, clear=False,
                **extra):
        return _http(
            "POST",
            f"http://127.0.0.1:{adapter.port}"
            "/console/recents",
            {"hash": hash_, "clear": clear, **extra},
            {"X-Console-Token": SECRET})

    def test_visit_syncs_newest_first_clear_evicts(
            self):
        adapter = self._started()
        for hash_ in ("#/chat/panel/home,pending",
                      "#/status/part/tools",
                      "#/chat/panel/home,pending"):
            status, raw = self._recent(adapter, hash_)
            self.assertEqual(status, 200, raw)
        # Most recent first, revisit moved to the
        # front without duplicating, hashes only,
        # rides every transcript sync any cursor.
        self.assertEqual(
            adapter.transcript()["recents"],
            ["#/chat/panel/home,pending",
             "#/status/part/tools"])
        self.assertEqual(
            adapter.transcript(after=99)["recents"],
            adapter.transcript()["recents"])
        # Re-recording the head is idempotent.
        status, raw = self._recent(
            adapter, "#/chat/panel/home,pending")
        self.assertTrue(
            json.loads(raw)["already_recent"])
        # Claimed label never rides along.
        status, raw = self._recent(
            adapter, "#/browser/session/My%20Session",
            label="Forged label")
        self.assertEqual(status, 200, raw)
        self.assertNotIn("Forged", raw.decode())
        # Clear forgets the others everywhere,
        # keeping where the owner is now.
        status, raw = self._recent(
            adapter, "#/status/part/tools",
            clear=True)
        self.assertTrue(json.loads(raw)["cleared"])
        self.assertEqual(
            adapter.transcript()["recents"],
            ["#/status/part/tools"])
        # Cap evicts the oldest, never the newest.
        with mock.patch.object(
                web_mod, "_MAX_RECENTS", 2):
            self._recent(adapter, "#/chat")
            self._recent(adapter, "#/browser")
            self.assertEqual(
                adapter.transcript()["recents"],
                ["#/browser", "#/chat"])

    def test_invalid_search_credential_refusals(self):
        adapter = self._started()
        for bad in ("#/chat/search/secretwords",
                    "#/bogus",
                    "#/chat/panel/bogus",
                    "#/browser/session/token%3Aabc",
                    "#/pair/account/whatsapp~"
                    "%2B2348012345678",
                    "#/chat?token=" + SECRET,
                    "https://example.com/#/chat"):
            status, raw = self._recent(adapter, bad)
            self.assertEqual(
                (status, json.loads(raw)["code"]),
                (400, "invalid_recent"), bad)
            self.assertNotIn(SECRET, raw.decode())
            self.assertNotIn("secretwords",
                             raw.decode())
        self.assertEqual(
            adapter.transcript()["recents"], [])
        # Non-bool clear / bad token refuse.
        status, raw = _http(
            "POST",
            f"http://127.0.0.1:{adapter.port}"
            "/console/recents",
            {"hash": "#/chat", "clear": "yes"},
            {"X-Console-Token": SECRET})
        self.assertEqual(
            (status, json.loads(raw)["code"]),
            (400, "invalid_clear"))
        status, _raw = _http(
            "POST",
            f"http://127.0.0.1:{adapter.port}"
            "/console/recents",
            {"hash": "#/chat", "clear": False},
            {"X-Console-Token": "wrong"})
        self.assertEqual(status, 403)
        self.assertEqual(
            adapter.transcript()["recents"], [])

    def test_persist_restart_and_clear_keeps(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(transcript_dir=tmp)
            status, _raw = self._recent(
                adapter, "#/pair/account/"
                         "whatsapp~personal")
            self.assertEqual(status, 200)
            adapter.stop()
            again = WebAdapter(
                host="127.0.0.1", port=0, token=SECRET,
                transcript_dir=tmp)
            self.assertEqual(
                again.transcript()["recents"],
                ["#/pair/account/whatsapp~personal"])
            # Places are not messages: clearing the
            # transcript everywhere keeps them.
            again.clear_transcript()
            self.assertEqual(
                again.transcript()["recents"],
                ["#/pair/account/whatsapp~personal"])
            third = WebAdapter(
                host="127.0.0.1", port=0, token=SECRET,
                transcript_dir=tmp)
            self.assertEqual(
                third.transcript()["recents"],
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
            types.SimpleNamespace(), token="api-secret",
            console_origin=(
                f"http://127.0.0.1:{adapter.port}"),
            console_token=SECRET)
        status, payload = api.dispatch(
            "POST", "/console/recents",
            {"hash": "#/chat/panel/home",
             "clear": False, "label": "Forged",
             "person_id": "forged"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["recents"],
                         ["#/chat/panel/home"])
        self.assertNotIn("Forged", json.dumps(payload))
        # Search words refuse through the bridge too.
        status, payload = api.dispatch(
            "POST", "/console/recents",
            {"hash": "#/chat/search/secretwords",
             "clear": False}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(
            (status, payload["code"]),
            (400, "invalid_recent"))
        self.assertNotIn("secretwords",
                         json.dumps(payload))
        status, _payload = api.dispatch(
            "POST", "/console/recents",
            {"hash": "#/chat/panel/home",
             "clear": True}, {},
            principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        self.assertEqual(
            adapter.transcript()["recents"],
            ["#/chat/panel/home"])
        # Recents ride the bridge transcript read.
        status, payload = api.dispatch(
            "GET", "/console/transcript", {},
            {"after": "0"}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["recents"],
                         ["#/chat/panel/home"])


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class RecentSyncLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            "\n".join(_extract(JS, m) for m in DEPS),
            "\n".join(_extract(CONSOLE, m)
                      for m in DEPS)]
        self.assertEqual(
            _extract(JS, "recents"),
            _extract(CONSOLE, "recents"))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {hashes: cleanRecentHashes," +
    " ops: cleanRecentOps," +
    " apply: applyRecentOps," +
    " seed: recentSeedPlan," +
    " note: recentsNoteText};");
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
    {hash: "#/chat/panel/home", clear: false},
    {hash: "#/chat/search/secretwords",
     clear: false},
    {hash: "#/status", clear: true},
    {hash: "#/browser", clear: false},
    {hash: "#/browser", clear: false},
    {hash: "#/pair", clear: "yes"},
    "junk"]);
  const applied = p.apply(synced, [
    {hash: "#/browser/session/My%20Session",
     clear: false},
    {hash: "#/chat", clear: true},
    {hash: "#/status/part/tools",
     clear: false}]);
  const local = p.hashes([
    "#/pair/account/whatsapp~personal",
    "#/browser/session/My%20Session",
    "#/chat/panel/home"]);
  return {
    synced: show(synced),
    ops: ops,
    applied: show(applied),
    seedEmpty: p.seed([], local),
    seedAdopt: p.seed(synced, local),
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
        # A clear forgets earlier queued ops; a
        # repeat visit keeps only its last place.
        self.assertEqual(web["ops"], [
            {"hash": "#/status", "clear": True},
            {"hash": "#/browser", "clear": False}])
        self.assertEqual(
            web["applied"],
            "Status › Tools @ #/status/part/tools | "
            "Chat @ #/chat")
        # Seed queues local visits oldest first so
        # the most recent ends first; a non-empty
        # synced list is adopted, never evicted by
        # a stale browser.
        self.assertEqual(web["seedEmpty"], [
            {"hash": "#/chat/panel/home",
             "clear": False},
            {"hash": "#/browser/session/My%20Session",
             "clear": False},
            {"hash": "#/pair/account/whatsapp~personal",
             "clear": False}])
        self.assertEqual(web["seedAdopt"], [])
        self.assertIn("synced through Devon",
                      web["note"])
        self.assertIn("never stored", web["note"])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn(
                '"/console/recents"', source)
            self.assertIn("recentsNoteSync(",
                          source)
            self.assertIn("recentsFlush()",
                          source)
            self.assertIn("recentsRecord(",
                          source)
            self.assertIn(
                '"devon.web.recents.ops.v1"',
                source)
            self.assertIn(
                "Not synced yet", source)
        self.assertIn("d.recents", JS)
        self.assertIn("fetchTranscriptPages(0)", JS)
        self.assertIn("d.recents", CONSOLE)
        self.assertIn("fetchTranscriptPages(0)", CONSOLE)


if __name__ == "__main__":
    unittest.main()
