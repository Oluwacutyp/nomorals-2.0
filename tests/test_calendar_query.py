"""calendar_query composition: fixture connector, no network."""

import unittest
from datetime import datetime, timezone

from nomorals.tools.calendar_query import (
    calendar_query,
    format_calendar_query,
)

NOW = datetime(2026, 12, 26, 9, 0, tzinfo=timezone.utc)


def event(eid, title, start="2026-12-27T10:00:00+01:00",
          **extra):
    row = {"id": eid, "summary": title,
           "start": {"dateTime": start},
           "end": {"dateTime": "2026-12-27T11:00:00+01:00"},
           "status": "confirmed"}
    row.update(extra)
    return row


class FakeConnector:
    def __init__(self, events=(), calendars=(), fail=None):
        self.events = list(events)
        self.calendars = list(calendars)
        self.fail = fail
        self.calls = []

    def list_events(self, **kw):
        self.calls.append(("list_events", kw))
        if self.fail:
            raise RuntimeError(self.fail)
        return {"events": self.events[:kw["max_results"]],
                "next_page_token": "", "time_zone": "Africa/Lagos"}

    def list_calendars(self):
        self.calls.append(("list_calendars", {}))
        if self.fail:
            raise RuntimeError(self.fail)
        return self.calendars

    def get_event(self, event_id, *, calendar_id="primary"):
        self.calls.append(("get_event", event_id, calendar_id))
        if self.fail:
            raise RuntimeError(self.fail)
        return event(event_id, "Dentist")


class CalendarQueryTests(unittest.TestCase):
    def test_status_names_fragmentation_touches_nothing(self):
        out = calendar_query("status")
        self.assertTrue(out["ok"], out)
        ids = [s["id"] for s in out["stacks"]]
        self.assertIn("gcalendar", ids)
        self.assertIn("household.shared_calendar", ids)
        self.assertIn("content_calendar", ids)
        self.assertIn("content", format_calendar_query(out))

    def test_agenda_window_rows_and_privacy(self):
        fake = FakeConnector([event(
            "e1", "Dentist", location="Lekki",
            attendees=[{"email": "a@example.com"}],
            organizer={"email": "owner@example.com"})])
        out = calendar_query("agenda", days=2, connector=fake,
                             now=NOW)
        self.assertTrue(out["ok"], out)
        kw = fake.calls[0][1]
        self.assertEqual(kw["time_min"], NOW.isoformat())
        self.assertIn("2026-12-28", kw["time_max"])
        row = out["rows"][0]
        self.assertEqual(row["attendee_count"], 1)
        self.assertNotIn("example.com", str(out))
        self.assertEqual(out["time_zone"], "Africa/Lagos")

    def test_all_day_and_dropped_rows_counted(self):
        fake = FakeConnector([
            {"id": "h1", "summary": "Holiday",
             "start": {"date": "2026-12-28"}},
            {"id": "", "summary": "broken",
             "start": {"date": "2026-12-28"}},
            "garbage",
        ])
        out = calendar_query("agenda", connector=fake, now=NOW)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["rows"][0]["all_day"])
        self.assertEqual(out["dropped"], 2)

    def test_paging_has_more_measured(self):
        fake = FakeConnector([event(f"e{i}", f"T{i}")
                              for i in range(5)])
        out = calendar_query("agenda", limit=2, offset=2,
                             connector=fake, now=NOW)
        self.assertEqual([r["id"] for r in out["rows"]],
                         ["e2", "e3"])
        self.assertTrue(out["has_more"])
        self.assertEqual(fake.calls[0][1]["max_results"], 5)

    def test_search_and_calendars_and_get(self):
        fake = FakeConnector(
            [event("e1", "Dentist")],
            calendars=[{"id": "primary", "summary": "Me",
                        "primary": True}, {"bad": 1}])
        out = calendar_query("search", query="dentist",
                             connector=fake, now=NOW)
        self.assertTrue(out["ok"], out)
        self.assertEqual(fake.calls[0][1]["query"], "dentist")
        out = calendar_query("calendars", connector=fake)
        self.assertEqual(out["count"], 1)
        out = calendar_query("get", event_id="e9",
                             connector=fake)
        self.assertEqual(out["row"]["title"], "Dentist")

    def test_garbage_refuses_before_connector(self):
        fake = FakeConnector([event("e1", "X")])
        for kw in ({"days": True}, {"days": 0}, {"days": 99},
                   {"limit": "5"}, {"offset": -1},
                   {"query": 3}, {"bogus": 1}):
            out = calendar_query("agenda", connector=fake,
                                 now=NOW, **kw)
            self.assertFalse(out["ok"], kw)
            self.assertEqual(out["error_kind"], "bad_input")
        self.assertEqual(fake.calls, [])
        self.assertFalse(calendar_query(
            "search", connector=fake, now=NOW)["ok"])
        self.assertFalse(calendar_query(
            "nope", connector=fake)["ok"])
        self.assertFalse(calendar_query(7)["ok"])

    def test_writes_refuse_write_gate(self):
        fake = FakeConnector()
        for action in ("add", "create_event", "delete_event"):
            out = calendar_query(action, connector=fake)
            self.assertFalse(out["ok"])
            self.assertEqual(out["error_kind"], "write_gate")
        self.assertEqual(fake.calls, [])

    def test_provider_failure_named_not_empty(self):
        fake = FakeConnector(fail="token rejected")
        out = calendar_query("agenda", connector=fake, now=NOW)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"],
                         "provider_unavailable")
        self.assertIn("token rejected", out["error"])

    def test_empty_agenda_is_checked_empty(self):
        out = calendar_query("agenda",
                             connector=FakeConnector(),
                             now=NOW)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["rows"], [])
        self.assertIn("checked Google",
                      format_calendar_query(out))


if __name__ == "__main__":
    unittest.main()
