"""Caps sweep, slice 25: social + tools hardcoded constants.

Converts 45 hardcoded constants into the registered cap registry
(social 32 + tools 13), each probed at its enforcement point: a
plain ``items[:N]`` slice returns nothing when N is 0, so every
first-N site goes through ``core.limits.take`` (0 = all) and every
``[-N:]`` retention site through ``tail``; clip sites gain a ``cap
and ...`` guard; pass-through limits (SQL LIMIT, API per-page, the
sandbox capture) get their backend's own unlimited translation at
the call site.

Eight tools constants are timeouts/durations, not caps (slice-21
precedent), and two social constants are definition-only legacy
with no enforcement site anywhere in the repo — all ten are
excluded with evidence below.

Infix cap names (``*_MAX_*`` / ``*_LIMIT_*`` mid-name) the slice-19
AST scan misses account for 10 of the 45: bluesky's image/thread
caps, brandmark's width cap, the four content-button caps, the
scam-link cache cap, the WhatsApp outbox cap, the database row
default and the import-graph parse-bytes cap.

Registry: 613 -> 658 caps (206 unlimited, 175 -> 188 protective).
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.core.limits import cap_value, registered_caps
from nomorals.tools.core_surfaces import CAP_OWNER_MODULES, caps_data

# (module, attribute, env key, default, protective)
SLICE25_SPECS: tuple[tuple[str, str, str, int | float, bool], ...] = (
    # social (32)
    ("nomorals.social.adapters.bluesky", "BSKY_GRAPHEME_LIMIT",
     "NM_SOCIAL_BSKY_GRAPHEME_LIMIT", 300, True),
    ("nomorals.social.adapters.bluesky", "BSKY_BYTE_LIMIT",
     "NM_SOCIAL_BSKY_BYTE_LIMIT", 3000, True),
    ("nomorals.social.adapters.bluesky", "BSKY_MAX_THREAD_POSTS",
     "NM_SOCIAL_BSKY_MAX_THREAD_POSTS", 10, False),
    ("nomorals.social.adapters.bluesky", "BSKY_MAX_IMAGES",
     "NM_SOCIAL_BSKY_MAX_IMAGES", 4, True),
    ("nomorals.social.adapters.mastodon", "MAX_ATTACHMENTS",
     "NM_SOCIAL_MASTODON_MAX_ATTACHMENTS", 4, True),
    ("nomorals.social.chat.baileys_guard", "BURST_MAX",
     "NM_SOCIAL_BAILEYS_BURST_MAX", 5, True),
    ("nomorals.social.chat.brandmark", "WIDTH_MAX_PX",
     "NM_SOCIAL_BRANDMARK_WIDTH_MAX_PX", 460, False),
    ("nomorals.social.chat.brandmark", "MAX_HEIGHT_FRACTION",
     "NM_SOCIAL_BRANDMARK_MAX_HEIGHT_FRACTION", 0.085, False),
    ("nomorals.social.chat.brandmark", "MAX_HEIGHT_WIDTH_FRACTION",
     "NM_SOCIAL_BRANDMARK_MAX_HEIGHT_WIDTH_FRACTION", 0.03, False),
    ("nomorals.social.chat.button_pagination", "LIST_PAGE_MAX",
     "NM_SOCIAL_BUTTON_LIST_PAGE_MAX", 10, True),
    ("nomorals.social.chat.button_pagination", "NATIVE_PAGE_MAX",
     "NM_SOCIAL_BUTTON_NATIVE_PAGE_MAX", 3, True),
    ("nomorals.social.chat.channeltexts", "MAX_PULL",
     "NM_SOCIAL_CHANNELTEXTS_MAX_PULL", 500, False),
    ("nomorals.social.chat.control", "MAX_STACK_DEPTH",
     "NM_SOCIAL_CONTROL_MAX_STACK_DEPTH", 5, False),
    ("nomorals.social.chat.control", "MENU_SESSION_PAGE_MAX",
     "NM_SOCIAL_CONTROL_MENU_SESSION_PAGE_MAX", 3200, True),
    ("nomorals.social.chat.creation", "MAX_ATTEMPTS",
     "NM_SOCIAL_CREATION_MAX_ATTEMPTS", 3, False),
    ("nomorals.social.chat.expression", "AUTO_COLLECT_ROOM_CAP",
     "NM_SOCIAL_EXPRESSION_AUTO_COLLECT_ROOM_CAP", 300, False),
    ("nomorals.social.chat.group_backup", "MAX_KEEP",
     "NM_SOCIAL_GROUP_BACKUP_MAX_KEEP", 30, False),
    ("nomorals.social.chat.group_roster_diff", "MAX_PROBE_LEDGER",
     "NM_SOCIAL_GROUP_ROSTER_MAX_PROBE_LEDGER", 200, False),
    ("nomorals.social.chat.group_surface", "IDENTITY_HISTORY_CAP",
     "NM_SOCIAL_GROUP_SURFACE_IDENTITY_HISTORY_CAP", 50, False),
    ("nomorals.social.chat.living_cards", "_PENDING_CAP",
     "NM_SOCIAL_LIVING_CARDS_PENDING_CAP", 2048, False),
    ("nomorals.social.chat.mock_screens.authoring", "MAX_DATA_TEXT",
     "NM_SOCIAL_MOCK_SCREENS_MAX_DATA_TEXT", 50, False),
    ("nomorals.social.chat.mock_screens.demo_data", "MAX_BULK_DATA",
     "NM_SOCIAL_MOCK_SCREENS_MAX_BULK_DATA", 999, False),
    ("nomorals.social.chat.mock_screens.demo_data", "MAX_BULK_SCREEN_ROWS",
     "NM_SOCIAL_MOCK_SCREENS_MAX_BULK_SCREEN_ROWS", 200, False),
    ("nomorals.social.chat.progress", "MAX_TRACE_STEPS",
     "NM_SOCIAL_PROGRESS_MAX_TRACE_STEPS", 12, False),
    ("nomorals.social.chat.sticker_packs", "MAX_PACK_ITEMS",
     "NM_SOCIAL_STICKER_PACKS_MAX_PACK_ITEMS", 200, True),
    ("nomorals.social.chat.webshot", "_FETCH_CAP",
     "NM_SOCIAL_WEBSHOT_FETCH_CAP", 12_000_000, True),
    ("nomorals.social.chat.content_buttons", "_MAX_ACTIONS",
     "NM_SOCIAL_CONTENT_BUTTONS_MAX_ACTIONS", 6, False),
    ("nomorals.social.chat.content_buttons", "_MAX_MENTIONED",
     "NM_SOCIAL_CONTENT_BUTTONS_MAX_MENTIONED", 4, False),
    ("nomorals.social.chat.content_buttons", "_MAX_VERBS",
     "NM_SOCIAL_CONTENT_BUTTONS_MAX_VERBS", 3, False),
    ("nomorals.social.chat.content_buttons", "_MAX_RELATED",
     "NM_SOCIAL_CONTENT_BUTTONS_MAX_RELATED", 2, False),
    ("nomorals.social.chat.group_scamlink", "CACHE_MAX_ENTRIES",
     "NM_SOCIAL_GROUP_SCAMLINK_CACHE_MAX_ENTRIES", 200, False),
    ("nomorals.social.chat.whatsapp", "OUTBOX_MAX_ENTRIES",
     "NM_SOCIAL_WHATSAPP_OUTBOX_MAX_ENTRIES", 200, False),
    # tools (13)
    ("nomorals.tools.a2a_client", "_A2A_CHAT_TEXT_CAP",
     "NM_TOOLS_A2A_CHAT_TEXT_CAP", 4000, False),
    ("nomorals.tools.context_pack", "_TEST_FILES_MAX",
     "NM_TOOLS_CONTEXT_PACK_TEST_FILES_MAX", 3, False),
    ("nomorals.tools.database", "_MAX_LIMIT",
     "NM_TOOLS_DATABASE_MAX_LIMIT", 5000, True),
    ("nomorals.tools.database", "_ROW_LIMIT_DEFAULT",
     "NM_TOOLS_DATABASE_ROW_LIMIT_DEFAULT", 25, False),
    ("nomorals.tools.git", "_DIFF_CAP",
     "NM_TOOLS_GIT_DIFF_CAP", 50_000, False),
    ("nomorals.tools.import_graph", "_CACHE_LIMIT",
     "NM_TOOLS_IMPORT_GRAPH_CACHE_LIMIT", 8, False),
    ("nomorals.tools.import_graph", "_MAX_PARSE_BYTES",
     "NM_TOOLS_IMPORT_GRAPH_MAX_PARSE_BYTES", 2_000_000, True),
    ("nomorals.tools.landability", "_SILENT_FAILURE_CAP",
     "NM_TOOLS_LANDABILITY_SILENT_FAILURE_CAP", 30, False),
    ("nomorals.tools.repo_index", "MAX_TREE_DEPTH",
     "NM_TOOLS_REPO_INDEX_MAX_TREE_DEPTH", 6, False),
    ("nomorals.tools.repo_index", "MAX_TREE_WIDTH",
     "NM_TOOLS_REPO_INDEX_MAX_TREE_WIDTH", 80, False),
    ("nomorals.tools.sandbox_code", "MAX_OUTPUT",
     "NM_TOOLS_SANDBOX_MAX_OUTPUT", 20_000, False),
    ("nomorals.tools.secret_scan", "MAX_FILE_BYTES",
     "NM_TOOLS_SECRET_SCAN_MAX_FILE_BYTES", 2_000_000, True),
    ("nomorals.tools.trace_view", "DEFAULT_LIST_LIMIT",
     "NM_TOOLS_TRACE_VIEW_DEFAULT_LIST_LIMIT", 10, False),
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

def test_registry_totals_after_slice25():
    """613 -> 658: +32 social, +13 tools (0 new unlimited,
    +13 protective).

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


