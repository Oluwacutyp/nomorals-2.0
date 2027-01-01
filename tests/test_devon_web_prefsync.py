"""Devon web preferences sync coherence.

Before: theme, text size and audio speed lived
in one browser's localStorage only (shared keys
between the two UIs, nothing server-side), so a
second device started from its own choices.
After: choices sync through Devon as
whitelisted values only, ride every transcript
sync, go via POST /console/preferences in both
UIs, queue offline in the browser and flush
when Devon answers, and a first sync seeds an
unset synced choice only from a browser holding
a non-default choice — defaults alone prove no
choice, so a stale browser never overwrites
another device's. Unset stays distinct from
explicit defaults. The server re-validates
atomically, so junk refuses and is never
stored. Clear-everywhere keeps preferences.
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

from nomorals.api.server import (
    DEFAULT_PRINCIPAL, OWNER_PRINCIPAL, APIServer)
from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
SECRET = "prefsync-test-secret"
DEFAULTS = {"theme": "auto",
            "text_size": "default",
            "audio_speed": 1}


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


class PrefSyncHttpTests(unittest.TestCase):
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

    def _set(self, adapter, body, token=SECRET):
        return _http(
            "POST",
            f"http://127.0.0.1:{adapter.port}"
            "/console/preferences",
            body, {"X-Console-Token": token})

    def test_partial_syncs_and_rides_transcript(self):
        adapter = self._started()
        # Unset is null, distinct from defaults.
        self.assertIsNone(
            adapter.transcript()["preferences"])
        status, raw = self._set(
            adapter, {"theme": "dark",
                      "label": "Forged label"})
        self.assertEqual(status, 200, raw)
        self.assertNotIn("Forged", raw.decode())
        want = {**DEFAULTS, "theme": "dark"}
        self.assertEqual(
            json.loads(raw)["preferences"], want)
        # Rides every transcript sync, any cursor.
        self.assertEqual(
            adapter.transcript()["preferences"], want)
        self.assertEqual(
            adapter.transcript(after=99)["preferences"],
            want)
        # A partial update preserves the rest.
        status, raw = self._set(
            adapter, {"text_size": "large",
                      "audio_speed": 1.5})
        self.assertEqual(status, 200, raw)
        want = {"theme": "dark",
                "text_size": "large",
                "audio_speed": 1.5}
        self.assertEqual(
            adapter.transcript()["preferences"], want)
        # Re-setting the same choice is idempotent.
        status, raw = self._set(
            adapter, {"theme": "dark"})
        self.assertTrue(
            json.loads(raw)["already_set"])
        # Explicit defaults are a real choice.
        status, raw = self._set(
            adapter, {"theme": "auto",
                      "text_size": "default",
                      "audio_speed": 1})
        self.assertEqual(status, 200, raw)
        self.assertEqual(
            adapter.transcript()["preferences"],
            DEFAULTS)

    def test_invalid_refusals_atomic(self):
        adapter = self._started()
        status, _raw = self._set(
            adapter, {"theme": "dark"})
        self.assertEqual(status, 200)
        want = {**DEFAULTS, "theme": "dark"}
        for bad in (
                {"theme": "junk"},
                {"theme": "light",
                 "text_size": "huge"},
                {"audio_speed": "1.5"},
                {"audio_speed": True},
                {"audio_speed": 3},
                {"audio_speed": None},
                {"theme": 7},
                {},
                {"label": "only a label"},
                {"theme": "token:abc"}):
            status, raw = self._set(adapter, bad)
            self.assertEqual(
                (status, json.loads(raw)["code"]),
                (400, "invalid_preferences"), bad)
            self.assertNotIn("token:abc",
                             raw.decode())
            # Atomic: nothing changed.
            self.assertEqual(
                adapter.transcript()["preferences"],
                want, bad)
        status, _raw = self._set(
            adapter, {"theme": "light"},
            token="wrong")
        self.assertEqual(status, 403)
        self.assertEqual(
            adapter.transcript()["preferences"], want)

    def test_persist_restart_and_clear_keeps(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(transcript_dir=tmp)
            status, _raw = self._set(
                adapter, {"theme": "light",
                          "audio_speed": 0.75})
            self.assertEqual(status, 200)
            adapter.stop()
            again = WebAdapter(
                host="127.0.0.1", port=0, token=SECRET,
                transcript_dir=tmp)
            want = {"theme": "light",
                    "text_size": "default",
                    "audio_speed": 0.75}
            self.assertEqual(
                again.transcript()["preferences"], want)
            # Choices are not messages: clearing
            # the transcript everywhere keeps them.
            again.clear_transcript()
            self.assertEqual(
                again.transcript()["preferences"], want)
            third = WebAdapter(
                host="127.0.0.1", port=0, token=SECRET,
                transcript_dir=tmp)
            self.assertEqual(
                third.transcript()["preferences"], want)
            # Corrupt persisted choices read as
            # unset, never as a guess.
            path = pathlib.Path(tmp) / "transcript.json"
            data = json.loads(path.read_text())
            data["preferences"] = {
                "theme": "junk",
                "text_size": "large",
                "audio_speed": 2}
            path.write_text(json.dumps(data))
            fourth = WebAdapter(
                host="127.0.0.1", port=0, token=SECRET,
                transcript_dir=tmp)
            self.assertIsNone(
                fourth.transcript()["preferences"])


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
            "POST", "/console/preferences",
            {"theme": "dark", "label": "Forged",
             "person_id": "forged"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            payload["preferences"],
            {**DEFAULTS, "theme": "dark"})
        self.assertNotIn("Forged", json.dumps(payload))
        # Junk refuses through the bridge too,
        # un-echoed and atomic.
        status, payload = api.dispatch(
            "POST", "/console/preferences",
            {"theme": "light",
             "audio_speed": "secretwords"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(
            (status, payload["code"]),
            (400, "invalid_preferences"))
        self.assertNotIn("secretwords",
                         json.dumps(payload))
        self.assertEqual(
            adapter.transcript()["preferences"],
            {**DEFAULTS, "theme": "dark"})
        status, _payload = api.dispatch(
            "POST", "/console/preferences",
            {"theme": "light"}, {},
            principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        # Choices ride the bridge transcript read.
        status, payload = api.dispatch(
            "GET", "/console/transcript", {},
            {"after": "0"}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            payload["preferences"],
            {**DEFAULTS, "theme": "dark"})


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class PrefSyncLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [_extract(JS, "prefsync"),
                  _extract(CONSOLE, "prefsync")]
        self.assertEqual(blocks[0], blocks[1])
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {themes: PREFERENCE_THEMES," +
    " sizes: PREFERENCE_TEXT_SIZES," +
    " speeds: PREFERENCE_AUDIO_SPEEDS," +
    " partial: cleanPreferencePartial," +
    " clean: cleanPreferences," +
    " ops: cleanPreferenceOps," +
    " apply: applyPreferenceOps," +
    " after: preferenceOpsAfterFlush," +
    " seed: preferenceSeedPlan," +
    " note: preferencesNoteText};");
  const p = fn();
  const dark = {theme: "dark",
    text_size: "large", audio_speed: 1.5};
  const defaults = {theme: "auto",
    text_size: "default", audio_speed: 1};
  return {
    themes: p.themes, sizes: p.sizes,
    speeds: p.speeds,
    partial: p.partial({theme: "dark",
      label: "Forged"}),
    partialJunk: p.partial({theme: "dark",
      audio_speed: "1.5"}),
    partialEmpty: p.partial({label: "x"}),
    clean: p.clean(dark),
    cleanPartial: p.clean({theme: "dark"}),
    cleanNull: p.clean(null),
    ops: p.ops([{theme: "dark"}, "junk",
      {text_size: "large"}, {theme: "light"},
      {audio_speed: 99}, null]),
    applied: p.apply(dark,
      [{theme: "light"}]),
    appliedUnset: p.apply(null,
      [{audio_speed: 2}]),
    afterFlush: p.after(
      [{theme: "light", text_size: "small"}],
      {theme: "dark", text_size: "small"}),
    seedUnset: p.seed(null, dark),
    seedDefaults: p.seed(null, defaults),
    seedAdopt: p.seed(dark, defaults),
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
        # Server whitelists mirror both UIs.
        self.assertEqual(set(web["themes"]),
                         set(web_mod._PREFERENCE_THEMES))
        self.assertEqual(
            set(web["sizes"]),
            set(web_mod._PREFERENCE_TEXT_SIZES))
        self.assertEqual(
            set(web["speeds"]),
            set(web_mod._PREFERENCE_AUDIO_SPEEDS))
        self.assertEqual(web["partial"],
                         {"theme": "dark"})
        self.assertIsNone(web["partialJunk"])
        self.assertIsNone(web["partialEmpty"])
        self.assertIsNone(web["cleanPartial"])
        self.assertIsNone(web["cleanNull"])
        # Pending changes merge last-wins.
        self.assertEqual(web["ops"], [{
            "theme": "light",
            "text_size": "large"}])
        self.assertEqual(web["applied"], {
            "theme": "light",
            "text_size": "large",
            "audio_speed": 1.5})
        self.assertEqual(web["appliedUnset"], {
            **DEFAULTS, "audio_speed": 2})
        # A change made mid-flight stays queued.
        self.assertEqual(web["afterFlush"],
                         [{"theme": "light"}])
        # Seed only from a non-default local
        # choice; a synced choice is adopted.
        self.assertEqual(web["seedUnset"], [{
            "theme": "dark",
            "text_size": "large",
            "audio_speed": 1.5}])
        self.assertEqual(web["seedDefaults"], [])
        self.assertEqual(web["seedAdopt"], [])
        self.assertIn("synced through Devon",
                      web["note"])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn(
                '"/console/preferences"', source)
            self.assertIn("preferencesNoteSync(",
                          source)
            self.assertIn("preferencesFlush()",
                          source)
            self.assertIn(
                "preferencesRecord({theme:", source)
            self.assertIn(
                "preferencesRecord({text_size:",
                source)
            self.assertIn(
                "preferencesRecord({audio_speed:",
                source)
            self.assertGreaterEqual(
                source.count(
                    "preferencesAppliers.push("), 3)
            self.assertIn(
                '"devon.web.preferences.ops.v1"',
                source)
            self.assertIn('"devon.theme.v1"', source)
            self.assertIn(
                '"devon.textsize.v1"', source)
            self.assertIn(
                '"devon.audiospeed.v1"', source)
            self.assertIn("Not synced yet", source)
            # No flush before the first sync that
            # reports preferences (stale browser
            # adopts, never overwrites).
            self.assertIn(
                "preferencesBase === undefined",
                source)
        self.assertIn("d.preferences", JS)
        self.assertIn("fetchTranscriptPages(0)", JS)
        self.assertIn("d.preferences", CONSOLE)
        self.assertIn("fetchTranscriptPages(0)", CONSOLE)


if __name__ == "__main__":
    unittest.main()
