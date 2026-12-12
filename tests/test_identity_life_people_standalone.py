"""Identity + life + people standalone surfaces (census queue #15).

Proves the service layer, brain-tool handlers, CLI handlers and the
identity expiry-reminder job over the EXISTING stores — vault refs
only, append-only life, derived closeness, no hard caps (env caps
default to unlimited), churn-free job registration.
"""

from __future__ import annotations

import argparse
import time
from types import SimpleNamespace

import pytest

from nomorals.identity.documents import IdentityTracker
from nomorals.identity.service import (
    EXPIRY_JOB,
    EXPIRY_TOOL,
    IdentityService,
    ensure_identity_expiry_job,
    run_identity_expiry_tick_once,
)
from nomorals.life.archive import LifeArchive
from nomorals.life.service import LifeService
from nomorals.people.service import PeopleService
from nomorals.people.store import PersonStore
from nomorals.tools.identity_standalone import handle_iddocs
from nomorals.tools.life_standalone import handle_life
from nomorals.tools.people_standalone import handle_people

DAY = 86400.0
NOW = 1_800_000_000.0  # fixed probe instant


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in (
            "NM_IDENTITY_MAX_RESULTS", "NM_IDENTITY_REMINDER_LEAD_DAYS",
            "NM_IDENTITY_REMINDER_SPEC", "NM_IDENTITY_REMINDER_ENABLED",
            "NM_IDENTITY_REMINDER_REPEAT_DAYS", "NM_LIFE_MAX_RESULTS",
            "NM_PEOPLE_MAX_RESULTS", "NM_PEOPLE_MAX_NOTES",
            "NM_PEOPLE_RECONNECT_DAYS",
            "NM_PEOPLE_RECONNECT_MIN_CLOSENESS"):
        monkeypatch.delenv(name, raising=False)


def _identity_service() -> IdentityService:
    return IdentityService(IdentityTracker(":memory:"))


# ── identity ─────────────────────────────────────────────────────────

def test_identity_add_list_expiring_overdue_renew_status():
    svc = _identity_service()
    soon = svc.add("passport", NOW + 10 * DAY, "vault:passport-main",
                   issuing_country="NG", now=NOW)
    svc.add("visa", NOW - 5 * DAY, "vault:visa-1", now=NOW)
    svc.add("licence", NOW + 400 * DAY, "vault:licence-1", now=NOW)

    assert [d["doc_type"] for d in svc.list(now=NOW)] == [
        "visa", "passport", "licence"]  # soonest expiry first
    expiring = svc.expiring(90, now=NOW)
    assert {d["doc_type"] for d in expiring} == {"visa", "passport"}
    overdue = svc.overdue(now=NOW)
    assert [d["doc_type"] for d in overdue] == ["visa"]
    assert overdue[0]["state"] == "overdue"

    renewed = svc.renew(soon["id"][:6], now=NOW)  # unique prefix
    assert renewed["document"]["id"] == soon["id"]
    assert renewed["checklist"][0]["order"] == 1

    status = svc.status(now=NOW)
    assert status["total"] == 3
    assert status["overdue"] == 1
    assert status["expiring_soon"] == 1
    assert status["config"]["max_results"] == 0  # unlimited default


def test_identity_rejects_raw_document_number():
    svc = _identity_service()
    with pytest.raises(ValueError):
        svc.add("passport", NOW + DAY, "A12345678", now=NOW)
    out = handle_iddocs(service=svc, action="add", doc_type="passport",
                        expiry="2030-01-01", number_ref="1234 5678")
    assert out["ok"] is False
    assert svc.list(now=NOW) == []


def test_identity_tool_handler_round_trip():
    svc = _identity_service()
    added = handle_iddocs(service=svc, action="add", doc_type="passport",
                          expiry=NOW + 30 * DAY,
                          number_ref="vault:passport-main", country="NG")
    assert added["ok"] and added["document"]["doc_type"] == "passport"
    assert "`/iddocs renew " in added["reply"]  # copyable command
    assert added["buttons"][0]["command"].startswith("/iddocs renew ")

    listed = handle_iddocs(service=svc, action="list")
    assert listed["count"] == 1
    status = handle_iddocs(service=svc, action="status")
    assert status["total"] == 1 and "identity documents" in status["reply"]
    bad = handle_iddocs(service=svc, action="frobnicate")
    assert bad["ok"] is False


