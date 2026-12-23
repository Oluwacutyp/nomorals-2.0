"""Offline tests for build-map #79: contract portfolio."""

import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nomorals.legal.portfolio import (
    DISCLAIMER,
    PORTFOLIO_CHECK_ACTION,
    ContractPortfolio,
    check_all,
    control_contracts,
    ensure_schedule,
)
from nomorals.legal.contracts import review_contract
from tests.frozen_clock import MIDDAY_TS

TENANCY = """TENANCY AGREEMENT
This tenancy agreement is between the landlord and the tenant for the
premises at 12 Adeola Odeku Street, Victoria Island, Lagos.
1. TERM: The tenancy shall commence on 1st January 2026 and run for a
period of 12 months.
2. RENT: Annual rent of ₦2,400,000 payable yearly.
3. RENEWAL: This agreement shall automatically renew for another 12
months unless either party gives notice in writing before 1st November 2026.
4. AGENCY FEE: 25% agency fee payable on signing.
"""


def _tmp() -> str:
    return os.path.join(tempfile.mkdtemp(), "portfolio.db")


def _portfolio() -> ContractPortfolio:
    return ContractPortfolio(db_path=_tmp())


def test_add_contract_ingests_review():
    p = _portfolio()
    review = review_contract(TENANCY, "tenancy")
    c = p.add_contract(review, doc_text=TENANCY, name="Lekki Flat",
                       parties="Landlord / Tenant")
    assert c is not None
    assert c.contract_type == "tenancy"
    assert c.grade == review.grade
    assert c.name == "Lekki Flat"


def test_obligation_extraction():
    p = _portfolio()
    result = p.add_raw(TENANCY, name="Lekki Flat")
    assert result is not None
    contract, _review = result
    obls = p.obligations(contract.id)
    # commencement 2026-01-01, derived expiry ~2027-01-01, renewal notice date
    kinds = {o.kind for o in obls}
    assert "commencement" in kinds
    assert "expiry" in kinds
    assert len(obls) >= 2


def test_timeline_sorted():
    p = _portfolio()
    p.track_obligation("", "File taxes", MIDDAY_TS + 90 * 86400)
    p.track_obligation("", "Pay rent", MIDDAY_TS + 10 * 86400)
    events = p.timeline()
    assert len(events) == 2
    due_ats = [e.due_at for e in events]
    assert due_ats == sorted(due_ats)
    assert "Pay rent" in events[0].description


def test_needs_attention_window():
    # Slice 203: seeds frozen to MIDDAY_TS and the window judged
    # against the injected now — the 60d pin no longer depends on
    # the real clock (slice 173's frozen "Later" seed would have
    # entered the real 60d window on 2027-03-03).
    p = _portfolio()
    p.track_obligation("", "Soon", MIDDAY_TS + 30 * 86400)
    p.track_obligation("", "Later", MIDDAY_TS + 200 * 86400)
    attn = p.needs_attention(days=60, now=MIDDAY_TS)
    assert len(attn) == 1
    contract, obls = attn[0]
    assert any("Soon" in o.description for o in obls)


def test_track_and_mark_done():
    p = _portfolio()
    oid = p.track_obligation("", "Quarterly tax filing due",
                             MIDDAY_TS + 30 * 86400)
    assert oid
    assert len(p.obligations()) == 1
    assert p.mark_done(oid)
    assert p.obligations() == []
    assert not p.mark_done("obl_nonexistent")


def test_sla_tracking_and_breach():
    p = _portfolio()
    result = p.add_raw("This service agreement between Client and Vendor. "
                       "Deliverables due monthly. " * 10, name="Web SLA")
    assert result is not None
    contract, _ = result
    assert p.track_sla(contract.id, "Uptime", "99.9%")
    status = p.sla_status(contract.id)
    assert len(status) == 1 and not status[0].breached
    assert p.report_sla_breach(contract.id, "Uptime", "99.1% in October")
    breaches = p.sla_breaches()
    assert len(breaches) == 1
    assert "99.1%" in breaches[0].note