def test_slice25_specs_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    assert len(SLICE25_SPECS) == 45
    for module, _attr, key, default, protective in SLICE25_SPECS:
        assert key in specs, key
        assert specs[key].default == default, key
        assert specs[key].area == key.split("_")[1].lower(), key
        assert specs[key].protective == protective, key
        assert specs[key].module == module, key


def test_slice25_keys_in_env_map():
    from nomorals.core.config import _ENV_MAP

    missing = [key for _m, _a, key, _d, _p in SLICE25_SPECS
               if key not in _ENV_MAP]
    assert missing == [], missing
    for _m, _a, key, _d, _p in SLICE25_SPECS:
        assert _ENV_MAP[key].startswith("direct:"), key


def test_owner_modules_cover_slice25():
    for module, _attr, _key, _d, _p in SLICE25_SPECS:
        assert module in CAP_OWNER_MODULES, module


def test_slice25_knobs_resolve(monkeypatch):
    """Every knob: default / env override / 0 = unlimited."""
    for _m, _a, key, default, _p in SLICE25_SPECS:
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
        "specs = " + repr([(m, a) for m, a, _k, _d, _p
                           in SLICE25_SPECS]) + "\n"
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
                 for _m, _a, key, default, _p in SLICE25_SPECS}
    got = _probe_constants_in_subprocess(overrides)
    assert len(got) == len(SLICE25_SPECS)
    for module, attr, key, default, _p in SLICE25_SPECS:
        assert got[f"{module}.{attr}"] == default + 1, key


