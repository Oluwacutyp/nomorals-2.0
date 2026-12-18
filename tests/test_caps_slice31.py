"""Caps sweep, slice 31: cap sweep round 9 — second-tier areas
(anime / archives / hub / partner / stream / vision / characters /
memory / missions / museum / wiki / goals / cognition / computer /
execbox / tui) + inline literals.

Converts 33 hardcoded constants into the registered cap registry —
anime 2 (source-registry journal, list cap [registration-only]),
archives 2 (listing cap, nest depth), hub 1 (rate limit — reversing
the earlier "deliberately not registered" note: 0 disables the
limiter, which *is* the unlimited end of the knob, and the site was
already 0-guarded), partner 3 (profile participants + topics,
title-overlay cap), stream 2 (page limit + drain depth, both
registration-only), vision 1 (max image dimension), characters 2
(pending-entry cap, journal-context inline ``[:200]`` x2), memory 3
(per-turn extraction, persona-guide lines, tier chunk chars),
missions 3 (results digest/step caps, stage-failure guard),
museum 3 (unpacked-exhibit cap, zip file/byte bomb caps),
wiki 1 (revision history), goals 2 (context snapshot, bundle scan),
cognition 2 (error-signature length, calibration replay),
computer 1 (frames per session), execbox 1 (run-output chars),
storage 1 (router-telemetry goal inline ``[:200]``), workspace 1
(room-title inline ``[:200]``), tui 2 (history + scrollback,
both registration-only).

Two shared 0-traps fixed along the way: ``ArtifactStore.search``
used ``max(1, limit)`` (0 meant "one row", now SQLite ``LIMIT -1``
= unlimited) and ``GoalTracker.today_focus`` used
``ranked[:max(1, limit)]`` (0 meant "top 1", now 0/None means all);
``ConversationLog.participant_counts`` passed 0 straight to SQL
``LIMIT 0`` / ``ranked[:0]`` (now 0 means unlimited on both paths).

Every enforcement point was verified at 0: first-N sites go through
``core.limits.take`` / ``tail`` / ``trim_inplace`` (0 = all);
clip/gate sites gain a ``cap and ...`` guard; the tier chunker
returns the whole text as one chunk at 0 (a zero range step would
have raised); the calibration replay passes ``LIMIT -1`` at 0.

Registry: 887 -> 920 caps (unlimited 223, protective 262 -> 268).
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import subprocess
import sys
import time
import zipfile
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.core.limits import cap_value, registered_caps
from nomorals.tools.core_surfaces import CAP_OWNER_MODULES, caps_data

# (module, attribute, env key, default, protective, area)
SLICE31_SPECS: tuple[tuple[str, str, str, int | float, bool, str], ...] = (
    # anime (2)
    ("nomorals.anime.registered_sources", "_JOURNAL_CAP",
     "NM_ANIME_JOURNAL_CAP", 200, False, "anime"),
    ("nomorals.anime.service", "_LIST_CAP",
     "NM_ANIME_LIST_CAP", 10, False, "anime"),
    # archives (2)
    ("nomorals.archives", "_MAX_LIST",
     "NM_ARCHIVE_MAX_LIST", 500, False, "archives"),
    ("nomorals.archives", "_MAX_NEST_DEPTH",
     "NM_ARCHIVE_MAX_NEST_DEPTH", 3, True, "archives"),
    # hub (1)
    ("nomorals.hub.server", "DEFAULT_RATE_LIMIT",
     "NM_HUB_RATE_LIMIT", 600, True, "hub"),
    # partner (3)
    ("nomorals.partner.chat_profile", "_MAX_PARTICIPANTS",
     "NM_PARTNER_MAX_PARTICIPANTS", 12, False, "partner"),
    ("nomorals.partner.chat_profile", "_MAX_TOPICS",
     "NM_PARTNER_MAX_TOPICS", 8, False, "partner"),
    ("nomorals.partner.chat_targets", "_TITLE_OVERLAY_CAP",
     "NM_PARTNER_TITLE_OVERLAY_CAP", 2048, False, "partner"),
    # stream (2)
    ("nomorals.stream._poll", "PAGE_LIMIT",
     "NM_STREAM_PAGE_LIMIT", 1000, False, "stream"),
    ("nomorals.stream._poll", "_MAX_DRAIN_DEPTH",
     "NM_STREAM_MAX_DRAIN_DEPTH", 50, False, "stream"),
    # vision (1)
    ("nomorals.vision.seer", "DEFAULT_MAX_DIMENSION",
     "NM_VISION_MAX_DIMENSION", 1568, True, "vision"),
    # characters (2)
    ("nomorals.characters.learn", "PENDING_CAP",
     "NM_CHARACTERS_PENDING_CAP", 200, False, "characters"),
    ("nomorals.characters.learn", "_CONTEXT_MAX_CHARS",
     "NM_CHARACTERS_JOURNAL_CONTEXT_MAX_CHARS", 200, False, "characters"),
    # memory (3)
    ("nomorals.memory.extract", "_MAX_PER_TURN",
     "NM_MEMORY_MAX_PER_TURN", 4, False, "memory"),
    ("nomorals.memory.persona", "GUIDE_MAX_LINES",
     "NM_MEMORY_GUIDE_MAX_LINES", 10, False, "memory"),
    ("nomorals.memory.tiers", "_CHUNK_MAX_CHARS",
     "NM_MEMORY_CHUNK_MAX_CHARS", 1000, False, "memory"),
    # missions (3)
    ("nomorals.missions.progress", "RESULT_DIGEST_CAP",
     "NM_MISSIONS_RESULT_DIGEST_CAP", 600, False, "missions"),
    ("nomorals.missions.progress", "RESULT_STEP_CAP",
     "NM_MISSIONS_RESULT_STEP_CAP", 2000, False, "missions"),
    ("nomorals.missions.render_driver", "MAX_STAGE_FAILURES",
     "NM_MISSIONS_MAX_STAGE_FAILURES", 3, True, "missions"),
    # museum (3)
    ("nomorals.museum", "_UNPACKED_CAP",
     "NM_MUSEUM_UNPACKED_CAP", 200, False, "museum"),
    ("nomorals.museum", "_ZIP_MAX_FILES",
     "NM_MUSEUM_ZIP_MAX_FILES", 10_000, True, "museum"),
    ("nomorals.museum", "_ZIP_MAX_BYTES",
     "NM_MUSEUM_ZIP_MAX_BYTES", 2 * 1024 * 1024 * 1024, True, "museum"),
    # wiki (1)
    ("nomorals.wiki.store", "_MAX_REVISIONS",
     "NM_WIKI_MAX_REVISIONS", 50, False, "wiki"),
    # goals (2)
    ("nomorals.goals.surface", "SNAPSHOT_LIMIT",
     "NM_GOALS_SNAPSHOT_LIMIT", 8, False, "goals"),
    ("nomorals.goals.providers", "GS_BUNDLE_SCAN_LIMIT",
     "NM_GOALS_BUNDLE_SCAN_LIMIT", 100, False, "goals"),
    # cognition (2)
    ("nomorals.cognition.trajectories", "_MAX_SIGNATURE_LEN",
     "NM_COGNITION_MAX_SIGNATURE_LEN", 220, False, "cognition"),
    ("nomorals.cognition.calibration_loop", "REPLAY_LIMIT",
     "NM_COGNITION_REPLAY_LIMIT", 5000, False, "cognition"),
    # computer (1)
    ("nomorals.computer.sessions", "MAX_FRAMES_PER_SESSION",
     "NM_COMPUTER_MAX_FRAMES_PER_SESSION", 60, False, "computer"),
    # execbox (1)
    ("nomorals.execbox", "MAX_OUTPUT",
     "NM_EXECBOX_MAX_OUTPUT", 50_000, False, "execbox"),
    # storage (1)
    ("nomorals.storage.router_telemetry", "_MAX_GOAL_CHARS",
     "NM_STORAGE_ROUTER_TELEMETRY_MAX_GOAL_CHARS", 200, False, "storage"),
    # workspace (1)
    ("nomorals.workspace.rooms", "_MAX_TITLE_CHARS",
     "NM_WORKSPACE_ROOM_MAX_TITLE_CHARS", 200, False, "workspace"),
    # tui (2)
    ("nomorals.tui.model", "_DEFAULT_MAX_HISTORY",
     "NM_TUI_MAX_HISTORY", 200, False, "tui"),
    ("nomorals.tui.model", "_DEFAULT_MAX_LINES",
     "NM_TUI_MAX_LINES", 2000, False, "tui"),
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

def test_registry_totals_after_slice31():
    """887 -> 920: +2 anime, +2 archives, +1 hub, +3 partner,
    +2 stream, +1 vision, +2 characters, +3 memory, +3 missions,
    +3 museum, +1 wiki, +2 goals, +2 cognition, +1 computer,
    +1 execbox, +1 storage, +1 workspace, +2 tui. Unlimited stays
    223 (no new default-0 key); protective 262 -> 268 (nest depth,
    hub rate, vision dimension, zip files, zip bytes, stage
    failures).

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