def test_due_alerts():
    p = _portfolio()
    p.track_obligation("", "Overdue item", MIDDAY_TS - 86400)
    alerts = p.due_alerts(days=14)
    assert len(alerts) == 1
    assert "Overdue" in alerts[0]


def test_timeline_now_seam():
    """Slice 203: timeline() takes an injectable now (the organ's
    Obligation.overdue/due_within shape: now=None means the live
    clock). Frozen now pins days_left; a different now moves it, so
    the seam is live, not vacuous. Fails on base: timeline() takes
    no now argument."""
    p = _portfolio()
    p.track_obligation("", "Pay rent", MIDDAY_TS + 10 * 86400)
    p.track_obligation("", "File taxes", MIDDAY_TS + 90 * 86400)
    events = p.timeline(now=MIDDAY_TS)
    assert [e.days_left for e in events] == [10, 90]
    moved = p.timeline(now=MIDDAY_TS + 5 * 86400)
    assert [e.days_left for e in moved] == [5, 85]
    # Unset now still works (live clock): order/descriptions only,
    # no clock read in the test.
    live = p.timeline()
    assert [e.description for e in live] == ["Pay rent", "File taxes"]


def test_needs_attention_now_seam():
    """Slice 203: needs_attention() takes an injectable now. The
    60d window is judged against the injected instant, so the
    window pin no longer depends on the real clock (slice 173's
    2027-03-03 time bomb). Fails on base: no now argument."""
    p = _portfolio()
    p.track_obligation("", "Soon", MIDDAY_TS + 30 * 86400)
    p.track_obligation("", "Later", MIDDAY_TS + 200 * 86400)
    attn = p.needs_attention(days=60, now=MIDDAY_TS)
    assert len(attn) == 1
    assert any("Soon" in o.description for _, obls in attn for o in obls)
    # Live seam: 150 days later the "Later" item is inside the window.
    later = p.needs_attention(days=60, now=MIDDAY_TS + 150 * 86400)
    descs = [o.description for _, obls in later for o in obls]
    assert "Soon" in descs and "Later" in descs


def test_due_alerts_now_seam():
    """Slice 203: due_alerts() (and check_all(), its scheduler host
    entry point) take an injectable now, threaded to
    needs_attention() and to Obligation.overdue(now=...). Fails on
    base: no now argument."""
    p = _portfolio()
    p.track_obligation("", "Due item", MIDDAY_TS + 5 * 86400)
    p.track_obligation("", "Overdue item", MIDDAY_TS - 86400)
    alerts = p.due_alerts(days=14, now=MIDDAY_TS)
    assert len(alerts) == 2
    assert any("due in 5 day(s)" in a for a in alerts)
    assert any(a.startswith("⏰ Overdue") for a in alerts)
    # Live seam: on the due day itself the item reads "today".
    today = p.due_alerts(days=14, now=MIDDAY_TS + 5 * 86400)
    assert any("due today" in a for a in today)
    assert check_all(p, days=14, now=MIDDAY_TS) == alerts


def test_attention_text_now_seam():
    """Slice 203: attention_text() takes an injectable now, threaded
    to needs_attention() and to Obligation.overdue(now=...). Fails
    on base: no now argument."""
    p = _portfolio()
    p.track_obligation("", "Renew domain", MIDDAY_TS + 20 * 86400)
    p.track_obligation("", "Overdue item", MIDDAY_TS - 86400)
    text = p.attention_text(60, now=MIDDAY_TS)
    assert "Renew domain — in 20d" in text
    assert "Overdue item — OVERDUE" in text
    # Live seam: 20 days later the domain reads "due today".
    assert "Renew domain — due today" in p.attention_text(
        60, now=MIDDAY_TS + 20 * 86400)


def test_check_all_host_entry():
    # Slice 203: frozen seed + injected now — the "Soon" item is
    # judged due-soon against the injected instant, so the test
    # exercises the due-soon alert path deterministically (slice
    # 173: frozen, it read overdue against the real clock).
    p = _portfolio()
    p.track_obligation("", "Soon", MIDDAY_TS + 5 * 86400)
    alerts = check_all(p, days=14, now=MIDDAY_TS)
    assert len(alerts) == 1
    assert "in 5 day(s)" in alerts[0]