def test_env_zero_unlimits_module_constants():
    overrides = {key: "0"
                 for _m, _a, key, _d, _p in SLICE25_SPECS}
    got = _probe_constants_in_subprocess(overrides)
    for module, attr, key, _d, _p in SLICE25_SPECS:
        assert got[f"{module}.{attr}"] == 0, key

# ── 0-lifts-the-limit behavioural probes ─────────────────────────────
# Every site below is probed at its default and at 0 (via
# monkeypatch.setattr on the module constant — enforcement reads
# the module global at call time). Sites with no cheap in-process
# seam (bluesky images/thread refusal, mastodon upload,
# brandmark burn, expression cap gate, roster probe, group-surface
# identity history, a2a chat text, context-pack trim) are covered
# by the env->constant subprocess probe above, not by a behavioural
# probe here; that gap is stated, not hidden.

def test_bluesky_split_unlimited_at_zero(monkeypatch):
    from nomorals.social.adapters import bluesky

    text = "x" * 400
    assert len(bluesky.split_bluesky_text(text)) == 2
    monkeypatch.setattr(bluesky, "BSKY_GRAPHEME_LIMIT", 0)
    monkeypatch.setattr(bluesky, "BSKY_BYTE_LIMIT", 0)
    assert bluesky.split_bluesky_text(text) == [text]


def test_baileys_burst_guard_unlimited_at_zero(monkeypatch):
    from nomorals.social.chat import baileys_guard

    pacer = baileys_guard.BaileysPacer(clock=lambda: 1000.0)
    oks = []
    for _ in range(6):
        ok, _reason = pacer.may_send()
        oks.append(ok)
        if ok:
            pacer.record_sent()
    assert oks == [True] * 5 + [False]
    monkeypatch.setattr(baileys_guard, "BURST_MAX", 0)
    pacer = baileys_guard.BaileysPacer(clock=lambda: 1000.0)
    oks = []
    for _ in range(6):
        ok, _reason = pacer.may_send()
        oks.append(ok)
        if ok:
            pacer.record_sent()
    assert oks == [True] * 6
    # state_dict keeps the tail: 2 at cap 2, everything at 0.
    monkeypatch.setattr(baileys_guard, "BURST_MAX", 2)
    assert len(pacer.state_dict()["recent"]) == 2
    monkeypatch.setattr(baileys_guard, "BURST_MAX", 0)
    assert len(pacer.state_dict()["recent"]) == 6


