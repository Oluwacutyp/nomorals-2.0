"""Caps sweep, slice 30: cap sweep round 8 — remaining enforced
constants (storage / immune / api / llm / workspace) + pre-existing
cap contradictions.

Converts 25 hardcoded constants into the registered cap registry —
storage 7 (artifacts index body/text, kv scan page, parity reported
ids, router-telemetry error length, share journal, db inline-restart
guard), immune 5 (chat learn-per-scan, feed detail citations,
police cancer threshold, wiring receipts + announcements), api 5
(request body + JSON depth / string len / total string bytes /
element count, all already 0 = unlimited), llm 1 (judge token
budget), workspace 5 (room decisions [registration-only] + slug,
vcpu restarts [registration-only], autoscale up/down steps),
codews 2 (man-corpus DESCRIPTION / SYNOPSIS inline literals
``[:2000]`` / ``[:1000]``). Also resolves four pre-existing
contradictions slice 29 left behind: the registered
``NM_MEDIA_TIMING_MAX_SAMPLES`` default (0 = keep all) vs the legacy
``MAX_SAMPLES = 50`` and ``test_ring_cap_keeps_newest`` (the test now
drives the knob at 50 and proves 0 keeps all); ``NM_MASTODON_TOKEN``
still in ``_ENV_MAP`` while two tests expect it removed (the entry
is gone — the only code mention was a docstring example of the
generic ``env:NAME`` Account credential reference); the
``recall_limit = 0`` ``_validate`` contradiction (``_validate`` now
accepts 0, and ``MemoryManager.recall`` / ``_recent`` translate 0 to
an unlimited sentinel instead of recalling nothing through a bare
``[:0]`` / ``LIMIT 0``); and the ``'\\k'`` SyntaxWarning from
``media_edit/captions.py:243`` (the docstring escape is doubled).

Every enforcement point was verified at 0: first-N sites go through
``core.limits.take`` / ``tail`` / ``trim_inplace`` (0 = all);
clip/gate sites gain a ``cap and ...`` guard; ``find(limit=0)``
would return nothing (SQL ``LIMIT 0``) so the kv namespaces path
passes ``None`` at 0; the judge omits ``max_tokens`` at 0 instead of
passing 0 to a provider (which would return nothing); the autoscale
steps treat 0 as "no per-decision rate limit" instead of
``min(0, ...)`` / ``scale_down(0)`` (both no-ops); the slug suffix
site guards ``base[:0 - len(suffix)]`` (which would chop the tail).

Registry: 862 -> 887 caps (unlimited 218 -> 223, protective
257 -> 262).
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import time
import warnings
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.core.limits import cap_value, registered_caps
from nomorals.tools.core_surfaces import CAP_OWNER_MODULES, caps_data

# (module, attribute, env key, default, protective, area)
SLICE30_SPECS: tuple[tuple[str, str, str, int | float, bool, str], ...] = (
    # storage (7)
    ("nomorals.storage.artifacts", "_MAX_INDEX_BODY_BYTES",
     "NM_STORAGE_ARTIFACT_MAX_INDEX_BODY_BYTES", 4_000_000, True, "storage"),
    ("nomorals.storage.artifacts", "_MAX_INDEX_TEXT_CHARS",
     "NM_STORAGE_ARTIFACT_MAX_INDEX_TEXT_CHARS", 1_000_000, True, "storage"),
    ("nomorals.storage.kv", "_MAX_SCAN",
     "NM_STORAGE_KV_MAX_SCAN", 100_000, True, "storage"),
    ("nomorals.storage.parity", "_MAX_REPORTED",
     "NM_STORAGE_PARITY_MAX_REPORTED", 50, False, "storage"),
    ("nomorals.storage.router_telemetry", "_MAX_ERROR_LEN",
     "NM_STORAGE_ROUTER_TELEMETRY_MAX_ERROR_LEN", 500, False, "storage"),
    ("nomorals.storage.share", "SHARE_LOG_MAX",
     "NM_STORAGE_SHARE_LOG_MAX", 200, False, "storage"),
    ("nomorals.storage.db", "_INLINE_RESTART_MAX",
     "NM_STORAGE_DB_INLINE_RESTART_MAX", 3, True, "storage"),
    # immune (5)
    ("nomorals.immune.chat", "_MAX_LEARN_PER_SCAN",
     "NM_IMMUNE_CHAT_MAX_LEARN_PER_SCAN", 3, False, "immune"),
    ("nomorals.immune.feeds", "_MAX_DETAIL_CITATIONS",
     "NM_IMMUNE_FEED_MAX_DETAIL_CITATIONS", 10, False, "immune"),
    ("nomorals.immune.police", "CANCER_MAX_PROCESSES",
     "NM_IMMUNE_POLICE_CANCER_MAX_PROCESSES", 100, False, "immune"),
    ("nomorals.immune.wiring", "_MAX_RECEIPTS",
     "NM_IMMUNE_WIRING_MAX_RECEIPTS", 100, False, "immune"),
    ("nomorals.immune.wiring", "_MAX_ANNOUNCEMENTS",
     "NM_IMMUNE_WIRING_MAX_ANNOUNCEMENTS", 20, False, "immune"),
    # api (5)
    ("nomorals.api.server", "DEFAULT_MAX_BODY_BYTES",
     "NM_API_MAX_BODY_BYTES", 0, False, "api"),
    ("nomorals.api.server", "DEFAULT_MAX_JSON_DEPTH",
     "NM_API_MAX_JSON_DEPTH", 0, False, "api"),
    ("nomorals.api.server", "DEFAULT_MAX_JSON_STRING_LEN",
     "NM_API_MAX_JSON_STRING_LEN", 0, False, "api"),
    ("nomorals.api.server", "DEFAULT_MAX_JSON_TOTAL_STRING_BYTES",
     "NM_API_MAX_JSON_TOTAL_STRING_BYTES", 0, False, "api"),
    ("nomorals.api.server", "DEFAULT_MAX_JSON_ELEMENTS",
     "NM_API_MAX_JSON_ELEMENTS", 0, False, "api"),
    # llm (1)
    ("nomorals.llm.adjudicate", "_JUDGE_MAX_TOKENS",
     "NM_LLM_JUDGE_MAX_TOKENS", 600, False, "llm"),
    # workspace (5)
    ("nomorals.workspace.rooms", "_MAX_DECISIONS",
     "NM_WORKSPACE_ROOM_MAX_DECISIONS", 100, False, "workspace"),
    ("nomorals.workspace.rooms", "_MAX_SLUG",
     "NM_WORKSPACE_ROOM_MAX_SLUG", 60, False, "workspace"),
    ("nomorals.workspace.vcpu", "MAX_RESTARTS",
     "NM_WORKSPACE_MAX_RESTARTS", 3, True, "workspace"),
    ("nomorals.workspace.workspace", "_SCALE_UP_MAX_STEP",
     "NM_WORKSPACE_SCALE_UP_STEP", 2, False, "workspace"),
    ("nomorals.workspace.workspace", "_SCALE_DOWN_MAX_STEP",
     "NM_WORKSPACE_SCALE_DOWN_STEP", 1, False, "workspace"),
    # codews (2)
    ("nomorals.codews.man_corpus", "_MAX_DESCRIPTION_CHARS",
     "NM_CODEWS_MAN_DESCRIPTION_MAX_CHARS", 2000, False, "codews"),
    ("nomorals.codews.man_corpus", "_MAX_SYNOPSIS_CHARS",
     "NM_CODEWS_MAN_SYNOPSIS_MAX_CHARS", 1000, False, "codews"),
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

def test_registry_totals_after_slice30():
    """862 -> 887: +7 storage, +5 immune, +5 api, +1 llm,
    +5 workspace, +2 codews. Unlimited 218 -> 223 (api x5),
    protective 257 -> 262 (artifacts x2, kv, db restart, vcpu).

    Post-30 (slice 51 re-pin, same accounting as slice 49's
    slice-33 re-pin): 999 -> 1001 — NM_CHAT_JOB_MAX_ELAPSED_S
    (slice 36, chat-jobs, default 0) and
    NM_DOCUMENTS_READ_MAX_CHARS (slice 45, documents, default 0).
    Unlimited 257 -> 260: those two plus NM_SKILL_MAX_DESCRIPTION
    flipped finite -> 0 by slice 44 (align skill enforcement
    defaults). Protective 284 on the rebased tree. Areas: documents 10 -> 11,
    chat-jobs 0 -> 1.
    Re-pinned slice 89: live registry is 1015 / 265 / 284. Slice 89
    adds the 5 owner modules the slice-19 guard caught (chat_jobs,
    games arcade/cards, leagues, tournaments_seasons), surfacing 7
    previously hidden games caps (+7 games, +2 unlimited:
    OFFLINE_HOURS and BANK_SIZE default 0). Protective 284 on the rebased tree.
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


