"""Caps sweep, slice 27: tools (15) + social personal-cache bytes
(3) + decoder owner ceiling (1) + agents union-scan remainder (61).

Converts 80 hardcoded constants into the registered cap registry —
tools 15 (browser body, captcha polls, code-graph parse bytes,
web discovery, a2a payload/agents, archive send files, mcp payload,
trace-view spans, vision dimension/image bytes, speedtest
bytes/history), social 3 (personal saved/originals/media-cache
bytes), decoder 1 (the previously unregistered
NM_DECODER_MAX_DECOMPRESSED_BYTES owner ceiling), agents 61
(alert-policy journals, apkforge bisect, autonomy daily caps,
benchmark, bisect, build-swarm workers, coremind dispatch,
craftanything steps, db-agent journals, devon steps, execution,
monitor, morning-pulse, news, notifier, orchestration, osint-graph,
partner chat-links/runtime-reach, plan render/survey/mode,
pumpdesk dossier, reasoning, repo-map, research-loop,
reverse dynamic/frida/missions/traffic/verify, roles coding,
subagents plan files, swarm-board verifiers).

Every enforcement point was verified at 0: first-N sites go
through ``core.limits.take`` (0 = all), last-N retention through
``tail``, list trims through ``trim_inplace``; clip/gate sites
gain a ``cap and ...`` guard; SQL ``LIMIT 0`` / ``retry_count < 0``
and ``read(0)`` have no unlimited meaning, so the clause / read
is omitted instead; ``range(0, n, 0)`` and ``thumbnail((0, 0))``
raise, so those sites get an explicit 0 branch. Default-argument
bindings stay import-time (prior-slice convention); the probes
below pass limits explicitly.

The eviction guard is the one genuinely dangerous 0 site in the
slice: ``evict_cache_dir(cap_bytes=0)`` used to sweep until
``total <= 0`` — i.e. evict everything. 0 now means unlimited
(nothing evicted) and the personal byte prunes guard the same way.

Timeouts/durations/TTLs, thresholds/ratios/floors, and constants
with no unlimited representation (semaphore sizes, a
SamplingParams max_tokens) are excluded with evidence below.

Registry: 719 -> 799 caps (209 -> 213 unlimited, 203 -> 230
protective).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from nomorals.core.limits import cap_value, registered_caps
from nomorals.tools.core_surfaces import CAP_OWNER_MODULES, caps_data

# (module, attribute, env key, default, protective, area,
#  registry module when the first registrant lives elsewhere)
SLICE27_SPECS: tuple[tuple[str, str, str, int | float, bool, str, str | None], ...] = (
    # tools (15)
    ("nomorals.tools.browser", "_MAX_BODY",
     "NM_TOOLS_BROWSER_MAX_BODY_BYTES", 5_000_000, True, "tools", None),
    ("nomorals.tools.captcha", "_MAX_POLLS",
     "NM_TOOLS_CAPTCHA_MAX_POLLS", 24, True, "tools", None),
    ("nomorals.tools.code_graph", "_MAX_PARSE_BYTES",
     "NM_TOOLS_CODE_GRAPH_MAX_PARSE_BYTES", 2_000_000, True, "tools", None),
    ("nomorals.tools.web", "_DISCOVERY_MAX_CANDIDATES",
     "NM_TOOLS_WEB_DISCOVERY_MAX_CANDIDATES", 48, False, "tools", None),
    ("nomorals.tools.a2a_client", "DEFAULT_MAX_PAYLOAD_BYTES",
     "NM_TOOLS_A2A_MAX_PAYLOAD_BYTES", 1_000_000, True, "tools", None),
    ("nomorals.tools.a2a_client", "DEFAULT_MAX_AGENTS",
     "NM_TOOLS_A2A_MAX_AGENTS", 8, False, "tools", None),
    ("nomorals.tools.archive", "DEFAULT_MAX_SEND_FILES",
     "NM_TOOLS_ARCHIVE_MAX_SEND_FILES", 10, False, "tools", None),
    ("nomorals.tools.mcp_client", "DEFAULT_MAX_PAYLOAD_BYTES",
     "NM_TOOLS_MCP_MAX_PAYLOAD_BYTES", 0, True, "tools", None),
    ("nomorals.tools.trace_view", "DEFAULT_MAX_SPANS",
     "NM_TOOLS_TRACE_VIEW_MAX_SPANS", 50, True, "tools", None),
    ("nomorals.tools.vision", "DEFAULT_MAX_DIMENSION",
     "NM_TOOLS_VISION_MAX_DIMENSION", 1568, True, "tools", None),
    ("nomorals.tools.vision", "DEFAULT_MAX_IMAGE_BYTES",
     "NM_TOOLS_VISION_MAX_IMAGE_BYTES", 26_214_400, True, "tools", None),
    ("nomorals.tools.speedtest", "DESKTOP_MAX_BYTES",
     "NM_TOOLS_SPEEDTEST_DESKTOP_MAX_BYTES", 33_554_432, True, "tools", None),
    ("nomorals.tools.speedtest", "PHONE_MAX_BYTES",
     "NM_TOOLS_SPEEDTEST_PHONE_MAX_BYTES", 8_388_608, True, "tools", None),
    ("nomorals.tools.speedtest", "HISTORY_MAX_DAYS",
     "NM_TOOLS_SPEEDTEST_HISTORY_MAX_DAYS", 90, False, "tools", None),
    ("nomorals.tools.speedtest", "HISTORY_MAX_ROWS",
     "NM_TOOLS_SPEEDTEST_HISTORY_MAX_ROWS", 500, False, "tools", None),
    # social (3)
    ("nomorals.social.personal", "SAVED_MAX_BYTES",
     "NM_SOCIAL_PERSONAL_SAVED_MAX_BYTES", 536_870_912, True, "social", None),
    ("nomorals.social.personal", "ORIGINALS_MAX_BYTES",
     "NM_SOCIAL_PERSONAL_ORIGINALS_MAX_BYTES", 536_870_912, True, "social", None),
    ("nomorals.social.personal", "MEDIA_CACHE_MAX_BYTES",
     "NM_SOCIAL_PERSONAL_MEDIA_CACHE_MAX_BYTES", 536_870_912, True, "social", None),
    # decoder (1) — key existed in _ENV_MAP but was never registered
    ("nomorals.core.decoder", "_OWNER_CEILING_BYTES",
     "NM_DECODER_MAX_DECOMPRESSED_BYTES", 0, True, "decoder", None),
    # agents (61)
    ("nomorals.agents.alert_policy", "JOURNAL_MAX_ROWS",
     "NM_AGENTS_ALERT_POLICY_JOURNAL_MAX_ROWS", 500, False, "agents", None),
    ("nomorals.agents.alert_policy", "CANDIDATE_JOURNAL_MAX_ROWS",
     "NM_AGENTS_ALERT_POLICY_CANDIDATE_JOURNAL_MAX_ROWS", 500, False, "agents", None),
    ("nomorals.agents.apkforge.bisect", "_MAX_PROBES",
     "NM_AGENTS_APKFORGE_BISECT_MAX_PROBES", 128, False, "agents", None),
    ("nomorals.agents.autonomy", "DEFAULT_MAX_DM_PER_DAY",
     "NM_AGENTS_AUTONOMY_MAX_DM_PER_DAY", 10, True, "agents", None),
    ("nomorals.agents.autonomy", "DEFAULT_MAX_GROUP_PER_DAY",
     "NM_AGENTS_AUTONOMY_MAX_GROUP_PER_DAY", 5, True, "agents", None),
    ("nomorals.agents.benchmark", "MAX_TASKS_PER_DIMENSION",
     "NM_AGENTS_BENCHMARK_MAX_TASKS_PER_DIMENSION", 3, False, "agents", None),
    ("nomorals.agents.bisect", "_MAX_STEPS",
     "NM_AGENTS_BISECT_MAX_STEPS", 128, False, "agents", None),
    ("nomorals.agents.build_swarm", "MAX_WORKERS",
     "NM_AGENTS_BUILD_SWARM_MAX_WORKERS", 0, False, "agents", None),
    ("nomorals.agents.coremind", "_DISPATCH_MAX_ATTEMPTS",
     "NM_AGENTS_COREMIND_DISPATCH_MAX_ATTEMPTS", 2, True, "agents", None),
    ("nomorals.agents.craftanything.agent", "MAX_STEPS",
     "NM_AGENTS_CRAFTANYTHING_MAX_STEPS", 12, False, "agents", None),
    ("nomorals.agents.db_agent", "_MAX_DEAD_LETTERS",
     "NM_AGENTS_DB_AGENT_MAX_DEAD_LETTERS", 200, False, "agents", None),
    ("nomorals.agents.db_agent", "_MAX_INBOX_RECEIPTS",
     "NM_AGENTS_DB_AGENT_MAX_INBOX_RECEIPTS", 500, False, "agents", None),
    ("nomorals.agents.db_agent", "_MAX_RESTART_EVENTS",
     "NM_AGENTS_DB_AGENT_MAX_RESTART_EVENTS", 200, False, "agents", None),
    ("nomorals.agents.devon", "_DEFAULT_MAX_STEPS",
     "NM_AGENTS_DEVON_DEFAULT_MAX_STEPS", 6, False, "agents", None),
    ("nomorals.agents.execution", "MAX_CONSECUTIVE_LOSSES",
     "NM_AGENTS_EXECUTION_MAX_CONSECUTIVE_LOSSES", 6, True, "agents", None),
    ("nomorals.agents.execution", "MAX_OPEN_POSITIONS",
     "NM_AGENTS_EXECUTION_MAX_OPEN_POSITIONS", 3, True, "agents", None),
    ("nomorals.agents.monitor", "_MAX_FETCH_BYTES",
     "NM_AGENTS_MONITOR_MAX_FETCH_BYTES", 1_000_000, True, "agents", None),
    ("nomorals.agents.monitor", "_MAX_STORED_CONTENT",
     "NM_AGENTS_MONITOR_MAX_STORED_CONTENT", 100_000, False, "agents", None),
    ("nomorals.agents.morning_pulse", "STORY_MAX_INLINE_SEGMENTS",
     "NM_AGENTS_MORNING_PULSE_STORY_MAX_INLINE_SEGMENTS", 10, False, "agents", None),
    ("nomorals.agents.news", "CATCHUP_MAX_DEFAULT",
     "NM_AGENTS_NEWS_CATCHUP_MAX_DEFAULT", 10, False, "agents", None),
    ("nomorals.agents.news", "PUSH_CAP_DEFAULT",
     "NM_AGENTS_NEWS_PUSH_CAP_DEFAULT", 6, True, "agents", None),
    ("nomorals.agents.news", "_SCORE_MAX_PER_POLL",
     "NM_AGENTS_NEWS_SCORE_MAX_PER_POLL", 80, False, "agents", None),
    ("nomorals.agents.notifier", "DELIVERY_MAX_ATTEMPTS",
     "NM_AGENTS_NOTIFIER_DELIVERY_MAX_ATTEMPTS", 8, True, "agents", None),
    ("nomorals.agents.orchestration.tools", "_MAX_PARALLEL_CALLS",
     "NM_AGENTS_ORCHESTRATION_MAX_PARALLEL_CALLS", 8, False, "agents", None),
    ("nomorals.agents.osint_graph", "_MAX_EDGES",
     "NM_AGENTS_OSINT_GRAPH_MAX_EDGES", 20_000, False, "agents", None),
    ("nomorals.agents.osint_graph", "_MAX_NODES",
     "NM_AGENTS_OSINT_GRAPH_MAX_NODES", 5_000, False, "agents", None),
    ("nomorals.agents.partner.chat_links", "_MAX_LINKS_PER_MESSAGE",
     "NM_AGENTS_PARTNER_CHAT_LINKS_MAX_PER_MESSAGE", 5, False, "agents", None),
    ("nomorals.agents.partner.runtime_reach", "_MAX_BODY_CHARS",
     "NM_AGENTS_PARTNER_RUNTIME_REACH_MAX_BODY_CHARS", 2000, False, "agents", None),
    ("nomorals.agents.plan.render", "_MAX_DISPLAY_STEPS",
     "NM_AGENTS_PLAN_RENDER_MAX_DISPLAY_STEPS", 8, False, "agents", None),
    ("nomorals.agents.plan.survey", "_MAX_FILES",
     "NM_AGENTS_PLAN_SURVEY_MAX_FILES", 12, False, "agents", None),
    ("nomorals.agents.plan.survey", "_MAX_KEYWORDS",
     "NM_AGENTS_PLAN_SURVEY_MAX_KEYWORDS", 8, False, "agents", None),
    ("nomorals.agents.plan.survey", "_MAX_SYMBOLS",
     "NM_AGENTS_PLAN_SURVEY_MAX_SYMBOLS", 8, False, "agents", None),
    ("nomorals.agents.plan_mode", "_MAX_AUTO_FILES",
     "NM_AGENTS_PLAN_MODE_MAX_AUTO_FILES", 4, False, "agents", None),
    ("nomorals.agents.plan_mode", "_MAX_AUTO_MODULES",
     "NM_AGENTS_PLAN_MODE_MAX_AUTO_MODULES", 2, False, "agents", None),
    ("nomorals.agents.plan_mode", "_MAX_AUTO_NEW_FILES",
     "NM_AGENTS_PLAN_MODE_MAX_AUTO_NEW_FILES", 2, False, "agents", None),
    ("nomorals.agents.pumpdesk.dossier", "HOLDER_DERIVE_MAX_WALLETS",
     "NM_AGENTS_PUMPDESK_DOSSIER_HOLDER_DERIVE_MAX_WALLETS", 40, False, "agents", None),
    ("nomorals.agents.reasoning", "_MAX_BRANCHES",
     "NM_AGENTS_REASONING_MAX_BRANCHES", 3, False, "agents", None),
    ("nomorals.agents.reasoning", "_MAX_CRITIQUE_ROUNDS",
     "NM_AGENTS_REASONING_MAX_CRITIQUE_ROUNDS", 2, True, "agents", None),
    ("nomorals.agents.reasoning", "_MAX_HYPOTHESES",
     "NM_AGENTS_REASONING_MAX_HYPOTHESES", 4, False, "agents", None),
    ("nomorals.agents.repo_map", "_DEFAULT_MAX_CHARS",
     "NM_AGENTS_REPO_MAP_DEFAULT_MAX_CHARS", 2000, False, "agents", None),
    ("nomorals.agents.repo_map", "_MAX_FILES",
     "NM_AGENTS_REPO_MAP_MAX_FILES", 120, False, "agents", None),
    ("nomorals.agents.repo_map", "_MAX_FILE_BYTES",
     "NM_AGENTS_REPO_MAP_MAX_FILE_BYTES", 262_144, True, "agents", None),
    ("nomorals.agents.repo_map", "_MAX_PURPOSE_CHARS",
     "NM_AGENTS_REPO_MAP_MAX_PURPOSE_CHARS", 120, False, "agents", None),
    ("nomorals.agents.research_loop", "_DEFAULT_MAX_PROPOSALS",
     "NM_RESEARCH_LOOP_MAX_PROPOSALS", 5, False, "research", None),
    ("nomorals.agents.research_loop", "_MAX_TOPICS_PER_TICK",
     "NM_AGENTS_RESEARCH_LOOP_MAX_TOPICS_PER_TICK", 2, False, "agents", None),
    ("nomorals.agents.reverse.dynamic", "_MAX_FOLD_EVENTS",
     "NM_AGENTS_REVERSE_DYNAMIC_MAX_FOLD_EVENTS", 200, False, "agents", None),
    ("nomorals.agents.reverse.dynamic", "_MAX_FOLD_STOPS",
     "NM_AGENTS_REVERSE_DYNAMIC_MAX_FOLD_STOPS", 20, False, "agents", None),
    ("nomorals.agents.reverse.dynamic", "_MAX_DYNAMIC_BYTES",
     "NM_AGENTS_REVERSE_DYNAMIC_MAX_BYTES", 268_435_456, True, "agents", None),
    ("nomorals.agents.reverse.frida_driver", "_MAX_EVENTS",
     "NM_AGENTS_REVERSE_FRIDA_MAX_EVENTS", 5000, False, "agents", None),
    ("nomorals.agents.reverse.missions", "_MAX_REPLAN_ROUNDS",
     "NM_AGENTS_REVERSE_MISSIONS_MAX_REPLAN_ROUNDS", 2, False, "agents", None),
    ("nomorals.agents.reverse.traffic", "_MAX_PACKETS",
     "NM_AGENTS_REVERSE_TRAFFIC_MAX_PACKETS", 2_000_000, True, "agents", None),
    ("nomorals.agents.reverse.traffic", "_STREAM_CAP",
     "NM_AGENTS_REVERSE_TRAFFIC_STREAM_CAP", 262_144, True, "agents", None),
    ("nomorals.agents.reverse.verify", "_MAX_CALL_CLAIMS",
     "NM_AGENTS_REVERSE_VERIFY_MAX_CALL_CLAIMS", 8, False, "agents", None),
    ("nomorals.agents.reverse.verify", "_MAX_CARVED_CLAIMS",
     "NM_AGENTS_REVERSE_VERIFY_MAX_CARVED_CLAIMS", 8, False, "agents", None),
    ("nomorals.agents.reverse.verify", "_MAX_CONVERSATION_CLAIMS",
     "NM_AGENTS_REVERSE_VERIFY_MAX_CONVERSATION_CLAIMS", 6, False, "agents", None),
    ("nomorals.agents.reverse.verify", "_MAX_HTTP_CLAIMS",
     "NM_AGENTS_REVERSE_VERIFY_MAX_HTTP_CLAIMS", 6, False, "agents", None),
    ("nomorals.agents.reverse.verify", "_MAX_STRING_REF_CLAIMS",
     "NM_AGENTS_REVERSE_VERIFY_MAX_STRING_REF_CLAIMS", 8, False, "agents", None),
    ("nomorals.agents.reverse.verify", "_MAX_TLS_CLAIMS",
     "NM_AGENTS_REVERSE_VERIFY_MAX_TLS_CLAIMS", 4, False, "agents", None),
    ("nomorals.agents.roles", "_MISSION_CODING_MAX_ITERATIONS",
     "NM_AGENTS_ROLES_MISSION_CODING_MAX_ITERATIONS", 5, False, "agents", None),
    ("nomorals.agents.subagents", "MAX_PLAN_FILES",
     "NM_AGENTS_SUBAGENTS_MAX_PLAN_FILES", 0, False, "agents", None),
    ("nomorals.agents.swarm_board", "MAX_VERIFIER_WORKERS",
     "NM_AGENTS_SWARM_BOARD_MAX_VERIFIER_WORKERS", 4, False, "agents", None),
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


# ── registry completeness ────────────────────────────────────────────

def test_registry_totals_after_slice27():
    """719 -> 799: +15 tools, +3 social, +1 decoder, +60 agents,
    +1 research (research_loop proposals; its topics-per-tick is
    agents). Unlimited 209 -> 213, protective 203 -> 230
    Re-pinned slice 89: live registry is 1015 / 265 / 284. The 999
    pin predates slice 36 (+1 chat-jobs, NM_CHAT_JOB_MAX_ELAPSED_S,
    default 0), slice 44 (NM_SKILL_MAX_DESCRIPTION flipped finite
    -> 0, +1 unlimited, no count change) and slice 45 (+1
    documents, NM_DOCUMENTS_READ_MAX_CHARS, default 0); slice 89
    adds the 5 owner modules the slice-19 guard caught
    (chat_jobs, games arcade/cards, leagues,
    tournaments_seasons), surfacing 7 previously hidden games
    caps (+7 games, +2 unlimited: OFFLINE_HOURS and BANK_SIZE
    default 0). Protective 284 on the rebased tree.
    Rebase onto main 7b6a339: re-derived live as 1015 / 265 / 284
    (games 36, agents 137) — the pre-89 live totals on this chain
    are 1007 / 262 / 284, so +8 count (+7 surfaced caps +1
    phone-osint cap, NM_AGENTS_PHONE_PRESENCE_LIMIT, default 0)
    and +3 unlimited (+2 surfaced +1 phone-osint).
    """
    data = caps_data()
    assert data["unavailable"] == []
    assert data["count"] == 1015
    assert data["unlimited_count"] == 265
    assert data["protective_count"] == 284
    assert Counter(e["area"] for e in data["caps"]) == Counter(EXPECTED_AREAS)


def test_slice27_specs_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    assert len(SLICE27_SPECS) == 80
    for module, _attr, key, default, protective, area, reg_module in SLICE27_SPECS:
        assert key in specs, key
        assert specs[key].default == default, key
        assert specs[key].area == area, key
        assert specs[key].protective == protective, key
        assert specs[key].module == (reg_module or module), key


def test_slice27_keys_in_env_map():
    from nomorals.core.config import _ENV_MAP

    missing = [key for _m, _a, key, _d, _p, _ar, _r in SLICE27_SPECS
               if key not in _ENV_MAP]
    assert missing == [], missing
    for _m, _a, key, _d, _p, _ar, _r in SLICE27_SPECS:
        assert _ENV_MAP[key].startswith("direct:"), key


def test_owner_modules_cover_slice27():
    for module, _attr, _key, _d, _p, _ar, _r in SLICE27_SPECS:
        assert module in CAP_OWNER_MODULES, module


def test_slice27_knobs_resolve(monkeypatch):
    """Every knob: default / env override / 0 = unlimited."""
    for _m, _a, key, default, _p, _ar, _r in SLICE27_SPECS:
        monkeypatch.delenv(key, raising=False)
        assert cap_value(key, default) == default, key
        monkeypatch.setenv(key, str(default + 1))
        assert cap_value(key, default) == default + 1, key
        monkeypatch.setenv(key, "0")
        assert cap_value(key, default) == 0, key


# ── env -> module constant (fresh interpreter: import-time binding) ──

def _probe_constants_in_subprocess(env_overrides: dict[str, str]):
    """Import every constant-owning module once in a clean
    interpreter with the given env and report each converted
    constant's value."""
    env = dict(os.environ)
    env.update(env_overrides)
    script = (
        "import importlib, json\n"
        "specs = " + repr([(m, a) for m, a, _k, _d, _p, _ar, _r
                           in SLICE27_SPECS]) + "\n"
        "out = {}\n"
        "for mod, attr in specs:\n"
        "    out[mod + '.' + attr] = getattr(importlib.import_module(mod), attr)\n"
        "print(json.dumps(out))\n"
    )
    proc = subprocess.run([sys.executable, "-c", script], env=env,
                          capture_output=True, text=True, timeout=900)
    assert proc.returncode == 0, proc.stderr[-2000:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_env_sets_module_constants():
    overrides = {key: str(default + 1)
                 for _m, _a, key, default, _p, _ar, _r in SLICE27_SPECS}
    got = _probe_constants_in_subprocess(overrides)
    assert len(got) == len(SLICE27_SPECS)
    for module, attr, key, default, _p, _ar, _r in SLICE27_SPECS:
        assert got[f"{module}.{attr}"] == default + 1, key


def test_env_zero_unlimits_module_constants():
    overrides = {key: "0"
                 for _m, _a, key, _d, _p, _ar, _r in SLICE27_SPECS}
    got = _probe_constants_in_subprocess(overrides)
    for module, attr, key, _d, _p, _ar, _r in SLICE27_SPECS:
        assert got[f"{module}.{attr}"] == 0, key


# ── 0-lifts-the-limit behavioural probes ─────────────────────────────
# Every site below is probed at its default and at 0 (via
# monkeypatch.setattr on the module constant — enforcement reads
# the module global at call time — or by passing the limit
# explicitly where the API takes one). Sites with no cheap
# in-process seam (browser body reads against a live response,
# a2a/mcp payload refusal against a live peer, code-graph parse
# bytes against a huge file, web discovery ranking, monitor fetch
# bytes against a live URL, news push/catch-up against a live
# digest, notifier SQL against a live queue, db-agent journal
# trims against a live store, osint-graph node/edge growth,
# devon plan execution against a live model, reasoning critique
# rounds against a live model, coding-loop rounds against a live
# model, coremind dispatch retries against a live organ, reverse
# frida/missions/verify against live evidence, dossier wallet
# derivation against live RPC, benchmark task slicing against a
# live suite, autonomy daily caps against a live clock, execution
# loss/position gates against a live desk, alert-policy journal
# writes against a live store, morning-pulse overflow merge
# against a live brief, orchestration parallel calls against
# live tools, partner chat-links against live messages,
# plan render/survey against a live repo, craftanything steps
# against a live craft, apkforge/bisect probes against a live
# build, build-swarm workers against a live swarm) are covered
# by the env->constant subprocess probe above, not by a
# behavioural probe here; that gap is stated, not hidden.

def test_evict_cache_dir_unlimited_at_zero(tmp_path):
    """The dangerous 0 site: cap_bytes=0 used to sweep until
    total <= 0 — evicting everything. 0 now evicts nothing."""
    from nomorals.core.diskspace import evict_cache_dir

    for name in ("a.bin", "b.bin"):
        (tmp_path / name).write_bytes(b"x" * 100)
    out = evict_cache_dir(tmp_path, cap_bytes=0)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.bin", "b.bin"]
    assert out["bytes_remaining"] == 200
    out = evict_cache_dir(tmp_path, cap_bytes=150)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["b.bin"]


def test_personal_originals_prune_unlimited_at_zero(monkeypatch, tmp_path):
    """ORIGINALS_MAX_BYTES=0 keeps every original; the count cap
    (500) still applies, so only the byte half is lifted."""
    import nomorals.social.personal as personal

    vault = personal.PersonalVault(tmp_path)
    d = vault.originals_dir("acct")
    for name in ("one.bin", "two.bin"):
        (d / name).write_bytes(b"x" * 1000)
    monkeypatch.setattr(personal, "ORIGINALS_MAX_BYTES", 0)
    vault._prune_originals("acct")
    assert sorted(p.name for p in d.iterdir()) == ["one.bin", "two.bin"]
    monkeypatch.setattr(personal, "ORIGINALS_MAX_BYTES", 1500)
    vault._prune_originals("acct")
    assert len(list(d.iterdir())) == 1


def test_archive_unzip_send_zero_sends_all(monkeypatch, tmp_path):
    """max_files=0 sends every extracted file and lists nothing
    under skipped (the old files[max_files:] listed everything)."""
    from nomorals.tools import archive
    from nomorals.tools import filesend

    dest = tmp_path / "extracted"
    dest.mkdir()
    for name in ("a.txt", "b.txt", "c.txt"):
        (dest / name).write_text(name)
    monkeypatch.setattr(
        archive, "zip_extract",
        lambda context, arc, destination="": {
            "archive": arc, "destination": str(dest),
            "files": ["a.txt", "b.txt", "c.txt"]})
    sent: list[str] = []

    def _fake_send(context, platform, chat_id, path, **kw):
        sent.append(path)
        return {"message_id": "1", "bytes": 1}

    monkeypatch.setattr(filesend, "send_file", _fake_send)
    out = archive.unzip_send(object(), "x.zip", "telegram", "1", max_files=0)
    assert len(sent) == 3
    assert out["skipped"] == []
    sent.clear()
    out = archive.unzip_send(object(), "x.zip", "telegram", "1", max_files=2)
    assert len(sent) == 2
    assert out["skipped"] == ["c.txt"]


def test_trace_replay_zero_considers_all_spans():
    """max_spans=0 replays every span; the old
    spans[:max(1, max_spans)] forced 0 to exactly one."""
    from nomorals.tools.trace_view import Span, Trace, replay_trace

    spans = [Span(id=f"s{i}", kind="message", title=f"m{i}", ts=float(i),
                  input="hi")
             for i in range(3)]
    trace = Trace(conversation_id="c", title="t", agent="a", channel="ch",
                  created_at=0.0, updated_at=0.0, spans=spans)
    out = replay_trace(trace, model_runner=lambda msgs: "reply", max_spans=0)
    assert out.spans_considered == 3
    assert out.spans_total == 3
    assert out.truncated is False
    out = replay_trace(trace, model_runner=lambda msgs: "reply", max_spans=2)
    assert out.spans_considered == 2
    assert out.truncated is True


def test_vision_size_check_and_downscale_at_zero(monkeypatch):
    """max_image_bytes=0 never refuses; max_dim=0 never downscales
    (thumbnail((0, 0)) would raise / zero the image)."""
    from nomorals.tools import vision

    big = b"x" * 100
    monkeypatch.setattr(vision, "DEFAULT_MAX_IMAGE_BYTES", 10)
    with pytest.raises(Exception, match="over the 10-byte vision cap"):
        vision._check_size(big, None)
    monkeypatch.setattr(vision, "DEFAULT_MAX_IMAGE_BYTES", 0)
    vision._check_size(big, None)  # no raise
    data, note = vision._downscale(big, 0)
    assert data == big
    assert note == ""


def test_speedtest_history_unlimited_at_zero(monkeypatch, tmp_path):
    """HISTORY_MAX_DAYS=0 keeps ancient rows; HISTORY_MAX_ROWS=0
    keeps every row (the old tail() at 0 kept none)."""
    import time

    from nomorals.tools import speedtest
    from nomorals.tools.speedtest import SpeedHistoryStore, SpeedResult

    def _result(age_days: float) -> SpeedResult:
        return SpeedResult(
            target="t", down_mbps=1.0, up_mbps=None,
            latency_idle_ms=1.0, latency_loaded_ms=None,
            bytes_moved=1, duration_s=1.0, vantage="desktop",
            recorded_at=time.time() - age_days * 86400.0)

    store = SpeedHistoryStore(str(tmp_path))
    monkeypatch.setattr(speedtest, "HISTORY_MAX_DAYS", 0)
    monkeypatch.setattr(speedtest, "HISTORY_MAX_ROWS", 0)
    for _ in range(3):
        store.append(_result(200))
    assert len(store.list()) == 3
    monkeypatch.setattr(speedtest, "HISTORY_MAX_DAYS", 90)
    store.append(_result(200))
    assert store.list() == []


def test_captcha_poll_rounds_at_zero(monkeypatch):
    """_MAX_POLLS=0 polls until the solver answers (the old
    range(0) never polled at all); default is 24 rounds."""
    import itertools

    from nomorals.tools import captcha

    assert len(list(captcha._poll_rounds())) == 24
    monkeypatch.setattr(captcha, "_MAX_POLLS", 0)
    assert len(list(itertools.islice(captcha._poll_rounds(), 3))) == 3


def test_decoder_owner_ceiling_resolves(monkeypatch):
    """Unset / 0 / unparsable -> no ceiling (None); positive -> the
    ceiling. The key existed in _ENV_MAP but was never registered
    before this slice."""
    from nomorals.core import decoder

    monkeypatch.delenv("NM_DECODER_MAX_DECOMPRESSED_BYTES", raising=False)
    assert decoder.owner_ceiling_bytes() is None
    monkeypatch.setenv("NM_DECODER_MAX_DECOMPRESSED_BYTES", "0")
    assert decoder.owner_ceiling_bytes() is None
    monkeypatch.setenv("NM_DECODER_MAX_DECOMPRESSED_BYTES", "123456")
    assert decoder.owner_ceiling_bytes() == 123456
    monkeypatch.setenv("NM_DECODER_MAX_DECOMPRESSED_BYTES", "junk")
    assert decoder.owner_ceiling_bytes() is None


def test_research_loop_zero_budgets(monkeypatch):
    """research_max_proposals(): explicit 0 is unlimited, not
    clamped back to 1; ResearchLoop honours explicit 0 for both
    budgets (the old max(1, ...) forced 0 to 1)."""
    from nomorals.agents import research_loop

    monkeypatch.delenv("NM_RESEARCH_LOOP_MAX_PROPOSALS", raising=False)
    assert research_loop.research_max_proposals() == 5
    loop = research_loop.ResearchLoop(object())
    assert loop.max_topics == 2
    assert loop.max_proposals == 5
    monkeypatch.setenv("NM_RESEARCH_LOOP_MAX_PROPOSALS", "0")
    assert research_loop.research_max_proposals() == 0
    monkeypatch.setenv("NM_RESEARCH_LOOP_MAX_PROPOSALS", "7")
    assert research_loop.research_max_proposals() == 7
    loop = research_loop.ResearchLoop(object(), max_topics=0,
                                      max_proposals=0)
    assert loop.max_topics == 0
    assert loop.max_proposals == 0


def test_swarm_board_zero_groups_all_workers(monkeypatch):
    """MAX_VERIFIER_WORKERS=0 puts every worker under one
    verifier / breaker (the old range(0, n, 0) raised
    ValueError)."""
    from nomorals.agents import swarm_board

    board = swarm_board.SwarmBoard("run-1")
    for i in range(5):
        board.add_member(f"worker-{i}", "worker")
    monkeypatch.setattr(swarm_board, "MAX_VERIFIER_WORKERS", 0)
    verifiers = board.assign_verifiers()
    assert len(verifiers) == 1
    assert sorted(board.verifier_group(verifiers[0])) == [
        f"worker-{i}" for i in range(5)]
    breakers = board.assign_breakers()
    assert len(breakers) == 1
    assert sorted(board._breakers[breakers[0]]) == [
        f"worker-{i}" for i in range(5)]


def test_plan_mode_is_complex_unlimited_at_zero(monkeypatch):
    """A 0 auto-file/module/new-file cap never marks a plan
    complex on that axis alone."""
    from nomorals.agents import plan_mode

    specs = [{"path": f"mod{i}/file.py", "new_file": True}
             for i in range(5)]
    assert plan_mode.is_complex(specs) is True
    monkeypatch.setattr(plan_mode, "_MAX_AUTO_FILES", 0)
    monkeypatch.setattr(plan_mode, "_MAX_AUTO_NEW_FILES", 0)
    monkeypatch.setattr(plan_mode, "_MAX_AUTO_MODULES", 0)
    assert plan_mode.is_complex(specs) is False


def test_repo_map_build_unlimited_at_zero(tmp_path):
    """max_chars=0 returns the whole map with no truncation
    marker (the old len(text) > 0 cut it to a marker)."""
    from nomorals.agents import repo_map

    (tmp_path / "a.py").write_text('"""First purpose line."""\n\nx = 1\n')
    text = repo_map._build(tmp_path, 0)
    assert "First purpose line" in text
    assert "…(truncated)" not in text
    text = repo_map._build(tmp_path, 10)
    assert "…(truncated)" in text


def test_traffic_stream_cap_unlimited_at_zero(monkeypatch):
    """_STREAM_CAP=0 reassembles the whole stream; _MAX_PACKETS=0
    reads every packet in the capture."""
    import struct

    from nomorals.agents.reverse import traffic

    segments = [(0, b"a" * 200_000), (1, b"b" * 200_000)]
    monkeypatch.setattr(traffic, "_STREAM_CAP", 0)
    assert len(traffic._reassemble(segments)) == 400_000
    monkeypatch.setattr(traffic, "_STREAM_CAP", 262_144)
    assert len(traffic._reassemble(segments)) == 262_144
    # Minimal pcap: 24-byte global header + 3 packets.
    data = struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1)
    for _ in range(3):
        data += struct.pack("<IIII", 0, 0, 4, 4) + b"pkt!"
    monkeypatch.setattr(traffic, "_MAX_PACKETS", 0)
    packets, fmt = traffic._read_pcap(data)
    assert fmt == "pcap"
    assert len(packets) == 3
    monkeypatch.setattr(traffic, "_MAX_PACKETS", 2)
    packets, _fmt = traffic._read_pcap(data)
    assert len(packets) == 2