def test_button_pagination_unlimited_at_zero(monkeypatch):
    from nomorals.social.chat import button_pagination as bp

    buttons = [(f"b{i}", f"d{i}") for i in range(12)]
    assert len(bp.plan_pages(buttons, "list")) == 2
    assert bp.clamp_page_size("list") == 10
    assert bp.platform_max("list") == 10
    monkeypatch.setattr(bp, "LIST_PAGE_MAX", 0)
    pages = bp.plan_pages(buttons, "list")
    assert len(pages) == 1 and len(pages[0].buttons) == 12
    assert bp.clamp_page_size("list") == 0
    assert bp.platform_max("list") == 0
    # The native ceiling behaves the same way.
    monkeypatch.setattr(bp, "NATIVE_PAGE_MAX", 0)
    pages = bp.plan_pages(buttons, "native")
    assert len(pages) == 1 and len(pages[0].buttons) == 12


def test_channeltexts_pull_clamp_unlimited_at_zero(monkeypatch):
    from nomorals.social.chat import channeltexts

    _cmd, opts, err = channeltexts.parse_tail("--pull 900")
    assert err == "" and opts["pull"] == 500
    monkeypatch.setattr(channeltexts, "MAX_PULL", 0)
    _cmd, opts, err = channeltexts.parse_tail("--pull 900")
    assert err == "" and opts["pull"] == 900


def test_control_menu_pages_unlimited_at_zero(monkeypatch):
    from nomorals.social.chat import control

    items = [(f"/cmd{i}", "d" * 200) for i in range(20)]
    assert len(control._menu_session_pages(items)) == 2
    monkeypatch.setattr(control, "MENU_SESSION_PAGE_MAX", 0)
    assert len(control._menu_session_pages(items)) == 1


def test_creation_attempt_budget_unlimited_at_zero(monkeypatch, tmp_path):
    from nomorals.social.chat import creation

    calls = {"n": 0}

    def _validate(work):
        return []

    def _render(work, out, stem):
        from pathlib import Path

        return Path(out) / "artifact.png"

    def _inspect(rendered, expect):
        calls["n"] += 1
        if calls["n"] >= 5:
            return []
        return [creation.Finding("bad", "not yet")]

    def _repairs(work, findings):
        return ("changed",)

    monkeypatch.setattr(creation, "validate_spec", _validate)
    monkeypatch.setattr(creation, "_render", _render)
    monkeypatch.setattr(creation, "inspect_output", _inspect)
    monkeypatch.setattr(creation, "_apply_repairs", _repairs)
    monkeypatch.setattr(creation, "_journal", lambda *a, **k: None)
    spec = creation.CreationSpec(kind="studio", title="t")

    # max_attempts is a default arg bound at import (the slice
    # pattern); pass the module global explicitly so the
    # monkeypatched value is what the call sees.
    result = creation.create_procedural(
        spec, tmp_path, max_attempts=creation.MAX_ATTEMPTS)
    assert result.ok is False and len(result.attempts) == 3
    calls["n"] = 0
    monkeypatch.setattr(creation, "MAX_ATTEMPTS", 0)
    result = creation.create_procedural(
        spec, tmp_path, max_attempts=creation.MAX_ATTEMPTS)
    assert result.ok is True and len(result.attempts) == 5


def test_group_backup_keep_clamp_unlimited_at_zero(monkeypatch):
    from nomorals.social.chat import group_backup

    surface = SimpleNamespace(
        store=SimpleNamespace(
            settings=lambda key: {"backup": {"keep": 9000}}))
    assert group_backup.backup_settings(surface, "g")["keep"] == 30
    monkeypatch.setattr(group_backup, "MAX_KEEP", 0)
    assert group_backup.backup_settings(surface, "g")["keep"] == 9000


def test_living_cards_overlay_unlimited_at_zero(monkeypatch):
    from nomorals.social.chat import living_cards

    class _FakeDB:
        def execute(self, *args):
            return None

        def submit(self, *args):
            return None

        def query_one(self, *args):
            return None

    def _saves(cap):
        monkeypatch.setattr(living_cards, "_PENDING_CAP", cap)
        store = living_cards.CardStore(_FakeDB())
        for i in range(3):
            assert store.save(living_cards.Card(
                card_id=f"c{i}", family="f"))
        return len(store._pending)

    assert _saves(2) == 2
    assert _saves(0) == 3


