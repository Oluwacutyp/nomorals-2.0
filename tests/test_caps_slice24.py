"""Caps sweep, slice 24: the next enforced hardcoded constants.

Converts 47 hardcoded constants into the registered cap registry
(agents 25 + research 12 + media 6 + scam 3 + resource 1), each
probed at its enforcement point: a plain ``items[:N]`` slice returns
nothing when N is 0, so every first-N site goes through
``core.limits.take`` (0 = all) and every ``[-N:]`` retention site
through ``tail``; clip sites gain a ``cap and ...`` guard;
pass-through limits (federated search, SQL LIMIT, API per-page)
get their backend's own unlimited translation at the call site.

Three caps the slice-19 AST scan missed were found by probing:
``MAX_EXTRACT_BYTES`` (RHS is ``1 << 30``, not a plain literal),
``MAX_PER_SOURCE`` in research extraction (misflagged converted),
and ``_MAX_EXEMPLARS`` (infix ``*_MAX_*`` name).  A fourth missed
site, ``ranked[:limit]`` in ``research/dev_answer.py``, was fixed
while designing tests.

Registry: 566 -> 613 caps (203 -> 206 unlimited, 172 -> 175
protective). Slice 25: 613 -> 658 (206 unlimited, 175 -> 188 protective).
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tarfile
from collections import Counter
from types import SimpleNamespace

from nomorals.core.limits import cap_value, registered_caps
from nomorals.tools.core_surfaces import CAP_OWNER_MODULES, caps_data

# (module, attribute, env key, default, protective)
# attribute is None for registration-only caps (scam, resource),
# which have no single module constant.
SLICE24_SPECS: tuple[tuple[str, str | None, str, int, bool], ...] = (
    # agents (25)
    ("nomorals.agents.apkforge.dissect", "_CLASS_NAMES_CAP",
     "NM_AGENTS_APKFORGE_CLASS_NAMES_CAP", 20000, False),
    ("nomorals.agents.arena_researcher.store", "MAX_RUNS",
     "NM_AGENTS_ARENA_RESEARCHER_MAX_RUNS", 50, False),
    ("nomorals.agents.partner.button_picks", "MAX_CHATS",
     "NM_AGENTS_BUTTON_PICKS_MAX_CHATS", 256, False),
    ("nomorals.agents.partner.button_picks", "MAX_PICKS",
     "NM_AGENTS_BUTTON_PICKS_MAX_PICKS", 12, False),
    ("nomorals.agents.partner.command_claims", "MAX_KEYS",
     "NM_AGENTS_COMMAND_CLAIMS_MAX_KEYS", 1024, False),
    ("nomorals.agents.partner.owner_replies", "MAX_CHATS",
     "NM_AGENTS_OWNER_REPLIES_MAX_CHATS", 512, False),
    ("nomorals.agents.partner.owner_replies", "MAX_TARGETS",
     "NM_AGENTS_OWNER_REPLIES_MAX_TARGETS", 256, False),
    ("nomorals.agents.partner.reply_claims", "MAX_KEYS",
     "NM_AGENTS_REPLY_CLAIMS_MAX_KEYS", 1024, False),
    ("nomorals.agents.partner.runtime_env", "_LIST_CAP",
     "NM_AGENTS_RUNTIME_ENV_LIST_CAP", 60, False),
    ("nomorals.agents.partner.runtime_expression", "_ADMIN_CAPTION_MAX",
     "NM_AGENTS_RUNTIME_EXPRESSION_ADMIN_CAPTION_MAX", 900, False),
    ("nomorals.agents.partner.runtime_fonts", "_LIST_CAP",
     "NM_AGENTS_RUNTIME_FONTS_LIST_CAP", 24, False),
    ("nomorals.agents.partner.runtime_makers", "_BIBLE_VERSE_CAP",
     "NM_AGENTS_RUNTIME_MAKERS_BIBLE_VERSE_CAP", 40, False),
    ("nomorals.agents.pumpdesk.board", "DEFAULT_LIMIT",
     "NM_AGENTS_PUMPDESK_BOARD_DEFAULT_LIMIT", 10, False),
    ("nomorals.agents.pumpdesk.board", "MAX_LIMIT",
     "NM_AGENTS_PUMPDESK_BOARD_MAX_LIMIT", 50, False),
    ("nomorals.agents.reverse.android_graph", "MAX_FILES",
     "NM_AGENTS_REVERSE_ANDROID_GRAPH_MAX_FILES", 20000, True),
    ("nomorals.agents.reverse.android_graph", "MAX_SAMPLE",
     "NM_AGENTS_REVERSE_ANDROID_GRAPH_MAX_SAMPLE", 100, False),
    ("nomorals.agents.reverse.evidence", "_RAW_CAP",
     "NM_AGENTS_REVERSE_EVIDENCE_RAW_CAP", 20000, False),
    ("nomorals.agents.reverse.firmware", "MAX_EXTRACT_FILES",
     "NM_AGENTS_REVERSE_FIRMWARE_MAX_EXTRACT_FILES", 20000, True),
    ("nomorals.agents.reverse.firmware", "MAX_EXTRACT_BYTES",
     "NM_AGENTS_REVERSE_FIRMWARE_MAX_EXTRACT_BYTES", 1 << 30, True),
    ("nomorals.agents.reverse.firmware", "MAX_INVENTORY_LISTED",
     "NM_AGENTS_REVERSE_FIRMWARE_MAX_INVENTORY_LISTED", 500, False),
    ("nomorals.agents.skill_distillation", "MAX_DRAFT_CHARS",
     "NM_AGENTS_SKILL_DISTILLATION_MAX_DRAFT_CHARS", 4000, False),
    ("nomorals.agents.skill_evolution", "MAX_DIFF_LINES",
     "NM_AGENTS_SKILL_EVOLUTION_MAX_DIFF_LINES", 60, False),
    ("nomorals.agents.skill_proving", "MAX_TEST_CHARS",
     "NM_AGENTS_SKILL_PROVING_MAX_TEST_CHARS", 8000, False),
    ("nomorals.agents.watcher", "DEFAULT_HISTORY_LIMIT",
     "NM_AGENTS_WATCHER_DEFAULT_HISTORY_LIMIT", 100, False),
    ("nomorals.agents.watchers", "HISTORY_CAP",
     "NM_AGENTS_WATCHERS_HISTORY_CAP", 50, False),
    # research (12)
    ("nomorals.research.dev_answer", "DEFAULT_LIMIT",
     "NM_RESEARCH_DEV_ANSWER_DEFAULT_LIMIT", 5, False),
    ("nomorals.research.dev_answer", "MAX_CODE_BLOCKS",
     "NM_RESEARCH_DEV_ANSWER_MAX_CODE_BLOCKS", 3, False),
    ("nomorals.research.dev_answer", "MAX_SENTENCES",
     "NM_RESEARCH_DEV_ANSWER_MAX_SENTENCES", 6, False),
    ("nomorals.research.extraction", "DEFAULT_LIMIT",
     "NM_RESEARCH_EXTRACTION_DEFAULT_LIMIT", 10, False),
    ("nomorals.research.extraction", "MAX_PER_SOURCE",
     "NM_RESEARCH_EXTRACTION_MAX_PER_SOURCE", 25, False),
    ("nomorals.research.paper_graph", "QUICK_REF_LIMIT",
     "NM_RESEARCH_PAPER_GRAPH_QUICK_REF_LIMIT", 50, False),
    ("nomorals.research.paper_graph", "DEEP_REF_LIMIT",
     "NM_RESEARCH_PAPER_GRAPH_DEEP_REF_LIMIT", 100, False),
    ("nomorals.research.paper_graph", "QUICK_CITING_LIMIT",
     "NM_RESEARCH_PAPER_GRAPH_QUICK_CITING_LIMIT", 25, False),
    ("nomorals.research.paper_graph", "DEEP_CITING_LIMIT",
     "NM_RESEARCH_PAPER_GRAPH_DEEP_CITING_LIMIT", 50, False),
    ("nomorals.research.paper_graph", "QUICK_NODE_LIMIT",
     "NM_RESEARCH_PAPER_GRAPH_QUICK_NODE_LIMIT", 40, False),
    ("nomorals.research.paper_graph", "DEEP_NODE_LIMIT",
     "NM_RESEARCH_PAPER_GRAPH_DEEP_NODE_LIMIT", 60, False),
    ("nomorals.research.paper_graph", "MAX_EDGES",
     "NM_RESEARCH_PAPER_GRAPH_MAX_EDGES", 80, False),
    # media (6)
    ("nomorals.media.explore.feed", "_DEFAULT_FEED_LIMIT",
     "NM_MEDIA_EXPLORE_FEED_DEFAULT_LIMIT", 10, False),
    ("nomorals.media.explore.feed", "_MAX_EXEMPLARS",
     "NM_MEDIA_EXPLORE_FEED_MAX_EXEMPLARS", 5, False),
    ("nomorals.media.lyrics", "_CACHE_MAX",
     "NM_MEDIA_LYRICS_CACHE_MAX", 200, False),
    ("nomorals.media.music_card", "_TITLE_MAX",
     "NM_MEDIA_MUSIC_CARD_TITLE_MAX", 48, False),
    ("nomorals.media.play_album", "_ALBUM_SEARCH_LIMIT",
     "NM_MEDIA_PLAY_ALBUM_SEARCH_LIMIT", 50, False),
    ("nomorals.media.play_album", "_TRACK_LOOKUP_LIMIT",
     "NM_MEDIA_PLAY_ALBUM_TRACK_LOOKUP_LIMIT", 200, False),
    # scam (3, registration-only: already env-driven, no constant)
    ("nomorals.scam.signals", None,
     "NM_SCAM_MAX_TEXT_CHARS", 0, False),
    ("nomorals.scam.signals", None,
     "NM_SCAM_MAX_URLS", 0, False),
    ("nomorals.scam.signals", None,
     "NM_SCAM_MAX_REASONS", 0, False),
    # resource (1, registration-only: already in _ENV_MAP)
    ("nomorals.os.resources", None,
     "NM_RESOURCE_HISTORY", 120, False),
)

# The 43 specs with a module constant (subprocess env probe).
SLICE24_CONSTANT_SPECS = tuple(
    s for s in SLICE24_SPECS if s[1] is not None)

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

def test_registry_totals_after_slice24():
    """566 -> 613: +25 agents, +12 research (new area), +6 media,
    +3 scam (new area), +1 resource (new area). Slice 25: 613 -> 658.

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