def test_slice31_specs_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    assert len(SLICE31_SPECS) == 33
    for module, _attr, key, default, protective, area in SLICE31_SPECS:
        assert key in specs, key
        assert specs[key].default == default, key
        assert specs[key].area == area, key
        assert specs[key].protective == protective, key
        assert specs[key].module == module, key


def test_slice31_keys_in_env_map():
    from nomorals.core.config import _ENV_MAP

    missing = [key for _m, _a, key, _d, _p, _ar in SLICE31_SPECS
               if key not in _ENV_MAP]
    assert missing == [], missing
    for _m, _a, key, _d, _p, _ar in SLICE31_SPECS:
        assert _ENV_MAP[key].startswith("direct:"), key


def test_owner_modules_cover_slice31():
    for module, _attr, _key, _d, _p, _ar in SLICE31_SPECS:
        assert module in CAP_OWNER_MODULES, module


def test_slice31_knobs_resolve(monkeypatch):
    """Every knob: default / env override / 0 = unlimited."""
    for _m, _a, key, default, _p, _ar in SLICE31_SPECS:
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
                           in SLICE31_SPECS]) + "\n"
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
                 for _m, _a, key, default, _p, _ar in SLICE31_SPECS}
    got = _probe_constants_in_subprocess(overrides)
    assert len(got) == len(SLICE31_SPECS)
    for module, attr, key, default, _p, _ar in SLICE31_SPECS:
        assert got[f"{module}.{attr}"] == default + 1, key


