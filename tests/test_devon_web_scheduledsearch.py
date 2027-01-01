"""Devon web scheduled search/filter + reschedule.

Before: the pending scheduled list in both UIs listed
every held message with no search, no time filter, and
no way to move a send time — cancel and re-schedule was
the only route, losing the scheduled identity.

After: both UIs search pending scheduled words (and any
quoted words) and filter by when (overdue/today/
tomorrow/this week/later), composing together, with
cancel unchanged and honest pending-scope words. Each
row also carries Reschedule +1h (send time pushed an
hour later) and Reschedule tomorrow 9am, moving the
same scheduled message server-side (same id, words and
quote unchanged, owner-only on both routes,
past/too-far/forged/firing refusals change nothing).
Identical pure logic both UIs; textContent-only.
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
HTML = (ROOT / "web/vercel/index.html").read_text()
SECRET = "scheduledsearch-secret"
HOUR = 3600.0


def _http(method, url, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json",
                 **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


class RescheduleHttpTests(unittest.TestCase):
    def _started(self, **kw):
        adapter = WebAdapter(host="127.0.0.1", port=0,
                             token=SECRET, **kw)
        self.delivered = []

        def handler(message):
            self.delivered.append(message.text)
            adapter.send(message.chat, "reply")

        self.assertTrue(adapter.start(handler))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter

    def _post(self, adapter, path, body, token=SECRET):
        return _http("POST",
                     f"http://127.0.0.1:{adapter.port}{path}",
                     body, {"X-Console-Token": token})

    def test_reschedule_moves_same_item_and_refusals(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(transcript_dir=tmp)
            now = time.time()
            status, raw = self._post(
                adapter, "/console/scheduled",
                {"text": "ship the cat plan",
                 "send_at": now + HOUR})
            self.assertEqual(status, 200, raw)
            item = json.loads(raw)["scheduled_item"]
            sid = item["id"]
            status, raw = self._post(
                adapter, "/console/scheduled",
                {"text": "later note",
                 "send_at": now + 2 * HOUR})
            self.assertEqual(status, 200, raw)
            # Move the first past the second: same id and
            # words, re-sorted soonest-first.
            status, raw = self._post(
                adapter, "/console/scheduled/reschedule",
                {"id": sid, "send_at": now + 3 * HOUR,
                 "text": "forged words"})
            self.assertEqual(status, 200, raw)
            payload = json.loads(raw)
            self.assertEqual(payload["scheduled_item"]["id"],
                             sid)
            self.assertEqual(
                payload["scheduled_item"]["text"],
                "ship the cat plan")
            self.assertEqual(
                [i["text"] for i in payload["scheduled"]],
                ["later note", "ship the cat plan"])
            moved = adapter.list_scheduled()
            # Same time answers already_set, unchanged.
            status, raw = self._post(
                adapter, "/console/scheduled/reschedule",
                {"id": sid, "send_at": now + 3 * HOUR})
            self.assertEqual(status, 200, raw)
            self.assertTrue(json.loads(raw)["already_set"])
            # Refusals change nothing.
            for body, want in [
                    ({"id": sid, "send_at": now - 10},
                     (400, "send_at_in_past")),
                    ({"id": sid,
                      "send_at": now + 400 * 24 * HOUR},
                     (400, "send_at_too_far")),
                    ({"id": sid, "send_at": "tomorrow"},
                     (400, "invalid_send_at")),
                    ({"id": "sched-forged",
                      "send_at": now + 4 * HOUR},
                     (404, "scheduled_unknown")),
                    ({"id": "bad id!",
                      "send_at": now + 4 * HOUR},
                     (400, "invalid_scheduled_id"))]:
                status, raw = self._post(
                    adapter, "/console/scheduled/reschedule",
                    body)
                self.assertEqual(
                    (status, json.loads(raw)["code"]), want,
                    body)
                self.assertEqual(adapter.list_scheduled(),
                                 moved)
            # Bad token and query token refuse, value hidden.
            status, _raw = self._post(
                adapter, "/console/scheduled/reschedule",
                {"id": sid, "send_at": now + 5 * HOUR},
                token="wrong")
            self.assertEqual(status, 403)
            status, raw = _http(
                "POST",
                f"http://127.0.0.1:{adapter.port}"
                f"/console/scheduled/reschedule?token={SECRET}",
                {"id": sid, "send_at": now + 5 * HOUR},
                {"X-Console-Token": SECRET})
            self.assertEqual(status, 403)
            self.assertNotIn(SECRET.encode(), raw)
            self.assertEqual(adapter.list_scheduled(), moved)
            # It does not fire at the old time; it fires
            # once at the new time after a restart.
            self.assertEqual(
                adapter.fire_due_scheduled(
                    now=now + HOUR + 5), 0)
            adapter.stop()
            again = WebAdapter(host="127.0.0.1", port=0,
                               token=SECRET,
                               transcript_dir=tmp)
            self.assertEqual(
                [i["id"] for i in again.list_scheduled()],
                [i["id"] for i in moved])
            self.assertTrue(again.start(
                lambda m: self.delivered.append(m.text)))
            self.addCleanup(again.stop)
            self.assertEqual(
                again.fire_due_scheduled(
                    now=now + 3 * HOUR + 5), 2)
            self.assertEqual(
                again.fire_due_scheduled(
                    now=now + 4 * HOUR), 0)
            self.assertEqual(
                sorted(self.delivered),
                ["later note", "ship the cat plan"])

    def test_bridge_owner_only_and_known_fields(self):
        adapter = self._started()
        api = APIServer(
            types.SimpleNamespace(), token="api-secret",
            console_origin=f"http://127.0.0.1:{adapter.port}",
            console_token=SECRET)
        now = time.time()
        status, payload = api.dispatch(
            "POST", "/console/scheduled",
            {"text": "seed", "send_at": now + HOUR}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        sid = payload["scheduled_item"]["id"]
        # Non-owner refused pre-upstream.
        status, _payload = api.dispatch(
            "POST", "/console/scheduled/reschedule",
            {"id": sid, "send_at": now + 2 * HOUR}, {},
            principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        self.assertEqual(
            adapter.list_scheduled()[0]["send_at"],
            now + HOUR)
        # Owner reschedule crosses; smuggled fields dropped.
        status, payload = api.dispatch(
            "POST", "/console/scheduled/reschedule",
            {"id": sid, "send_at": now + 2 * HOUR,
             "text": "forged", "person_id": "forged"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["scheduled"][0]["send_at"],
                         now + 2 * HOUR)
        self.assertEqual(payload["scheduled"][0]["text"],
                         "seed")
        status, payload = api.dispatch(
            "POST", "/console/scheduled/reschedule",
            {"id": sid, "send_at": "tomorrow"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload["code"]),
                         (400, "invalid_send_at"))


@unittest.skipUnless(shutil.which("node"), "node required")
class ScheduledSearchLogicTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* scheduled:start.*?"
            r"/\* scheduled:end \*/",
            source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        script = r"""