def test_identity_expiry_reminder_payload_and_tick():
    svc = _identity_service()
    svc.add("passport", NOW + 10 * DAY, "vault:passport-main", now=NOW)
    svc.add("licence", NOW + 400 * DAY, "vault:licence-1", now=NOW)

    payload = svc.expiry_reminder_payload(now=NOW, lead_days=90)
    assert payload["due_count"] == 1
    assert payload["expiring_count"] == 1
    assert payload["overdue_count"] == 0
    assert "passport" in payload["message"]
    assert payload["buttons"][0]["command"].startswith("/iddocs renew ")

    sent = []

    class _Notifier:
        def publish(self, kind, **kwargs):
            sent.append((kind, kwargs))

    tick = run_identity_expiry_tick_once(
        service=svc, notifier=_Notifier(), now=NOW, lead_days=90)
    assert tick["ok"] and tick["notified"] is True
    assert sent[0][0] == "identity-expiry"
    assert "passport" in sent[0][1]["body"]

    # Repeat window: same doc, same expiry/state → suppressed.
    again = run_identity_expiry_tick_once(
        service=svc, notifier=_Notifier(), now=NOW + DAY, lead_days=90)
    assert again["due_count"] == 0
    assert again["notified"] is False
    assert len(sent) == 1

    # After the repeat window (default 7d) it reminds again.
    later = run_identity_expiry_tick_once(
        service=svc, notifier=_Notifier(), now=NOW + 8 * DAY,
        lead_days=90)
    assert later["due_count"] == 1 and later["notified"] is True

    # Becoming overdue always re-reminds, repeat window or not.
    overdue_tick = run_identity_expiry_tick_once(
        service=svc, notifier=_Notifier(), now=NOW + 11 * DAY,
        lead_days=90)
    assert overdue_tick["overdue_count"] == 1
    assert overdue_tick["notified"] is True


def test_identity_reminder_repeat_zero_means_every_tick(monkeypatch):
    monkeypatch.setenv("NM_IDENTITY_REMINDER_REPEAT_DAYS", "0")
    svc = _identity_service()
    svc.add("passport", NOW + 10 * DAY, "vault:p", now=NOW)
    first = svc.expiry_reminder_payload(now=NOW, mark_sent=True)
    second = svc.expiry_reminder_payload(now=NOW + 60, mark_sent=True)
    assert first["due_count"] == second["due_count"] == 1


class _FakeAgentScheduler:
    """The boot shape: add/list_jobs/remove, dict jobs."""

    def __init__(self):
        self.jobs = []
        self.adds = 0
        self.removes = 0

    def list_jobs(self):
        return list(self.jobs)

    def add(self, name, spec, kind, payload, routine=None):
        self.adds += 1
        job = {"id": f"job{self.adds}", "name": name, "spec": spec,
               "kind": kind, "payload": payload, "routine": routine}
        self.jobs.append(job)
        return job

    def remove(self, job_id):
        self.removes += 1
        self.jobs = [j for j in self.jobs if j["id"] != job_id]
        return True


def test_ensure_identity_expiry_job_churn_free_and_configurable(
        monkeypatch):
    sched = _FakeAgentScheduler()
    job = ensure_identity_expiry_job(sched)
    assert job["name"] == EXPIRY_JOB
    assert job["spec"] == "daily 08:00"
    assert job["payload"] == {"tool": EXPIRY_TOOL, "args": {}}
    assert job["routine"] is True

    again = ensure_identity_expiry_job(sched)  # no churn
    assert again is job
    assert sched.adds == 1 and sched.removes == 0

    monkeypatch.setenv("NM_IDENTITY_REMINDER_SPEC", "daily 09:30")
    replaced = ensure_identity_expiry_job(sched)  # stale spec replaced
    assert replaced["spec"] == "daily 09:30"
    assert sched.adds == 2 and sched.removes == 1
    assert len(sched.jobs) == 1

    monkeypatch.setenv("NM_IDENTITY_REMINDER_ENABLED", "0")
    assert ensure_identity_expiry_job(sched) is None
    assert sched.jobs == []

    assert ensure_identity_expiry_job(None) is None