def test_env_zero_unlimits_module_constants():
    overrides = {key: "0"
                 for _m, _a, key, _d, _p, _ar in SLICE31_SPECS}
    got = _probe_constants_in_subprocess(overrides)
    for module, attr, key, _d, _p, _ar in SLICE31_SPECS:
        assert got[f"{module}.{attr}"] == 0, key


# ── behavioural 0-probes ─────────────────────────────────────────────

def test_anime_journal_cap_at_zero(monkeypatch, tmp_path):
    """Anime source journal: 5 events, cap 2 keeps 2, cap 0 keeps
    all 5 (the old ``del entries[:-0]`` kept everything only by
    accident — ``-0 == 0``)."""
    from nomorals.anime import registered_sources as rs_mod

    reg = rs_mod.SourceRegistry(tmp_path / "registry.json")
    monkeypatch.setattr(rs_mod, "_JOURNAL_CAP", 2)
    for i in range(5):
        reg._journal("added", f"src{i}")
    assert len(reg.data["journal"]) == 2
    monkeypatch.setattr(rs_mod, "_JOURNAL_CAP", 0)
    for i in range(5):
        reg._journal("added", f"more{i}")
    assert len(reg.data["journal"]) == 7


def test_anime_list_cap_resolver(monkeypatch):
    """Anime list cap: default 10, env 7 reads 7, env 0 is
    unlimited (None) — and the resolver never slices the records
    the source did return."""
    from nomorals.anime.service import resolve_list_cap

    monkeypatch.delenv("NM_ANIME_LIST_CAP", raising=False)
    assert resolve_list_cap() == 10
    monkeypatch.setenv("NM_ANIME_LIST_CAP", "7")
    assert resolve_list_cap() == 7
    monkeypatch.setenv("NM_ANIME_LIST_CAP", "0")
    assert resolve_list_cap() is None
    assert resolve_list_cap(0) is None
    assert resolve_list_cap(3) == 3