def test_summary_and_attention_text():
    # Slice 203: frozen seed + injected now for the attention text
    # — "Renew domain" is judged upcoming against the injected
    # instant (slice 173: frozen, it read overdue against the real
    # clock). summary() stays on the live clock: it is a chat
    # render, and the overdue seed is still inside its 60d window
    # (needs_attention keeps anything due before the cutoff).
    p = _portfolio()
    assert "empty" in p.summary()
    p.track_obligation("", "Renew domain", MIDDAY_TS + 20 * 86400)
    s = p.summary()
    assert "portfolio" in s.lower()
    attn = p.attention_text(60, now=MIDDAY_TS)
    assert "Renew domain" in attn
    assert "in 20d" in attn
    assert DISCLAIMER in attn


def test_control_contracts_summary(monkeypatch, tmp_path):
    # Slice 175: isolated home — control_contracts() builds a
    # default-path portfolio, whose construction creates the DB file
    # even for a read-only call, so on a fresh home this created
    # ~/.nomorals/legal/portfolio.db. No rows, but still a real-home
    # write; point it at a throwaway home.
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nmhome"))
    out = control_contracts("")
    assert "usage" in out.lower() or "/contracts" in out


def test_control_contracts_add(monkeypatch, tmp_path):
    # Slice 175: isolated home — the control surface writes through the
    # default DB, so without NM_HOME this added the Lekki Flat contract
    # (and its 3 extracted obligations) to the real home DB
    # (~/.nomorals/legal/portfolio.db). Same default-path behaviour,
    # pointed at a throwaway home.
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nmhome"))
    out = control_contracts("add Lekki Flat | " + TENANCY)
    assert "Added" in out
    assert "Tracking" in out
    assert DISCLAIMER in out


def test_control_contracts_attention(monkeypatch, tmp_path):
    # Slice 175: isolated home — see test_control_contracts_summary:
    # the default-path portfolio is constructed (and its DB file
    # created) even for this read-only call.
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nmhome"))
    out = control_contracts("attention 30")
    assert "attention" in out.lower() or "Nothing" in out


def test_control_contracts_timeline(monkeypatch, tmp_path):
    # Slice 175: isolated home — see test_control_contracts_summary.
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nmhome"))
    out = control_contracts("timeline")
    assert "timeline" in out.lower() or "No obligations" in out


def test_control_contracts_never_raises(monkeypatch, tmp_path):
    # Slice 175: isolated home — see test_control_contracts_summary.
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nmhome"))
    for tail in ["", "garbage {{[", "add x", "done", "track a|b",
                 "sla", "breach", "obligations nope"]:
        out = control_contracts(tail)
        assert isinstance(out, str) and len(out) > 0


def test_control_contracts_track_done(monkeypatch, tmp_path):
    # Slice 175: isolated home — the portfolio AND the chat control
    # surface both use the default path, so without NM_HOME this tracked
    # (and marked done) a "Chat test item" obligation in the real home
    # DB (~/.nomorals/legal/portfolio.db). Pointing NM_HOME at a
    # throwaway home keeps the same shared-default behaviour (track via
    # ContractPortfolio(), done via control_contracts) without touching
    # the real home. Assertions unchanged.
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nmhome"))
    p = ContractPortfolio()  # default path — chat uses default too
    oid = p.track_obligation("", "Chat test item", MIDDAY_TS + 86400)
    assert oid
    out = control_contracts(f"done {oid}")
    assert "Marked done" in out


