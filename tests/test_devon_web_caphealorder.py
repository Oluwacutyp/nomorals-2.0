"""Devon web cap-before-heal order tails.

Persisted squat rows (future ``t-<seq>`` marks/places,
future-entry delivered records, entry-namespace previews
and tombstones) heal at load -- but every bounded list
was truncated to its cap BEFORE the heal ran, so a cap
full of squats pushed the honest row past the cut and
the heal then dropped the squats into an empty list:
the real pin/saved/reaction/favourite/recent, the
exactly-once delivered proof, the queued/failed preview
and the cancel tombstone were all lost on restart, and
a cancelled send could resurrect.

After: identity heals run on the whole persisted list
(the store file itself is bounded) and caps apply to
what survives; honest over-cap rows still cap in the
same order as before.
"""
import json
import pathlib
import tempfile
import time
import unittest

from nomorals.social.chat.web import WebAdapter


class CapHealOrderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name)
        self.now = time.time()

    def _adapter(self):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token="t",
            transcript_dir=str(self.dir),
            media_dir=str(self.dir))
        adapter._handler = lambda message: None
        return adapter

    def _store(self):
        return json.loads(
            (self.dir / "transcript.json").read_text())

    def _write(self, store):
        (self.dir / "transcript.json").write_text(
            json.dumps(store))

    def test_squat_marks_and_places_do_not_evict_honest(self):
        adapter = self._adapter()
        entry = adapter.record_transcript("you", "orig")
        store = self._store()
        store["pins"] = [
            {"id": f"t-{9000 + i}", "seq": 1,
             "pinned_ts": self.now} for i in range(20)] + [
            {"id": entry["id"], "seq": 1,
             "pinned_ts": self.now}]
        store["saved"] = [
            {"id": entry["id"], "seq": 1,
             "saved_ts": self.now}] + [
            {"id": f"t-{9000 + i}", "seq": 1,
             "saved_ts": self.now} for i in range(200)]
        store["reactions"] = [
            {"id": f"t-{9000 + i}", "seq": 1,
             "emoji": "❤️", "reacted_ts": self.now}
            for i in range(500)] + [
            {"id": entry["id"], "seq": 1,
             "emoji": "👍", "reacted_ts": self.now}]
        store["favourites"] = [
            {"hash": f"#/chat/msg/t-{9000 + i}",
             "pinned_ts": self.now} for i in range(12)] + [
            {"hash": "#/chat/msg/aged-1",
             "pinned_ts": self.now}]
        store["recents"] = [
            {"hash": f"#/chat/msg/t-{9000 + i}",
             "visited_ts": self.now} for i in range(8)] + [
            {"hash": "#/chat/msg/aged-2",
             "visited_ts": self.now}]
        self._write(store)
        healed = self._adapter()
        self.assertEqual(
            [r["id"] for r in healed._pins], [entry["id"]])
        self.assertEqual(
            [r["id"] for r in healed._saved], [entry["id"]])
        self.assertEqual(
            [r["id"] for r in healed._reactions],
            [entry["id"]])
        self.assertEqual(
            [r["hash"] for r in healed._favourites],
            ["#/chat/msg/aged-1"])
        self.assertEqual(
            [r["hash"] for r in healed._recents],
            ["#/chat/msg/aged-2"])
        # Cleaned store persists, squats gone.
        raw = (self.dir / "transcript.json").read_text()
        self.assertNotIn("t-9000", raw)

    def test_squat_delivered_and_previews_do_not_evict(self):
        adapter = self._adapter()
        entry = adapter.record_transcript("you", "orig")
        store = self._store()
        store["delivered"] = [
            {"client_id": "honest-send",
             "entry_id": entry["id"], "seq": 1,
             "ts": self.now}] + [
            {"client_id": f"squat-{i}",
             "entry_id": f"t-{9000 + i}", "seq": 1,
             "ts": self.now} for i in range(500)]
        store["outbox_items"] = [
            {"client_id": f"t-{9000 + i}",
             "preview": "squat", "attempts": 0,
             "queued_ts": int(self.now * 1000),
             "reply": False} for i in range(60)] + [
            {"client_id": "honest-queued",
             "preview": "real words", "attempts": 0,
             "queued_ts": int(self.now * 1000),
             "reply": False}]
        store["undelivered_items"] = [
            {"client_id": f"t-{9000 + i}",
             "text": "squat", "ts": self.now}
            for i in range(60)] + [
            {"client_id": "honest-failed",
             "text": "real failed", "ts": self.now}]
        self._write(store)
        healed = self._adapter()
        self.assertEqual(
            [r["client_id"] for r in healed._delivered],
            ["honest-send"])
        self.assertIsNotNone(
            healed.delivered_reply("honest-send"))
        self.assertEqual(
            [i["client_id"] for i in healed._outbox_items],
            ["honest-queued"])
        self.assertEqual(
            [i["client_id"]
             for i in healed._undelivered_items],
            ["honest-failed"])

    def test_squat_tombstones_do_not_evict_honest(self):
        adapter = self._adapter()
        adapter.record_transcript("you", "orig")
        store = self._store()
        store["outbox_cancelled"] = [
            f"t-{9000 + i}" for i in range(500)] + [
            "honest-cancel"]
        store["undelivered_resolved"] = [
            f"t-{9000 + i}" for i in range(500)] + [
            "honest-resolve"]
        self._write(store)
        healed = self._adapter()
        self.assertEqual(
            healed._outbox_cancelled, ["honest-cancel"])
        self.assertEqual(
            healed._undelivered_resolved,
            ["honest-resolve"])
        # The cancelled send stays cancelled at intake.
        self.assertTrue(
            healed.outbox_cancelled("honest-cancel"))
        self.assertEqual(
            healed.claim_send("honest-cancel")[0],
            "cancelled")
        # Honest over-cap rows still cap in order.
        store = self._store()
        store["pins"] = [
            {"id": f"aged-{i}", "seq": 1,
             "pinned_ts": self.now} for i in range(25)]
        store["saved"] = [
            {"id": f"aged-{i}", "seq": 1,
             "saved_ts": self.now} for i in range(205)]
        self._write(store)
        capped = self._adapter()
        self.assertEqual(
            [r["id"] for r in capped._pins],
            [f"aged-{i}" for i in range(20)])
        # Newest saved first (consol66 sort
        # before cap); same 200 survivors.
        self.assertEqual(
            [r["id"] for r in capped._saved],
            [f"aged-{i}"
             for i in range(204, 4, -1)])


if __name__ == "__main__":
    unittest.main()