def test_archive_list_cap_at_zero(monkeypatch, tmp_path):
    """Archive listing: a 5-member zip lists 2 at cap 2 and all 5
    at 0 (the old ``infos[:0]`` listed nothing)."""
    import zipfile

    from nomorals.archives import Archivist
    from nomorals import archives as arch_mod

    zpath = tmp_path / "five.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        for i in range(5):
            zf.writestr(f"file{i}.txt", "x")
    ctx = SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=str(tmp_path)))
    arch = Archivist(ctx)
    monkeypatch.setattr(arch_mod, "_MAX_LIST", 2)
    assert len(arch.list(str(zpath))["entries"]) == 2
    monkeypatch.setattr(arch_mod, "_MAX_LIST", 0)
    assert len(arch.list(str(zpath))["entries"]) == 5


def test_archive_nest_depth_at_zero(monkeypatch, tmp_path):
    """Archive nesting: two levels (outer > middle > inner) — at
    depth 1 the middle opens but the inner is left unopened, and
    at 0 both open (the old ``depth >= 0`` guard refused every
    nested archive at 0)."""
    from nomorals import archives as arch_mod

    inner = tmp_path / "inner.zip"
    with zipfile.ZipFile(inner, "w") as zf:
        zf.writestr("deep.txt", "deep")
    middle = tmp_path / "middle.zip"
    with zipfile.ZipFile(middle, "w") as zf:
        zf.write(inner, "inner.zip")
    outer = tmp_path / "outer.zip"
    with zipfile.ZipFile(outer, "w") as zf:
        zf.write(middle, "middle.zip")
    ctx = SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=str(tmp_path)))
    arch = arch_mod.Archivist(ctx)
    monkeypatch.setattr(arch_mod, "_MAX_NEST_DEPTH", 1)
    result = arch.extract(str(outer), dest="out1")
    opened = sorted((n["member"], n["opened"])
                    for n in result.get("nested") or [])
    assert opened == [("middle.zip", True),
                      ("middle.zip.extracted/inner.zip", False)]
    monkeypatch.setattr(arch_mod, "_MAX_NEST_DEPTH", 0)
    result = arch.extract(str(outer), dest="out0")
    opened = sorted((n["member"], n["opened"])
                    for n in result.get("nested") or [])
    assert opened == [("middle.zip", True),
                      ("middle.zip.extracted/inner.zip", True)]


def test_partner_topics_at_zero(monkeypatch):
    """Partner topics: 8 scored topics, cap 2 keeps 2, cap 0 keeps
    all 8 (the old ``scored[:0]`` kept none)."""
    from nomorals.partner import chat_profile as cp_mod

    texts = [
        "alpha alpha alpha bravo",
        "alpha alpha charlie charlie",
        "delta delta echo echo",
        "foxtrot foxtrot golf golf",
        "hotel hotel india india",
    ]
    monkeypatch.setattr(cp_mod, "_MAX_TOPICS", 2)
    assert len(cp_mod._mine_topics(texts)) == 2
    monkeypatch.setattr(cp_mod, "_MAX_TOPICS", 0)
    assert len(cp_mod._mine_topics(texts)) == 8


def test_partner_participants_at_zero():
    """Participant counts: 3 senders, limit 2 reads 2, limit 0
    reads all 3 — on both the SQL path and the in-memory path
    (both used to return nothing at 0)."""
    from nomorals.storage.conversations import ConversationLog

    class _FakeTable:
        def __init__(self, rows):
            self.rows = rows

        def find(self, query):
            return [r for r in self.rows
                    if r["conversation_id"] == query["conversation_id"]
                    and r["role"] == query["role"]]

    class _FakeDb:
        def __init__(self, rows, sql_rows):
            self._table = _FakeTable(rows)
            self._sql_rows = sql_rows

        def query(self, _sql, params):
            # Emulate SQL LIMIT: (conversation_id, limit) when
            # bounded, (conversation_id,) when unlimited.
            if len(params) == 2:
                return list(self._sql_rows[:params[1]])
            return list(self._sql_rows)

    rows = [{"conversation_id": "c", "role": "user", "name": n}
            for n in ("amy", "amy", "bob", "cy")]
    sql_rows = [{"name": "amy", "n": 2},
                {"name": "bob", "n": 1}, {"name": "cy", "n": 1}]

    # In-memory path (a messages table exists).
    import nomorals.storage.conversations as conv_mod

    real_attached = conv_mod.attached_rows
    monkeypatch_table = lambda db, name: db._table  # noqa: E731
    conv_mod.attached_rows = monkeypatch_table
    try:
        log = ConversationLog(_FakeDb(rows, sql_rows))
        assert len(log.participant_counts("c", limit=2)) == 2
        assert len(log.participant_counts("c", limit=0)) == 3
    finally:
        conv_mod.attached_rows = real_attached

    # SQL path (no messages table).
    conv_mod.attached_rows = lambda db, name: None  # noqa: E731
    try:
        log = ConversationLog(_FakeDb(rows, sql_rows))
        assert len(log.participant_counts("c", limit=2)) == 2
        assert len(log.participant_counts("c", limit=0)) == 3
    finally:
        conv_mod.attached_rows = real_attached