def test_ensure_identity_expiry_job_unified_shape():
    from nomorals.scheduler.unified_scheduler import UnifiedScheduler

    sched = UnifiedScheduler(store_path=None)
    job = ensure_identity_expiry_job(sched)
    assert job is not None
    assert job.name == EXPIRY_JOB
    assert job.recurrence == {"type": "cron", "spec": "0 8 * * *"}
    again = ensure_identity_expiry_job(sched)
    assert again is job  # churn-free on this shape too
    assert len(sched.list_jobs()) == 1


def test_identity_result_cap_env(monkeypatch):
    svc = _identity_service()
    for i in range(5):
        svc.add("other", NOW + (i + 1) * DAY, f"vault:doc-{i}", now=NOW)
    assert len(svc.list(now=NOW)) == 5  # unlimited by default
    monkeypatch.setenv("NM_IDENTITY_MAX_RESULTS", "2")
    assert len(svc.list(now=NOW)) == 2
    assert len(svc.list(limit=0, now=NOW)) == 5  # explicit 0 = unlimited


# ── life ─────────────────────────────────────────────────────────────

def test_life_add_search_show_list_status_via_tool():
    svc = LifeService(LifeArchive(":memory:"))
    added = handle_life(service=svc, action="add", kind="milestone",
                        text="shipped the first Devon build",
                        source="chat")
    assert added["ok"]
    event_id = added["event"]["id"]
    handle_life(service=svc, action="add", kind="journal",
                text="quiet day, long walk")

    found = handle_life(service=svc, action="search", query="DEVON")
    assert found["count"] == 1
    assert found["events"][0]["id"] == event_id
    assert "`/life show " in found["reply"]
    assert found["buttons"][0]["command"] == f"/life show {event_id}"

    shown = handle_life(service=svc, action="show", id=event_id[:6])
    assert shown["ok"] and "Devon" in shown["event"]["text"]

    listed = handle_life(service=svc, action="list", kind="journal")
    assert listed["count"] == 1
    status = handle_life(service=svc, action="status")
    assert status["total"] == 2 and status["append_only"] is True
    assert handle_life(service=svc, action="delete")["ok"] is False


def test_life_no_hidden_timeline_cap(monkeypatch):
    svc = LifeService(LifeArchive(":memory:"))
    for i in range(60):  # past LifeArchive.timeline's default limit=50
        svc.add(f"event {i}", kind="log")
    assert len(svc.list()) == 60
    assert len(svc.search("event")) == 60
    monkeypatch.setenv("NM_LIFE_MAX_RESULTS", "3")
    assert len(svc.list()) == 3
    assert len(svc.list(limit=0)) == 60


# ── people ───────────────────────────────────────────────────────────

def test_people_add_note_show_closeness_via_tool():
    svc = PeopleService(PersonStore(":memory:"))
    added = handle_people(service=svc, action="add", name="Ada Lovelace")
    assert added["ok"]
    assert added["person"]["person_id"] == "ada_lovelace"

    noted = handle_people(service=svc, action="note", name="Ada Lovelace",
                          text="building the analytical engine")
    assert noted["ok"] and noted["note_id"] is not None

    shown = handle_people(service=svc, action="show", name="Ada")
    assert shown["ok"]
    assert shown["person"]["notes"] == [
        "building the analytical engine"]
    assert "`/people note Ada Lovelace <text>`" in shown["reply"]

    # Closeness is derived: owner-initiated contact moves it.
    svc.store.record_outbound("ada_lovelace", owner_initiated=True)
    close = handle_people(service=svc, action="closeness",
                          name="Ada Lovelace")
    assert close["ok"] and close["person"]["closeness"] > 0

    ranking = handle_people(service=svc, action="closeness")
    assert ranking["ranking"][0]["person_id"] == "ada_lovelace"
    assert "needs_reconnect" in ranking

    status = handle_people(service=svc, action="status")
    assert status["total"] == 1 and status["with_notes"] == 1
    missing = handle_people(service=svc, action="show", name="Nobody")
    assert missing["ok"] is False