def test_slice24_specs_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    assert len(SLICE24_SPECS) == 47
    for module, _attr, key, default, protective in SLICE24_SPECS:
        assert key in specs, key
        assert specs[key].default == default, key
        assert specs[key].area == key.split("_")[1].lower(), key
        assert specs[key].protective == protective, key
        assert specs[key].module == module, key


def test_slice24_keys_in_env_map():
    from nomorals.core.config import _ENV_MAP

    missing = [key for _m, _a, key, _d, _p in SLICE24_SPECS
               if key not in _ENV_MAP]
    assert missing == [], missing
    for _m, _a, key, _d, _p in SLICE24_SPECS:
        assert _ENV_MAP[key].startswith("direct:"), key


def test_owner_modules_cover_slice24():
    for module, _attr, _key, _d, _p in SLICE24_SPECS:
        assert module in CAP_OWNER_MODULES, module


def test_slice24_knobs_resolve(monkeypatch):
    """Every knob: default / env override / 0 = unlimited."""
    for _m, _a, key, default, _p in SLICE24_SPECS:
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
                           in SLICE24_CONSTANT_SPECS]) + "\n"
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
                 for _m, _a, key, default, _p in SLICE24_CONSTANT_SPECS}
    got = _probe_constants_in_subprocess(overrides)
    assert len(got) == len(SLICE24_CONSTANT_SPECS)
    for module, attr, key, default, _p in SLICE24_CONSTANT_SPECS:
        assert got[f"{module}.{attr}"] == default + 1, key


