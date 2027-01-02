"""Devon web mark identity tails.

Pins, saved items and reactions resolve by entry id, but
that identity was outside the law the other reference
holders obey at load: a persisted mark naming a future
``t-<seq>`` or a pending scheduled/reminder send id loaded
and never healed, so when the real entry was recorded
later under that id (a reminder id even becomes the
surfaced entry's id when it fires) it inherited a pin, a
saved slot and a reaction nobody chose; twenty squat pins
also filled the pin cap and refused a real pin.

After: persisted squat marks drop at load and the cleaned
store persists; retained and aged-out marks stand.
"""
import json
import pathlib
import tempfile
import time
import unittest

from nomorals.social.chat.web import WebAdapter


class MarkIdentityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name)
        self.now = time.time()

    def _adapter(self):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token="test-token",
            transcript_dir=str(self.dir),
            media_dir=str(self.dir))
        adapter._handler = lambda message: None
        return adapter

    def _plant(self, adapter, entry):
        future = f"t-{adapter._transcript_seq + 1}"
        adapter.schedule_message(
            "held", self.now + 3600, now=self.now)
        sched_id = adapter.list_scheduled()[0]["id"]
        reminder = adapter.add_reminder(
            entry["id"], self.now + 3600, now=self.now)
        reminder_id = reminder[1]["reminder"]["reminder_id"]
        self.assertEqual(
            adapter.set_pin(entry["id"], True)[0], 200)
        self.assertEqual(
            adapter.set_saved(entry["id"], True)[0], 200)
        self.assertEqual(
            adapter.set_reaction(entry["id"], "👍")[0],
            200)
        path = self.dir / "transcript.json"
        store = json.loads(path.read_text())
        squats = (future, sched_id, reminder_id)
        for mark_id in squats + ("aged-1",):
            store["pins"].append(
                {"id": mark_id, "seq": 1,
                 "pinned_ts": self.now})
            store["saved"].append(
                {"id": mark_id, "seq": 1,
                 "saved_ts": self.now})
            store["reactions"].append(
                {"id": mark_id, "seq": 1, "emoji": "❤️",
                 "reacted_ts": self.now})
        path.write_text(json.dumps(store))
        return future, squats

    def test_persisted_mark_squats_heal_at_load(self):
        adapter = self._adapter()
        entry = adapter.record_transcript("you", "orig")
        future, squats = self._plant(adapter, entry)
        healed = self._adapter()
        for records in (healed._pins, healed._saved,
                        healed._reactions):
            ids = [r["id"] for r in records]
            self.assertEqual(
                sorted(ids), sorted([entry["id"], "aged-1"]))
            for squat in squats:
                self.assertNotIn(squat, ids)
        # The cleaned store persists: no squat reloads.
        raw = (self.dir / "transcript.json").read_text()
        for squat in squats:
            self.assertNotIn(squat, raw)
        # The later real entry inherits no mark.
        later = healed.record_transcript(
            "devon", "words never chosen")
        self.assertEqual(later["id"], future)
        self.assertNotIn(
            future,
            [s["id"] for s in
             healed._pin_snapshots_locked()])
        self.assertNotIn(
            future,
            [s["id"] for s in
             healed._saved_snapshots_locked()])
        self.assertNotIn(
            future,
            [s["id"] for s in
             healed._reaction_snapshots_locked()])

    def test_squat_pins_do_not_fill_the_cap(self):
        adapter = self._adapter()
        entry = adapter.record_transcript("you", "orig")
        path = self.dir / "transcript.json"
        store = json.loads(path.read_text())
        store["pins"] = [
            {"id": f"t-{9000 + i}", "seq": 1,
             "pinned_ts": self.now} for i in range(20)]
        store["saved"] = [
            {"id": f"t-{9000 + i}", "seq": 1,
             "saved_ts": self.now} for i in range(200)]
        store["reactions"] = [
            {"id": f"t-{9000 + i}", "seq": 1,
             "emoji": "❤️", "reacted_ts": self.now}
            for i in range(500)]
        path.write_text(json.dumps(store))
        healed = self._adapter()
        self.assertEqual(healed._pins, [])
        self.assertEqual(healed._saved, [])
        self.assertEqual(healed._reactions, [])
        self.assertEqual(
            healed.set_pin(entry["id"], True)[0], 200)
        self.assertEqual(
            healed.set_saved(entry["id"], True)[0], 200)
        self.assertEqual(
            healed.set_reaction(entry["id"], "👍")[0], 200)

    def test_retained_and_aged_marks_stand(self):
        adapter = self._adapter()
        entry = adapter.record_transcript("you", "orig")
        self._plant(adapter, entry)
        healed = self._adapter()
        pins = {s["id"]: s for s in
                healed._pin_snapshots_locked()}
        self.assertEqual(pins[entry["id"]]["text"], "orig")
        self.assertTrue(pins["aged-1"]["unavailable"])
        saved = {s["id"]: s for s in
                 healed._saved_snapshots_locked()}
        self.assertEqual(saved[entry["id"]]["text"], "orig")
        self.assertTrue(saved["aged-1"]["unavailable"])
        reactions = {s["id"]: s["emoji"] for s in
                     healed._reaction_snapshots_locked()}
        self.assertEqual(reactions[entry["id"]], "👍")
        self.assertEqual(reactions["aged-1"], "❤️")
        # Unpinning an aged-out mark still works.
        self.assertEqual(
            healed.set_pin("aged-1", False)[0], 200)


if __name__ == "__main__":
    unittest.main()