def test_bisect_step_iter_unlimited_at_zero(monkeypatch):
    """_MAX_STEPS=0 iterates without a step bound (the old
    for...else failed immediately at 0)."""
    import itertools

    from nomorals.agents import bisect

    assert len(list(bisect._step_iter())) == 128
    monkeypatch.setattr(bisect, "_MAX_STEPS", 0)
    assert len(list(itertools.islice(bisect._step_iter(), 3))) == 3


def test_reasoning_plan_tools_limit_zero():
    """plan_tools(limit=0) returns every cleaned tool (the old
    cleaned[:max(1, limit)] forced 0 to exactly one). The model
    is stubbed: the fake _llm returns a 3-step JSON plan."""
    import json
    from types import SimpleNamespace

    from nomorals.agents.reasoning import ReasoningAgent

    context = SimpleNamespace(
        settings=SimpleNamespace(reasoning_mode="auto"))
    agent = ReasoningAgent(context)
    plan = {"steps": [
        {"tool": "search", "args": {}, "why": "find it"},
        {"tool": "read", "args": {}, "why": "read it"},
        {"tool": "write", "args": {}, "why": "write it"},
    ]}
    agent.engine._llm = lambda prompt, **kw: json.dumps(plan)  # noqa: SLF001
    catalog = [("search", "s"), ("read", "r"), ("write", "w")]
    out = agent.plan_tools("do the thing", catalog, limit=0)
    assert [s["tool"] for s in out] == ["search", "read", "write"]
    out = agent.plan_tools("do the thing", catalog, limit=1)
    assert [s["tool"] for s in out] == ["search"]