def test_env_zero_unlimits_module_constants():
    overrides = {key: "0"
                 for _m, _a, key, _d, _p in SLICE24_CONSTANT_SPECS}
    got = _probe_constants_in_subprocess(overrides)
    for module, attr, key, _d, _p in SLICE24_CONSTANT_SPECS:
        assert got[f"{module}.{attr}"] == 0, key


# ── registration-only caps: scam + resource ──────────────────────────

def test_scam_caps_table_registered():
    """The three scam caps were already env-driven with default 0;
    this slice registers them so the registry can see them."""
    from nomorals.scam.signals import SCAM_CAPS, caps

    assert {k for k, _d, _w in SCAM_CAPS} == {
        "NM_SCAM_MAX_TEXT_CHARS", "NM_SCAM_MAX_URLS",
        "NM_SCAM_MAX_REASONS"}
    assert all(d == 0 for _k, d, _w in SCAM_CAPS)
    cfg = caps()
    assert cfg["max_text_chars"] == 0
    assert cfg["max_urls"] == 0
    assert cfg["max_reasons"] == 0


def test_resource_history_registered():
    """NM_RESOURCE_HISTORY was already in _ENV_MAP; this slice
    registers it and makes 0 mean an unbounded history deque."""
    from nomorals.os.resources import ResourceManager

    assert ResourceManager()._history.maxlen == 120
    assert ResourceManager(history_size=0)._history.maxlen is None
    assert ResourceManager(history_size=3)._history.maxlen == 3


# ── enforcement: 0 lifts the limit (agents) ─────────────────────────

def test_arena_store_runs_uncapped(monkeypatch, tmp_path):
    from nomorals.agents.arena_researcher import store as arena_store
    from nomorals.agents.arena_researcher.store import ArenaResearcherStore

    path = tmp_path / "runs.json"
    store = ArenaResearcherStore(path=path)
    for i in range(55):
        store.record_run({"id": f"run-{i}", "ts": float(i)})
    assert len(store.runs(limit=100)) == 50
    monkeypatch.setattr(arena_store, "MAX_RUNS", 0)
    for i in range(55, 60):
        store.record_run({"id": f"run-{i}", "ts": float(i)})
    assert len(store.runs(limit=100)) == 55


def test_button_picks_zero_keeps_all(monkeypatch):
    from nomorals.agents.partner import button_picks
    from nomorals.agents.partner.button_picks import ButtonPickStore

    store = ButtonPickStore()
    store.register("chat", [f"cmd{i}" for i in range(15)])
    slots = store._ops._slots
    assert len(slots[("chat", "")].current.actions) == 12
    monkeypatch.setattr(button_picks, "MAX_PICKS", 0)
    store.register("chat2", [f"cmd{i}" for i in range(15)])
    assert len(slots[("chat2", "")].current.actions) == 15


def test_button_picks_max_chats_zero_keeps_all(monkeypatch):
    from nomorals.agents.partner import button_picks
    from nomorals.agents.partner.button_picks import ButtonPickStore

    monkeypatch.setattr(button_picks, "MAX_CHATS", 256)
    store = ButtonPickStore()
    for i in range(300):
        store.register(f"chat{i}", ["go"])
    assert len(store._ops._slots) == 256
    monkeypatch.setattr(button_picks, "MAX_CHATS", 0)
    store2 = ButtonPickStore()
    for i in range(300):
        store2.register(f"chat{i}", ["go"])
    assert len(store2._ops._slots) == 300


def test_command_claims_zero_keeps_all(monkeypatch):
    from nomorals.agents.partner import command_claims
    from nomorals.agents.partner.command_claims import CommandClaimLedger

    ledger = CommandClaimLedger()
    for i in range(1100):
        ledger.record_answer(f"key{i}", surface="s")
    assert len(ledger._answers) == 1024
    monkeypatch.setattr(command_claims, "MAX_KEYS", 0)
    for i in range(1100, 2200):
        ledger.record_answer(f"key{i}", surface="s")
    assert len(ledger._answers) == 2124