def test_slice30_specs_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    assert len(SLICE30_SPECS) == 25
    for module, _attr, key, default, protective, area in SLICE30_SPECS:
        assert key in specs, key
        assert specs[key].default == default, key
        assert specs[key].area == area, key
        assert specs[key].protective == protective, key
        assert specs[key].module == module, key


def test_slice30_keys_in_env_map():
    from nomorals.core.config import _ENV_MAP

    missing = [key for _m, _a, key, _d, _p, _ar in SLICE30_SPECS
               if key not in _ENV_MAP]
    assert missing == [], missing
    for _m, _a, key, _d, _p, _ar in SLICE30_SPECS:
        assert _ENV_MAP[key].startswith("direct:"), key


def test_owner_modules_cover_slice30():
    for module, _attr, _key, _d, _p, _ar in SLICE30_SPECS:
        assert module in CAP_OWNER_MODULES, module


def test_slice30_knobs_resolve(monkeypatch):
    """Every knob: default / env override / 0 = unlimited."""
    for _m, _a, key, default, _p, _ar in SLICE30_SPECS:
        monkeypatch.delenv(key, raising=False)
        assert cap_value(key, default) == default, key
        monkeypatch.setenv(key, str(default + 1))
        assert cap_value(key, default) == default + 1, key
        monkeypatch.setenv(key, "0")
        assert cap_value(key, default) == 0, key