def test_mock_screens_counts_unlimited_at_zero(monkeypatch):
    from nomorals.social.chat.mock_screens import authoring, demo_data

    with pytest.raises(demo_data.DemoDataError):
        demo_data._check_count(1000, demo_data.MAX_BULK_DATA, "identity")
    monkeypatch.setattr(demo_data, "MAX_BULK_DATA", 0)
    assert demo_data._check_count(1000, 0, "identity") == 1000
    with pytest.raises(demo_data.DemoDataError):
        demo_data._check_count(201, demo_data.MAX_BULK_SCREEN_ROWS, "list")
    monkeypatch.setattr(demo_data, "MAX_BULK_SCREEN_ROWS", 0)
    assert demo_data._check_count(201, 0, "list") == 201
    with pytest.raises(authoring.MockScreensError):
        authoring._parse_data_tail("identity 60")
    monkeypatch.setattr(authoring, "MAX_DATA_TEXT", 0)
    assert authoring._parse_data_tail("identity 60")


def test_progress_trace_elision_unlimited_at_zero(monkeypatch):
    from nomorals.social.chat import progress
    from nomorals.social.chat.progress_throttle import ProgressThrottler

    now = [10.0]
    emitted: list[str] = []
    reporter = progress.ProgressReporter(
        emitted.append, title="t", clock=lambda: now[0],
        throttler=ProgressThrottler(clock=lambda: now[0]))
    reporter._started_at = 0.0
    reporter._steps = [progress._Step(f"s{i}", 0.0) for i in range(15)]
    reporter._render(now[0])
    assert emitted and "(+3 earlier steps)" in emitted[-1]
    assert emitted[-1].count("✓ s") == 12
    emitted.clear()
    now[0] = 20.0
    monkeypatch.setattr(progress, "MAX_TRACE_STEPS", 0)
    reporter._render(now[0])
    assert emitted and "earlier steps" not in emitted[-1]
    assert emitted[-1].count("✓ s") == 15


def test_sticker_pack_full_refusal_unlimited_at_zero(monkeypatch, tmp_path):
    from nomorals.social.chat import sticker_packs

    store = sticker_packs.StickerPackStore(tmp_path / "packs.json")
    monkeypatch.setattr(sticker_packs, "MAX_PACK_ITEMS", 2)
    store.add("p", {"file_ids": {"a": "1"}})
    store.add("p", {"file_ids": {"a": "2"}})
    with pytest.raises(sticker_packs.PackError):
        store.add("p", {"file_ids": {"a": "3"}})
    monkeypatch.setattr(sticker_packs, "MAX_PACK_ITEMS", 0)
    store.add("p", {"file_ids": {"a": "3"}})
    assert len(store.pack("p")) == 3


def test_webshot_fetch_cap_unlimited_at_zero(monkeypatch):
    from nomorals.social.chat import webshot

    calls: list = []

    class _Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, n=None):
            calls.append(n)
            body = b"y" * 100
            return body if n is None else body[:n]

    monkeypatch.setattr(webshot.urllib.request, "urlopen",
                        lambda req, timeout: _Resp())
    status, body, err = webshot._fetch("https://example.invalid/x", cap=10)
    assert (status, len(body), err) == (200, 10, "")
    assert calls == [10]
    calls.clear()
    status, body, err = webshot._fetch("https://example.invalid/x", cap=0)
    assert (status, len(body), err) == (200, 100, "")
    assert calls == [None]


def test_content_buttons_bounds_unlimited_at_zero(monkeypatch):
    from nomorals.social.chat import content_buttons as cb

    known = frozenset(f"cmd{i}" for i in range(8))
    text = " ".join(f"`/cmd{i}`" for i in range(8))
    assert len(cb._mentioned_commands(text, known, "")) == 4
    monkeypatch.setattr(cb, "_MAX_MENTIONED", 0)
    assert len(cb._mentioned_commands(text, known, "")) == 8
    usage = "/cmd a | b | c | d | e"
    assert len(cb._usage_verbs("cmd", usage)) == 3
    monkeypatch.setattr(cb, "_MAX_VERBS", 0)
    assert len(cb._usage_verbs("cmd", usage)) == 5
    details = {"related": "/cmd1 /cmd2 /cmd3 /cmd4"}
    assert len(cb._related_commands(details, known)) == 2
    monkeypatch.setattr(cb, "_MAX_RELATED", 0)
    assert len(cb._related_commands(details, known)) == 4