def test_reply_claims_zero_keeps_all(monkeypatch):
    from nomorals.agents.partner import reply_claims
    from nomorals.agents.partner.reply_claims import ReplyClaimLedger

    ledger = ReplyClaimLedger()
    for i in range(1100):
        ledger.claim(f"key{i}")
    assert len(ledger._claims) == 1024
    monkeypatch.setattr(reply_claims, "MAX_KEYS", 0)
    for i in range(1100, 2200):
        ledger.claim(f"key{i}")
    assert len(ledger._claims) == 2124


def test_owner_replies_zero_keeps_all(monkeypatch):
    from nomorals.agents.partner import owner_replies
    from nomorals.agents.partner.owner_replies import OwnerReplyLedger

    ledger = OwnerReplyLedger()
    for i in range(600):
        ledger.record_owner_reply(f"chat{i}", reply_to=f"m{i}")
    assert len(ledger._chats) == 512
    monkeypatch.setattr(owner_replies, "MAX_CHATS", 0)
    for i in range(600, 700):
        ledger.record_owner_reply(f"chat{i}", reply_to=f"m{i}")
    assert len(ledger._chats) == 612
    ledger2 = OwnerReplyLedger()
    for i in range(300):
        ledger2.record_owner_reply("one", reply_to=f"m{i}")
    assert len(ledger2._chats["one"][1]) == 256
    monkeypatch.setattr(owner_replies, "MAX_TARGETS", 0)
    ledger3 = OwnerReplyLedger()
    for i in range(300):
        ledger3.record_owner_reply("one", reply_to=f"m{i}")
    assert len(ledger3._chats["one"][1]) == 300


def test_runtime_env_list_zero_shows_all(monkeypatch):
    from nomorals.agents.partner import runtime_env
    from nomorals.agents.partner.runtime_env import RuntimeEnvMixin

    mixin = RuntimeEnvMixin()
    for i in range(70):
        monkeypatch.setenv(f"NM_T24_TEST_{i:02d}", "v")
    out = mixin._control_env("list NM_T24_TEST_", "chat")
    assert "and 10 more" in out
    monkeypatch.setattr(runtime_env, "_LIST_CAP", 0)
    out = mixin._control_env("list NM_T24_TEST_", "chat")
    assert "more" not in out
    assert "NM_T24_TEST_69" in out


def test_runtime_expression_caption_zero_keeps_text(monkeypatch):
    from nomorals.agents.partner import runtime_expression
    from nomorals.agents.partner.runtime_expression import RuntimeExpressionMixin

    mixin = RuntimeExpressionMixin()
    captured: dict[str, str] = {}

    def fake_fire(message, moment, caption="", buttons=None):
        captured["caption"] = caption
        return {"sent": True}

    mixin._fire_expression = fake_fire
    text = "verdict " * 150  # 1200 chars
    assert mixin._admin_theatre(None, "moment", text) == text
    assert captured["caption"] == ""
    monkeypatch.setattr(runtime_expression, "_ADMIN_CAPTION_MAX", 0)
    assert mixin._admin_theatre(None, "moment", text) == ""
    assert captured["caption"] == text


def test_runtime_fonts_search_zero_shows_all(monkeypatch):
    from nomorals.agents.partner import runtime_fonts
    from nomorals.agents.partner.runtime_fonts import RuntimeFontsMixin

    mixin = RuntimeFontsMixin()
    fams = [SimpleNamespace(name=f"Fam{i}", category="serif",
                            faces=[1, 2], tier="core")
            for i in range(30)]
    fake_lib = SimpleNamespace(
        stats=lambda: {"tiers": [{"tier": "pack", "stocked": True,
                                  "families": 30, "files": 30}],
                       "families": 30, "faces": 60, "categories": {}},
        search=lambda _q: list(fams))
    mixin._fonts_library = lambda: fake_lib
    out = mixin._control_fonts("fonts", "search fam")
    assert "first 24 shown" in out
    assert "Fam29" not in out
    monkeypatch.setattr(runtime_fonts, "_LIST_CAP", 0)
    out = mixin._control_fonts("fonts", "search fam")
    assert "first 24 shown" not in out
    assert "Fam29" in out


def test_runtime_makers_bible_zero_shows_all(monkeypatch):
    from nomorals.agents.partner import runtime_makers
    from nomorals.agents.partner.runtime_makers import RuntimeMakersMixin

    mixin = RuntimeMakersMixin()
    verses = [{"verse": f"Gen 1:{i}", "text": f"verse {i}"}
              for i in range(50)]
    fake_service = SimpleNamespace(
        bible=lambda _t: {"ok": True, "verses": verses,
                          "reference": "Gen 1", "translation": "KJV",
                          "source": "test"})
    mixin._makers_service = lambda: fake_service
    out = mixin._makers_bible("Gen 1")
    assert "verse 49" not in out
    assert "more verses" in out
    monkeypatch.setattr(runtime_makers, "_BIBLE_VERSE_CAP", 0)
    out = mixin._makers_bible("Gen 1")
    assert "verse 49" in out
    assert "more verses" not in out


def test_pumpdesk_board_limit_clamp_and_zero(monkeypatch):
    from nomorals.agents.pumpdesk import board

    filters, bad = board.parse_board_filters("limit=500")
    assert bad == []
    assert filters["limit"] == 50
    monkeypatch.setattr(board, "MAX_LIMIT", 0)
    filters, bad = board.parse_board_filters("limit=500")
    assert bad == []
    assert filters["limit"] == 500
    # A typed 0 falls through to the default in board_rows/desk.py;
    # only DEFAULT_LIMIT=0 makes the board itself unlimited.
    filters, bad = board.parse_board_filters("limit=0")
    assert bad == []
    assert filters["limit"] == 0