const blocks = JSON.parse(process.argv[1]);
// Local noon so today/tomorrow buckets are stable.
const base = new Date(2027, 0, 15, 12, 0, 0);
const now = base.getTime();
const H = 3600000, D = 86400000;
const items = [
  {id: "sched-old", text: "overdue cat",
   send_at: (now - H) / 1000},
  {id: "sched-today", text: "ship the Cat plan",
   send_at: (now + 2 * H) / 1000,
   quote: {text: "quoted zebra words", role: "devon"},
   token: "smuggled"},
  {id: "sched-tomorrow", text: "plain note",
   send_at: (now + D) / 1000},
  {id: "sched-week", text: "weekend cat",
   send_at: (now + 3 * D) / 1000},
  {id: "sched-later", text: "far future",
   send_at: (now + 30 * D) / 1000},
  {id: "bad id!", text: "forged", send_at: now / 1000},
  {id: "sched-empty", text: "  ",
   send_at: now / 1000}];
const out = blocks.map((block) => {
  const f = new Function(block +
    "; return {filterScheduled, scheduledSearchHeader," +
    " scheduledCleanList, rescheduleScheduledAt," +
    " scheduledWhenBucket};")();
  const all = f.filterScheduled(items, "", "all", now);
  const cat = f.filterScheduled(items, "CAT", "all", now);
  const quote = f.filterScheduled(items, "zebra", "all",
    now);
  const today = f.filterScheduled(items, "", "today",
    now);
  const catWeek = f.filterScheduled(items, "cat",
    "week", now);
  const overdue = f.filterScheduled(items, "",
    "overdue", now);
  const junk = f.filterScheduled(items, "", "whenever",
    now);
  const none = f.filterScheduled(items, "zzz", "all",
    now);
  const empty = f.filterScheduled([], "", "all", now);
  const tomorrow = f.rescheduleScheduledAt(
    "tomorrow", items[1], now);
  const tomDate = new Date(tomorrow);
  return {all: all, cat: cat, quote: quote,
    today: today, catWeek: catWeek, overdue: overdue,
    junk: junk, none: none, empty: empty,
    header: f.scheduledSearchHeader(all),
    catHeader: f.scheduledSearchHeader(cat),
    noneHeader: f.scheduledSearchHeader(none),
    emptyHeader: f.scheduledSearchHeader(empty),
    cleaned: f.scheduledCleanList(items),
    buckets: items.slice(0, 5).map((i) =>
      f.scheduledWhenBucket(i.send_at * 1000, now)),
    plus1h: f.rescheduleScheduledAt("1h", items[1], now),
    overdue1h: f.rescheduleScheduledAt(
      "1h", items[0], now),
    badKind: String(f.rescheduleScheduledAt(
      "whenever", items[1], now)),
    forged: String(f.rescheduleScheduledAt(
      "1h", {id: "bad id!"}, now)),
    tomorrowHours: tomDate.getHours(),
    tomorrowMinutes: tomDate.getMinutes(),
    tomorrowAfterNow: tomorrow > now};
});
console.log(JSON.stringify(out));
"""
        blocks = [self._extract(JS),
                  self._extract(web_mod._CONSOLE_PAGE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure scheduled block identical")
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        self.assertEqual(r["all"]["total"], 5)
        self.assertEqual(
            [i["id"] for i in r["cat"]["items"]],
            ["sched-old", "sched-today", "sched-week"])
        self.assertEqual(
            [i["id"] for i in r["quote"]["items"]],
            ["sched-today"])
        self.assertEqual(
            [i["id"] for i in r["today"]["items"]],
            ["sched-today"])
        self.assertEqual(
            [i["id"] for i in r["catWeek"]["items"]],
            ["sched-week"])
        self.assertEqual(
            [i["id"] for i in r["overdue"]["items"]],
            ["sched-old"])
        self.assertEqual(r["junk"]["when"], "all")
        self.assertEqual(r["junk"]["matching"], 5)
        self.assertEqual(r["none"]["matching"], 0)
        self.assertIn("No pending scheduled message "
                      "matches", r["noneHeader"])
        self.assertIn("Nothing scheduled yet",
                      r["emptyHeader"])
        self.assertIn("not Devon's memory", r["header"])
        self.assertIn('matching "cat"', r["catHeader"])
        self.assertEqual(
            r["buckets"],
            ["overdue", "today", "tomorrow", "week",
             "later"])
        cleaned = {i["id"]: i for i in r["cleaned"]}
        self.assertNotIn("token", cleaned["sched-today"])
        self.assertEqual(
            cleaned["sched-today"]["quote_text"],
            "quoted zebra words")
        # +1h from a future send vs +1h from now (overdue).
        self.assertEqual(r["plus1h"] - r["overdue1h"],
                         2 * 3600000)
        self.assertEqual(r["badKind"], "NaN")
        self.assertEqual(r["forged"], "NaN")
        self.assertEqual(
            (r["tomorrowHours"], r["tomorrowMinutes"]),
            (9, 0))
        self.assertTrue(r["tomorrowAfterNow"])


class ScheduledSearchWiringTests(unittest.TestCase):
    def test_both_uis_wired(self):
        console = web_mod._CONSOLE_PAGE
        for needle in ('id="schedsearch"',
                       'id="schedwhenfilter"',
                       'id="schedstatus"',
                       "filterScheduled(schedItems",
                       "scheduledSearchHeader(panel)",
                       '"/console/scheduled/reschedule"',
                       "Reschedule +1h",
                       "Reschedule tomorrow 9am"):
            self.assertIn(needle, console, needle)
        for needle in ('id="chat-sched-search"',
                       'id="chat-sched-whenfilter"',
                       'id="chat-sched-status"'):
            self.assertIn(needle, HTML, needle)
        for needle in ("filterScheduled(schedItems",
                       "scheduledSearchHeader(panel)",
                       '"/console/scheduled/reschedule"',
                       "Reschedule +1h",
                       "Reschedule tomorrow 9am"):
            self.assertIn(needle, JS, needle)
        # Status/header text stays textContent-only.
        self.assertNotIn("schedstatus\").innerHTML", console)
        self.assertNotIn("chat-sched-status\").innerHTML",
                         JS)


if __name__ == "__main__":
    unittest.main()