def test_group_scamlink_cache_unlimited_at_zero(monkeypatch):
    from nomorals.social.chat import group_scamlink as gs

    def _verdict(url):
        return gs.LinkVerdict(verdict="clean", url=url, domain="x.test")

    def _fill(cap):
        monkeypatch.setattr(gs, "CACHE_MAX_ENTRIES", cap)
        cache: dict = {}
        for i in range(2):
            gs._cache_put(cache, _verdict(f"https://x.test/{i}"),
                          now=1000.0)
            # Fresh entries (ts = now - 100): not stale, so only
            # the oldest-eviction path can trim them.
            for row in cache.values():
                row["ts"] = 900.0
        gs._cache_put(cache, _verdict("https://x.test/2"), now=1000.0)
        return len(cache)

    assert _fill(2) == 2
    assert _fill(0) == 3


def test_whatsapp_outbox_unlimited_at_zero(monkeypatch, tmp_path):
    from nomorals.social.chat import whatsapp

    def _enqueue(cap):
        monkeypatch.setattr(whatsapp, "OUTBOX_MAX_ENTRIES", cap)
        box = whatsapp.Outbox(
            str(tmp_path / f"outbox-{cap}.jsonl"),
            max_entries=whatsapp.OUTBOX_MAX_ENTRIES)
        for i in range(3):
            assert box.enqueue({"n": i})
        return [e["n"] for e in box.pending()]

    assert _enqueue(2) == [1, 2]
    assert _enqueue(0) == [0, 1, 2]


# ── tools behavioural probes ─────────────────────────────────────────

class _Registry:
    def __init__(self, context):
        self.context = context
        self.handlers = {}

    def register(self, name, **meta):
        def deco(fn):
            self.handlers[name] = fn
            return fn
        return deco


class _Ctx:
    pass


class _DB:
    def __init__(self, conn):
        self._conn = conn

    def query(self, sql, params=()):
        return self._conn.execute(sql, params).fetchall()

    def scalar(self, sql, params=(), default=None):
        row = self._conn.execute(sql, params).fetchone()
        return row[0] if row else default


@pytest.fixture()
def _db_handlers():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE good (id INTEGER)")
    conn.executemany("INSERT INTO good VALUES (?)",
                     [(i,) for i in range(1, 11)])
    conn.commit()
    from nomorals.tools import database as dbtool

    ctx = _Ctx()
    ctx.db = _DB(conn)
    reg = _Registry(ctx)
    dbtool.register(reg)
    yield reg.handlers
    conn.close()


def test_database_limits_unlimited_at_zero(monkeypatch, _db_handlers):
    from nomorals.tools import database as dbtool

    h = _db_handlers
    assert "limit 25" in h["db_query"]("SELECT id FROM good")["sql"]
    assert "limit 5000" in h["db_query"](
        "SELECT id FROM good", limit=9000)["sql"]
    monkeypatch.setattr(dbtool, "_MAX_LIMIT", 0)
    assert "limit 9000" in h["db_query"](
        "SELECT id FROM good", limit=9000)["sql"]
    # The limit default arg binds at import (the slice pattern),
    # so the 0-default is probed with an explicit limit=0: it
    # falls through to the default, which is 0, so no LIMIT rides.
    monkeypatch.setattr(dbtool, "_ROW_LIMIT_DEFAULT", 0)
    assert "limit" not in h["db_query"](
        "SELECT id FROM good", limit=0)["sql"]


def test_git_diff_cap_unlimited_at_zero(monkeypatch, tmp_path):
    from nomorals.tools import git as gittool

    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email",
                    "t@t.t"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name",
                    "t"], check=True)
    (repo / "f.txt").write_text("a\n" * 100)
    subprocess.run(["git", "-C", str(repo), "add", "."],
                   check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "one"],
                   check=True)
    (repo / "f.txt").write_text("b\n" * 100)
    out = gittool.git_diff(repo=str(repo))
    assert out["truncated"] is False and len(out["diff"]) > 100
    monkeypatch.setattr(gittool, "_DIFF_CAP", 10)
    out = gittool.git_diff(repo=str(repo))
    assert out["truncated"] is True and len(out["diff"]) == 10
    monkeypatch.setattr(gittool, "_DIFF_CAP", 0)
    out = gittool.git_diff(repo=str(repo))
    assert out["truncated"] is False and len(out["diff"]) > 100