def _fake_pumpdesk_store(n_dossiers: int):
    dossiers = {
        f"mint{i}": {"mint": f"mint{i}", "curve": {}, "attention": {},
                     "dev": {}, "created_at": float(i)}
        for i in range(n_dossiers)}
    return SimpleNamespace(
        dossiers=lambda: dossiers,
        watched_smart=lambda: set(),
        watched_mints=lambda: set(),
        score_params=lambda: None)


def test_pumpdesk_board_rows_zero_shows_all(monkeypatch):
    from nomorals.agents.pumpdesk import board

    store = _fake_pumpdesk_store(15)
    rows, total = board.board_rows(store)
    assert total == 15
    assert len(rows) == 10
    # board_rows' limit defaults to DEFAULT_LIMIT at import time, so
    # 0 must be passed explicitly once the default itself is 0.
    monkeypatch.setattr(board, "DEFAULT_LIMIT", 0)
    rows, total = board.board_rows(store, limit=0)
    assert len(rows) == 15


def test_android_graph_search_zero_returns_all(monkeypatch):
    from nomorals.agents.reverse import android_graph
    from nomorals.agents.reverse.android_graph import search

    graph = {"classes": {
        f"com.example.Foo{i}": {"methods": ["bar"]}
        for i in range(150)}}
    result = search(graph, "foo")
    assert result["class_count"] == 150
    assert len(result["classes"]) == 100
    monkeypatch.setattr(android_graph, "MAX_SAMPLE", 0)
    assert len(search(graph, "foo")["classes"]) == 150


def test_evidence_raw_cap_zero_keeps_all(monkeypatch):
    from nomorals.agents.reverse import evidence
    from nomorals.agents.reverse.evidence import EvidenceStore
    from nomorals.storage.db import Database

    db = Database(":memory:")
    store = EvidenceStore(db)
    ev = store.record(subject_sha256="a" * 64, predicate_type="t",
                      operation="op", provider_id="p",
                      raw_result="x" * 25000)
    assert len(ev.raw_result) == 20000
    monkeypatch.setattr(evidence, "_RAW_CAP", 0)
    ev2 = store.record(subject_sha256="b" * 64, predicate_type="t",
                       operation="op", provider_id="p",
                       raw_result="x" * 25000)
    assert len(ev2.raw_result) == 25000


def _make_tar(n_files: int, size: int = 6) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for i in range(n_files):
            data = b"y" * size
            info = tarfile.TarInfo(f"file{i}.txt")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def test_firmware_extract_caps_zero_extracts_all(monkeypatch, tmp_path):
    from nomorals.agents.reverse import firmware

    data = _make_tar(5)
    dest = tmp_path / "out1"
    out = firmware.extract_native(data, dest, max_files=2,
                                  max_bytes=firmware.MAX_EXTRACT_BYTES)
    assert out["files"] == 2
    assert out["refused"] == "native extraction hit the cap"
    dest2 = tmp_path / "out2"
    monkeypatch.setattr(firmware, "MAX_EXTRACT_FILES", 0)
    out = firmware.extract_native(data, dest2,
                                  max_files=firmware.MAX_EXTRACT_FILES,
                                  max_bytes=firmware.MAX_EXTRACT_BYTES)
    assert out["files"] == 5
    assert out.get("refused") is None
    dest3 = tmp_path / "out3"
    monkeypatch.setattr(firmware, "MAX_EXTRACT_BYTES", 10)
    out = firmware.extract_native(data, dest3,
                                  max_files=firmware.MAX_EXTRACT_FILES,
                                  max_bytes=firmware.MAX_EXTRACT_BYTES)
    assert out["files"] == 1
    dest4 = tmp_path / "out4"
    monkeypatch.setattr(firmware, "MAX_EXTRACT_BYTES", 0)
    out = firmware.extract_native(data, dest4,
                                  max_files=firmware.MAX_EXTRACT_FILES,
                                  max_bytes=firmware.MAX_EXTRACT_BYTES)
    assert out["files"] == 5


def test_firmware_inventory_zero_lists_all(monkeypatch, tmp_path):
    from nomorals.agents.reverse import firmware

    root = tmp_path / "tree"
    root.mkdir()
    for i in range(600):
        (root / f"f{i}.txt").write_text("x")
    inv = firmware.build_inventory(root)
    assert len(inv["files_listed"]) == 500
    assert inv["listing_capped"] is True
    monkeypatch.setattr(firmware, "MAX_INVENTORY_LISTED", 0)
    inv = firmware.build_inventory(root)
    assert len(inv["files_listed"]) == 600
    assert inv["listing_capped"] is False


def test_skill_distillation_draft_zero_keeps_all(monkeypatch):
    from nomorals.agents import skill_distillation
    from nomorals.agents.skill_distillation import _parse_draft

    workflow = "step " * 1200  # 6000 chars
    text = (f"NAME: Distill Test\nDESCRIPTION: a test skill\n"
            f"TOOLS: tool1\nWORKFLOW:\n{workflow}")
    draft = _parse_draft(text)
    assert len(draft.workflow) == 4000
    monkeypatch.setattr(skill_distillation, "MAX_DRAFT_CHARS", 0)
    draft = _parse_draft(text)
    assert draft.workflow == workflow.strip()