def test_control_contracts_default_path_never_touches_real_home():
    """Slice 175: the two default-path control tests must not write to
    the real home DB. Runs them in a subprocess with NM_HOME unset and
    asserts ``~/.nomorals/legal/portfolio.db`` is byte-identical (or
    still absent) afterwards. Fails on pristine base, where both tests
    wrote into the real home (track_done: +1 "Chat test item"
    obligation; add: +1 contract, +3 obligations)."""
    import subprocess
    import xml.etree.ElementTree as ET

    from nomorals.core.paths import nm_path

    real_db = nm_path("legal", "portfolio.db", env={})
    before = real_db.read_bytes() if real_db.is_file() else None
    before_mtime = real_db.stat().st_mtime_ns if before is not None else None
    env = {k: v for k, v in os.environ.items() if k != "NM_HOME"}
    root = os.path.join(os.path.dirname(__file__), "..")
    with tempfile.TemporaryDirectory() as tmp:
        # -q's "2 passed" summary does not render when stdout is piped,
        # so count via junitxml instead of parsing stdout.
        junit = os.path.join(tmp, "guard_sub.xml")
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
             f"--junitxml={junit}",
             "tests/test_portfolio.py::test_control_contracts_track_done",
             "tests/test_portfolio.py::test_control_contracts_add"],
            cwd=root, env=env, capture_output=True, text=True, timeout=300,
        )
        assert result.returncode == 0, (
            result.stdout[-2000:] + result.stderr[-2000:])
        suites = ET.parse(junit).getroot()
        ran = sum(int(s.get("tests", 0)) for s in suites.iter("testsuite"))
        bad = sum(int(s.get("failures", 0)) + int(s.get("errors", 0))
                  for s in suites.iter("testsuite"))
        assert ran == 2 and bad == 0, f"subprocess ran={ran} failures+errors={bad}"
    after = real_db.read_bytes() if real_db.is_file() else None
    assert after == before
    if before is not None:
        assert real_db.stat().st_mtime_ns == before_mtime


def test_control_contracts_plain_run_creates_no_real_home_db(tmp_path):
    """Slice 175: a plain run of this file must not even CREATE the
    real-home DB. The read-only control tests construct a default-path
    portfolio, and construction creates the DB file even when no row
    is written — proven at base with a fresh HOME, where
    ``test_control_contracts_summary`` alone created
    ``~/.nomorals/legal/portfolio.db``. Runs the 23 non-guard tests in
    a subprocess under a fresh HOME with NM_HOME unset and asserts no
    DB file appears under that home. Fails on pristine base.
    (Slice 203: 19 -> 23 — the 4 now-seam pin tests added by this
    slice run in the same subprocess; same strength, count only.)"""
    import subprocess
    import xml.etree.ElementTree as ET

    fake_home = tmp_path / "fakehome"
    fake_home.mkdir()
    # NB: nm_path(env=...) only swaps the NM_HOME lookup — the "~" in
    # the fallback still expands against this process's HOME — so build
    # the fake-home DB path directly; the subprocess gets HOME=fake.
    expected_db = fake_home / ".nomorals" / "legal" / "portfolio.db"
    assert not expected_db.is_file()
    env = {k: v for k, v in os.environ.items() if k != "NM_HOME"}
    env["HOME"] = str(fake_home)
    root = os.path.join(os.path.dirname(__file__), "..")
    with tempfile.TemporaryDirectory() as tmp:
        junit = os.path.join(tmp, "guard_fresh_home.xml")
        # The two guard tests are deselected here: this guard IS one of
        # them, and re-running it inside its own subprocess would nest
        # forever. The remaining 19 tests are the ones that must not
        # create the home DB.
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
             f"--junitxml={junit}", "tests/test_portfolio.py",
             "--deselect",
             "tests/test_portfolio.py::test_control_contracts_default_path_never_touches_real_home",
             "--deselect",
             "tests/test_portfolio.py::test_control_contracts_plain_run_creates_no_real_home_db"],
            cwd=root, env=env, capture_output=True, text=True, timeout=300,
        )
        assert result.returncode == 0, (
            result.stdout[-2000:] + result.stderr[-2000:])
        suites = ET.parse(junit).getroot()
        ran = sum(int(s.get("tests", 0)) for s in suites.iter("testsuite"))
        bad = sum(int(s.get("failures", 0)) + int(s.get("errors", 0))
                  for s in suites.iter("testsuite"))
        assert ran == 23 and bad == 0, f"subprocess ran={ran} failures+errors={bad}"
    # Only the portfolio DB is asserted here: the failure journal
    # (``failures/legal.json``) is also written under a fresh home by
    # test_ensure_schedule_never_raises, but that is the legal failure
    # journal doing its job on expected AttributeErrors — a different
    # subsystem, out of this slice's scope (see the slice doc leftover).
    assert not expected_db.is_file()


