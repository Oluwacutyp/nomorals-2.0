"""Devon web persisted future-ts / attempts tails.

Mark, place and outbox times are stamped when the
event happens, but a persisted far-future value
(the 2100 bound) loaded unhealed: a future
saved_ts topped the newest-first saved list
forever (a new save ranked below it), a future
current-place ts never read fresh elsewhere and
re-recording the same place kept it, and outbox
attempts at the JS safe-int ceiling crossed it
on the next retry and reset on reload.

After: server-stamped times past the clock-skew
allowance read as unknown at load/register, a
future place reads unset, attempts clamp to the
counter ceiling, the cleaned store persists,
and honest recent times stand. Scheduled and
reminder times are legitimately future and are
not touched.
"""
import json
import pathlib
import tempfile
import time
import unittest

from nomorals.social.chat.web import WebAdapter

FUTURE = 4102444799
MAX_SAFE = 9007199254740991
CEILING = 10 ** 15


class FutureTsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = pathlib.Path(self.tmp.name)
        self.now = time.time()

    def _adapter(self):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token="x",
            transcript_dir=str(self.dir),
            media_dir=str(self.dir))
        adapter._handler = lambda message: None
        return adapter

    def _plant(self, **fields):
        path = self.dir / "transcript.json"
        store = json.loads(path.read_text())
        store.update(fields)
        path.write_text(json.dumps(store))
        return path

    def test_future_saved_and_place_heal(self):
        adapter = self._adapter()
        first = adapter.record_transcript("you", "orig")
        second = adapter.record_transcript("you", "second")
        third = adapter.record_transcript("you", "third")
        path = self._plant(
            saved=[
                {"id": first["id"], "seq": 1,
                 "saved_ts": FUTURE},
                {"id": second["id"], "seq": 2,
                 "saved_ts": self.now}],
            current_place={
                "hash": "#/chat",
                "device": "dev-12345678",
                "ts": FUTURE})
        healed = self._adapter()
        sync = healed.transcript()
        self.assertEqual(
            [s["id"] for s in sync["saved"]],
            [second["id"], first["id"]])
        self.assertNotIn(
            "saved_ts", sync["saved"][1])
        self.assertIsNone(sync["current_place"])
        status, payload = healed.set_saved(
            third["id"], True)
        self.assertEqual(status, 200)
        self.assertEqual(
            payload["saved_list"][0]["id"],
            third["id"])
        status, payload = healed.set_current_place(
            "#/chat", "dev-12345678")
        self.assertEqual(status, 200)
        self.assertNotIn("already_current", payload)
        self.assertLess(
            payload["current_place"]["ts"],
            self.now + 300)
        reloaded = self._adapter().transcript()
        self.assertEqual(
            reloaded["saved"][0]["id"], third["id"])
        self.assertNotIn(str(FUTURE), path.read_text())

    def test_future_mark_outbox_tails_heal(self):
        adapter = self._adapter()
        entry = adapter.record_transcript("you", "orig")
        path = self._plant(
            pins=[{"id": entry["id"], "seq": 1,
                   "pinned_ts": FUTURE}],
            favourites=[{"hash": "#/chat",
                         "pinned_ts": FUTURE}],
            recents=[{"hash": "#/chat",
                      "visited_ts": FUTURE}],
            emoji_recents=[{"emoji": "\U0001F525",
                            "picked_ts": FUTURE}],
            reactions=[{"id": entry["id"], "seq": 1,
                        "emoji": "\U0001F525",
                        "reacted_ts": FUTURE}],
            outbox_items=[{
                "client_id": "c1", "preview": "hi",
                "attempts": MAX_SAFE,
                "queued_ts": FUTURE * 1000}],
            undelivered_items=[{
                "client_id": "c2", "text": "hi",
                "ts": FUTURE}])
        healed = self._adapter()
        self.assertEqual(
            healed._pins[0]["pinned_ts"], 0.0)
        self.assertEqual(
            healed._favourites[0]["pinned_ts"], 0.0)
        self.assertEqual(
            healed._recents[0]["visited_ts"], 0.0)
        self.assertEqual(
            healed._emoji_recents[0]["picked_ts"], 0.0)
        self.assertEqual(
            healed._reactions[0]["reacted_ts"], 0.0)
        sync = healed.transcript()
        self.assertEqual(
            sync["outbox_items"][0]["attempts"],
            CEILING)
        self.assertEqual(
            sync["outbox_items"][0]["queued_ts"], 0)
        self.assertEqual(
            sync["undelivered_items"][0]["ts"], 0.0)
        stored = path.read_text()
        self.assertNotIn(str(FUTURE), stored)
        self.assertNotIn(str(MAX_SAFE), stored)

    def test_honest_recent_times_stand(self):
        adapter = self._adapter()
        entry = adapter.record_transcript("you", "orig")
        recent = self.now - 10
        skew = self.now + 60
        self._plant(
            saved=[{"id": entry["id"], "seq": 1,
                    "saved_ts": recent}],
            current_place={
                "hash": "#/chat",
                "device": "dev-12345678",
                "ts": skew},
            outbox_items=[{
                "client_id": "c1", "preview": "hi",
                "attempts": 3,
                "queued_ts": int(recent * 1000)}],
            undelivered_items=[{
                "client_id": "c2", "text": "hi",
                "ts": recent}])
        healed = self._adapter()
        sync = healed.transcript()
        self.assertEqual(
            sync["saved"][0]["saved_ts"], recent)
        self.assertEqual(
            sync["current_place"]["ts"], skew)
        self.assertEqual(
            sync["outbox_items"][0]["attempts"], 3)
        self.assertEqual(
            sync["outbox_items"][0]["queued_ts"],
            float(int(recent * 1000)))
        self.assertEqual(
            sync["undelivered_items"][0]["ts"], recent)


if __name__ == "__main__":
    unittest.main()