def test_skill_proving_test_zero_keeps_all(monkeypatch):
    from nomorals.agents import skill_proving
    from nomorals.agents.skill_proving import generate_test

    draft = SimpleNamespace(name="s", description="d",
                            tools=["t"], workflow="w")
    long_test = "def test_long():\n    " + "assert True\n    " * 1000

    def llm_fn(_prompt):
        return long_test

    out = generate_test(draft, llm_fn=llm_fn)
    assert len(out) == 8000
    monkeypatch.setattr(skill_proving, "MAX_TEST_CHARS", 0)
    assert generate_test(draft, llm_fn=llm_fn) == long_test.strip()


def test_watcher_history_zero_unbounded():
    from nomorals.agents.watcher import WatchLoop

    assert WatchLoop(SimpleNamespace())._history.maxlen == 100
    assert WatchLoop(SimpleNamespace(),
                     history_limit=0)._history.maxlen is None


def test_watchers_store_zero_keeps_all(monkeypatch):
    from nomorals.agents import watchers
    from nomorals.agents.watchers import WatcherStore
    from nomorals.storage.db import Database

    db = Database(":memory:")
    db.execute(
        "CREATE TABLE watcher_checks ("
        "id TEXT PRIMARY KEY, watcher_id TEXT NOT NULL, "
        "checked_at REAL NOT NULL DEFAULT 0, "
        "changed INTEGER NOT NULL DEFAULT 0, "
        "summary TEXT NOT NULL DEFAULT '', "
        "value_hash TEXT NOT NULL DEFAULT '')")
    store = WatcherStore(db)
    for i in range(60):
        store.record_check("w", changed=False, summary="s",
                           value_hash=f"h{i}")
    assert len(store.check_history("w")) == 50
    # Pruning already dropped 10 at insert time, so 0 here returns
    # the 50 that survived; the unbounded part is proven below.
    assert len(store.check_history("w", limit=0)) == 50
    monkeypatch.setattr(watchers, "HISTORY_CAP", 0)
    for i in range(60, 120):
        store.record_check("w", changed=False, summary="s",
                           value_hash=f"h{i}")
    assert len(store.check_history("w", limit=0)) == 110


# ── enforcement: 0 lifts the limit (research) ────────────────────────

def _dev_query():
    from nomorals.research.dev_answer import DevQuery

    return DevQuery(question="how do I sort a list in python")


def test_dev_answer_sentences_zero_picks_all(monkeypatch):
    from nomorals.research import dev_answer
    from nomorals.research.dev_answer import _extractive_answer

    snippet = " ".join(
        f"Step {j} sorts the list in python well." for j in range(10))
    hits = [{"title": "Doc", "snippet": snippet}]
    answer = _extractive_answer(_dev_query(), hits, [])
    assert answer.count("[") == 6
    monkeypatch.setattr(dev_answer, "MAX_SENTENCES", 0)
    answer = _extractive_answer(_dev_query(), hits, [])
    assert answer.count("[") == 10


def _fake_dev_search(n_hits: int):
    hits = []
    for i in range(n_hits):
        hits.append(SimpleNamespace(
            provenance={"url": f"https://example.com/doc{i}"},
            score=1.0, title=f"Doc {i}",
            snippet=f"```python\nprint({i})\n```",
            source="test"))
    return SimpleNamespace(hits=hits, sources_searched=["test"],
                           sources_skipped={})


def _fake_dev_store():
    return SimpleNamespace(get=lambda _aid: None,
                           save=lambda _rec: None)


def test_dev_answer_code_blocks_and_limit_zero(monkeypatch):
    from nomorals.research import dev_answer
    from nomorals.research.dev_answer import answer_dev_question

    record = answer_dev_question(
        None, "how do I sort a list in python",
        store=_fake_dev_store(),
        search_fn=lambda _q, **_k: _fake_dev_search(5),
        pack=([], {}))
    assert len(record["code_blocks"]) == 3
    assert len(record["citations"]) == 5
    monkeypatch.setattr(dev_answer, "MAX_CODE_BLOCKS", 0)
    record = answer_dev_question(
        None, "how do I sort a list in python",
        store=_fake_dev_store(),
        search_fn=lambda _q, **_k: _fake_dev_search(5),
        pack=([], {}))
    assert len(record["code_blocks"]) == 5
    # Explicit 0 ranks everything the search returned (the
    # [:limit] site this slice fixed: [:0] used to rank nothing).
    record = answer_dev_question(
        None, "how do I sort a list in python", limit=0,
        store=_fake_dev_store(),
        search_fn=lambda _q, **_k: _fake_dev_search(8),
        pack=([], {}))
    assert len(record["citations"]) == 8


def _fake_openalex_payload(n: int):
    return {"results": [
        {"title": f"Paper {i}", "id": f"https://openalex.org/W{i}",
         "doi": "", "publication_year": 2024, "cited_by_count": i,
         "abstract_inverted_index": {}, "authorships": [],
         "primary_location": {}, "type": "article"}
        for i in range(n)]}