def test_people_no_hidden_caps(monkeypatch):
    svc = PeopleService(PersonStore(":memory:"))
    for i in range(55):  # past chat /people list's clamp of 50
        svc.add(f"Person {i:02d}")
    assert len(svc.list()) == 55
    for i in range(15):  # past chat show's last-10-notes slice
        svc.note("Person 00", f"note {i}")
    assert len(svc.show("Person 00")["notes"]) == 15
    monkeypatch.setenv("NM_PEOPLE_MAX_RESULTS", "4")
    monkeypatch.setenv("NM_PEOPLE_MAX_NOTES", "2")
    assert len(svc.list()) == 4
    assert svc.show("Person 00")["notes"] == ["note 13", "note 14"]
    assert len(svc.list(limit=0)) == 55


def test_people_reconnect_thresholds_configurable(monkeypatch):
    svc = PeopleService(PersonStore(":memory:"))
    svc.add("Quiet Friend")
    for _ in range(5):
        svc.store.record_outbound(
            "quiet_friend", owner_initiated=True, at=NOW - 60 * DAY)
    result = svc.closeness(now=NOW)
    assert [r["person_id"] for r in result["needs_reconnect"]] == [
        "quiet_friend"]
    monkeypatch.setenv("NM_PEOPLE_RECONNECT_DAYS", "90")
    assert svc.closeness(now=NOW)["needs_reconnect"] == []


# ── CLI handlers ─────────────────────────────────────────────────────

def _context(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=tmp_path))


def test_cli_handlers_round_trip(tmp_path, capsys):
    from nomorals.cmdline.commands.iddocs import _cmd_iddocs
    from nomorals.cmdline.commands.life import _cmd_life
    from nomorals.cmdline.commands.people import _cmd_people

    ctx = _context(tmp_path)
    expiry = time.strftime("%Y-%m-%d",
                           time.localtime(time.time() + 10 * DAY))
    args = argparse.Namespace(
        iddocs_action="add",
        iddocs_rest=["passport", expiry, "vault:passport-main", "NG"],
        json=False)
    assert _cmd_iddocs(args, ctx) == 0
    assert "passport" in capsys.readouterr().out

    args = argparse.Namespace(iddocs_action="expiring",
                              iddocs_rest=["90"], json=True)
    assert _cmd_iddocs(args, ctx) == 0
    assert "vault:passport-main" in capsys.readouterr().out

    args = argparse.Namespace(
        life_action="add",
        life_rest=["milestone", "|", "shipped", "it"], json=False)
    assert _cmd_life(args, ctx) == 0
    args = argparse.Namespace(life_action="search",
                              life_rest=["shipped"], json=False)
    assert _cmd_life(args, ctx) == 0
    assert "shipped it" in capsys.readouterr().out

    args = argparse.Namespace(people_action="add",
                              people_rest=["Ada", "Lovelace"], json=False)
    assert _cmd_people(args, ctx) == 0
    args = argparse.Namespace(
        people_action="note",
        people_rest=["Ada", "Lovelace", "first", "programmer"],
        json=False)
    assert _cmd_people(args, ctx) == 0
    args = argparse.Namespace(people_action="show",
                              people_rest=["Ada"], json=False)
    assert _cmd_people(args, ctx) == 0
    assert "first programmer" in capsys.readouterr().out

    # Stores landed on the durable home paths chat uses.
    assert (tmp_path / "data" / "identity_documents.sqlite").exists()
    assert (tmp_path / "data" / "life.sqlite").exists()
    assert (tmp_path / "data" / "people.sqlite").exists()