# ── env -> module constant (fresh interpreter: import-time binding) ──

def _probe_constants_in_subprocess(env_overrides: dict[str, str]):
    env = dict(os.environ)
    env.update(env_overrides)
    script = (
        "import importlib, json\n"
        "specs = " + repr([(m, a) for m, a, _k, _d, _p, _ar
                           in SLICE30_SPECS]) + "\n"
        "out = {}\n"
        "for mod, attr in specs:\n"
        "    obj = importlib.import_module(mod)\n"
        "    for part in attr.split('.'):\n"
        "        obj = getattr(obj, part)\n"
        "    out[mod + '.' + attr] = obj\n"
        "print(json.dumps(out))\n"
    )
    proc = subprocess.run([sys.executable, "-c", script], env=env,
                          capture_output=True, text=True, timeout=900)
    assert proc.returncode == 0, proc.stderr[-2000:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_env_sets_module_constants():
    overrides = {key: str(default + 1)
                 for _m, _a, key, default, _p, _ar in SLICE30_SPECS}
    got = _probe_constants_in_subprocess(overrides)
    assert len(got) == len(SLICE30_SPECS)
    for module, attr, key, default, _p, _ar in SLICE30_SPECS:
        assert got[f"{module}.{attr}"] == default + 1, key


def test_env_zero_unlimits_module_constants():
    overrides = {key: "0"
                 for _m, _a, key, _d, _p, _ar in SLICE30_SPECS}
    got = _probe_constants_in_subprocess(overrides)
    for module, attr, key, _d, _p, _ar in SLICE30_SPECS:
        assert got[f"{module}.{attr}"] == 0, key


# ── behavioural 0-probes ─────────────────────────────────────────────

def test_kv_scan_cap_at_zero(monkeypatch):
    """KV scan page: 5 keys, cap 2 returns 2, cap 0 returns all 5;
    the document-store backend's namespaces listing caps the same
    way (3 namespaces, cap 2 sees 2, cap 0 sees all 3)."""
    from nomorals.storage.db import Database
    from nomorals.storage.kv import KVStore
    from nomorals.storage import kv as kv_mod

    db = Database(":memory:")
    db.migrate()
    main = KVStore(db, namespace="main")
    for i in range(5):
        main.set(f"key{i}", i)
    monkeypatch.setattr(kv_mod, "_MAX_SCAN", 2)
    assert len(main.keys(limit=100)) == 2
    cursor, rows = main.scan_cursor(count=100)
    assert len(rows) == 2 and cursor != ""
    monkeypatch.setattr(kv_mod, "_MAX_SCAN", 0)
    assert len(main.keys(limit=100)) == 5
    cursor, rows = main.scan_cursor(count=100)
    assert len(rows) == 5 and cursor == ""
    db.close()

    class _FakeDocStore:
        def __init__(self, ids):
            self.ids = ids

        def find(self, collection, limit=None):
            docs = [{"_id": i} for i in self.ids]
            return docs if limit is None else docs[:limit]

    backend = kv_mod._DocKvBackend(
        _FakeDocStore(["ns0:k", "ns1:k", "ns2:k"]), time.time)
    monkeypatch.setattr(kv_mod, "_MAX_SCAN", 2)
    assert len(backend.namespaces(time.time())) == 2
    monkeypatch.setattr(kv_mod, "_MAX_SCAN", 0)
    assert backend.namespaces(time.time()) == ["ns0", "ns1", "ns2"]


def test_parity_max_reported_at_zero():
    """Parity report: 3 divergent ids each side; max_reported=2
    lists 2, max_reported=0 lists all 3 (counts stay exact)."""
    from nomorals.storage.parity import check_document_parity

    class _FakeStore:
        def __init__(self, docs):
            self.docs = docs

        def find(self, collection, include_expired=False, limit=None):
            return self.docs if limit is None else self.docs[:limit]

    docs_a = [{"_id": f"a{i}", "v": i} for i in range(1, 7)]
    docs_b = ([{"_id": f"a{i}", "v": i + 100} for i in range(1, 4)]
              + [{"_id": f"a{i}", "v": i} for i in range(4, 7)])
    # only_in_a: none (same ids); differing: a1..a3. Add only-in-a
    # by dropping a5/a6 from b and adding a7 to a.
    docs_a = docs_a + [{"_id": "a7", "v": 7}]
    docs_b = [d for d in docs_b if d["_id"] not in ("a5", "a6")]
    report = check_document_parity(_FakeStore(docs_a), _FakeStore(docs_b),
                                   max_reported=2)
    assert len(report.differing) == 2
    assert len(report.only_in_a) == 2
    report = check_document_parity(_FakeStore(docs_a), _FakeStore(docs_b),
                                   max_reported=0)
    assert len(report.differing) == 3
    assert len(report.only_in_a) == 3


def test_router_telemetry_error_len_at_zero(monkeypatch):
    """Plan-error text: clipped to 500 by default, to the lowered
    cap when set, kept whole at 0."""
    from nomorals.storage.db import Database
    from nomorals.storage import router_telemetry

    db = Database(":memory:")
    db.migrate()
    error = "e" * 600
    router_telemetry.record_plan_error(db, error)
    assert len(router_telemetry.snapshot(db)["last_plan_error"]["error"]) == 500
    monkeypatch.setattr(router_telemetry, "_MAX_ERROR_LEN", 10)
    router_telemetry.record_plan_error(db, error)
    assert len(router_telemetry.snapshot(db)["last_plan_error"]["error"]) == 10
    monkeypatch.setattr(router_telemetry, "_MAX_ERROR_LEN", 0)
    router_telemetry.record_plan_error(db, error)
    assert len(router_telemetry.snapshot(db)["last_plan_error"]["error"]) == 600
    db.close()


def test_share_journal_cap_at_zero(monkeypatch, tmp_path):
    """Share journal: 5 receipts, cap 2 keeps 2 (in memory and on
    disk), cap 0 keeps all 5."""
    from nomorals.storage.share import ShareStore
    from nomorals.storage import share as share_mod

    store = ShareStore(home=str(tmp_path))
    for i in range(5):
        store._log(f"s{i}", "created")
    monkeypatch.setattr(share_mod, "SHARE_LOG_MAX", 2)
    store._log("s5", "created")
    assert len(store.journal) == 2
    store._save()
    saved = json.loads((tmp_path / "data" / "shares.json").read_text())
    assert len(saved["journal"]) == 2
    monkeypatch.setattr(share_mod, "SHARE_LOG_MAX", 0)
    for i in range(5):
        store._log(f"t{i}", "created")
    assert len(store.journal) == 7
    store._save()
    saved = json.loads((tmp_path / "data" / "shares.json").read_text())
    assert len(saved["journal"]) == 7


def test_db_inline_restart_guard_at_zero(monkeypatch):
    """Inline-restart guard: 3 restarts in the window blocks the
    next one at the default 3; at 0 the guard is gone."""
    from nomorals.storage.db import Database
    from nomorals.storage import db as db_mod

    db = Database(":memory:")
    now = time.monotonic()
    db._writer_inline_restarts.extend([now, now, now])
    assert db._inline_restart_allowed() is False
    monkeypatch.setattr(db_mod, "_INLINE_RESTART_MAX", 0)
    assert db._inline_restart_allowed() is True
    db.close()


def test_immune_learn_per_scan_at_zero(monkeypatch):
    """One pasted blob must not flood the antibody store: cap 1
    learns 1 of 2 labelled hits; cap 0 learns both."""
    from nomorals.immune import chat as chat_mod

    class _FakeStore:
        def __init__(self):
            self.learned: list = []

        def all(self):
            return []

        def add_learned(self, accepted):
            self.learned.append(accepted)

    class _FakeThymus:
        def propose(self, pattern, class_id, reason):
            return SimpleNamespace(id=f"ab-{pattern}")

        def accept(self, candidate):
            return candidate

    def _state():
        return SimpleNamespace(
            scan_patterns=[{"id": "p1", "pattern": "PAT1"},
                           {"id": "p2", "pattern": "PAT2"}],
            store=_FakeStore(), thymus=_FakeThymus(),
            label_fn=lambda bundle: {"verdict": "real_threat",
                                     "confidence": 0.9,
                                     "reasoning": "test"},
            event_sink=None, events=[])

    hits = [SimpleNamespace(pattern_id="p1", class_id="c1"),
            SimpleNamespace(pattern_id="p2", class_id="c1")]
    monkeypatch.setattr(chat_mod, "_MAX_LEARN_PER_SCAN", 1)
    state = _state()
    chat_mod._label_and_learn(state, "suspicious blob", hits)
    assert len(state.store.learned) == 1
    monkeypatch.setattr(chat_mod, "_MAX_LEARN_PER_SCAN", 0)
    state = _state()
    chat_mod._label_and_learn(state, "suspicious blob", hits)
    assert len(state.store.learned) == 2


def test_immune_feed_detail_citations_at_zero(monkeypatch):
    """Feed case: 5 rows, cap 2 cites 2 rows in detail (+ the
    summary citing every id); cap 0 cites all 5."""
    from nomorals.immune import feeds as feeds_mod

    group = [{"id": f"f{i}", "effective_ts": float(i), "error": "boom"}
             for i in range(5)]
    monkeypatch.setattr(feeds_mod, "_MAX_DETAIL_CITATIONS", 2)
    casefiles: list = []
    case = feeds_mod._open_feed_case(casefiles, "k", "tool", "sig", group)
    kinds = [e["kind"] for e in case.evidence]
    assert kinds.count("failure_ledger_row") == 2
    assert kinds.count("failure_ledger_summary") == 1
    assert case.evidence[0]["failure_ids"] == [f"f{i}" for i in range(5)]
    monkeypatch.setattr(feeds_mod, "_MAX_DETAIL_CITATIONS", 0)
    casefiles = []
    case = feeds_mod._open_feed_case(casefiles, "k", "tool", "sig", group)
    kinds = [e["kind"] for e in case.evidence]
    assert kinds.count("failure_ledger_row") == 5


def test_immune_cancer_threshold_at_zero(monkeypatch):
    """Cancer threshold: 500 spawned processes flags cancer at the
    default 100; at 0 the count alone never flags (the explicit
    ``unbounded`` flag still does)."""
    from nomorals.immune import police as police_mod

    assert police_mod._exceeds_cancer(
        {"processes_spawned": 500, "process_growth": 0}) is True
    monkeypatch.setattr(police_mod, "CANCER_MAX_PROCESSES", 0)
    assert police_mod._exceeds_cancer(
        {"processes_spawned": 500, "process_growth": 0}) is False
    assert police_mod._exceeds_cancer(
        {"processes_spawned": 1, "unbounded": True}) is True


def test_immune_wiring_receipts_announcements_at_zero(monkeypatch, tmp_path):
    """Receipts/announcements: 5 each, cap 2 keeps 2, cap 0 keeps
    all 5 (the old ``del x[:-0]`` deleted nothing by accident)."""
    from nomorals.immune import wiring as wiring_mod

    monitor = wiring_mod.ImmuneMonitor(path=tmp_path / "immune.json")
    monkeypatch.setattr(wiring_mod, "_MAX_ANNOUNCEMENTS", 2)
    monkeypatch.setattr(wiring_mod, "_MAX_RECEIPTS", 2)
    for i in range(5):
        monitor._announce(f"m{i}")
        monitor._remember_receipt(SimpleNamespace(id=f"r{i}"))
    assert len(monitor.announcements) == 2
    assert len(monitor._pending_announcements) == 2
    assert len(monitor.receipts) == 2
    monkeypatch.setattr(wiring_mod, "_MAX_ANNOUNCEMENTS", 0)
    monkeypatch.setattr(wiring_mod, "_MAX_RECEIPTS", 0)
    for i in range(5):
        monitor._announce(f"n{i}")
        monitor._remember_receipt(SimpleNamespace(id=f"s{i}"))
    assert len(monitor.announcements) == 7
    assert len(monitor.receipts) == 7


def test_api_json_limits_at_zero():
    """JSON limits: a 5-deep body with long strings and 3 keys
    passes every check at 0 and trips each check when set."""
    from nomorals.api.server import _json_limit_error

    deep = {"a": {"b": {"c": {"d": {"e": "x" * 100}}}}, "f": 1, "g": 2}
    assert _json_limit_error(deep, max_depth=0, max_string_len=0,
                             max_total_string_bytes=0,
                             max_elements=0) is None
    assert _json_limit_error(deep, max_depth=2, max_string_len=0,
                             max_total_string_bytes=0,
                             max_elements=0) is not None
    assert _json_limit_error(deep, max_depth=0, max_string_len=5,
                             max_total_string_bytes=0,
                             max_elements=0) is not None
    assert _json_limit_error(deep, max_depth=0, max_string_len=0,
                             max_total_string_bytes=10,
                             max_elements=0) is not None
    assert _json_limit_error(deep, max_depth=0, max_string_len=0,
                             max_total_string_bytes=0,
                             max_elements=2) is not None


def test_api_body_read_at_zero():
    """Body read: cap 0 reads the whole body; a positive cap
    refuses a body past it."""
    from nomorals.api.server import _make_handler

    Handler = _make_handler(SimpleNamespace(cors_origins=[]))
    body = b"x" * 100
    assert Handler._read_capped(
        SimpleNamespace(rfile=io.BytesIO(body)), 0) == body
    assert Handler._read_capped(
        SimpleNamespace(rfile=io.BytesIO(body)), 10) is None


def test_judge_params_at_zero(monkeypatch):
    """Judge budget: 600 by default, the lowered cap when set,
    and the SamplingParams default (1024) at 0 — never a provider
    call with max_tokens=0."""
    import importlib

    adj_mod = importlib.import_module("nomorals.llm.adjudicate")

    assert adj_mod._judge_params().max_tokens == 600
    monkeypatch.setattr(adj_mod, "_JUDGE_MAX_TOKENS", 10)
    assert adj_mod._judge_params().max_tokens == 10
    monkeypatch.setattr(adj_mod, "_JUDGE_MAX_TOKENS", 0)
    assert adj_mod._judge_params().max_tokens == 1024


def test_rooms_slug_at_zero(monkeypatch, tmp_path):
    """Room slugs: a 70-char title truncates to 60 by default
    (a colliding second room fits its -2 suffix inside 60);
    at 0 the full slug stands (suffix appended whole)."""
    from nomorals.workspace import rooms as rooms_mod

    title = "a very long room title that keeps going and going on"
    long_title = title + " and on and on and on and on"
    assert len(long_title) > 70
    # 80 chars -> capped at 60, but the 60th char is a separator so the
    # truncation strips it and the slug lands on 59.
    assert len(rooms_mod.slugify(long_title)) == 59
    manager = rooms_mod.RoomManager(root=tmp_path, db=None)
    first = manager.create(long_title)
    second = manager.create(long_title)
    assert len(first.slug) == 59
    assert len(second.slug) == 60 and second.slug.endswith("-2")
    monkeypatch.setattr(rooms_mod, "_MAX_SLUG", 0)
    assert rooms_mod.slugify(long_title) == long_title.replace(" ", "-")
    manager0 = rooms_mod.RoomManager(root=tmp_path / "u", db=None)
    first0 = manager0.create(long_title)
    second0 = manager0.create(long_title)
    assert first0.slug == long_title.replace(" ", "-")
    assert second0.slug == first0.slug + "-2"


def test_workspace_resolvers_at_zero(monkeypatch):
    """Room decisions / vcpu restarts / autoscale steps are
    call-time resolvers: env 0 reads back as 0, a set value reads
    back as itself, unset reads back as the default."""
    from nomorals.workspace import rooms as rooms_mod
    from nomorals.workspace import vcpu as vcpu_mod
    from nomorals.workspace import workspace as ws_mod

    monkeypatch.delenv("NM_WORKSPACE_ROOM_MAX_DECISIONS", raising=False)
    assert rooms_mod.max_decisions() == 100
    monkeypatch.setenv("NM_WORKSPACE_ROOM_MAX_DECISIONS", "0")
    assert rooms_mod.max_decisions() == 0
    monkeypatch.setenv("NM_WORKSPACE_ROOM_MAX_DECISIONS", "7")
    assert rooms_mod.max_decisions() == 7
    monkeypatch.delenv("NM_WORKSPACE_MAX_RESTARTS", raising=False)
    assert vcpu_mod.max_restarts() == 3
    monkeypatch.setenv("NM_WORKSPACE_MAX_RESTARTS", "0")
    assert vcpu_mod.max_restarts() == 0
    monkeypatch.delenv("NM_WORKSPACE_SCALE_UP_STEP", raising=False)
    monkeypatch.delenv("NM_WORKSPACE_SCALE_DOWN_STEP", raising=False)
    assert ws_mod.scale_up_step() == 2
    assert ws_mod.scale_down_step() == 1
    monkeypatch.setenv("NM_WORKSPACE_SCALE_UP_STEP", "0")
    monkeypatch.setenv("NM_WORKSPACE_SCALE_DOWN_STEP", "0")
    assert ws_mod.scale_up_step() == 0
    assert ws_mod.scale_down_step() == 0
    monkeypatch.setenv("NM_WORKSPACE_SCALE_UP_STEP", "5")
    monkeypatch.setenv("NM_WORKSPACE_SCALE_DOWN_STEP", "3")
    assert ws_mod.scale_up_step() == 5
    assert ws_mod.scale_down_step() == 3


def test_man_corpus_description_synopsis_at_zero(monkeypatch):
    """Man-page DESCRIPTION (2500 chars) truncates to 2000 and
    SYNOPSIS (1500) to 1000 by default; at 0 both stay whole."""
    from nomorals.codews import man_corpus as mc_mod

    roff = (
        ".TH FROB 1\n.SH NAME\nfrob \\- frobnicate a widget\n"
        ".SH SYNOPSIS\n" + "z" * 1500 + "\n"
        ".SH DESCRIPTION\n" + "q" * 2500 + "\n"
    )
    page = mc_mod.parse_man_page_text(roff, name="frob", section=1)
    assert len(page.description) == 2000
    assert page.text.count("z") == 1000
    assert page.text.count("q") == 2000
    monkeypatch.setattr(mc_mod, "_MAX_DESCRIPTION_CHARS", 0)
    monkeypatch.setattr(mc_mod, "_MAX_SYNOPSIS_CHARS", 0)
    page = mc_mod.parse_man_page_text(roff, name="frob", section=1)
    assert len(page.description) == 2500
    assert page.text.count("z") == 1500
    assert page.text.count("q") == 2500


def test_artifacts_index_caps_at_zero():
    """Artifact indexing: a 100-byte body with 3000 chars of text
    is skipped past a 10-byte body cap, indexed whole at 0 — and
    the text cap clips at 500, whole at 0."""
    from nomorals.storage.artifacts import Artifact, ArtifactStore
    from nomorals.storage.db import Database

    db = Database(":memory:")
    art = Artifact(id="a1", type="note", content_hash="h", size=100,
                   mime="text/plain", metadata={})
    text = "w" * 3000
    small = ArtifactStore(db, None, max_index_body_bytes=10,
                          max_index_text_chars=0)
    assert small._extract_content_text(art, data=text.encode()) is None
    assert small._last_extract_truncated is True
    whole = ArtifactStore(db, None, max_index_body_bytes=0,
                          max_index_text_chars=0)
    assert whole._extract_content_text(art, data=text.encode()) == text
    clipped = ArtifactStore(db, None, max_index_body_bytes=0,
                            max_index_text_chars=500)
    assert clipped._extract_content_text(art, data=text.encode()) == text[:500]
    db.close()


def test_recall_limit_zero_is_unlimited():
    """memory.recall_limit = 0 ranks everything: the empty-query
    path returns all 3 memories (the old ``[:0]`` / ``LIMIT 0``
    returned none), and a scored recall still finds its match."""
    from nomorals.memory.manager import DEFAULT_WEIGHTS, MemoryManager
    from nomorals.storage.db import Database

    db = Database(":memory:")
    db.migrate()
    memory_settings = SimpleNamespace(
        recall_limit=0, context_budget_tokens=6000,
        decay_half_life_hours=72.0, forget_threshold=0.02,
        consolidate_on_pressure=5000, weights=dict(DEFAULT_WEIGHTS))
    ctx = SimpleNamespace(db=db, settings=SimpleNamespace(memory=memory_settings),
                          router=None)
    mgr = MemoryManager(ctx, vector_backend="legacy")
    assert mgr.limit == 0
    for text in ("the sky is blue", "the sea is deep", "grass is green"):
        mgr.remember(text, source="tool:test", origin="chat:t")
    assert len(mgr.recall("").records) == 3
    assert len(mgr.recall("sky").records) >= 1
    assert mgr.recall("sky").records[0].content == "the sky is blue"
    db.close()


# ── contradiction resolutions ────────────────────────────────────────

def test_mastodon_token_not_in_env_map():
    """Slice 30: NM_MASTODON_TOKEN is no longer a known config var
    (the only code mention was a docstring example of the generic
    ``env:NAME`` Account credential reference)."""
    from nomorals.core.config import env_var_path

    assert env_var_path("NM_MASTODON_TOKEN") is None


def test_captions_docstring_has_no_invalid_escape():
    """Slice 30: media_edit/captions.py:243 no longer raises the
    ``'\\k'`` SyntaxWarning (the docstring escape is doubled)."""
    path = Path(__file__).resolve().parent.parent / "nomorals" / "media_edit" / "captions.py"
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        compile(path.read_text(encoding="utf-8"), str(path), "exec")
    assert [str(w.message) for w in caught
            if issubclass(w.category, SyntaxWarning)] == []
