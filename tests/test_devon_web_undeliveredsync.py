"""Devon web undelivered sync coherence.

Before: finally-failed sends lived in one
browser's local transcript only, so another
device could neither see, resend nor dismiss
them. After: capped words + attachment
descriptors sync through Devon and ride every
transcript sync via POST /console/undelivered
in both UIs (web through the owner-only
bridge); attachment bytes were never kept and
never sync. Resolving (dismiss or resend)
from any device leaves a tombstone so a stale
browser cannot resurrect it; the origin drops
its local entry and acks. Ops queue offline
and flush when Devon answers; no flush before
the first sync that reports undelivered. The
server re-validates, so junk refuses and is
never stored or echoed. Clear-everywhere
keeps the registry (failed sends never
reached Devon). Landed not live.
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
TOKEN = "test-token-123"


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


ITEM = {"client_id": "c-1", "text": "ship it",
        "truncated": False, "ts": 1700000000,
        "reply": True, "quote_id": "e-1",
        "attachments": [{"name": "cat.png",
                         "mime": "image/png",
                         "voice": False,
                         "data_b64": "SECRETBYTES"}],
        "token": "smuggled", "label": "Forged"}


class UndeliveredSyncHttpTests(unittest.TestCase):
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

    def _post(self, adapter, path, body, token=TOKEN):
        return _http(
            "POST",
            f"http://127.0.0.1:{adapter.port}{path}",
            body, {"X-Console-Token": token})

    def test_register_rides_resolve_tombstone_ack(self):
        adapter = self._started()
        self.assertEqual(
            adapter.transcript()["undelivered_items"],
            [])
        status, raw = self._post(
            adapter, "/console/undelivered",
            {"action": "register",
             "client_id": "c-1", "item": ITEM,
             "device": "secret device"})
        self.assertEqual(status, 200, raw)
        for secret in ("SECRETBYTES", "smuggled",
                       "Forged", "secret device",
                       "data_b64"):
            self.assertNotIn(secret, raw.decode())
        items = json.loads(raw)["undelivered_items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["text"], "ship it")
        self.assertEqual(items[0]["quote_id"], "e-1")
        self.assertEqual(
            adapter.transcript()["undelivered_items"],
            items)
        self.assertEqual(
            adapter.transcript(after=99)
            ["undelivered_items"], items)
        # Idempotent re-register.
        status, raw = self._post(
            adapter, "/console/undelivered",
            {"action": "register",
             "client_id": "c-1", "item": ITEM})
        self.assertTrue(json.loads(raw)["already_set"])
        # Resolve from another device: record gone,
        # tombstone rides, resurrection refused.
        status, raw = self._post(
            adapter, "/console/undelivered",
            {"action": "resolve", "client_id": "c-1"})
        self.assertEqual(status, 200, raw)
        payload = json.loads(raw)
        self.assertEqual(payload["undelivered_items"],
                         [])
        self.assertEqual(
            payload["undelivered_resolved"], ["c-1"])
        status, raw = self._post(
            adapter, "/console/undelivered",
            {"action": "register",
             "client_id": "c-1", "item": ITEM})
        self.assertEqual(status, 409, raw)
        self.assertEqual(
            json.loads(raw)["code"],
            "undelivered_resolved")
        # Origin ack clears the tombstone.
        status, raw = self._post(
            adapter, "/console/undelivered",
            {"action": "ack", "client_id": "c-1"})
        self.assertEqual(
            json.loads(raw)["undelivered_resolved"],
            [])
        # Ack is idempotent for unknown ids.
        status, raw = self._post(
            adapter, "/console/undelivered",
            {"action": "ack", "client_id": "c-9"})
        self.assertEqual(status, 200, raw)
        self.assertTrue(json.loads(raw)["already_set"])

    def test_delivered_refuses_and_invalid(self):
        adapter = self._started()
        status, raw = self._post(
            adapter, "/console/message",
            {"text": "hello", "client_id": "c-2"})
        self.assertEqual(status, 200, raw)
        status, raw = self._post(
            adapter, "/console/undelivered",
            {"action": "register",
             "client_id": "c-2",
             "item": dict(ITEM, client_id="c-2")})
        self.assertEqual(status, 409, raw)
        self.assertEqual(
            json.loads(raw)["code"],
            "undelivered_already_delivered")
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
                          "text": "x" * 4001}},
                {"action": "register",
                 "client_id": "c-3",
                 "item": {"client_id": "c-3",
                          "text": "secretwords",
                          "attachments": "junk"}}):
            status, raw = self._post(
                adapter, "/console/undelivered", body)
            self.assertEqual(status, 400, raw)
            self.assertNotIn("secretwords",
                             raw.decode())
        self.assertEqual(
            adapter.transcript()["undelivered_items"],
            [])
        status, _raw = self._post(
            adapter, "/console/undelivered",
            {"action": "resolve", "client_id": "c-3"},
            token="wrong-token")
        self.assertEqual(status, 403)
        for i in range(60):
            status, _payload = adapter.set_undelivered(
                "register", f"c-cap{i}",
                {"client_id": f"c-cap{i}",
                 "text": "failed"})
            self.assertEqual(status, 200)
        status, payload = adapter.set_undelivered(
            "register", "c-capx",
            {"client_id": "c-capx",
             "text": "one too many"})
        self.assertEqual(
            (status, payload["code"]),
            (409, "undelivered_limit"))

    def test_persist_restart_and_clear_keeps(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(
                transcript_dir=tmp)
            adapter.set_undelivered(
                "register", "c-1",
                {"client_id": "c-1",
                 "text": "ship it"})
            adapter.set_undelivered("resolve", "c-0")
            adapter.stop()
            again = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            self.assertEqual(
                [i["client_id"] for i in
                 again.transcript()
                 ["undelivered_items"]],
                ["c-1"])
            self.assertEqual(
                again.transcript()
                ["undelivered_resolved"],
                ["c-0"])
            again.clear_transcript()
            self.assertEqual(
                [i["client_id"] for i in
                 again.transcript()
                 ["undelivered_items"]],
                ["c-1"])
            self.assertEqual(
                again.transcript()
                ["undelivered_resolved"],
                ["c-0"])
            path = pathlib.Path(tmp) / "transcript.json"
            data = json.loads(path.read_text())
            data["undelivered_items"] = [
                {"client_id": "bad id!",
                 "text": "junk"}, "junk"]
            data["undelivered_resolved"] = [
                "bad id!", 5]
            path.write_text(json.dumps(data))
            third = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            self.assertEqual(
                third.transcript()["undelivered_items"],
                [])
            self.assertEqual(
                third.transcript()
                ["undelivered_resolved"],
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
            types.SimpleNamespace(), token="api-token",
            console_origin=(
                f"http://127.0.0.1:{adapter.port}"),
            console_token=TOKEN)
        status, payload = api.dispatch(
            "POST", "/console/undelivered",
            {"action": "register", "client_id": "c-1",
             "item": ITEM, "label": "Forged",
             "device": "secret device"},
            {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            payload["undelivered_items"][0]["text"],
            "ship it")
        for secret in ("Forged", "secret",
                       "SECRETBYTES", "data_b64"):
            self.assertNotIn(secret,
                             json.dumps(payload))
        status, payload = api.dispatch(
            "POST", "/console/undelivered",
            {"action": "bogus", "client_id": "c-1"},
            {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(
            (status, payload["code"]),
            (400, "invalid_undelivered"))
        status, _payload = api.dispatch(
            "POST", "/console/undelivered",
            {"action": "resolve", "client_id": "c-1"},
            {}, principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        status, payload = api.dispatch(
            "GET", "/console/transcript", {},
            {"after": "0"}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            payload["undelivered_items"][0]
            ["client_id"],
            "c-1")
        self.assertEqual(
            payload["undelivered_resolved"], [])


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class UndeliveredSyncLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append(
                _extract(source, "undelivered-panel"))
        self.assertEqual(blocks[0], blocks[1],
                         "pure undelivered-panel block "
                         "must be identical")
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {clean: cleanSyncedUndeliveredItem," +
    " list: cleanSyncedUndelivered," +
    " resolved: cleanUndeliveredResolved," +
    " meta: undeliveredMetadata," +
    " ops: cleanUndeliveredOps," +
    " queue: undeliveredOpsQueue," +
    " plan: undeliveredSyncPlan," +
    " panel: buildUndeliveredPanel," +
    " header: undeliveredPanelHeader," +
    " label: undeliveredItemLabel};");
  const p = fn();
  const local = [
    {role: "user", text: "ship it",
     undelivered: true, client_id: "c-1",
     ts: 1700000000,
     quote: {id: "e-1", role: "devon", text: "hi"},
     attachments: [{name: "cat.png",
       mime: "image/png",
       data_b64: "SECRETBYTES"}]},
    {role: "you", text: "second",
     undelivered: true, client_id: "c-2",
     ts: 1700000060}];
  const synced = [
    {client_id: "c-1", text: "ship it",
     truncated: false, ts: 1700000000,
     reply: true, quote_id: "e-1",
     attachments: [{name: "cat.png",
       mime: "image/png", voice: false}]},
    {client_id: "c-9", text: "from phone",
     truncated: false, ts: 1700000030,
     reply: false}];
  const panel = p.panel(local, "", synced);
  return {
    meta: p.meta(local[0]),
    cleanJunk: p.clean({client_id: "bad id!",
      text: "x"}),
    cleanLong: p.clean({client_id: "c-1",
      text: "x".repeat(4001)}),
    listDedupe: p.list(synced.concat(synced))
      .map(function (i) { return i.client_id; }),
    resolved: p.resolved(["c-1", "c-1",
      "bad id!", 5]),
    opsSticky: p.queue(
      [{action: "resolve", client_id: "c-1"}],
      {action: "register", client_id: "c-1",
       item: synced[0]}),
    opsAck: p.queue(
      [{action: "resolve", client_id: "c-1"}],
      {action: "ack", client_id: "c-1"}),
    opsLatest: p.ops([
      {action: "register", client_id: "c-1",
       item: synced[0]},
      {action: "resolve", client_id: "c-1"},
      "junk"]),
    plan: p.plan(local, synced, ["c-2"]),
    planClean: p.plan(local, synced.concat([
      {client_id: "c-2", text: "second",
       truncated: false, ts: 1700000060,
       reply: false}]), []),
    panelTotal: panel.total,
    panelRows: panel.items.map(function (r) {
      return [r.client_id, r.mine, r.synced,
              r.resendable];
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
        self.assertEqual(web["meta"]["text"], "ship it")
        self.assertEqual(web["meta"]["quote_id"], "e-1")
        self.assertEqual(
            web["meta"]["attachments"],
            [{"name": "cat.png", "mime": "image/png",
              "voice": False}])
        self.assertNotIn("SECRETBYTES",
                         json.dumps(web))
        self.assertNotIn("data_b64", json.dumps(web))
        self.assertIsNone(web["cleanJunk"])
        self.assertIsNone(web["cleanLong"])
        self.assertEqual(web["listDedupe"],
                         ["c-1", "c-9"])
        self.assertEqual(web["resolved"], ["c-1"])
        self.assertEqual(web["opsSticky"],
                         [{"action": "resolve",
                           "client_id": "c-1"}])
        self.assertEqual(web["opsAck"],
                         [{"action": "ack",
                           "client_id": "c-1"}])
        self.assertEqual(web["opsLatest"],
                         [{"action": "resolve",
                           "client_id": "c-1"}])
        self.assertEqual(web["plan"]["drop"], ["c-2"])
        self.assertEqual(web["plan"]["ack"], ["c-2"])
        self.assertEqual(web["plan"]["register"], [])
        self.assertEqual(web["planClean"],
                         {"drop": [], "register": [],
                          "ack": []})
        self.assertEqual(web["panelTotal"], 3)
        self.assertEqual(web["panelRows"], [
            ["c-1", True, True, False],
            ["c-2", True, False, True],
            ["c-9", False, True, True]])
        self.assertIn("sync through", web["header"])
        self.assertIn("another device",
                      web["otherLabel"])

    def test_wiring_both_uis(self):
        for source, name in ((JS, "web"),
                             (CONSOLE, "console")):
            for needle in (
                    "/console/undelivered",
                    "undeliveredSyncNoteSync",
                    'undeliveredSyncRecord("register"',
                    'undeliveredSyncRecord("resolve"',
                    "undelivered_resolved",
                    "undeliveredSyncItems()",
                    "another device"):
                self.assertIn(needle, source,
                              f"{name}: {needle}")
        def state(source):
            start = source.index(
                "var UNDELIVERED_SYNC_OPS_KEY")
            end = source.index(
                "function breadcrumbRender", start)
            return source[start:end]
        self.assertEqual(state(JS), state(CONSOLE))


if __name__ == "__main__":
    unittest.main()