def test_partner_title_overlay_cap_at_zero(monkeypatch):
    """Title overlay: 3 noted titles, cap 2 keeps 2, cap 0 keeps
    all 3 (the old ``len(overlay) > 0`` evicted on every note)."""
    from nomorals.partner import chat_targets as ct_mod

    class _FakeDb:
        def execute(self, _sql, _params=None):
            return None

        def query_one(self, _sql, _params=None):
            return None

    db = _FakeDb()
    monkeypatch.setattr(ct_mod, "_TITLE_OVERLAY_CAP", 2)
    for i in range(3):
        ct_mod.note_chat_title(
            db, SimpleNamespace(key=f"chat{i}", title=f"Title {i}"))
    assert len(ct_mod._title_overlay(db)) == 2
    db2 = _FakeDb()
    monkeypatch.setattr(ct_mod, "_TITLE_OVERLAY_CAP", 0)
    for i in range(3):
        ct_mod.note_chat_title(
            db2, SimpleNamespace(key=f"chat{i}", title=f"Title {i}"))
    assert len(ct_mod._title_overlay(db2)) == 3


def test_stream_resolvers_at_zero(monkeypatch):
    """Stream page limit / drain depth are call-time resolvers:
    env 0 reads back as 0 (unlimited), a set value as itself,
    unset as the default."""
    from nomorals.stream import _poll as poll_mod

    monkeypatch.delenv("NM_STREAM_PAGE_LIMIT", raising=False)
    monkeypatch.delenv("NM_STREAM_MAX_DRAIN_DEPTH", raising=False)
    assert poll_mod.page_limit() == 1000
    assert poll_mod.max_drain_depth() == 50
    monkeypatch.setenv("NM_STREAM_PAGE_LIMIT", "0")
    monkeypatch.setenv("NM_STREAM_MAX_DRAIN_DEPTH", "0")
    assert poll_mod.page_limit() == 0
    assert poll_mod.max_drain_depth() is None
    monkeypatch.setenv("NM_STREAM_PAGE_LIMIT", "7")
    monkeypatch.setenv("NM_STREAM_MAX_DRAIN_DEPTH", "3")
    assert poll_mod.page_limit() == 7
    assert poll_mod.max_drain_depth() == 3


def test_vision_max_dimension_at_zero(monkeypatch):
    """Vision downscale: a 200x100 image is untouched at cap 0 and
    downscaled to a 50px longest side at cap 50."""
    pytest.importorskip("PIL")
    from PIL import Image

    from nomorals.vision.seer import _prepare_bytes

    buf = io.BytesIO()
    Image.new("RGB", (200, 100), "red").save(buf, format="PNG")
    data = buf.getvalue()
    out = Image.open(io.BytesIO(_prepare_bytes(data, 0)))
    assert out.size == (200, 100)
    out = Image.open(io.BytesIO(_prepare_bytes(data, 50)))
    assert max(out.size) == 50


