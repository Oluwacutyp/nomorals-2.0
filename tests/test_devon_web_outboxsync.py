"""Devon web outbox sync coherence.

Before: queued offline sends lived in one
browser's localStorage only, under a
different key per UI, so another device
could neither see nor cancel a message
still waiting to send. After: a preview
(capped words + attachment descriptors
only, never payload bytes) syncs through
Devon and rides every transcript sync via
POST /console/outbox in both UIs; the
payload stays in the browser that queued
it and retries only there. Cancelling
from another device leaves a tombstone
the message intake refuses, so a late
retry cannot deliver a cancelled send;
delivery stays exactly-once through the
client_id dedupe, and cancelling an
already-delivered send refuses in words.
Ops queue offline in the browser and
flush when Devon answers; no flush before
the first sync that reports the outbox.
The server re-validates, so junk refuses
and is never stored or echoed.
Clear-everywhere keeps the registry
(queued sends are not messages yet).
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
TOKEN = "tok-outboxsync-test"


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


ITEM = {"client_id": "c-1", "preview": "ship it",
        "attempts": 1, "queued_ts": 123000,
        "reply": True,
        "attachments": [{"name": "cat.png",
                         "mime": "image/png",
                         "voice": False,
                         "data_b64": "SECRETBYTES"}],
        "token": "smuggled", "label": "Forged"}


class OutboxSyncHttpTests(unittest.TestCase):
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

    def _post(self, adapter, path, body,
              token=TOKEN):
        return _http(
            "POST",
            f"http://127.0.0.1:{adapter.port}{path}",
            body, {"X-Console-Token": token})

    def test_register_rides_cancel_tombstone_ack(self):
        adapter = self._started()
        self.assertEqual(
            adapter.transcript()["outbox_items"], [])
        status, raw = self._post(
            adapter, "/console/outbox",
            {"action": "register",
             "client_id": "c-1", "item": ITEM,
             "device": "secret device"})
        self.assertEqual(status, 200, raw)
        for secret in ("SECRETBYTES", "smuggled",
                       "Forged", "secret device",
                       "data_b64"):
            self.assertNotIn(secret, raw.decode())
        items = json.loads(raw)["outbox_items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["preview"], "ship it")
        self.assertEqual(
            items[0]["attachments"][0]["name"],
            "cat.png")
        # Rides every transcript sync, any cursor.
        self.assertEqual(
            adapter.transcript()["outbox_items"], items)
        self.assertEqual(
            adapter.transcript(after=99)
            ["outbox_items"], items)
        # Idempotent re-register, then attempts update.
        status, raw = self._post(
            adapter, "/console/outbox",
            {"action": "register",
             "client_id": "c-1", "item": ITEM})
        self.assertTrue(json.loads(raw)["already_set"])
        newer = dict(ITEM, attempts=3)
        status, raw = self._post(
            adapter, "/console/outbox",
            {"action": "register",
             "client_id": "c-1", "item": newer})
        self.assertEqual(
            json.loads(raw)["outbox_items"][0]
            ["attempts"], 3)
        # Cancel from another device: preview gone,
        # tombstone rides, late retry refused.
        status, raw = self._post(
            adapter, "/console/outbox",
            {"action": "cancel", "client_id": "c-1"})
        self.assertEqual(status, 200, raw)
        payload = json.loads(raw)
        self.assertEqual(payload["outbox_items"], [])
        self.assertEqual(
            payload["outbox_cancelled"], ["c-1"])
        status, raw = self._post(
            adapter, "/console/message",
            {"text": "ship it", "client_id": "c-1"})
        self.assertEqual(status, 409, raw)
        self.assertEqual(
            json.loads(raw)["code"], "outbox_cancelled")
        # Registering a cancelled send refuses too.
        status, raw = self._post(
            adapter, "/console/outbox",
            {"action": "register",
             "client_id": "c-1", "item": ITEM})
        self.assertEqual(status, 409, raw)
        # Origin ack clears the tombstone.
        status, raw = self._post(
            adapter, "/console/outbox",
            {"action": "ack", "client_id": "c-1"})
        self.assertEqual(
            json.loads(raw)["outbox_cancelled"], [])
        # Remove is idempotent for unknown ids.
        status, raw = self._post(
            adapter, "/console/outbox",
            {"action": "remove", "client_id": "c-9"})
        self.assertEqual(status, 200, raw)
        self.assertTrue(json.loads(raw)["already_set"])

    def test_delivered_refuses_and_invalid(self):
        adapter = self._started()
        status, raw = self._post(
            adapter, "/console/message",
            {"text": "hello", "client_id": "c-2"})
        self.assertEqual(status, 200, raw)
        # Exactly-once already happened: cancel and
        # re-register both refuse in words.
        for body in (
                {"action": "cancel",
                 "client_id": "c-2"},
                {"action": "register",
                 "client_id": "c-2",
                 "item": dict(ITEM,
                              client_id="c-2")}):
            status, raw = self._post(
                adapter, "/console/outbox", body)
            self.assertEqual(status, 409, raw)
            self.assertEqual(
                json.loads(raw)["code"],
                "outbox_already_delivered")
        # Junk refuses, un-echoed, nothing stored.
        for body in (
                {"action": "bogus",
                 "client_id": "c-3"},
                {"action": "register",
                 "client_id": "bad id!",
                 "item": ITEM},
                {"action": "register",
                 "client_id": "c-3",
                 "item": dict(ITEM,
                              client_id="c-4")},
                {"action": "register",
                 "client_id": "c-3",
                 "item": {"client_id": "c-3",
                          "preview": "x" * 501}},
                {"action": "register",
                 "client_id": "c-3",
                 "item": {"client_id": "c-3",
                          "preview": "secretwords",
                          "attachments": "junk"}}):
            status, raw = self._post(
                adapter, "/console/outbox", body)
            self.assertEqual(status, 400, raw)
            self.assertNotIn("secretwords",
                             raw.decode())
        self.assertEqual(
            adapter.transcript()["outbox_items"], [])
        status, _raw = self._post(
            adapter, "/console/outbox",
            {"action": "cancel", "client_id": "c-3"},
            token="wrong")
        self.assertEqual(status, 403)
        # Registry cap refuses honestly.
        for i in range(60):
            status, _payload = adapter.set_outbox(
                "register", f"c-cap{i}",
                {"client_id": f"c-cap{i}",
                 "preview": "queued"})
            self.assertEqual(status, 200)
        status, payload = adapter.set_outbox(
            "register", "c-capx",
            {"client_id": "c-capx",
             "preview": "one too many"})
        self.assertEqual(
            (status, payload["code"]),
            (409, "outbox_limit"))

    def test_persist_restart_and_clear_keeps(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(
                transcript_dir=tmp)
            adapter.set_outbox(
                "register", "c-1",
                {"client_id": "c-1",
                 "preview": "ship it"})
            adapter.set_outbox("cancel", "c-0")
            adapter.stop()
            again = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            self.assertEqual(
                [i["client_id"] for i in
                 again.transcript()["outbox_items"]],
                ["c-1"])
            self.assertEqual(
                again.transcript()["outbox_cancelled"],
                ["c-0"])
            # Clear-everywhere keeps queued previews
            # and tombstones: not messages yet.
            again.clear_transcript()
            self.assertEqual(
                [i["client_id"] for i in
                 again.transcript()["outbox_items"]],
                ["c-1"])
            self.assertEqual(
                again.transcript()["outbox_cancelled"],
                ["c-0"])
            # Corrupt persisted previews read empty,
            # never a guess; transcript survives.
            path = pathlib.Path(tmp) / "transcript.json"
            data = json.loads(path.read_text())
            data["outbox_items"] = [
                {"client_id": "bad id!",
                 "preview": "junk"}, "junk"]
            data["outbox_cancelled"] = ["bad id!", 5]
            path.write_text(json.dumps(data))
            third = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            self.assertEqual(
                third.transcript()["outbox_items"], [])
            self.assertEqual(
                third.transcript()["outbox_cancelled"],
                [])


class BridgeTests(unittest.TestCase):
    def test_bridge_owner_only_and_known_fields(self):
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
            types.SimpleNamespace(), token="api-tok",
            console_origin=(
                f"http://127.0.0.1:{adapter.port}"),
            console_token=TOKEN)
        status, payload = api.dispatch(
            "POST", "/console/outbox",
            {"action": "register", "client_id": "c-1",
             "item": ITEM, "label": "Forged",
             "device": "secret device"},
            {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            payload["outbox_items"][0]["preview"],
            "ship it")
        for secret in ("Forged", "secret",
                       "SECRETBYTES", "data_b64"):
            self.assertNotIn(secret,
                             json.dumps(payload))
        status, payload = api.dispatch(
            "POST", "/console/outbox",
            {"action": "bogus", "client_id": "c-1"},
            {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(
            (status, payload["code"]),
            (400, "invalid_outbox"))
        status, _payload = api.dispatch(
            "POST", "/console/outbox",
            {"action": "cancel", "client_id": "c-1"},
            {}, principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        # The preview rides the bridge read.
        status, payload = api.dispatch(
            "GET", "/console/transcript", {},
            {"after": "0"}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            payload["outbox_items"][0]["client_id"],
            "c-1")
        self.assertEqual(payload["outbox_cancelled"],
                         [])


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class OutboxSyncLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append(
                _extract(source, "reply-quote") + "\n" +
                _extract(source, "outbox") + "\n" +
                _extract(source, "outbox-panel") + "\n" +
                _extract(source, "outboxsync"))
        self.assertEqual(
            _extract(JS, "outboxsync"),
            _extract(CONSOLE, "outboxsync"),
            "pure outboxsync block must be identical")
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {clean: cleanSyncedOutboxItem," +
    " list: cleanSyncedOutbox," +
    " cancelled: cleanOutboxCancelled," +
    " meta: outboxMetadata," +
    " ops: cleanOutboxOps," +
    " queue: outboxOpsQueue," +
    " plan: outboxSyncPlan," +
    " panel: buildOutboxPanel," +
    " header: outboxPanelHeader," +
    " label: outboxItemLabel};");
  const p = fn();
  const local = [
    {client_id: "c-1", label: "ship it",
     attempts: 2, queued_ts: 1000,
     payload: {text: "ship it", reply_to: "e1",
       attachments: [{name: "cat.png",
         mime: "image/png",
         data_b64: "SECRETBYTES"}]}},
    {client_id: "c-2", label: "second",
     attempts: 0, queued_ts: 2000,
     payload: {text: "second"}}];
  const synced = [
    {client_id: "c-1", preview: "ship it",
     attempts: 1, queued_ts: 1000, reply: true},
    {client_id: "c-9", preview: "from phone",
     attempts: 4, queued_ts: 500, reply: false}];
  const panel = p.panel(local, "", false, synced);
  return {
    meta: p.meta(local[0]),
    cleanJunk: p.clean({client_id: "bad id!",
      preview: "x"}),
    cleanLong: p.clean({client_id: "c-1",
      preview: "x".repeat(501)}),
    listDedupe: p.list(synced.concat(synced))
      .map(function (i) { return i.client_id; }),
    cancelled: p.cancelled(["c-1", "c-1",
      "bad id!", 5]),
    opsSticky: p.queue(
      [{action: "cancel", client_id: "c-1"}],
      {action: "register", client_id: "c-1",
       item: synced[0]}),
    opsAck: p.queue(
      [{action: "cancel", client_id: "c-1"}],
      {action: "ack", client_id: "c-1"}),
    opsLatest: p.ops([
      {action: "register", client_id: "c-1",
       item: synced[0]},
      {action: "remove", client_id: "c-1"},
      "junk"]),
    plan: p.plan(local, synced, ["c-2"]),
    planClean: p.plan(local, [
      {client_id: "c-1", preview: "ship it",
       attempts: 2, queued_ts: 1000, reply: true},
      {client_id: "c-2", preview: "second",
       attempts: 0, queued_ts: 2000,
       reply: false}], []),
    panelTotal: panel.total,
    panelMine: panel.mine,
    panelRows: panel.items.map(function (r) {
      return [r.client_id, r.mine, r.synced,
              r.head];
    }),
    header: p.header(panel),
    otherLabel: p.label(panel.items[2]),
    blob: JSON.stringify(panel)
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
        self.assertEqual(web["meta"]["preview"],
                         "ship it")
        self.assertEqual(
            web["meta"]["attachments"],
            [{"name": "cat.png", "mime": "image/png",
              "voice": False}])
        self.assertNotIn("SECRETBYTES",
                         json.dumps(web))
        self.assertNotIn("data_b64", json.dumps(web))
        self.assertIsNone(web["cleanJunk"])
        self.assertIsNone(web["cleanLong"])
        # Earliest queued first (consol66,
        # like the server register sort).
        self.assertEqual(web["listDedupe"],
                         ["c-9", "c-1"])
        self.assertEqual(web["cancelled"], ["c-1"])
        # Cancel is sticky over register; ack wins.
        self.assertEqual(web["opsSticky"],
                         [{"action": "cancel",
                           "client_id": "c-1"}])
        self.assertEqual(web["opsAck"],
                         [{"action": "ack",
                           "client_id": "c-1"}])
        self.assertEqual(web["opsLatest"],
                         [{"action": "remove",
                           "client_id": "c-1"}])
        # Plan: drop+ack cancelled, register the
        # attempts-changed local preview.
        self.assertEqual(web["plan"]["drop"], ["c-2"])
        self.assertEqual(web["plan"]["ack"], ["c-2"])
        self.assertEqual(
            [i["client_id"]
             for i in web["plan"]["register"]],
            ["c-1"])
        self.assertEqual(web["planClean"],
                         {"drop": [], "register": [],
                          "ack": []})
        # Panel unions local + other-device rows.
        self.assertEqual(web["panelTotal"], 3)
        self.assertEqual(web["panelMine"], 2)
        self.assertEqual(web["panelRows"], [
            ["c-1", True, True, True],
            ["c-2", True, False, False],
            ["c-9", False, True, False]])
        self.assertIn("preview", web["header"])
        self.assertIn("another device",
                      web["otherLabel"])

    def test_wiring_both_uis(self):
        for source, name in ((JS, "web"),
                             (CONSOLE, "console")):
            for needle in (
                    "/console/outbox",
                    "outboxSyncNoteSync",
                    "outboxSyncRecord(\"register\"",
                    "outboxSyncRecord(\"remove\"",
                    "outboxSyncRecord(\"cancel\"",
                    "outboxSyncRecord(\"ack\"",
                    "outbox_cancelled",
                    "outboxSyncItems()",
                    "other device"):
                self.assertIn(needle, source,
                              f"{name}: {needle}")
        # State segment identical in both UIs.
        def state(source):
            start = source.index(
                "var OUTBOX_SYNC_OPS_KEY")
            end = source.index(
                "function breadcrumbRender", start)
            return source[start:end]
        self.assertEqual(state(JS), state(CONSOLE))


if __name__ == "__main__":
    unittest.main()
