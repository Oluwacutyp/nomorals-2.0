"""Devon web place-hash identity tails.

Favourite / recent / current-place hashes can name a
transcript entry (``#/chat/msg/<id>``), but that identity
was outside every law the other reference holders obey:
import reserved pin/saved/reaction/quote/send ids, never
place-hash ids, so a forged re-import of an aged-out id
sold its words as the favourite/recent/current deep-link
target; the place doors themselves accepted a future
``t-<seq>`` (pre-claiming a message that does not exist
yet) and a pending scheduled id (the send namespace, not
an entry); and one import batch could claim the same
unknown media descriptor on two entries, because the
claimed set never learned what the batch itself kept.

After: place-hash ids are reserved on import, the place
doors refuse future/send identities in words (unpinning
still removes), a persisted squat heals at load, and a
descriptor is claimed once per batch.
"""
import json
import pathlib
import tempfile
import time
import unittest

from nomorals.social.chat.web import WebAdapter


class PlaceIdentityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name)
        self.now = time.time()

    def _adapter(self):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token="x",
            transcript_dir=str(self.dir))
        adapter._handler = lambda message: None
        return adapter

    def test_import_reserves_place_hash_ids(self):
        adapter = self._adapter()
        adapter.record_transcript("you", "orig")
        self.assertEqual(adapter.set_favourite(
            "#/chat/msg/aged-1", True)[0], 200)
        self.assertEqual(adapter.set_recent(
            "#/chat/thread/aged-2", False)[0], 200)
        self.assertEqual(adapter.set_current_place(
            "#/chat/msg/aged-3", "device-1234")[0], 200)
        result = adapter.import_transcript([
            {"id": "aged-1", "role": "devon",
             "text": "FORGED fav"},
            {"id": "aged-2", "role": "devon",
             "text": "FORGED recent"},
            {"id": "aged-3", "role": "devon",
             "text": "FORGED place"},
            {"id": "legacy-1", "role": "you",
             "text": "legacy ok"}])
        self.assertEqual(result["imported"], 1)
        self.assertEqual(result["skipped"], 3)
        self.assertEqual(
            [e["id"] for e in adapter._transcript],
            ["t-1", "legacy-1"])

    def test_place_doors_refuse_future_and_send_ids(self):
        adapter = self._adapter()
        entry = adapter.record_transcript("you", "orig")
        sched_id = adapter.schedule_message(
            "sched words", self.now + 3600)[1][
                "scheduled_item"]["id"]
        for bad in ("#/chat/msg/t-999999",
                    f"#/chat/msg/{sched_id}"):
            self.assertEqual(adapter.set_favourite(
                bad, True)[0], 400, bad)
            self.assertEqual(adapter.set_recent(
                bad, False)[0], 400, bad)
            self.assertEqual(adapter.set_current_place(
                bad, "device-1234")[0], 400, bad)
        self.assertEqual(adapter._favourites, [])
        self.assertEqual(adapter._recents, [])
        self.assertIsNone(adapter._current_place)
        # Retained and aged-out entry places still work.
        self.assertEqual(adapter.set_favourite(
            f"#/chat/msg/{entry['id']}", True)[0], 200)
        self.assertEqual(adapter.set_recent(
            "#/chat/msg/aged-1", False)[0], 200)
        # A persisted squat heals at load and persists.
        stored = json.loads(
            (self.dir / "transcript.json").read_text())
        stored["favourites"] = [
            {"hash": "#/chat/msg/t-999999",
             "pinned_ts": self.now},
            {"hash": "#/chat/msg/aged-1",
             "pinned_ts": self.now}]
        stored["recents"] = [
            {"hash": f"#/chat/msg/{sched_id}",
             "visited_ts": self.now}]
        stored["current_place"] = {
            "hash": "#/chat/msg/t-999999",
            "device": "device-1234", "ts": self.now}
        (self.dir / "transcript.json").write_text(
            json.dumps(stored))
        healed = self._adapter()
        self.assertEqual(
            [r["hash"] for r in healed._favourites],
            ["#/chat/msg/aged-1"])
        self.assertEqual(healed._recents, [])
        self.assertIsNone(healed._current_place)
        stored = json.loads(
            (self.dir / "transcript.json").read_text())
        self.assertEqual(
            [r["hash"] for r in stored["favourites"]],
            ["#/chat/msg/aged-1"])
        self.assertEqual(stored["recents"], [])

    def test_import_batch_claims_descriptor_once(self):
        adapter = self._adapter()
        desc = {"id": "unknown-desc-1", "kind": "image",
                "name": "p.png", "caption": "cap",
                "mime": "image/png"}
        result = adapter.import_transcript([
            {"id": "batch-1", "role": "you", "text": "one",
             "attachments": [dict(desc)]},
            {"id": "batch-2", "role": "you", "text": "two",
             "attachments": [dict(desc, caption="other")]}])
        self.assertEqual(result["imported"], 2)
        by_id = {e["id"]: e for e in adapter._transcript}
        self.assertEqual(
            [d["id"] for d in
             by_id["batch-1"]["attachments"]],
            ["unknown-desc-1"])
        self.assertNotIn("attachments", by_id["batch-2"])
        self.assertNotIn("media", by_id["batch-2"])


if __name__ == "__main__":
    unittest.main()