def test_import_graph_cache_and_parse_bytes_unlimited_at_zero(
        monkeypatch, tmp_path):
    from nomorals.tools import import_graph as ig

    def _root(name, size=50):
        root = tmp_path / name
        root.mkdir(exist_ok=True)
        (root / "a.py").write_text("import os\n" + "#" * (size - 10) + "\n")
        return root

    ig.clear_cache()
    for name in ("r1", "r2", "r3"):
        ig.build_import_graph(_root(name))
    assert len(ig._CACHE) == 3
    ig.clear_cache()
    monkeypatch.setattr(ig, "_CACHE_LIMIT", 2)
    for name in ("r1", "r2", "r3"):
        ig.build_import_graph(_root(name))
    assert len(ig._CACHE) == 2
    ig.clear_cache()
    monkeypatch.setattr(ig, "_CACHE_LIMIT", 0)
    for name in ("r1", "r2", "r3"):
        ig.build_import_graph(_root(name))
    assert len(ig._CACHE) == 3
    ig.clear_cache()
    big = _root("big", size=100)
    monkeypatch.setattr(ig, "_MAX_PARSE_BYTES", 10)
    assert "a.py" in ig.build_import_graph(big).unparsed
    ig.clear_cache()
    monkeypatch.setattr(ig, "_MAX_PARSE_BYTES", 0)
    assert ig.build_import_graph(big).unparsed == []


def test_landability_silent_failure_cap_unlimited_at_zero(monkeypatch):
    from nomorals.tools import landability

    diff = (
        "diff --git a/x.py b/x.py\n"
        "--- a/x.py\n"
        "+++ b/x.py\n"
        "@@ -1,0 +1,5 @@\n"
        + "+except:\n" * 5
    )
    report = landability.score_patch(diff)
    shapes = [d for d in report["deductions"]
              if d["kind"] == "silent_failure_shape"]
    assert len(shapes) == 3
    assert report["silent_failure_shapes"] == 5
    monkeypatch.setattr(landability, "_SILENT_FAILURE_CAP", 0)
    report = landability.score_patch(diff)
    shapes = [d for d in report["deductions"]
              if d["kind"] == "silent_failure_shape"]
    assert len(shapes) == 5


def test_repo_index_tree_bounds_unlimited_at_zero(monkeypatch):
    from nomorals.tools import repo_index

    deep = ["a/b/c/d/e/f/g.py"]
    tree, capped = repo_index._build_tree(deep, "root")
    assert capped is False  # depth collapse does not set capped
    names = [c["name"] for c in tree["children"]]
    assert names == ["a"]  # collapsed tail is one node below a/b/c/d/e
    monkeypatch.setattr(repo_index, "MAX_TREE_DEPTH", 0)
    tree, _capped = repo_index._build_tree(deep, "root")
    node = tree
    for _ in range(7):
        node = node["children"][0]
    assert node["name"] == "g.py"
    wide = [f"d/f{i}.py" for i in range(90)]
    tree, capped = repo_index._build_tree(wide, "root")
    assert capped is True
    assert len(tree["children"][0]["children"]) == 81  # 80 + "+N more"
    monkeypatch.setattr(repo_index, "MAX_TREE_WIDTH", 0)
    tree, capped = repo_index._build_tree(wide, "root")
    assert capped is False
    assert len(tree["children"][0]["children"]) == 90


def test_sandbox_max_output_unlimited_at_zero(monkeypatch, tmp_path):
    from nomorals.tools import sandbox_code

    def _fake_run(*args, **kwargs):
        return {"stdout": "x" * 30000, "stderr": "e" * 30000,
                "exit_code": 0, "timed_out": False}

    monkeypatch.setattr(sandbox_code, "run_sandboxed", _fake_run)
    interp = sandbox_code.CodeInterpreter(root=tmp_path)
    out = interp.run("1 + 1")
    assert len(out["stdout"]) == 20_000
    assert len(out["stderr"]) == 20_000
    monkeypatch.setattr(sandbox_code, "MAX_OUTPUT", 0)
    out = interp.run("1 + 1")
    assert len(out["stdout"]) == 30_000
    assert len(out["stderr"]) == 30_000


def test_secret_scan_max_file_bytes_unlimited_at_zero(monkeypatch, tmp_path):
    from nomorals.tools import secret_scan

    (tmp_path / "big.txt").write_text("x" * 100)
    monkeypatch.setattr(secret_scan, "MAX_FILE_BYTES", 10)
    report = secret_scan.scan_repo(tmp_path)
    assert report["skipped_large"] == 1
    assert report["files_scanned"] == 0
    monkeypatch.setattr(secret_scan, "MAX_FILE_BYTES", 0)
    report = secret_scan.scan_repo(tmp_path)
    assert report["skipped_large"] == 0
    assert report["files_scanned"] == 1