def test_characters_pending_cap_at_zero(monkeypatch):
    """Character pending ids: 5 journaled lines, cap 2 keeps the
    newest 2, cap 0 keeps all 5 (the old ``[-0:]`` kept none)."""
    from nomorals.characters import learn as learn_mod

    class _FakeStore:
        def __init__(self):
            self.n = 0

        def doc(self, _char_id):
            return {}

        def journal(self, _char_id, _entry):
            self.n += 1
            return f"e{self.n}"

    char = SimpleNamespace(id="char1", expression={}, voice_fingerprint={})
    handle = learn_mod.LearnHandle(char, store=_FakeStore())
    monkeypatch.setattr(learn_mod, "PENDING_CAP", 2)
    for i in range(5):
        handle.journal_line(f"line {i}", candidates=["a", "b"], chosen=0)
    assert handle._pending == ["e4", "e5"]
    handle2 = learn_mod.LearnHandle(char, store=_FakeStore())
    monkeypatch.setattr(learn_mod, "PENDING_CAP", 0)
    for i in range(5):
        handle2.journal_line(f"line {i}", candidates=["a", "b"], chosen=0)
    assert handle2._pending == ["e1", "e2", "e3", "e4", "e5"]


def test_characters_context_clip_at_zero(monkeypatch):
    """Journal context: 250 chars clip to 200 by default and stay
    whole at 0 (the old inline ``[:0]`` kept nothing)."""
    from nomorals.characters import learn as learn_mod

    assert len(learn_mod._clip_context("c" * 250)) == 200
    monkeypatch.setattr(learn_mod, "_CONTEXT_MAX_CHARS", 0)
    assert len(learn_mod._clip_context("c" * 250)) == 250


def test_memory_per_turn_at_zero(monkeypatch):
    """Memory extraction: 6 preference sentences yield 4 by
    default and all 6 at 0 (the old ``len(found) >= 0`` broke out
    before learning anything)."""
    from nomorals.memory import extract as ex_mod

    text = " ".join(
        f"I prefer tea number {i} over coffee." for i in range(6))
    assert len(ex_mod._heuristic_pass_python(text)) == 4
    monkeypatch.setattr(ex_mod, "_MAX_PER_TURN", 0)
    assert len(ex_mod._heuristic_pass_python(text)) == 6


def test_memory_guide_max_lines_at_zero(monkeypatch):
    """Persona guide: 12 lines keep 10 by default and all 12 at 0
    (the old ``list(lines)[:0]`` kept none)."""
    from nomorals.memory.persona import PersonaGuide
    from nomorals.memory import persona as persona_mod

    lines = [f"line {i}" for i in range(12)]
    assert len(PersonaGuide(lines).lines) == 10
    monkeypatch.setattr(persona_mod, "GUIDE_MAX_LINES", 0)
    assert len(PersonaGuide(lines).lines) == 12


def test_memory_chunk_at_zero(monkeypatch):
    """Tier chunking: a long text chunks at the default 1000 and
    stays one whole chunk at 0 (the old code raised on a zero
    range step and packed one chunk per sentence)."""
    from nomorals.memory import tiers as tiers_mod

    text = ("word " * 600).strip() + "."
    assert len(tiers_mod.chunk_text(text)) > 1
    monkeypatch.setattr(tiers_mod, "_CHUNK_MAX_CHARS", 0)
    assert tiers_mod.chunk_text(text) == [text]
    assert tiers_mod.chunk_text(text, 0) == [text]


def test_missions_digest_step_caps_at_zero():
    """Mission digests: a 2500-char step output truncates to 2000
    per step and 600 in the digest by default; both stay whole
    at 0 (the old ``text[:0]`` returned an empty string)."""
    from nomorals.missions.progress import (
        final_result_digest, render_results_text)

    mission = SimpleNamespace(
        name="m", status="done",
        state={"outputs": {"step1": {"text": "x" * 2500}}})
    capped = render_results_text(mission, per_step_cap=2000)
    assert "x" * 2000 in capped
    assert "…truncated — 2500 chars total" in capped
    whole = render_results_text(mission, per_step_cap=0)
    assert "x" * 2500 in whole
    assert "…truncated" not in whole
    assert len(final_result_digest(mission, cap=600)) < 2500
    assert final_result_digest(mission, cap=0) == "x" * 2500