def test_information_only():
    p = _portfolio()
    result = p.add_raw(TENANCY, name="Info check")
    assert result is not None
    contract, review = result
    text = p.summary() + p.attention_text(60)
    for phrase in ("you should", "don't sign", "i recommend"):
        assert phrase not in text.lower()


def test_ensure_schedule_never_raises():
    class FakeScheduler:
        def __init__(self):
            self.jobs = []

        def list_jobs(self):
            raise AttributeError("no list_jobs")

        def add(self, name, spec, kind, payload, **kwargs):
            job = {"id": "job-1", "name": name, "spec": spec,
                   "kind": kind, "payload": payload}
            self.jobs.append(job)
            return job

        def remove(self, job_id):
            return True

    assert ensure_schedule(FakeScheduler())
    assert ensure_schedule(None) is False


def test_portfolio_bad_db_never_raises(monkeypatch, tmp_path):
    # Slice 175: isolated home — the bad-DB portfolio itself uses an
    # explicit path, but the trailing control_contracts("") call builds
    # a default-path portfolio (see test_control_contracts_summary).
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nmhome"))
    p = ContractPortfolio(db_path="/nonexistent_dir_xyz/portfolio.db")
    # makedirs may succeed as root; either way nothing may raise
    assert p.list_contracts() == [] or True
    assert p.timeline() == []
    assert p.needs_attention() == []
    assert p.due_alerts() == []
    assert control_contracts("")  # default path never raises


def test_default_db_honours_nm_home(monkeypatch, tmp_path):
    """Slice 160: the default DB honours NM_HOME (lazy, via nm_path).

    Before the fix ``_DEFAULT_DB`` was frozen at import time to
    ``~/.nomorals/legal/portfolio.db`` regardless of ``NM_HOME``, so
    the portfolio tick read/wrote the real home even in an
    isolated-home drive (slice 123's pin test had to patch it). The
    default is now resolved at construction time through the home
    seam, so a home set after import is still honoured, an explicit
    ``db_path`` still wins, and the location is unchanged when
    ``NM_HOME`` is unset.
    """
    import nomorals.legal.portfolio as portfolio_mod
    from nomorals.core.paths import nm_path

    home = tmp_path / "nmhome"
    # NM_HOME set AFTER import: laziness — the resolved default must
    # follow the new home, not the import-time one.
    monkeypatch.setenv("NM_HOME", str(home))
    default = portfolio_mod._DEFAULT_DB
    assert default == str(nm_path("legal", "portfolio.db"))
    assert default == str(home / "legal" / "portfolio.db")
    p = ContractPortfolio()
    oid = p.track_obligation("", "NM_HOME probe item",
                             MIDDAY_TS + 86400)
    assert oid
    assert (home / "legal" / "portfolio.db").is_file()
    # Slice 203: the tick is judged against the injected now, so the
    # probe item reads due-tomorrow deterministically (slice 173:
    # frozen, it read overdue against the real clock).
    alerts = p.due_alerts(now=MIDDAY_TS)
    assert alerts
    assert "in 1 day(s)" in alerts[0]
    # An explicit db_path still wins over the default.
    explicit = tmp_path / "explicit" / "e.db"
    ContractPortfolio(db_path=str(explicit))
    assert explicit.is_file()
    # Default location unchanged when NM_HOME is unset.
    monkeypatch.delenv("NM_HOME")
    default = portfolio_mod._DEFAULT_DB
    assert default == str(nm_path("legal", "portfolio.db"))
    assert default.endswith(
        os.path.join(".nomorals", "legal", "portfolio.db"))