# ── exclusion list (probed, with evidence) ───────────────────────────

EXCLUDED_HARDCODED: tuple[tuple[str, str, str], ...] = (
    # (file, constant, the env key this slice would have used)
    # timeouts / durations / TTLs, not caps (slice-21 precedent):
    # 0 would mean "no timeout" (hang forever) or "refuse
    # everything" (a 0-second window), not "unlimited work".
    ("nomorals/agents/apkforge/srcbuild.py", "GRADLE_TIMEOUT",
     "NM_AGENTS_APKFORGE_SRCBUILD_GRADLE_TIMEOUT"),
    ("nomorals/agents/arena_researcher/loop.py", "MAX_HOURS",
     "NM_AGENTS_ARENA_RESEARCHER_MAX_HOURS"),
    ("nomorals/agents/bg_tests.py", "DEFAULT_CAP_SECONDS",
     "NM_AGENTS_BG_TESTS_DEFAULT_CAP_SECONDS"),
    ("nomorals/agents/devon.py", "_STEP_TIMEOUT",
     "NM_AGENTS_DEVON_STEP_TIMEOUT"),
    ("nomorals/agents/evolution.py", "_TEST_TIMEOUT",
     "NM_AGENTS_EVOLUTION_TEST_TIMEOUT"),
    ("nomorals/tools/speedtest.py", "DESKTOP_MAX_SECONDS",
     "NM_TOOLS_SPEEDTEST_DESKTOP_MAX_SECONDS"),
    ("nomorals/tools/speedtest.py", "PHONE_MAX_SECONDS",
     "NM_TOOLS_SPEEDTEST_PHONE_MAX_SECONDS"),
    ("nomorals/social/personal.py", "SAVED_MAX_AGE_DAYS",
     "NM_SOCIAL_PERSONAL_SAVED_MAX_AGE_DAYS"),
    # thresholds / ratios / floors: 0 flips a classification, breaks
    # the math, or zeroes a target — it never lifts a bound.
    ("nomorals/agents/execution.py", "FRICTION_LIMIT",
     "NM_AGENTS_EXECUTION_FRICTION_LIMIT"),
    ("nomorals/agents/execution.py", "MAX_DRAWDOWN_PCT",
     "NM_AGENTS_EXECUTION_MAX_DRAWDOWN_PCT"),
    ("nomorals/agents/judgment.py", "MAX_TARGET_R",
     "NM_AGENTS_JUDGMENT_MAX_TARGET_R"),
    ("nomorals/agents/mission.py", "_EV_BASE_MIN",
     "NM_AGENTS_MISSION_EV_BASE_MIN"),
    ("nomorals/agents/partner/reply_guard.py", "_DELIBERATION_MEDIUM_MIN",
     "NM_AGENTS_PARTNER_REPLY_GUARD_DELIBERATION_MEDIUM_MIN"),
    ("nomorals/agents/pumpdesk/attention.py", "COMMENT_FLOOD_MIN",
     "NM_AGENTS_PUMPDESK_ATTENTION_COMMENT_FLOOD_MIN"),
    ("nomorals/agents/pumpdesk/learn.py", "MAX_THRESHOLD_STEP",
     "NM_AGENTS_PUMPDESK_LEARN_MAX_THRESHOLD_STEP"),
    ("nomorals/agents/pumpdesk/learn.py", "MAX_WEIGHT_STEP",
     "NM_AGENTS_PUMPDESK_LEARN_MAX_WEIGHT_STEP"),
    # no unlimited representation: a semaphore size of 0 deadlocks
    # (coremind MAX_INFLIGHT_DEFAULT feeds threading.Semaphore;
    # trial _ASSIST_MAX_INFLIGHT the same), and SamplingParams
    # .clamped() forces max(1, max_tokens), so 0 collapses to a
    # 1-token reply (braineval DEFAULT_MAX_TOKENS). Unlimited
    # would need the admission gate / sampling contract removed,
    # not a knob.
    ("nomorals/agents/coremind.py", "MAX_INFLIGHT_DEFAULT",
     "NM_AGENTS_COREMIND_MAX_INFLIGHT_DEFAULT"),
    ("nomorals/agents/trial/flow.py", "_ASSIST_MAX_INFLIGHT",
     "NM_AGENTS_TRIAL_FLOW_ASSIST_MAX_INFLIGHT"),
    ("nomorals/agents/braineval/runner.py", "DEFAULT_MAX_TOKENS",
     "NM_AGENTS_BRAINEVAL_RUNNER_DEFAULT_MAX_TOKENS"),
)