def test_museum_unpacked_cap_at_zero(monkeypatch, tmp_path):
    """Museum census: 5 unpacked files exhibit 2 at cap 2 and all
    5 at 0 (the old ``files[:0]`` exhibited none)."""
    from nomorals import museum as museum_mod

    unpacked = tmp_path / "unpacked"
    unpacked.mkdir()
    for i in range(5):
        (unpacked / f"file{i}.txt").write_text("x")
    monkeypatch.setattr(museum_mod, "_UNPACKED_CAP", 2)
    cards = museum_mod.museum_store_exhibitor(tmp_path, None)
    exhibited = [c for c in cards if c.get("shelf") == "museum-unpacked"]
    assert len(exhibited) == 2
    monkeypatch.setattr(museum_mod, "_UNPACKED_CAP", 0)
    cards = museum_mod.museum_store_exhibitor(tmp_path, None)
    exhibited = [c for c in cards if c.get("shelf") == "museum-unpacked"]
    assert len(exhibited) == 5


def test_wiki_revisions_at_zero(monkeypatch, tmp_path):
    """Wiki revisions: 5 updates keep 2 revisions at cap 2 and
    all 5 at 0 (the old ``[-0:]`` kept everything only by accident
    — ``-0 == 0`` — so this pins the explicit ``tail()`` contract
    instead of the accident)."""
    from nomorals.wiki.store import WikiStore
    from nomorals.wiki import store as store_mod

    store = WikiStore(tmp_path / "wiki.json")
    page = store.create("Test Page", "v0")
    monkeypatch.setattr(store_mod, "_MAX_REVISIONS", 2)
    for i in range(1, 6):
        store.update(page.slug, f"v{i}", note=f"edit {i}")
    assert len(store.get(page.slug).revisions) == 2
    monkeypatch.setattr(store_mod, "_MAX_REVISIONS", 0)
    for i in range(6, 9):
        store.update(page.slug, f"v{i}", note=f"edit {i}")
    assert len(store.get(page.slug).revisions) == 5


def test_goals_today_focus_at_zero():
    """Goal focus: 10 active goals, limit 2 returns 2, limit 0
    returns all 10 (the old ``ranked[:max(1, 0)]`` returned 1)."""
    from nomorals.goals import GoalTracker
    from nomorals.storage.db import Database

    db = Database(":memory:")
    tracker = GoalTracker(db)
    for i in range(10):
        asyncio.run(tracker.create("u1", f"goal {i}"))
    assert len(asyncio.run(tracker.today_focus("u1", limit=2))) == 2
    assert len(asyncio.run(tracker.today_focus("u1", limit=0))) == 10
    assert len(asyncio.run(tracker.today_focus("u1", limit=None))) == 10
    db.close()


def test_cognition_signature_len_at_zero(monkeypatch):
    """Error signatures: a 300-char message truncates to 220 by
    default (219 + "…") and stays whole at 0."""
    from nomorals.cognition import trajectories as traj_mod

    msg = "ValueError: " + "y" * 300
    assert traj_mod.normalize_error(msg) == "ValueError: " + "y" * 207 + "…"
    monkeypatch.setattr(traj_mod, "_MAX_SIGNATURE_LEN", 0)
    assert traj_mod.normalize_error(msg) == msg


def test_computer_frames_at_zero(monkeypatch, tmp_path):
    """Computer frames: 5 saved frames keep 2 at cap 2 and all 5
    at 0 (the old ``frames[:-0]`` kept everything only by
    accident — ``[:-0]`` is ``[:0]``)."""
    from nomorals.computer.sessions import ComputerSessionManager
    from nomorals.computer import sessions as sess_mod

    mgr = ComputerSessionManager(home=tmp_path)
    monkeypatch.setattr(sess_mod, "MAX_FRAMES_PER_SESSION", 2)
    for _i in range(5):
        mgr.save_frame("s1", b"\x89PNG\r\n")
    assert len(list((tmp_path / "computer" / "frames" / "s1").glob("*.png"))) == 2
    monkeypatch.setattr(sess_mod, "MAX_FRAMES_PER_SESSION", 0)
    for _i in range(5):
        mgr.save_frame("s2", b"\x89PNG\r\n")
    assert len(list((tmp_path / "computer" / "frames" / "s2").glob("*.png"))) == 5


def test_execbox_output_at_zero(monkeypatch):
    """Execbox output: 60000 chars clip to 50000 by default and
    stay whole at 0 (the old ``text[:0]`` kept nothing)."""
    from nomorals import execbox as exec_mod

    assert len(exec_mod._clip_output("z" * 60000)) == 50000
    monkeypatch.setattr(exec_mod, "MAX_OUTPUT", 0)
    assert len(exec_mod._clip_output("z" * 60000)) == 60000


