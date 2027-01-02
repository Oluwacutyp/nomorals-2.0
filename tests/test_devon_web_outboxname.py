"""Devon web outbox/undelivered naming.

Before: device naming labelled the Devices
bar and activity bars, but synced queued and
failed sends from another device read only
"queued/failed on another device" — the
origin device was stripped on register, so
two same-kind devices stayed
indistinguishable exactly where a payload
was stranded. After: only the random
per-browser tag rides the register item, and
rows compose the owner-chosen label already
synced with presence; claimed names never
ride, junk tags strip, unnamed or legacy
rows read as before. Landed not live.
"""
import json
import pathlib
import re
import subprocess
import tempfile
import time
import unittest

from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
TOKEN = "outboxname-test-token"
DEPS = ["placevisibility", "scheduled", "remind",
        "reply-quote", "outbox", "outbox-panel",
        "outboxsync", "undelivered-panel",
        "pending-overview"]


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


class OutboxNameTests(unittest.TestCase):
    def test_pure_composition_both_uis(self):
        blocks = [
            "\n".join(_extract(JS, m) for m in DEPS),
            "\n".join(_extract(CONSOLE, m)
                      for m in DEPS)]
        for marker in ("outbox-panel", "outboxsync",
                       "undelivered-panel",
                       "pending-overview"):
            self.assertEqual(
                _extract(JS, marker),
                _extract(CONSOLE, marker), marker)
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {panel: buildOutboxPanel," +
    " label: outboxItemLabel," +
    " meta: outboxMetadata," +
    " plan: outboxSyncPlan," +
    " upanel: buildUndeliveredPanel," +
    " ulabel: undeliveredItemLabel," +
    " umeta: undeliveredMetadata," +
    " uplan: undeliveredSyncPlan," +
    " pending: buildPendingOverview," +
    " cleanOut: cleanSyncedOutboxItem," +
    " cleanUnd: cleanSyncedUndeliveredItem};");
  const p = fn();
  const now = 1700000000;
  const presence = [
    {device: "phone-tag-1", ui: "web",
     last_seen: now - 30, label: "My Phone"},
    {device: "tablet-tag-3", ui: "console",
     last_seen: now - 90,
     label: "me@secretplace.example"}];
  const synced = [
    {client_id: "c-phone", preview: "ship it",
     attempts: 1, queued_ts: now * 1000,
     device: "phone-tag-1",
     label: "Forged Name"},
    {client_id: "c-tablet", preview: "later",
     attempts: 0, queued_ts: now * 1000,
     device: "tablet-tag-3"},
    {client_id: "c-legacy", preview: "old one",
     attempts: 0, queued_ts: now * 1000},
    {client_id: "c-junk", preview: "junk tag",
     attempts: 0, queued_ts: now * 1000,
     device: "me@secretplace.example"}];
  const panel = p.panel([], "", false, synced,
    presence);
  const searched = p.panel([], "phone", false,
    synced, presence);
  const failed = [
    {client_id: "u-phone", text: "did not land",
     ts: now, device: "phone-tag-1"},
    {client_id: "u-legacy", text: "old fail",
     ts: now}];
  const upanel = p.upanel([], "", failed,
    presence);
  const usearched = p.upanel([], "phone", failed,
    presence);
  const local = [{client_id: "c-local",
    label: "mine", attempts: 0,
    queued_ts: now * 1000,
    payload: {text: "mine"}}];
  const heldLegacy = [{client_id: "c-local",
    preview: "mine", attempts: 0,
    queued_ts: now * 1000, reply: false}];
  const pend = p.pending([], [], 0, [], [],
    now * 1000, "", "all", false, synced,
    failed, presence);
  return {
    labels: panel.items.map(p.label),
    searched: searched.items.map(
      function (r) { return r.client_id; }),
    ulabels: upanel.items.map(p.ulabel),
    usearched: usearched.items.map(
      function (r) { return r.client_id; }),
    meta: p.meta(local[0], "phone-tag-1"),
    metaJunk: p.meta(local[0],
      "me@secretplace.example"),
    planRegister: p.plan(local, heldLegacy, [],
      "phone-tag-1").register,
    planSettled: p.plan(local,
      [Object.assign({}, heldLegacy[0],
        {device: "phone-tag-1"})], [],
      "phone-tag-1").register,
    umeta: p.umeta({role: "user",
      client_id: "u-local", undelivered: true,
      text: "boom", ts: now}, "phone-tag-1"),
    cleanOut: p.cleanOut(synced[0]),
    cleanJunk: p.cleanOut(synced[3]),
    cleanUnd: p.cleanUnd(
      Object.assign({}, failed[0],
        {label: "Forged Name"})),
    pendingWhen: pend.items.map(
      function (r) { return r.kind + ":" +
        r.when; })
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
        self.assertNotIn("Forged", json.dumps(web))
        # Equal queued_ts ties break by
        # client_id (consol66, server order),
        # so the phone row is not first.
        phone = [label for label in web["labels"]
                 if "ship it" in label]
        self.assertEqual(len(phone), 1)
        self.assertIn("queued on My Phone", phone[0])
        for label in web["labels"]:
            if label is not phone[0]:
                self.assertIn(
                    "queued on another device", label)
        self.assertEqual(web["searched"], ["c-phone"])
        # Equal ts ties break by client_id
        # (consol66): u-legacy lists first.
        self.assertIn("failed on another device",
                      web["ulabels"][0])
        self.assertIn("failed on My Phone",
                      web["ulabels"][1])
        self.assertEqual(web["usearched"],
                         ["u-phone"])
        self.assertEqual(web["meta"]["device"],
                         "phone-tag-1")
        self.assertNotIn("device", web["metaJunk"])
        self.assertEqual(
            web["planRegister"][0]["device"],
            "phone-tag-1")
        self.assertEqual(web["planSettled"], [])
        self.assertEqual(web["umeta"]["device"],
                         "phone-tag-1")
        self.assertEqual(web["cleanOut"]["device"],
                         "phone-tag-1")
        self.assertNotIn("label", web["cleanOut"])
        self.assertNotIn("device", web["cleanJunk"])
        self.assertEqual(web["cleanUnd"]["device"],
                         "phone-tag-1")
        self.assertNotIn("label", web["cleanUnd"])
        self.assertTrue(any(
            w.startswith("queued:queued on My Phone")
            for w in web["pendingWhen"]),
            web["pendingWhen"])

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

    def test_server_tag_kept_junk_stripped(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(
                transcript_dir=tmp)
            status, payload = adapter.set_outbox(
                "register", "c-1",
                {"client_id": "c-1",
                 "preview": "ship it",
                 "device": "phone-tag-1",
                 "label": "Forged Name"})
            self.assertEqual(status, 200)
            item = payload["outbox_items"][0]
            self.assertEqual(item["device"],
                             "phone-tag-1")
            self.assertNotIn("label", item)
            status, payload = adapter.set_outbox(
                "register", "c-2",
                {"client_id": "c-2",
                 "preview": "junk tag",
                 "device":
                     "me@secretplace.example"})
            self.assertEqual(status, 200)
            self.assertNotIn(
                "secretplace", json.dumps(payload))
            junk = [i for i in payload["outbox_items"]
                    if i["client_id"] == "c-2"][0]
            self.assertNotIn("device", junk)
            status, payload = adapter.set_undelivered(
                "register", "u-1",
                {"client_id": "u-1",
                 "text": "did not land",
                 "device": "phone-tag-1",
                 "label": "Forged Name"})
            self.assertEqual(status, 200)
            uitem = payload["undelivered_items"][0]
            self.assertEqual(uitem["device"],
                             "phone-tag-1")
            self.assertNotIn("label", uitem)
            adapter.stop()
            again = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            self.assertEqual(
                again.transcript()
                ["outbox_items"][0]["device"],
                "phone-tag-1")
            self.assertEqual(
                again.transcript()
                ["undelivered_items"][0]["device"],
                "phone-tag-1")

    def test_wiring_both_uis(self):
        for source, name in ((JS, "web"),
                             (CONSOLE, "console")):
            for needle in (
                    "outboxMetadata(itemOrId,",
                    "undeliveredMetadata(entryOrId,",
                    "placeDevice())",
                    "presenceSynced)",
                    "queued on ",
                    "failed on "):
                self.assertIn(needle, source,
                              f"{name}: {needle}")


if __name__ == "__main__":
    unittest.main()
