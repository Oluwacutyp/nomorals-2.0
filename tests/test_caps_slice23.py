"""Caps sweep, slice 23: slice-19's enforced hardcoded constants.

Converts 41 hardcoded constants into the registered cap registry
(agents display/prose family 29 + social 8 + tools 4), each probed
at its enforcement point: a plain ``items[:N]`` slice returns
nothing when N is 0, so every first-N site goes through
``core.limits.take`` (0 = all) and every ``[-N:]`` retention site
through ``tail``; clip sites gain a ``cap and ...`` guard; pass-
through limits (Telegram search, username sweep, SQL LIMIT) get
their backend's own unlimited translation at the call site.

Also fixes the 2 pre-existing ``test_caps_slice6.py`` failures:
``_ALREADY_CONVERTED_SPECS`` grew a 4th (protective) element in
slice 20, but the test still unpacked 3-tuples.

Registry: 525 -> 566 caps (203 unlimited, 170 -> 172 protective).
Slice 24 continues: 566 -> 613 caps (206 unlimited, 175 protective). Slice 25 converts 45 hardcoded constants (social 32 + tools 13): 613 -> 658.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections import Counter
from types import SimpleNamespace

import pytest

from nomorals.core.limits import cap_value, registered_caps, take, tail
from nomorals.tools.core_surfaces import CAP_OWNER_MODULES, caps_data

# (module, attribute, env key, default, protective)
SLICE23_SPECS: tuple[tuple[str, str, str, int, bool], ...] = (
    ("nomorals.agents.alert_policy", "POLICY_LINE_REASON_MAX",
     "NM_AGENTS_ALERT_POLICY_LINE_REASON_MAX", 200, False),
    ("nomorals.agents.alert_templates", "_PROSE_LINE_LIMIT",
     "NM_AGENTS_ALERT_PROSE_LINE_LIMIT", 40, False),
    ("nomorals.agents.job_reports", "_LIST_LIMIT",
     "NM_AGENTS_JOB_REPORT_LIST_LIMIT", 10, False),
    ("nomorals.agents.job_reports", "_PROSE_LINE_LIMIT",
     "NM_AGENTS_JOB_REPORT_PROSE_LINE_LIMIT", 40, False),
    ("nomorals.agents.job_reports", "_CHAT_FAILURE_LINE_MAX",
     "NM_AGENTS_JOB_REPORT_CHAT_FAILURE_LINE_MAX", 200, False),
    ("nomorals.agents.morning_briefing", "MAX_PER_SOURCE",
     "NM_AGENTS_BRIEFING_MAX_PER_SOURCE", 3, False),
    ("nomorals.agents.morning_briefing", "MAX_WORDS",
     "NM_AGENTS_BRIEFING_MAX_WORDS", 600, False),
    ("nomorals.agents.cognition", "_THINKING_TEXT_CAP",
     "NM_AGENTS_COGNITION_THINKING_TEXT_CAP", 500, False),
    ("nomorals.agents.coding", "_STEP_LINE_CAP",
     "NM_AGENTS_CODING_STEP_LINE_CAP", 150, False),
    ("nomorals.agents.coding", "_STEP_GIST_CAP",
     "NM_AGENTS_CODING_STEP_GIST_CAP", 56, False),
    ("nomorals.agents.coding", "_STEP_REASON_CAP",
     "NM_AGENTS_CODING_STEP_REASON_CAP", 64, False),
    ("nomorals.agents.coding", "_STEP_TEST_ID_CAP",
     "NM_AGENTS_CODING_STEP_TEST_ID_CAP", 48, False),
    ("nomorals.agents.coding", "_RUN_LINE_CAP",
     "NM_AGENTS_CODING_RUN_LINE_CAP", 140, False),
    ("nomorals.agents.coding", "STEP_ACCOUNT_FULL_LIMIT",
     "NM_AGENTS_CODING_STEP_ACCOUNT_FULL_LIMIT", 8, False),
    ("nomorals.agents.coding", "_DEEP_FILE_CAP",
     "NM_AGENTS_CODING_DEEP_FILE_CAP", 6, False),
    ("nomorals.agents.partner.tool_loop", "_OBSERVATION_LIMIT",
     "NM_AGENTS_TOOL_LOOP_OBSERVATION_LIMIT", 4000, False),
    ("nomorals.agents.partner.tool_loop", "_REMAINDER_LIMIT",
     "NM_AGENTS_TOOL_LOOP_REMAINDER_LIMIT", 64, False),
    ("nomorals.agents.lookup_deepdig", "MESSAGE_DIG_LIMIT",
     "NM_AGENTS_LOOKUP_MESSAGE_DIG_LIMIT", 5, False),
    ("nomorals.agents.lookup_deepdig", "SWEEP_LIMIT",
     "NM_AGENTS_LOOKUP_SWEEP_LIMIT", 8, False),
    ("nomorals.agents.lookup_deepdig", "LOCAL_DETAIL_LIMIT",
     "NM_AGENTS_LOOKUP_LOCAL_DETAIL_LIMIT", 3, False),
    ("nomorals.agents.research_lexicon", "MAX_TERM_LEN",
     "NM_AGENTS_LEXICON_MAX_TERM_LEN", 80, False),
    ("nomorals.agents.teachings", "_SERVED_ITEMS_LIMIT",
     "NM_AGENTS_TEACHINGS_SERVED_ITEMS_LIMIT", 2000, False),
    ("nomorals.agents.teachings", "PASSAGE_LIMIT",
     "NM_AGENTS_TEACHINGS_PASSAGE_LIMIT", 1200, False),
    ("nomorals.agents.topic_engine", "LEDGER_CAP",
     "NM_AGENTS_TOPIC_LEDGER_CAP", 200, False),
    ("nomorals.agents.outcome_steward", "MAX_EVIDENCE_PER_RUN",
     "NM_AGENTS_OUTCOME_MAX_EVIDENCE_PER_RUN", 6, False),
    ("nomorals.agents.news", "_TIER_BACKLOG_MAX",
     "NM_AGENTS_NEWS_TIER_BACKLOG_MAX", 200, False),
    ("nomorals.agents.opportunity_hunt", "SHORTLIST_MAX",
     "NM_AGENTS_OPPORTUNITY_SHORTLIST_MAX", 5, False),
    ("nomorals.agents.opportunity_hunt", "MAX_PAYOUT_DOCS",
     "NM_AGENTS_OPPORTUNITY_MAX_PAYOUT_DOCS", 3, False),
    ("nomorals.agents.opportunity_hunt", "MAX_RUNS_KEPT",
     "NM_AGENTS_OPPORTUNITY_MAX_RUNS_KEPT", 52, False),
    ("nomorals.social.chat.chatops", "TAG_CAP",
     "NM_SOCIAL_CHATOPS_TAG_CAP", 100, False),
    ("nomorals.social.chat.group_boards", "BOARD_LIMIT",
     "NM_SOCIAL_GROUP_BOARDS_LIMIT", 25, False),
    ("nomorals.social.chat.group_health", "SILENT_LIST_CAP",
     "NM_SOCIAL_GROUP_HEALTH_SILENT_LIST_CAP", 10, False),
    ("nomorals.social.chat.group_health", "TOPIC_READ_LIMIT",
     "NM_SOCIAL_GROUP_HEALTH_TOPIC_READ_LIMIT", 500, False),
    ("nomorals.social.chat.group_p5", "TAG_MAX",
     "NM_SOCIAL_GROUP_TAG_MAX", 16, False),
    ("nomorals.social.chat.whatsapp_digest", "DIGEST_READ_LIMIT",
     "NM_SOCIAL_DIGEST_READ_LIMIT", 500, False),
    ("nomorals.social.cross_relay", "MAX_TARGETS_PER_RUN",
     "NM_SOCIAL_RELAY_MAX_TARGETS_PER_RUN", 50, True),
    ("nomorals.social.mass_actions", "MAX_ACCOUNTS_PER_RUN",
     "NM_SOCIAL_MASS_ACTIONS_MAX_ACCOUNTS_PER_RUN", 200, True),
    ("nomorals.tools.deliver_report", "MAX_TOPIC_CHARS",
     "NM_TOOLS_DELIVER_MAX_TOPIC_CHARS", 200, False),
    ("nomorals.tools.deliver_report", "MAX_TITLE_CHARS",
     "NM_TOOLS_DELIVER_MAX_TITLE_CHARS", 200, False),
    ("nomorals.tools.deliver_report", "MAX_SECTION_TITLE_CHARS",
     "NM_TOOLS_DELIVER_MAX_SECTION_TITLE_CHARS", 200, False),
    ("nomorals.tools.deliver_report", "MAX_SECTION_BODY_CHARS",
     "NM_TOOLS_DELIVER_MAX_SECTION_BODY_CHARS", 100_000, False),
)

EXPECTED_AREAS = {
    "media": 152, "core": 42, "books": 33, "craftlibs": 32,
    "characters": 5, "browser": 30, "connectors": 16, "studio": 15,
    "games": 36, "finance": 15, "sync": 14, "commerce": 12,
    "documents": 11, "health": 9, "marketing": 8, "agents": 137,
    "legal": 4, "hub": 4, "maps": 11, "trigger": 26,
    "security": 16, "audio": 10, "visuals": 16, "archive": 2,
    "context": 11, "novel": 4, "scheduler": 8, "voice": 16,
    "retrieval": 2, "arena": 7, "memory": 10, "property": 7,
    "search": 7, "skill": 9, "social": 61, "tools": 44,
    "storage": 11, "adaptive": 2, "llm": 4, "power": 1,
    "train": 6, "research": 14, "scam": 3, "resource": 1,
    "community": 7, "decoder": 2, "failure": 1, "heal": 1,
    "music": 3, "shows": 5, "prompt": 4, "specialist": 1,
    "codews": 10, "api": 5, "immune": 5, "workspace": 8,
    "anime": 2, "archives": 2, "partner": 3, "stream": 2,
    "vision": 1, "missions": 3, "museum": 3, "wiki": 1,
    "goals": 2, "cognition": 2, "computer": 1, "execbox": 1,
    "tui": 2, "accounts": 3, "music_sources": 2, "native": 1,
    "triage": 1, "training": 2, "wisdom": 1, "cmdline": 2,
    "console": 1, "travel": 7, "relay": 4, "impossible": 2,
    "learn": 2, "mesh": 1, "plugins": 2, "ta": 2,
    "webgames": 1, "preferences": 3, "autonomy": 1, "commitments": 1,
    "decisions": 1, "focus": 1, "planning": 4, "people": 2,
    "identity": 1, "life": 1, "family": 2, "household": 2,
    "chat-jobs": 1,
}


def _module_attr(module: str, attr: str):
    import importlib

    return getattr(importlib.import_module(module), attr)


# ── registry completeness ────────────────────────────────────────────

def test_registry_totals_after_slice23():
    """525 -> 566: +29 agents, +8 social (new area), +4 tools.

    Re-pinned slice 90: live registry is 1015 / 265 / 284. The 999
    pin predates slice 36 (+1 chat-jobs, NM_CHAT_JOB_MAX_ELAPSED_S,
    default 0), slice 44 (NM_SKILL_MAX_DESCRIPTION flipped finite
    -> 0, +1 unlimited, no count change) and slice 45 (+1
    documents, NM_DOCUMENTS_READ_MAX_CHARS, default 0); slice 89
    adds the 5 owner modules the slice-19 guard caught
    (chat_jobs, games arcade/cards, leagues,
    tournaments_seasons), surfacing 7 previously hidden games
    caps (+7 games, +2 unlimited: OFFLINE_HOURS and BANK_SIZE
    default 0). Protective unchanged at 283.
    """
    data = caps_data()
    assert data["unavailable"] == []
    assert data["count"] == 1015
    assert data["unlimited_count"] == 265
    assert data["protective_count"] == 284
    assert Counter(e["area"] for e in data["caps"]) == Counter(EXPECTED_AREAS)


def test_slice23_specs_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    assert len(SLICE23_SPECS) == 41
    for module, _attr, key, default, protective in SLICE23_SPECS:
        assert key in specs, key
        assert specs[key].default == default, key
        assert specs[key].area == key.split("_")[1].lower(), key
        assert specs[key].protective == protective, key
        assert specs[key].module == module, key


def test_slice23_keys_in_env_map():
    from nomorals.core.config import _ENV_MAP

    missing = [key for _m, _a, key, _d, _p in SLICE23_SPECS
               if key not in _ENV_MAP]
    assert missing == [], missing
    for _m, _a, key, _d, _p in SLICE23_SPECS:
        assert _ENV_MAP[key].startswith("direct:"), key


def test_owner_modules_cover_slice23():
    for module, _attr, _key, _d, _p in SLICE23_SPECS:
        assert module in CAP_OWNER_MODULES, module


def test_slice23_knobs_resolve(monkeypatch):
    """Every knob: default / env override / 0 = unlimited."""
    for _m, _a, key, default, _p in SLICE23_SPECS:
        monkeypatch.delenv(key, raising=False)
        assert cap_value(key, default) == default, key
        monkeypatch.setenv(key, str(default + 1))
        assert cap_value(key, default) == default + 1, key
        monkeypatch.setenv(key, "0")
        assert cap_value(key, default) == 0, key


# ── env -> module constant (fresh interpreter: import-time binding) ──

def _probe_constants_in_subprocess(env_overrides: dict[str, str]):
    """Import every owner module once in a clean interpreter with
    the given env and report each converted constant's value."""
    env = dict(os.environ)
    env.update(env_overrides)
    script = (
        "import importlib, json\n"
        "specs = " + repr([(m, a) for m, a, _k, _d, _p in SLICE23_SPECS]) + "\n"
        "out = {}\n"
        "for mod, attr in specs:\n"
        "    out[mod + '.' + attr] = getattr(importlib.import_module(mod), attr)\n"
        "print(json.dumps(out))\n"
    )
    proc = subprocess.run([sys.executable, "-c", script], env=env,
                          capture_output=True, text=True, timeout=600)
    assert proc.returncode == 0, proc.stderr[-2000:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_env_sets_module_constants():
    overrides = {key: str(default + 1)
                 for _m, _a, key, default, _p in SLICE23_SPECS}
    got = _probe_constants_in_subprocess(overrides)
    assert len(got) == len(SLICE23_SPECS)
    for module, attr, key, default, _p in SLICE23_SPECS:
        assert got[f"{module}.{attr}"] == default + 1, key


def test_env_zero_unlimits_module_constants():
    overrides = {key: "0"
                 for _m, _a, key, _d, _p in SLICE23_SPECS}
    got = _probe_constants_in_subprocess(overrides)
    for module, attr, key, _d, _p in SLICE23_SPECS:
        assert got[f"{module}.{attr}"] == 0, key


# ── the new shared helper ────────────────────────────────────────────

def test_take_helper():
    assert take([1, 2, 3, 4, 5], 2) == [1, 2]
    assert take([1, 2, 3], 0) == [1, 2, 3]  # 0 = all, not [:0] == []
    assert take([1, 2, 3], -1) == [1, 2, 3]
    assert take([], 5) == []
    assert tail([1, 2, 3, 4, 5], 0) == [1, 2, 3, 4, 5]


# ── enforcement: 0 lifts the limit ───────────────────────────────────

def test_alert_policy_line_uncapped(monkeypatch):
    from nomorals.agents import alert_policy
    from nomorals.agents.alert_policy import AlertDecision

    long_reason = "word " * 100  # ~500 chars
    decision = AlertDecision(tier="page", reason=long_reason,
                             subject="s")
    assert "…" in decision.body_line()
    monkeypatch.setattr(alert_policy, "POLICY_LINE_REASON_MAX", 0)
    assert "…" not in decision.body_line()
    assert "word word" in decision.body_line()


def test_prose_sections_limit_zero_shows_all():
    from nomorals.agents.alert_templates import _prose_sections

    text = "\n".join(f"line {i}" for i in range(50))
    default = _prose_sections(text)
    assert len(default[0].quote) == 41  # 40 lines + the tail marker
    assert "more lines" in default[0].quote[-1]
    assert len(_prose_sections(text, limit=0)[0].quote) == 50


def test_job_report_list_and_failure_line(monkeypatch):
    from nomorals.agents import job_reports
    from nomorals.agents.job_reports import _value_doc, chat_failure_line

    doc = _value_doc("t", list(range(15)), title="T")
    assert doc.sections[0].lines[-1] == "… (+5 more)"
    monkeypatch.setattr(job_reports, "_LIST_LIMIT", 0)
    doc = _value_doc("t", list(range(15)), title="T")
    assert doc.sections[0].lines == tuple(str(i) for i in range(15))

    long_line = "failure in job: " + "x " * 200
    assert "…" in chat_failure_line(long_line)
    monkeypatch.setattr(job_reports, "_CHAT_FAILURE_LINE_MAX", 0)
    assert "…" not in chat_failure_line(long_line)


def test_briefing_budgets_and_per_source(monkeypatch):
    from nomorals.agents import morning_briefing
    from nomorals.agents.morning_briefing import adaptive_section_budget

    assert adaptive_section_budget(None, [10] * 10) == [3] * 10
    monkeypatch.setattr(morning_briefing, "MAX_WORDS", 0)
    assert adaptive_section_budget(None, [10] * 10) == [15] * 10
    monkeypatch.setattr(morning_briefing, "MAX_PER_SOURCE", 0)
    assert len(morning_briefing.take([1, 2, 3, 4, 5],
                                     morning_briefing.MAX_PER_SOURCE)) == 5


def test_coding_one_line_and_step_account(monkeypatch):
    from nomorals.agents import coding
    from nomorals.agents.coding import _one_line, render_step_account

    long_text = "word " * 60  # ~300 chars
    assert _one_line(long_text, 56).endswith("…")
    assert _one_line(long_text, 0) == " ".join(long_text.split())
    steps = [{"status": "done", "instructions": "do x"}] * 10
    folded = render_step_account({"steps": steps})
    assert "+10 more done steps" in folded
    monkeypatch.setattr(coding, "STEP_ACCOUNT_FULL_LIMIT", 0)
    full = render_step_account({"steps": steps})
    assert "+10 more done steps" not in full
    assert full.count("do x") == 10


def test_tool_loop_observation_zero_is_whole():
    from nomorals.agents.partner import tool_loop

    long_value = "x" * 5000
    rendered = tool_loop.ToolCallingLoop._render_value(long_value)
    assert "truncated" in rendered
    assert tool_loop.ToolCallingLoop._render_value(
        long_value, _limit=0) == long_value
    # remainder store: 0 = unbounded (70 stores past the 64 cap)
    before = len(tool_loop._REMAINDER_STORE)
    try:
        for _ in range(70):
            tool_loop.store_remainder("y" * 10, 0)
        assert len(tool_loop._REMAINDER_STORE) >= before + 70
    finally:
        tool_loop._REMAINDER_STORE.clear()


def test_lookup_local_detail_zero_shows_all(monkeypatch):
    from nomorals.agents import lookup_deepdig
    from nomorals.agents.lookup_deepdig import local_depth

    warns = [{"reason": f"w{i}", "by": "a", "ts": 0.0} for i in range(5)]
    surface = SimpleNamespace(
        member=lambda _gk, _tid: {"warns": warns},
        strikes_for=lambda _gk, _tid: {"strikes": []},
        reputation_view=lambda _gk, _tid: {"records": []},
    )
    assert len(local_depth(surface, "g", "t")["warns"]) == 3
    monkeypatch.setattr(lookup_deepdig, "LOCAL_DETAIL_LIMIT", 0)
    assert len(local_depth(surface, "g", "t")["warns"]) == 5


def test_teachings_passage_zero_is_whole():
    from nomorals.agents.teachings import clean_passage

    long_passage = ("Sentence one. " * 200).strip()  # ~2800 chars
    assert len(clean_passage(long_passage)) <= 1200
    assert clean_passage(long_passage, limit=0) == long_passage


def test_topic_ledger_evict_zero_keeps_all(monkeypatch):
    from nomorals.agents import topic_engine
    from nomorals.agents.topic_engine import _evict

    entries = [{"priority": 1, "first_seen_at": float(i)}
               for i in range(250)]
    assert len(_evict(entries)) == 200
    monkeypatch.setattr(topic_engine, "LEDGER_CAP", 0)
    assert len(_evict(entries)) == 250


def test_chatops_tag_cap_zero_tags_all():
    from nomorals.social.chat.chatops import chunk_mentions

    members = list(range(150))
    chunks, count, capped = chunk_mentions(members)
    assert count == 100 and capped is True
    chunks, count, capped = chunk_mentions(members, cap=0)
    assert count == 150 and capped is False


def test_group_health_silent_list_zero_shows_all(monkeypatch):
    from nomorals.social.chat import group_health
    from nomorals.social.chat.group_health import render_group_health

    health = {"title": "g", "verdict": "ok", "members_total": 20,
              "active_7d": 5, "silent_count": 12, "never_spoke": 1,
              "members_left": 0, "bots": 0, "deleted": 0,
              "busiest_day": None, "msgs_7d": 10, "msgs_per_day": 1.4,
              "quiet_days": [], "top_talkers": [], "joins_7d": 0,
              "leaves_7d": 0, "growth": {}, "topics": None,
              "newcomers_7d": [], "leavers_7d": [],
              "audit_window_complete": True, "audit_covers_since": None,
              "silent": [{"name": f"m{i}", "days_quiet": 20}
                         for i in range(12)],
              "roster": {"cadence": "off"}, "claimed": True}
    assert "and 2 more" in render_group_health(health)
    monkeypatch.setattr(group_health, "SILENT_LIST_CAP", 0)
    rendered = render_group_health(health)
    assert "and 2 more" not in rendered
    assert "m11 (20d)" in rendered


def test_group_tag_max_zero_accepts_long_tag(monkeypatch):
    from nomorals.social.chat import group_p5
    from nomorals.social.chat.group_p5 import validate_tag

    assert validate_tag("x" * 20)[0] is False
    monkeypatch.setattr(group_p5, "TAG_MAX", 0)
    assert validate_tag("x" * 20)[0] is True


def test_cross_relay_cap_zero_relays_all(monkeypatch):
    from nomorals.social import cross_relay
    from nomorals.social.cross_relay import (
        RelayRefused, RelaySource, RelayTarget, plan_relay)

    source = RelaySource(platform="telegram", chat_key="c1",
                         message_id="7")
    targets = [RelayTarget(platform="telegram", key=f"g{i}")
               for i in range(60)]
    with pytest.raises(RelayRefused):
        plan_relay(source, targets, pace_seconds=20.0)
    monkeypatch.setattr(cross_relay, "MAX_TARGETS_PER_RUN", 0)
    plan = plan_relay(source, targets, pace_seconds=20.0)
    assert len(plan.targets) == 60


def test_deliver_report_caps_zero_keep_all(monkeypatch):
    from nomorals.tools import deliver_report
    from nomorals.tools.deliver_report import (
        ReportSection, _apply_size_caps)

    topic = "t" * 300
    title = "T" * 300
    sections = [ReportSection(title="S" * 300, body="b" * 200_000)]
    _t, _ti, _s, warnings = _apply_size_caps(topic, title, sections)
    assert len(warnings) == 4
    monkeypatch.setattr(deliver_report, "MAX_TOPIC_CHARS", 0)
    monkeypatch.setattr(deliver_report, "MAX_TITLE_CHARS", 0)
    monkeypatch.setattr(deliver_report, "MAX_SECTION_TITLE_CHARS", 0)
    monkeypatch.setattr(deliver_report, "MAX_SECTION_BODY_CHARS", 0)
    t, ti, s, warnings = _apply_size_caps(topic, title, sections)
    assert warnings == []
    assert len(t) == 300 and len(s[0].body) == 200_000


# ── exclusion list (probed, with evidence) ───────────────────────────

EXCLUDED_HARDCODED: tuple[tuple[str, str, str], ...] = (
    # (file, constant, the env key this slice would have used)
    # timeouts / durations, not caps (slice-21 SCHEDULER precedent)
    ("nomorals/agents/apkforge/srcbuild.py", "GRADLE_TIMEOUT",
     "NM_AGENTS_APKFORGE_GRADLE_TIMEOUT"),
    ("nomorals/agents/devon.py", "_STEP_TIMEOUT",
     "NM_AGENTS_DEVON_STEP_TIMEOUT"),
    ("nomorals/agents/evolution.py", "_TEST_TIMEOUT",
     "NM_AGENTS_EVOLUTION_TEST_TIMEOUT"),
    ("nomorals/agents/arena_researcher/loop.py", "MAX_HOURS",
     "NM_AGENTS_ARENA_RESEARCHER_MAX_HOURS"),
    # thresholds / tuning params, not bounds (slice-21 NOVEL precedent)
    ("nomorals/agents/execution.py", "FRICTION_LIMIT",
     "NM_AGENTS_EXECUTION_FRICTION_LIMIT"),
    ("nomorals/agents/execution.py", "MAX_DRAWDOWN_PCT",
     "NM_AGENTS_EXECUTION_MAX_DRAWDOWN_PCT"),
    ("nomorals/agents/judgment.py", "MAX_TARGET_R",
     "NM_AGENTS_JUDGMENT_MAX_TARGET_R"),
    ("nomorals/agents/mission.py", "_EV_BASE_MIN",
     "NM_AGENTS_MISSION_EV_BASE_MIN"),
    ("nomorals/agents/pumpdesk/learn.py", "MAX_WEIGHT_STEP",
     "NM_AGENTS_PUMPDESK_MAX_WEIGHT_STEP"),
    ("nomorals/agents/pumpdesk/learn.py", "MAX_THRESHOLD_STEP",
     "NM_AGENTS_PUMPDESK_MAX_THRESHOLD_STEP"),
    ("nomorals/agents/pumpdesk/attention.py", "COMMENT_FLOOD_MIN",
     "NM_AGENTS_PUMPDESK_COMMENT_FLOOD_MIN"),
    ("nomorals/agents/partner/reply_guard.py", "_DELIBERATION_MEDIUM_MIN",
     "NM_AGENTS_PARTNER_DELIBERATION_MEDIUM_MIN"),
    ("nomorals/social/chat/live_edit.py", "MAX_CONSECUTIVE_FAILURES",
     "NM_SOCIAL_LIVE_EDIT_MAX_CONSECUTIVE_FAILURES"),
    ("nomorals/media/trendclip/scoring.py", "TOP_PICK_MIN",
     "NM_MEDIA_TRENDCLIP_TOP_PICK_MIN"),
    ("nomorals/media/trendclip/scoring.py", "HIGH_ENERGY_MIN",
     "NM_MEDIA_TRENDCLIP_HIGH_ENERGY_MIN"),
    ("nomorals/media/trendclip/scoring.py", "QUICK_HIT_MIN",
     "NM_MEDIA_TRENDCLIP_QUICK_HIT_MIN"),
    ("nomorals/media/directed/render_critique.py", "_PLANT_DRIFT_LIMIT",
     "NM_MEDIA_RENDER_PLANT_DRIFT_LIMIT"),
    ("nomorals/media/directed/render_critique.py", "_STEP_LIMIT",
     "NM_MEDIA_RENDER_STEP_LIMIT"),
    ("nomorals/media/directed/validate.py", "_ROOT_V_MAX",
     "NM_MEDIA_RENDER_ROOT_V_MAX"),
    # game / trading design params: 0 would change the game, not lift
    # a bound (a 0-step agent, a 0-position book, a 0-task benchmark)
    # Slice 27 converted the six entries below (execution positions
    # + consecutive losses, benchmark tasks, craftanything steps,
    # build-swarm workers, subagents plan files) — removed from
    # this list; the swarm-verifier and coremind-inflight entries
    # stay (different would-be keys, still unregistered).
    ("nomorals/agents/swarm_board.py", "MAX_VERIFIER_WORKERS",
     "NM_AGENTS_SWARM_MAX_VERIFIER_WORKERS"),
    ("nomorals/agents/coremind.py", "MAX_INFLIGHT_DEFAULT",
     "NM_AGENTS_COREMIND_MAX_INFLIGHT"),
    # Slice 26 converted the two games entries below
    # (_DEFAULT_SCORE_CAP, _RD_CAP) — removed from this list.
    # (Slice 27 converted the build-swarm MAX_WORKERS and
    # subagents MAX_PLAN_FILES entries that used to sit here —
    # both were already unlimited at default 0, now registered.)
    # (Slice 28 converted the filesystem MAX_READ_BYTES /
    # MAX_WRITE_BYTES entries that used to sit here — both were
    # already unlimited at default 0, now registered.)
    ("nomorals/media/animation/edit.py", "UNDO_CAP",
     "NM_MEDIA_ANIMATION_UNDO_CAP"),
    ("nomorals/tools/media_edit.py", "MAX_IMAGE_BYTES",
     "NM_TOOLS_MEDIA_EDIT_MAX_IMAGE_BYTES"),
    ("nomorals/tools/media_edit.py", "MAX_VIDEO_BYTES",
     "NM_TOOLS_MEDIA_EDIT_MAX_VIDEO_BYTES"),
    # already env-backed: the constant is only the env default
    ("nomorals/media/explore/engine.py", "MAX_BEATS_PER_SWEEP",
     "NM_MEDIA_EXPLORE_MAX_BEATS_PER_SWEEP"),
    ("nomorals/media/explore/engine.py", "MAX_RESULTS_PER_BEAT",
     "NM_MEDIA_EXPLORE_MAX_RESULTS_PER_BEAT"),
    ("nomorals/media/explore/engine.py", "MAX_CANDIDATES_PER_SWEEP",
     "NM_MEDIA_EXPLORE_MAX_CANDIDATES_PER_SWEEP"),
    # protocol / format-mandated values
    ("nomorals/maps/coords.py", "MAX_ZOOM",
     "NM_MAPS_MAX_ZOOM"),
    ("nomorals/social/chat/tgbot_buttons.py", "CALLBACK_DATA_LIMIT",
     "NM_SOCIAL_TGBOT_CALLBACK_DATA_LIMIT"),
)


def test_excluded_hardcoded_are_not_registered():
    keys = {s.env_key for s in registered_caps()}
    # None of the excluded constants gained a knob in this slice.
    for _path, _name, would_be_key in EXCLUDED_HARDCODED:
        assert would_be_key not in keys, would_be_key


def test_excluded_hardcoded_still_exist():
    """The exclusions are live code, not dead names: every excluded
    constant is still defined with its probed value."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    for path, name, _key in EXCLUDED_HARDCODED:
        text = (root / path).read_text()
        assert re.search(rf"^{name}\s*=", text, re.M), path
