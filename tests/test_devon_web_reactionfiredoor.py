"""Devon web reaction delivery race (consol32).

Before: set_reaction committed under the lock, then
delivered to the runtime after releasing it, capturing
the epoch at delivery time. A clear-everywhere landing
while delivery was in flight still let the handler's
reply record into the cleared transcript; a delete
landing mid-delivery removed the reaction the runtime
was being told about; and two rapid reactions could
deliver to the runtime in the opposite order to the
stored state. The main send and pending-fire doors
already capture the epoch at claim; the reaction door
did not. After: reaction commit + delivery are
serialised against clear/delete and each other, and
the epoch is captured at commit -- a clear/delete
waits for the in-flight delivery and then wins, the
reply is wiped with the clear, and delivery order
matches stored order. Landed != live.
"""
import tempfile
import threading
import time
import unittest

from nomorals.social.chat.web import WebAdapter


class ReactionFireDoorTests(unittest.TestCase):
    def _adapter(self, tmp):
        return WebAdapter(
            host="127.0.0.1", port=0, token="t",
            transcript_dir=tmp, media_dir=tmp)

    def test_clear_waits_for_delivery_then_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._adapter(tmp)
            entry = adapter.record_transcript(
                "devon", "secret words")
            seen = []
            gate = threading.Event()
            entered = threading.Event()

            def handler(message):
                seen.append(
                    message.meta.get("reaction_new"))
                entered.set()
                gate.wait(5)
                adapter.send(
                    adapter.chat, "reply to reaction")

            adapter._handler = handler
            react = threading.Thread(
                target=lambda: adapter.set_reaction(
                    entry["id"], "❤️"))
            react.start()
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
            react.join(5)
            clearer.join(5)
            self.assertEqual(seen, [["❤️"]])
            self.assertEqual(
                adapter.transcript()["entries"], [])
            self.assertEqual(
                adapter.transcript()["reactions"], [])

    def test_delete_waits_for_delivery_then_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._adapter(tmp)
            entry = adapter.record_transcript(
                "you", "my words")
            seen = []
            gate = threading.Event()
            entered = threading.Event()

            def handler(message):
                seen.append(
                    message.meta.get("reaction_new"))
                entered.set()
                gate.wait(5)

            adapter._handler = handler
            react = threading.Thread(
                target=lambda: adapter.set_reaction(
                    entry["id"], "🔥"))
            react.start()
            self.assertTrue(entered.wait(5))
            deleted = threading.Event()

            def delete():
                adapter.delete_transcript_entry(
                    entry["id"])
                deleted.set()

            deleter = threading.Thread(target=delete)
            deleter.start()
            time.sleep(0.3)
            self.assertFalse(deleted.is_set())
            gate.set()
            react.join(5)
            deleter.join(5)
            self.assertEqual(seen, [["🔥"]])
            self.assertEqual(
                adapter.transcript()["reactions"], [])

    def test_delivery_order_matches_stored_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._adapter(tmp)
            entry = adapter.record_transcript(
                "devon", "words")
            seen = []
            gate = threading.Event()
            entered = threading.Event()

            def handler(message):
                if message.meta.get(
                        "reaction_new") == ["❤️"]:
                    entered.set()
                    gate.wait(5)
                seen.append(
                    message.meta.get("reaction_new"))

            adapter._handler = handler
            first = threading.Thread(
                target=lambda: adapter.set_reaction(
                    entry["id"], "❤️"))
            first.start()
            self.assertTrue(entered.wait(5))
            second = threading.Thread(
                target=lambda: adapter.set_reaction(
                    entry["id"], "🔥"))
            second.start()
            time.sleep(0.3)
            gate.set()
            first.join(5)
            second.join(5)
            self.assertEqual(seen, [["❤️"], ["🔥"]])
            reactions = adapter.transcript()["reactions"]
            self.assertEqual(
                [r["emoji"] for r in reactions], ["🔥"])


if __name__ == "__main__":
    unittest.main()
