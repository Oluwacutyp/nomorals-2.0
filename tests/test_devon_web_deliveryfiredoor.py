"""Devon web delivery-door race (consol33).

Before: only the reaction door serialised commit +
delivery against clear/delete (consol32). The main
send and scheduled-fire doors recorded, then
delivered outside any such lock, and edit took no
delivery lock at all: a clear landing between record
and delivery still delivered the scheduled words
with the cleared quote snapshot, an edit in that gap
left Devon holding the edited-out words while the
record showed the new ones, and a delete in that gap
delivered the deleted words. A clear during a main
or scheduled delivery likewise completed mid-flight.
After: quote refresh + record + delivery on the main
and scheduled doors are serialised against
clear/edit/delete and other deliveries (the reaction
lock, now every delivery door) -- a clear/edit/delete
waits for the in-flight delivery and then wins, and
delivery order matches record order. Landed != live.
"""
import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

from nomorals.social.chat.web import WebAdapter

SECRET = "deliveryfiredoor-secret"


class DeliveryFireDoorTests(unittest.TestCase):
    def _adapter(self, tmp):
        return WebAdapter(
            host="127.0.0.1", port=0, token=SECRET,
            transcript_dir=tmp, media_dir=tmp)

    def _blocking(self, adapter, seen):
        entered = threading.Event()
        gate = threading.Event()

        def handler(message):
            seen.append(message)
            entered.set()
            gate.wait(5)
            adapter.send(adapter.chat, "reply words")

        adapter._handler = handler
        return entered, gate

    def test_scheduled_clear_waits_then_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._adapter(tmp)
            seen = []
            entered, gate = self._blocking(adapter, seen)
            parent = adapter.record_transcript(
                "devon", "quoted words")
            now = time.time()
            status, _ = adapter.schedule_message(
                "scheduled words", now + 3600,
                quote={"id": parent["id"],
                       "role": "devon",
                       "text": "quoted words"})
            self.assertEqual(status, 200)
            fire = threading.Thread(
                target=lambda: adapter.fire_due_scheduled(
                    now=now + 3601))
            fire.start()
            self.assertTrue(entered.wait(5))
            cleared = threading.Event()

            def clear():
                adapter.clear_transcript()
                cleared.set()

            clearer = threading.Thread(target=clear)
            clearer.start()
            time.sleep(0.3)
            self.assertFalse(cleared.is_set())
            gate.set()
            fire.join(5)
            clearer.join(5)
            self.assertEqual(
                [m.text for m in seen],
                ["scheduled words"])
            self.assertEqual(
                seen[0].meta.get("quoted_text"),
                "quoted words")
            self.assertEqual(
                adapter.transcript()["entries"], [])
            self.assertEqual(adapter.list_scheduled(), [])

    def test_scheduled_edit_and_delete_wait(self):
        for kind in ("edit", "delete"):
            with tempfile.TemporaryDirectory() as tmp:
                adapter = self._adapter(tmp)
                seen = []
                entered, gate = self._blocking(
                    adapter, seen)
                now = time.time()
                adapter.schedule_message(
                    "old words", now + 3600)
                fire = threading.Thread(
                    target=lambda: adapter
                    .fire_due_scheduled(now=now + 3601))
                fire.start()
                self.assertTrue(entered.wait(5))
                entry_id = adapter.transcript(
                )["entries"][0]["id"]
                done = threading.Event()
                result = {}

                def mutate():
                    if kind == "edit":
                        result["r"] = adapter \
                            .edit_transcript_entry(
                                entry_id, "new words")
                    else:
                        result["r"] = adapter \
                            .delete_transcript_entry(
                                entry_id)
                    done.set()

                mutator = threading.Thread(target=mutate)
                mutator.start()
                time.sleep(0.3)
                self.assertFalse(done.is_set(), kind)
                gate.set()
                fire.join(5)
                mutator.join(5)
                self.assertEqual(result["r"][0], 200)
                self.assertEqual(
                    [m.text for m in seen], ["old words"])
                entries = adapter.transcript()["entries"]
                if kind == "edit":
                    self.assertEqual(
                        [e.get("text") for e in entries],
                        ["new words", "reply words"])
                else:
                    self.assertEqual(
                        entries[0].get("deleted"), True)
                    self.assertEqual(
                        entries[0].get("text"), "")

    def test_main_clear_waits_then_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._adapter(tmp)
            seen = []
            entered, gate = self._blocking(adapter, seen)
            self.assertTrue(adapter.start(seen_handler(
                adapter, seen, entered, gate)))
            self.addCleanup(adapter.stop)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline \
                    and not adapter.port:
                time.sleep(0.05)
            results = {}

            def post(path, body, key):
                req = urllib.request.Request(
                    f"http://127.0.0.1:{adapter.port}{path}",
                    data=json.dumps(body).encode(),
                    method="POST",
                    headers={
                        "Content-Type": "application/json",
                        "X-Console-Token": SECRET})
                try:
                    with urllib.request.urlopen(
                            req, timeout=10) as resp:
                        results[key] = (
                            resp.status,
                            json.loads(resp.read()))
                except urllib.error.HTTPError as exc:
                    results[key] = (
                        exc.code, json.loads(exc.read()))

            sender = threading.Thread(
                target=lambda: post(
                    "/console/message",
                    {"text": "hello",
                     "session_id": "tab-1",
                     "client_id": "c-door1"}, "send"))
            sender.start()
            self.assertTrue(entered.wait(5))
            clearer = threading.Thread(
                target=lambda: post(
                    "/console/transcript/clear", {},
                    "clear"))
            clearer.start()
            time.sleep(0.3)
            self.assertNotIn("clear", results)
            gate.set()
            sender.join(10)
            clearer.join(10)
            self.assertEqual(results["send"][0], 200)
            self.assertEqual(results["clear"][0], 200)
            self.assertEqual(
                [m.text for m in seen], ["hello"])
            self.assertEqual(
                adapter.transcript()["entries"], [])


def seen_handler(adapter, seen, entered, gate):
    def handler(message):
        seen.append(message)
        entered.set()
        gate.wait(5)
        adapter.send(adapter.chat, "reply words")
    return handler


if __name__ == "__main__":
    unittest.main()