def test_router_telemetry_goal_chars_at_zero(monkeypatch):
    """Re-evaluation goal: 250 chars persist as 200 by default
    and whole at 0 (the old inline ``[:0]`` persisted nothing)."""
    from nomorals.storage.db import Database
    from nomorals.storage import router_telemetry

    db = Database(":memory:")
    db.migrate()
    goal = "g" * 250
    router_telemetry.record_reevaluation(db, "continue", "r", goal=goal)
    assert len(router_telemetry.snapshot(db)["last_reevaluation"]["goal"]) == 200
    monkeypatch.setattr(router_telemetry, "_MAX_GOAL_CHARS", 0)
    router_telemetry.record_reevaluation(db, "continue", "r", goal=goal)
    assert len(router_telemetry.snapshot(db)["last_reevaluation"]["goal"]) == 250
    db.close()


def test_rooms_title_chars_at_zero(monkeypatch, tmp_path):
    """Room titles: a 250-char title stores as 200 by default and
    whole at 0 (the old inline ``[:0]`` stored an empty title)."""
    from nomorals.workspace import rooms as rooms_mod

    manager = rooms_mod.RoomManager(root=tmp_path, db=None)
    room = manager.create("t" * 250)
    assert len(room.title) == 200
    monkeypatch.setattr(rooms_mod, "_MAX_TITLE_CHARS", 0)
    manager0 = rooms_mod.RoomManager(root=tmp_path / "u", db=None)
    room0 = manager0.create("t" * 250)
    assert len(room0.title) == 250


def test_tui_resolvers_at_zero(monkeypatch):
    """TUI history / scrollback are call-time resolvers: env 0
    reads back as 0 (unlimited), a set value as itself, unset as
    the default."""
    from nomorals.tui import model as tui_mod

    monkeypatch.delenv("NM_TUI_MAX_HISTORY", raising=False)
    monkeypatch.delenv("NM_TUI_MAX_LINES", raising=False)
    assert tui_mod.default_max_history() == 200
    assert tui_mod.default_max_lines() == 2000
    monkeypatch.setenv("NM_TUI_MAX_HISTORY", "0")
    monkeypatch.setenv("NM_TUI_MAX_LINES", "0")
    assert tui_mod.default_max_history() == 0
    assert tui_mod.default_max_lines() == 0
    monkeypatch.setenv("NM_TUI_MAX_HISTORY", "7")
    monkeypatch.setenv("NM_TUI_MAX_LINES", "9")
    assert tui_mod.default_max_history() == 7
    assert tui_mod.default_max_lines() == 9


def test_artifacts_search_limit_zero_is_unlimited(tmp_path):
    """Artifact search: the shared ``max(1, limit)`` trap turned
    limit 0 into "one row"; 0 now returns every match."""
    from nomorals.storage.artifacts import ArtifactStore
    from nomorals.storage.blob import BlobStore
    from nomorals.storage.db import Database

    db = Database(":memory:")
    db.migrate()
    store = ArtifactStore(db, BlobStore(db, tmp_path / "blobs"))
    for i in range(5):
        store.put_text(f"note {i}", type="note")
    assert len(store.search(limit=2)) == 2
    assert len(store.search(limit=0)) == 5
    db.close()


def test_calibration_replay_limit_at_zero():
    """Calibration replay: 3 trajectory rows replay 2 at limit 2
    and all 3 at 0 (the old SQL ``LIMIT 0`` replayed none)."""
    from nomorals.cognition import calibration_loop as cal_mod
    from nomorals.cognition.trajectories import TrajectoryStore
    from nomorals.storage.db import Database

    db = Database(":memory:")
    TrajectoryStore(db)
    now = time.time()
    for i in range(3):
        db.execute(
            "INSERT INTO cog_trajectories "
            "(id, task_kind, capability, model_id, success, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (f"row{i}", "t", "c", "m", 1, now - float(i)))
    _store, stats = cal_mod.build_calibration_store(db, limit=2)
    assert stats["replayed"] == 2
    _store, stats = cal_mod.build_calibration_store(db, limit=0)
    assert stats["replayed"] == 3
    db.close()