def test_extraction_limit_zero_fetches_per_source_cap(monkeypatch):
    from nomorals.research import extraction
    from nomorals.research.extraction import _per_page, retrieve_papers

    def fake_json(_url, **_k):
        return _fake_openalex_payload(30)

    papers, _notes = retrieve_papers("test", fetch_json=fake_json,
                                     sources=("openalex",))
    assert len(papers) == 10
    papers, _notes = retrieve_papers("test", fetch_json=fake_json,
                                     sources=("openalex",), limit=0)
    assert len(papers) == 25
    # A large limit fetches the whole payload; MAX_PER_SOURCE only
    # bounds the per-page the API is asked for, so prove that on
    # the URL itself.
    seen_urls: list[str] = []

    def capturing_json(url, **_k):
        seen_urls.append(url)
        return _fake_openalex_payload(30)

    papers, _notes = retrieve_papers("test", fetch_json=capturing_json,
                                     sources=("openalex",), limit=500)
    assert len(papers) == 30
    assert "per_page=25" in seen_urls[-1]
    monkeypatch.setattr(extraction, "MAX_PER_SOURCE", 0)
    papers, _notes = retrieve_papers("test", fetch_json=capturing_json,
                                     sources=("openalex",), limit=500)
    assert len(papers) == 30
    assert "per_page=200" in seen_urls[-1]
    monkeypatch.setattr(extraction, "MAX_PER_SOURCE", 25)
    assert _per_page(0, 200) == 25
    assert _per_page(500, 200) == 25
    monkeypatch.setattr(extraction, "MAX_PER_SOURCE", 0)
    assert _per_page(0, 200) == 200
    assert _per_page(500, 200) == 200


def test_paper_graph_citing_per_page_zero_asks_api_max():
    from nomorals.research.paper_graph import _fetch_citing

    seen: list[str] = []

    def fake_fetch(url, **_k):
        seen.append(url)
        return {"results": []}

    assert _fetch_citing("W123", 0, fake_fetch) == []
    assert "per-page=50" in seen[-1]
    assert _fetch_citing("W123", 10, fake_fetch) == []
    assert "per-page=10" in seen[-1]


# ── enforcement: 0 lifts the limit (media) ───────────────────────────

def test_feed_claims_zero_shows_all(monkeypatch):
    from nomorals.media.explore import feed

    claims = [{"id": f"c{i}", "standing": "fresh"} for i in range(15)]
    monkeypatch.setattr(feed, "current_claims",
                        lambda _store, now=None: list(claims))
    monkeypatch.setattr(feed, "claim_to_finding",
                        lambda c, _store, **_k: {"claim": c["id"]})
    store = SimpleNamespace()
    assert len(feed.claims_as_findings(store)) == 10
    assert len(feed.claims_as_findings(store, limit=0)) == 15


def test_feed_exemplars_zero_shows_all(monkeypatch):
    from nomorals.media.explore import feed

    evidence = [{"title": f"E{i}", "url": "https://example.com",
                 "instrument": "test"} for i in range(8)]
    store = SimpleNamespace(
        candidate=lambda _k: {"evidence": evidence},
        observations=lambda limit=10000: [])
    claim = {"backing": {"candidate_key": "k"}}
    assert len(feed.claim_exemplars(store, claim)) == 5
    monkeypatch.setattr(feed, "_MAX_EXEMPLARS", 0)
    assert len(feed.claim_exemplars(store, claim)) == 8


def test_lyrics_cache_zero_is_unbounded(monkeypatch):
    from nomorals.media import lyrics
    from nomorals.media.lyrics import LyricsResult, fetch_lyrics

    monkeypatch.setattr(lyrics, "_cache", {})
    monkeypatch.setattr(
        lyrics, "_CHAIN",
        [("fake", None,
          lambda t, a: LyricsResult(ok=True, title=t, artist=a,
                                   plain_lines=["la"]), False)])
    monkeypatch.setattr(lyrics, "_CACHE_MAX", 3)
    for i in range(5):
        fetch_lyrics(f"Song {i}", "Artist")
    assert len(lyrics._cache) == 3
    monkeypatch.setattr(lyrics, "_CACHE_MAX", 0)
    for i in range(5, 10):
        fetch_lyrics(f"Song {i}", "Artist")
    assert len(lyrics._cache) == 8


def test_music_card_title_zero_keeps_whole(monkeypatch):
    from nomorals.media import music_card
    from nomorals.media.music_card import render_music_text_card

    long_title = "A" * 100
    assert "…" in render_music_text_card(long_title, "Artist")
    monkeypatch.setattr(music_card, "_TITLE_MAX", 0)
    rendered = render_music_text_card(long_title, "Artist")
    assert "…" not in rendered
    assert "𝒜" in rendered


def test_play_album_api_limit_and_search_zero(monkeypatch):
    from nomorals.media import play_album
    from nomorals.media.play_album import _api_limit, search_albums

    assert _api_limit(0, 200) == 200
    assert _api_limit(50, 200) == 50
    # No clamp: the cap wins when set, even above the API max.
    assert _api_limit(500, 200) == 500

    def fake_fetcher(url):
        if "itunes.apple.com" not in url:
            return "{}"
        rows = [{"wrapperType": "collection",
                 "collectionName": f"Album {i}",
                 "artistName": "Test Artist",
                 "collectionId": str(i), "trackCount": 10,
                 "releaseDate": "2020-01-01T00:00:00Z"}
                for i in range(60)]
        return json.dumps({"results": rows})

    assert len(search_albums("Test Artist", fetcher=fake_fetcher)) == 50
    # search_albums' limit defaults to _ALBUM_SEARCH_LIMIT at import
    # time, so 0 must be passed explicitly once the default is 0.
    monkeypatch.setattr(play_album, "_ALBUM_SEARCH_LIMIT", 0)
    assert len(search_albums("Test Artist", fetcher=fake_fetcher,
                             limit=0)) == 60


