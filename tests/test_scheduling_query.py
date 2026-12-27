"""Wave 150: scheduling parity composition."""
from types import SimpleNamespace

from nomorals.agents.scheduler import Scheduler
from nomorals.core.config import Settings
from nomorals.storage.db import Database
from nomorals.tools.scheduling import (
    SCHEDULING_QUERY_ACTIONS,
    format_scheduling_query,
    scheduling_query,
)


def _sched(tmp_path):
    settings = Settings(home=str(tmp_path))
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    db = Database(str(settings.db_path))
    db.migrate()
    ctx = SimpleNamespace(db=db, settings=settings, extras={})
    return Scheduler(ctx), ctx, settings


def test_home_catalogue_paged_no_repeat():
    a = scheduling_query("home", limit=4)
    b = scheduling_query("home", limit=4, offset=4)
    assert a["ok"] and a["has_more"] and a["total"] == 18
    assert not {r["name"] for r in a["catalogue"]} & \
        {r["name"] for r in b["catalogue"]}
    assert "add" in a["writes"] and "enabled" in a["states"]
    assert "reminder" in SCHEDULING_QUERY_ACTIONS
    assert "canonical" in format_scheduling_query(a)


def test_validation_before_any_scheduler_touch():
    class Boom:
        def list_jobs(self):
            raise AssertionError("touched")

    for kwargs in ({"action": "nope"},
                   {"action": "list", "state": "bogus"},
                   {"action": "list", "limit": True},
                   {"action": "add", "name": "x"},
                   {"action": "add", "name": "x", "spec": "daily 08:00",
                    "payload_kind": "tool"},
                   {"action": "reminder", "text": "hi",
                    "when": "in 5 minutes", "minutes": -1},
                   {"action": "explain"},
                   {"action": "update", "ref": "x", "fields": {}},
                   {"action": "snooze", "ref": "x", "minutes": 0}):
        out = scheduling_query(scheduler=Boom(), **kwargs)
        assert not out["ok"] and out["error_kind"] == "bad_input", kwargs


def test_add_reminder_list_reminders_paged(tmp_path):
    sched, _ctx, _s = _sched(tmp_path)
    job = scheduling_query(
        "add", name="standup", spec="daily 08:00",
        text="standup time", scheduler=sched)
    assert job["ok"] and job["job"]["name"] == "standup"
    rem = scheduling_query(
        "reminder", text="call mum", when="in 20 minutes",
        scheduler=sched)
    assert rem["ok"]
    assert rem["reminder"]["name"].startswith("reminder: ")
    page1 = scheduling_query("list", limit=1, scheduler=sched)
    page2 = scheduling_query("list", limit=1, offset=1,
                             scheduler=sched)
    assert page1["total"] == 2 and page1["has_more"]
    assert page1["jobs"][0]["id"] != page2["jobs"][0]["id"]
    rems = scheduling_query("reminders", scheduler=sched)
    assert rems["total"] == 1
    assert "reminder:" in format_scheduling_query(rems)
    enabled = scheduling_query("list", state="enabled",
                               scheduler=sched)
    assert enabled["matched"] == 2


def test_explain_preview_runs_honest(tmp_path):
    sched, _ctx, _s = _sched(tmp_path)
    scheduling_query("add", name="digest", spec="every 1h",
                     text="digest", scheduler=sched)
    ex = scheduling_query("explain", ref="digest", scheduler=sched)
    assert ex["ok"] and ex["job"]["name"] == "digest"
    assert ex["verdict"] in ("waiting", "due", "blocked")
    prev = scheduling_query("preview", ref="digest", n=3, limit=2,
                            scheduler=sched)
    assert prev["ok"] and prev["total"] == 3 and prev["has_more"]
    assert prev["firings"][0]["at_iso"]
    runs = scheduling_query("runs", ref="digest", scheduler=sched)
    assert runs["ok"] and runs["total"] == 0
    missing = scheduling_query("runs", ref="ghost", scheduler=sched)
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"


def test_pause_resume_update_cancel(tmp_path):
    sched, _ctx, _s = _sched(tmp_path)
    scheduling_query("add", name="gym", spec="daily 18:00",
                     text="gym", scheduler=sched)
    paused = scheduling_query("pause", ref="gym", scheduler=sched)
    assert paused["ok"] and not paused["job"]["enabled"]
    assert scheduling_query("list", state="disabled",
                            scheduler=sched)["matched"] == 1
    resumed = scheduling_query("resume", ref="gym", scheduler=sched)
    assert resumed["ok"] and resumed["job"]["enabled"]
    updated = scheduling_query(
        "update", ref="gym", fields={"spec": "daily 19:00"},
        scheduler=sched)
    assert updated["ok"] and "19:00" in updated["job"]["spec"]
    bad = scheduling_query("update", ref="gym",
                           fields={"bogus_key": 1}, scheduler=sched)
    assert not bad["ok"] and bad["error_kind"] == "bad_input"
    gone = scheduling_query("cancel", ref="gym", scheduler=sched)
    assert gone["ok"] and gone["removed"]
    again = scheduling_query("cancel", ref="gym", scheduler=sched)
    assert not again["ok"] and again["error_kind"] == "not_found"


def test_snooze_revive_status_health(tmp_path):
    sched, _ctx, _s = _sched(tmp_path)
    scheduling_query("reminder", text="water plants",
                     when="in 10 minutes", scheduler=sched)
    snoozed = scheduling_query(
        "snooze", ref="reminder: water plants", minutes=30,
        scheduler=sched)
    assert snoozed["ok"] and snoozed["reminder"]["enabled"]
    revived = scheduling_query("revive", ref="dead",
                               scheduler=sched)
    assert revived["ok"]
    assert isinstance(revived["revived_dead_letters"], int)
    status = scheduling_query("status", scheduler=sched)
    assert status["ok"] and status["jobs"]["total"] == 1
    assert "Scheduler:" in format_scheduling_query(status)
    health = scheduling_query("health", scheduler=sched)
    assert health["ok"] and "delivery" in health["health"]


def test_no_database_read_unavailable_write_creates(tmp_path):
    settings = Settings(home=str(tmp_path / "fresh"))
    ctx = SimpleNamespace(settings=settings, extras={})
    read = scheduling_query("list", context=ctx)
    assert not read["ok"] and read["error_kind"] == "unavailable"
    assert not settings.db_path.exists()
    home = scheduling_query("home", context=ctx)
    assert home["ok"]
    wrote = scheduling_query(
        "reminder", text="first", when="in 5 minutes", context=ctx)
    assert wrote["ok"] and settings.db_path.exists()
    listed = scheduling_query("reminders", context=ctx)
    assert listed["ok"] and listed["total"] == 1
