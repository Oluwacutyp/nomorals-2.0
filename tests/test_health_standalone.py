"""Health standalone: limits knobs, service layer, brain tool, CLI.

Census #15 (health cluster): caps configurable (0 = unlimited),
expose revived through service.health_action, chat status/caps verbs,
form vision wired to the real Seer seam with honest unavailable.
"""

from __future__ import annotations

import argparse
from types import SimpleNamespace

import pytest

from nomorals.health import limits
from nomorals.health.service import (
    ACTIONS,
    control_health,
    health_action,
    health_buttons,
)
from nomorals.health.timeline import HealthTimeline


@pytest.fixture()
def tl(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HEALTH_DB", str(tmp_path / "health.db"))
    timeline = HealthTimeline()
    yield timeline
    timeline.close()


# ── limits ────────────────────────────────────────────────────────────

def test_limits_defaults_protective_and_unlimited(monkeypatch):
    for knob in limits.KNOBS:
        monkeypatch.delenv(knob, raising=False)
    assert limits.max_pings_per_day() == 1      # protective (spam)
    assert limits.form_max_frames() == 3        # protective (vision cost)
    assert limits.meal_max_questions() == 2     # protective (short flow)
    assert limits.max_freezes() == 0            # unlimited by default
    assert limits.failure_ledger_max() == 0     # unlimited by default (slice 7: a failure ledger must not silently drop; a positive N caps it)
    assert limits.squad_max() == 8              # protective, 0 lifts it
    assert limits.form_vision_mode() == "auto"


def test_limits_zero_is_unlimited_and_env_wins(monkeypatch):
    monkeypatch.setenv("NM_HEALTH_MAX_PINGS_PER_DAY", "0")
    monkeypatch.setenv("NM_HEALTH_FORM_MAX_FRAMES", "12")
    assert limits.max_pings_per_day() == 0
    assert limits.form_max_frames() == 12
    report = limits.limits_report()
    row = {r["knob"]: r for r in report["caps"]}
    assert row["NM_HEALTH_MAX_PINGS_PER_DAY"]["effective_label"] == "unlimited"
    assert row["NM_HEALTH_FORM_MAX_FRAMES"]["source"] == "env"


def test_limits_invalid_env_falls_back_honestly(monkeypatch):
    monkeypatch.setenv("NM_HEALTH_MAX_FREEZES", "lots")
    assert limits.max_freezes() == 0
    row = {r["knob"]: r for r in limits.limits_report()["caps"]}
    assert "invalid" in row["NM_HEALTH_MAX_FREEZES"]["source"]
    assert "NM_HEALTH_MAX_FREEZES=0" in limits.render_limits()


def test_drift_ping_cap_configurable(tmp_path, tl, monkeypatch):
    from nomorals.health.drift import DriftMonitor, DriftReport
    mon = DriftMonitor(tl, db_path=str(tmp_path / "drift.db"))
    report = DriftReport(severity="act", forecast="rough night ahead")
    sent: list[str] = []
    monkeypatch.delenv("NM_HEALTH_MAX_PINGS_PER_DAY", raising=False)
    assert mon.maybe_notify(report, sent.append) is True
    assert mon.maybe_notify(report, sent.append) is False  # protective 1
    monkeypatch.setenv("NM_HEALTH_MAX_PINGS_PER_DAY", "0")  # unlimited
    assert mon.maybe_notify(report, sent.append) is True
    assert len(sent) == 2


def test_freezes_and_squad_caps_configurable(tmp_path, monkeypatch):
    from nomorals.health.challenges import ChallengeStore
    monkeypatch.delenv("NM_HEALTH_MAX_FREEZES", raising=False)
    monkeypatch.setenv("NM_HEALTH_SQUAD_MAX", "0")  # lift protective 8
    store = ChallengeStore(str(tmp_path / "ch.db"))
    store._set_freezes("owner", 25)
    assert store.freezes("owner") == 25          # was hard-capped at 3
    squad = store.create_squad("big", [f"m{i}" for i in range(20)])
    assert squad is not None and len(squad.members) == 20  # knob lifted 8
    monkeypatch.setenv("NM_HEALTH_MAX_FREEZES", "2")
    store._set_freezes("owner", 25)
    assert store.freezes("owner") == 2           # knob still caps


def test_failure_ledger_unlimited_and_configurable(monkeypatch):
    from nomorals.health import failures
    failures.clear_failures()
    monkeypatch.setenv("NM_HEALTH_FAILURE_LEDGER_MAX", "0")
    for i in range(5):
        failures.record_failure(f"site{i}", RuntimeError("x"))
    assert len(failures.recent_failures(0)) == 5  # 0 = all
    monkeypatch.setenv("NM_HEALTH_FAILURE_LEDGER_MAX", "2")
    failures.record_failure("site5", RuntimeError("x"))
    assert len(failures.recent_failures(0)) == 2
    failures.clear_failures()


def test_meal_questions_configurable(monkeypatch):
    from nomorals.health.nutrition import MealDraft, MealItem, \
        follow_up_questions
    draft = MealDraft(photo_path="x.jpg", items=[MealItem(
        name="jollof", portion_hint="", cal_low=1, cal_high=2,
        known=True, oily=True)])
    monkeypatch.delenv("NM_HEALTH_MEAL_MAX_QUESTIONS", raising=False)
    assert len(follow_up_questions(draft)) == 2
    monkeypatch.setenv("NM_HEALTH_MEAL_MAX_QUESTIONS", "0")
    assert len(follow_up_questions(draft)) == 3  # oil + portion + drink


def test_timeline_limit_zero_is_all(tl):
    for i in range(5):
        tl.log("note", f"entry {i}")
    assert len(tl.timeline(limit=0)) == 5
    assert len(tl.timeline(limit=2)) == 2
    assert "all time" in tl.summary(days=0)


# ── service layer ─────────────────────────────────────────────────────

def test_service_status_caps_help_designed(tl):
    status = health_action("status", timeline=tl)
    assert status["ok"] and status["data"]["events"] == 0
    assert "<code>/health caps</code>" in status["text"]
    caps = health_action("caps")
    assert "NM_HEALTH_MAX_PINGS_PER_DAY" in caps["text"]
    assert caps["data"]["note"].startswith("0 = unlimited")
    help_text = control_health("")
    assert "<code>/health status</code>" in help_text
    assert "<code>/health caps</code>" in help_text
    assert "status" in control_health("status", timeline=tl).lower()


def test_service_log_timeline_summary_search(tl):
    assert health_action("log", text="headache, 3/5",
                         timeline=tl)["ok"]
    out = health_action("timeline", timeline=tl)
    assert "headache" in out["text"] and out["data"]
    assert "headache" in health_action(
        "summary", days=0, timeline=tl)["text"]
    assert health_action("search", text="head",
                         timeline=tl)["data"]
    assert health_action("log", text="", timeline=tl)["ok"] is False


def test_service_unknown_action_honest(tl):
    out = health_action("diagnose-me", timeline=tl)
    assert out["ok"] is False
    assert set(out["data"]["actions"]) == set(ACTIONS)


def test_buttons_correspond_to_surface():
    readiness = health_buttons("readiness")
    assert {b["command"] for b in readiness} >= {
        "/health week", "/health patterns"}
    assert all(b["command"].startswith("/") for b in readiness)
    assert health_buttons("caps")[0]["command"] == "/health status"


def test_service_readiness_honest_no_data(tl):
    out = health_action("readiness", timeline=tl)
    assert out["data"]["has_data"] is False  # nothing synced here
    gate = health_action("gate", timeline=tl)
    assert gate["data"]["allowed_hard"] is False


# ── form vision wiring ────────────────────────────────────────────────

def test_form_vision_modes_honest(tmp_path):
    from nomorals.health.expose import analyze_lifting_form
    # legacy facade contract preserved: injected-only by default
    out = analyze_lifting_form("/nope.mp4", "squat")
    assert out["available"] is False
    assert "No vision callable supplied" in out["note"]
    # off mode
    out = analyze_lifting_form("/nope.mp4", "squat", vision_mode="off")
    assert out["available"] is False and "off" in out["note"]
    # auto mode reaches the real engine (honest missing-video reason,
    # not the injected-only refusal)
    out = analyze_lifting_form("/nope.mp4", "squat", vision_mode="auto")
    assert out["available"] is False
    assert "no video found" in out["note"]
    # injected vision actually runs the checkpoint parse
    img = tmp_path / "frame.jpg"
    img.write_bytes(b"\xff\xd8\xff")
    out = analyze_lifting_form(
        str(img), "squat",
        vision=lambda p, q: "depth: PASS — hips below knees\n"
                            "knees: FLAG — caving in")
    assert out["available"] is True
    assert out["issues"] and out["frames_used"] == 1


def test_service_form_uses_auto_vision():
    out = health_action("form", path="/nope.mp4", exercise="squat")
    assert out["ok"] is False
    assert out["data"]["vision_mode"] == "auto"
    assert "no video found" in out["text"]


# ── brain tool + CLI parity ───────────────────────────────────────────

def test_brain_tool_registers_and_runs(tl, monkeypatch):
    from nomorals.tools.health_standalone import register
    from nomorals.tools.registry import ToolRegistry
    reg = ToolRegistry(SimpleNamespace(), default_grant_mode="all")
    register(reg)
    outcome = reg.call("health", actor="test", action="caps")
    assert outcome.ok, outcome.error
    assert outcome.value["action"] == "caps"
    outcome = reg.call("health", actor="test", action="log",
                       text="slept badly")
    assert outcome.ok and outcome.value["ok"]


def test_cli_handler(tl, capsys):
    from nomorals.cmdline.commands.health import _cmd_health
    args = argparse.Namespace(health_query=["caps"], days=None,
                              limit=None, json=False)
    assert _cmd_health(args) == 0
    assert "NM_HEALTH_MAX_PINGS_PER_DAY=1" in capsys.readouterr().out
    args = argparse.Namespace(health_query=["log", "headache"],
                              days=None, limit=None, json=True)
    assert _cmd_health(args) == 0
    assert '"action": "log"' in capsys.readouterr().out
    args = argparse.Namespace(health_query=["bogus"], days=None,
                              limit=None, json=False)
    assert _cmd_health(args) == 1


def test_cli_parser_builder():
    from nomorals.cmdline.commands.health import add_health_parser
    parser = argparse.ArgumentParser()
    add_health_parser(parser.add_subparsers(dest="cmd"))
    args = parser.parse_args(["health", "summary", "0", "--json"])
    assert args.health_query == ["summary", "0"] and args.json
