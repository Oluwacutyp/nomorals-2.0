"""Devon web device naming coherence.

Before: presence said which devices are
online, but every device read as just Web
or Console — two of the same kind were
indistinguishable. After: the owner may
name a device in either UI; that short
chosen label (bounded, never an address
or long number) rides its presence beat
and every transcript sync, empty clears
it, absent keeps it, and junk refuses
unstored and un-echoed. Landed not live.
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
TOKEN = "devicename-test-token"
DEPS = ["panel-nav", "panel-deeplink",
        "msg-deeplink", "thread-deeplink",
        "search-deeplink", "view-deeplink",
        "settings-deeplink", "browser-deeplink",
        "pair-deeplink", "status-deeplink",
        "breadcrumbs", "recents",
        "placevisibility", "presence"]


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


class DeviceNameHttpTests(unittest.TestCase):
    def _started(self, **kw):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token=TOKEN, **kw)
        self.assertTrue(adapter.start(
            lambda m: adapter.send(m.chat, "ok")))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline \
                and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter

    def _post(self, adapter, body, token=TOKEN):
        return _http(
            "POST",
            f"http://127.0.0.1:{adapter.port}"
            "/console/presence",
            body, {"X-Console-Token": token})

    def test_label_rides_keeps_clears(self):
        adapter = self._started()
        status, raw = self._post(adapter, {
            "device": "phone-tag-1", "ui": "web",
            "label": "  My   Phone ",
            "name": "Forged", "location": "secretplace"})
        self.assertEqual(status, 200, raw)
        self.assertNotIn("Forged", raw.decode())
        self.assertNotIn("secretplace", raw.decode())
        rows = json.loads(raw)["presence"]
        self.assertEqual(rows[0]["label"], "My Phone")
        self.assertEqual(
            adapter.transcript(after=99)["presence"],
            rows)
        # Absent label keeps the stored name.
        status, raw = self._post(adapter, {
            "device": "phone-tag-1", "ui": "web"})
        rows = json.loads(raw)["presence"]
        self.assertEqual(rows[0]["label"], "My Phone")
        # Rename, then empty clears.
        status, raw = self._post(adapter, {
            "device": "phone-tag-1", "ui": "console",
            "label": "Desk"})
        rows = json.loads(raw)["presence"]
        self.assertEqual(rows[0]["label"], "Desk")
        status, raw = self._post(adapter, {
            "device": "phone-tag-1", "ui": "console",
            "label": ""})
        rows = json.loads(raw)["presence"]
        self.assertNotIn("label", rows[0])

    def test_junk_label_refuses_unstored_unechoed(self):
        adapter = self._started()
        adapter.set_presence(
            "phone-tag-1", "web", "My Phone")
        for label in (
                "x" * 25, "call 08031234567",
                "me@secretplace.example",
                "https://secretplace.example",
                "<b>Phone</b>", "a" * 20,
                7, ["Phone"], {"x": 1}):
            status, raw = self._post(adapter, {
                "device": "phone-tag-1", "ui": "web",
                "label": label})
            self.assertEqual(status, 400, raw)
            self.assertEqual(
                json.loads(raw)["code"],
                "invalid_presence")
            self.assertNotIn("secretplace",
                             raw.decode())
            self.assertNotIn("08031234567",
                             raw.decode())
        rows = adapter.transcript()["presence"]
        self.assertEqual(rows[0]["label"], "My Phone")
        status, _raw = self._post(adapter, {
            "device": "phone-tag-1", "ui": "web",
            "label": "Phone"}, token="wrong-token")
        self.assertEqual(status, 403)

    def test_persist_restart_clear_corrupt(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(transcript_dir=tmp)
            adapter.set_presence(
                "phone-tag-1", "web", "My Phone")
            adapter.stop()
            again = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            rows = again.transcript()["presence"]
            self.assertEqual(rows[0]["label"],
                             "My Phone")
            again.clear_transcript()
            self.assertEqual(
                again.transcript()["presence"], rows)
            path = pathlib.Path(tmp) / "transcript.json"
            data = json.loads(path.read_text())
            data["presence"][0]["label"] = \
                "me@secretplace.example"
            path.write_text(json.dumps(data))
            third = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            rows = third.transcript()["presence"]
            self.assertEqual(len(rows), 1)
            self.assertNotIn("label", rows[0])
            self.assertNotIn(
                "secretplace", json.dumps(rows))


class BridgeTests(unittest.TestCase):
    def test_bridge_owner_only_known_fields(self):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token=TOKEN)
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
            console_token=TOKEN)
        status, payload = api.dispatch(
            "POST", "/console/presence",
            {"device": "phone-tag-1", "ui": "web",
             "label": "My Phone", "name": "Forged",
             "location": "secretplace"},
            {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            payload["presence"][0]["label"],
            "My Phone")
        for secret in ("Forged", "secretplace"):
            self.assertNotIn(secret,
                             json.dumps(payload))
        for body in (
                {"device": "phone-tag-1", "ui": "web",
                 "label": "me@secretplace.example"},
                {"device": "phone-tag-1", "ui": "web",
                 "label": 7},
                {"device": "phone-tag-1", "ui": "web",
                 "label": "x" * 65}):
            status, payload = api.dispatch(
                "POST", "/console/presence", body,
                {}, principal=OWNER_PRINCIPAL)
            self.assertEqual(
                (status, payload["code"]),
                (400, "invalid_presence"))
            self.assertNotIn("secretplace",
                             json.dumps(payload))
        status, _payload = api.dispatch(
            "POST", "/console/presence",
            {"device": "phone-tag-1", "ui": "web",
             "label": "Phone"},
            {}, principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class DeviceNameLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            "\n".join(_extract(JS, m) for m in DEPS),
            "\n".join(_extract(CONSOLE, m)
                      for m in DEPS)]
        self.assertEqual(
            _extract(JS, "presence"),
            _extract(CONSOLE, "presence"))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {clean: cleanPresence," +
    " label: cleanDeviceLabel," +
    " summary: presenceSummaryText," +
    " note: presenceNoteText};");
  const p = fn();
  const now = 1700000000;
  const raw = [
    {device: "phone-tag-1", ui: "web",
     last_seen: now - 30, label: "My Phone"},
    {device: "desk-tag-2", ui: "web",
     last_seen: now - 60, label: "Desk"},
    {device: "tablet-tag-3", ui: "console",
     last_seen: now - 7200,
     label: "me@secretplace.example"},
    {device: "phone-tag-1", ui: "web",
     last_seen: now - 600}];
  return {
    clean: p.clean(raw),
    summary: p.summary(raw, "phone-tag-1", now),
    labels: ["  My   Phone ", "", "x".repeat(25),
      "call 08031234567", "<b>Phone</b>",
      "a".repeat(20), 7, null].map(p.label),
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
        self.assertNotIn("secretplace",
                         json.dumps(web))
        self.assertEqual(
            web["summary"],
            "This device (My Phone) online · "
            "Desk (Web) online · "
            "Console last seen 2h ago")
        self.assertEqual(
            web["labels"],
            ["My Phone", "", "", "", "", "", "", ""])
        self.assertIn("name you choose", web["note"])

    def test_wiring_both_uis(self):
        for source, name in ((JS, "web"),
                             (CONSOLE, "console")):
            for needle in (
                    "Name this device", "Save name",
                    "Clear name", "deviceLabel",
                    "DEVICE_LABEL_KEY",
                    "label: deviceLabel()"):
                self.assertIn(needle, source,
                              f"{name}: {needle}")
        self.assertIn("label: op.label", JS)
        self.assertIn("label:op.label", CONSOLE)

        def state(source):
            start = source.index(
                "var PLACE_DEVICE_KEY")
            end = source.index(
                "var EMOJI_RECENTS_KEY", start)
            return source[start:end]
        self.assertEqual(state(JS), state(CONSOLE))


if __name__ == "__main__":
    unittest.main()