def test_scam_caps_zero_means_no_truncation(monkeypatch):
    from nomorals.scam.signals import assess

    long_text = "x" * 5000
    result = assess(long_text, max_text_chars=10)
    assert any("truncated" in r for r in result["reasons"])
    result = assess(long_text, max_text_chars=0)
    assert not any("truncated" in r for r in result["reasons"])
    monkeypatch.setenv("NM_SCAM_MAX_TEXT_CHARS", "10")
    result = assess(long_text)
    assert any("truncated" in r for r in result["reasons"])
    monkeypatch.setenv("NM_SCAM_MAX_TEXT_CHARS", "0")
    result = assess(long_text)
    assert not any("truncated" in r for r in result["reasons"])


# ── exclusion list (probed, with evidence) ───────────────────────────

EXCLUDED_HARDCODED: tuple[tuple[str, str, str], ...] = (
    # (file, constant, the env key this slice would have used)
    # weight / tuning thresholds, not bounds: 0 forces the weight to
    # zero or clamps everything to the minimum, it lifts nothing.
    ("nomorals/research/consensus.py", "MAX_WEIGHT",
     "NM_RESEARCH_CONSENSUS_MAX_WEIGHT"),
    ("nomorals/media/dj_engine.py", "_TASTE_W_MAX",
     "NM_MEDIA_DJ_TASTE_W_MAX"),
    ("nomorals/media/photo_editor/effects.py", "STROKE_CHAMFER_MAX",
     "NM_MEDIA_PHOTO_STROKE_CHAMFER_MAX"),
    # a format/design bound: 0 would reject every input.
    ("nomorals/media/textures/tiles.py", "MAX_COMPS",
     "NM_MEDIA_TILES_MAX_COMPS"),
    # timeouts / durations, not caps (slice-21 precedent).
    ("nomorals/media/play_album.py", "_FETCH_TIMEOUT",
     "NM_MEDIA_PLAY_ALBUM_FETCH_TIMEOUT"),
    ("nomorals/media/sources.py", "_HTTP_TIMEOUT",
     "NM_MEDIA_SOURCES_HTTP_TIMEOUT"),
    ("nomorals/media/spotify_meta.py", "_HTTP_TIMEOUT",
     "NM_MEDIA_SPOTIFY_HTTP_TIMEOUT"),
    ("nomorals/media/edit_engine/render3d_rust.py", "_PROVISION_TIMEOUT",
     "NM_MEDIA_RENDER3D_PROVISION_TIMEOUT"),
    ("nomorals/media/picklist.py", "PICK_TTL",
     "NM_MEDIA_PICKLIST_PICK_TTL"),
    ("nomorals/media/picklist.py", "PICK_TOMBSTONE_TTL",
     "NM_MEDIA_PICKLIST_PICK_TOMBSTONE_TTL"),
)

# Env keys that exist in _ENV_MAP but are thresholds, durations,
# fractions, tick counts, modes or ranking params — not caps — so
# they stay unregistered (slice-22 precise-scan remainder).
EXCLUDED_ENV_KEYS: tuple[str, ...] = (
    # RESOURCE throttles (pressure fractions / percentages / thresholds)
    "NM_RESOURCE_CPU_THROTTLE", "NM_RESOURCE_CPU_CRITICAL",
    "NM_RESOURCE_MEM_THROTTLE", "NM_RESOURCE_MEM_CRITICAL",
    "NM_RESOURCE_DISK_THROTTLE", "NM_RESOURCE_DISK_CRITICAL",
    "NM_RESOURCE_BATTERY_MIN", "NM_RESOURCE_BATTERY_THROTTLE",
    "NM_RESOURCE_THERMAL_WARM_C", "NM_RESOURCE_THERMAL_HOT_C",
    "NM_RESOURCE_MAX_PRESSURE", "NM_RESOURCE_RESERVE_PCT",
    "NM_RESOURCE_RESERVE_MIN_MB", "NM_RESOURCE_CALM_SECONDS",
    "NM_RESOURCE_UP_TICKS", "NM_RESOURCE_STEAL_WARN",
    "NM_RESOURCE_STEAL_CRITICAL", "NM_RESOURCE_PSI_MEM_WARN",
    "NM_RESOURCE_PSI_MEM_FULL_CRIT", "NM_RESOURCE_METERED",
    # SCAM thresholds and modes (matched-weight thresholds, not bounds)
    "NM_SCAM_REVIEW_AT", "NM_SCAM_SUSPICIOUS_AT",
    "NM_SCAM_OVERLAP_AT", "NM_SCAM_THRESHOLD_MODE",
    "NM_SCAM_LINK_MODE",
    # RETRIEVAL ranking params / vector sizing, not bounds (slice 22)
    "NM_RETRIEVAL_MMR_LAMBDA", "NM_RETRIEVAL_RRF_K",
    "NM_RETRIEVAL_BM25_K1", "NM_RETRIEVAL_BM25_B",
    "NM_RETRIEVAL_HASH_DIM",
)


def test_excluded_hardcoded_are_not_registered():
    keys = {s.env_key for s in registered_caps()}
    for _path, _name, would_be_key in EXCLUDED_HARDCODED:
        assert would_be_key not in keys, would_be_key
    for key in EXCLUDED_ENV_KEYS:
        assert key not in keys, key


def test_excluded_hardcoded_still_exist():
    """The exclusions are live code, not dead names: every excluded
    constant is still defined with its probed value."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    for path, name, _key in EXCLUDED_HARDCODED:
        text = (root / path).read_text()
        assert re.search(rf"^{name}\s*(?::[^=]+)?=", text, re.M), path