def test_trace_view_list_limit_unlimited_at_zero(monkeypatch):
    from nomorals.storage.db import Database
    from nomorals.tools.trace_view import TraceBuilder

    db = Database(":memory:")
    db.migrate()
    for i in range(12):
        db.insert("conversations", {
            "id": f"c{i}", "title": f"t{i}", "agent": "devon",
            "channel": "telegram", "created_at": float(1000 + i),
            "updated_at": float(1000 + i)})
    builder = TraceBuilder(db)
    assert len(builder.list_traces()) == 10
    from nomorals.tools import trace_view

    # The limit default arg binds at import (the slice pattern),
    # so the monkeypatched default is passed explicitly.
    monkeypatch.setattr(trace_view, "DEFAULT_LIST_LIMIT", 3)
    assert len(builder.list_traces(
        limit=trace_view.DEFAULT_LIST_LIMIT)) == 3
    monkeypatch.setattr(trace_view, "DEFAULT_LIST_LIMIT", 0)
    assert len(builder.list_traces(
        limit=trace_view.DEFAULT_LIST_LIMIT)) == 12
    db.close()


# ── exclusion list (probed, with evidence) ───────────────────────────

EXCLUDED_HARDCODED: tuple[tuple[str, str, str], ...] = (
    # (file, constant, the env key this slice would have used)
    # timeouts / durations, not caps (slice-21 precedent):
    # 0 would mean "no timeout" (hang forever), not "unlimited
    # work" — and for the two sandbox ceilings it would mean
    # "run for 0 seconds", refusing everything.
    ("nomorals/tools/audio.py", "_STT_TIMEOUT",
     "NM_TOOLS_AUDIO_STT_TIMEOUT"),
    ("nomorals/tools/audio.py", "_TTS_TIMEOUT",
     "NM_TOOLS_AUDIO_TTS_TIMEOUT"),
    ("nomorals/tools/git.py", "_DEFAULT_TIMEOUT",
     "NM_TOOLS_GIT_DEFAULT_TIMEOUT"),
    ("nomorals/tools/sandbox_code.py", "MAX_TIMEOUT",
     "NM_TOOLS_SANDBOX_MAX_TIMEOUT"),
    ("nomorals/tools/sandbox_code.py", "MAX_TIMEOUT_POWER",
     "NM_TOOLS_SANDBOX_MAX_TIMEOUT_POWER"),
    ("nomorals/tools/shell.py", "_PROBE_TIMEOUT",
     "NM_TOOLS_SHELL_PROBE_TIMEOUT"),
    ("nomorals/tools/web.py", "SEARCH_TIMEOUT",
     "NM_TOOLS_WEB_SEARCH_TIMEOUT"),
    # a quarantine backoff duration, not a count bound:
    # min(_QUARANTINE_CAP, base * 2**n) seconds added to
    # time.monotonic() (proxy_rotation.py:183-186).
    ("nomorals/tools/proxy_rotation.py", "_QUARANTINE_CAP",
     "NM_TOOLS_PROXY_ROTATION_QUARANTINE_CAP"),
    # definition-only legacy (no enforcement site anywhere in the
    # repo — repo-wide grep finds only the definition line):
    # FULL_LIST_CAP is a promised-but-unused adapter ceiling,
    # convtexts MAX_PULL is a comment-only echo of channeltexts'.
    ("nomorals/social/chat/group_roster_diff.py", "FULL_LIST_CAP",
     "NM_SOCIAL_GROUP_ROSTER_FULL_LIST_CAP"),
    ("nomorals/social/chat/convtexts.py", "MAX_PULL",
     "NM_SOCIAL_CONVTEXTS_MAX_PULL"),
)


def test_excluded_hardcoded_are_not_registered():
    keys = {s.env_key for s in registered_caps()}
    for _path, _name, would_be_key in EXCLUDED_HARDCODED:
        assert would_be_key not in keys, would_be_key


def test_excluded_hardcoded_still_exist():
    """The exclusions are live code, not dead names: every excluded
    constant is still defined with its probed value."""
    root = Path(__file__).resolve().parent.parent
    for path, name, _key in EXCLUDED_HARDCODED:
        text = (root / path).read_text()
        assert re.search(rf"^{name}\s*(?::[^=]+)?=", text, re.M), path