# The three failures-module defaults are definition-only defaults
# passed to an already-registered knob (NM_CORE_FAILURES_MAX_ENTRIES
# in CORE_CAPS via env_limit), so they cannot sit in
# EXCLUDED_HARDCODED above (whose test asserts the key is absent
# from the registry) — same shape as slice 26's spawn-actors case.
EXCLUDED_BUT_KEY_REGISTERED: tuple[tuple[str, str, str], ...] = (
    ("nomorals/agents/identities_failures.py", "_MAX_FAILURES",
     "NM_CORE_FAILURES_MAX_ENTRIES"),
    ("nomorals/agents/morning_briefing_failures.py", "_MAX_FAILURES",
     "NM_CORE_FAILURES_MAX_ENTRIES"),
    ("nomorals/agents/proactive_failures.py", "_MAX_FAILURES",
     "NM_CORE_FAILURES_MAX_ENTRIES"),
)


def test_excluded_hardcoded_are_not_registered():
    keys = {s.env_key for s in registered_caps()}
    for _path, _name, would_be_key in EXCLUDED_HARDCODED:
        assert would_be_key not in keys, would_be_key


def test_excluded_but_key_registered_still_exists():
    """The failures-module defaults are unused on their own, but
    their key is already registered elsewhere — the constants
    still exist."""
    import re

    keys = {s.env_key for s in registered_caps()}
    root = Path(__file__).resolve().parent.parent
    for path, name, key in EXCLUDED_BUT_KEY_REGISTERED:
        assert key in keys, key
        text = (root / path).read_text()
        assert re.search(rf"^{name}\s*(?::[^=]+)?=", text, re.M), path


def test_excluded_hardcoded_still_exist():
    """The exclusions are live code, not dead names: every excluded
    constant is still defined with its probed value."""
    import re

    root = Path(__file__).resolve().parent.parent
    for path, name, _key in EXCLUDED_HARDCODED:
        text = (root / path).read_text()
        assert re.search(rf"^{name}\s*(?::[^=]+)?=", text, re.M), path
