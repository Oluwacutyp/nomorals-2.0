"""Wave 13D: department-learning REAL wiring for maps/memory/os/
social/games/wisdom + full books/craftlibs department surfaces.

Every assertion proves an outcome landed in the shared
``core.department_learning`` ledger under its TRUE label at a real
success/failure point — not keyword presence:

- maps: geocode/reverse miss, pack_verify failure, failure shim
- memory: remember/recall hit+miss/forget, remember_many index=False
  bug (silently ignored; now honored)
- os: kernel start/stop, service start/stop, supervisor refusal =
  denied (access path), restart recovery = success
- social: connect, publish success, quota/auth = denied, schedule
  = pending (never success)
- games: start success/unknown failure/lobby pending, fenced stale
  + not-turn denied, move applied
- wisdom: ask miss, ingest_text success, search answered-empty = []
  (bug: raised "every backend failed" with no failures), all-down
  search = errored
- failure ledgers (memory/social/games/os + maps/wisdom shims)
  teach errored; label="denied"/"success" teach their true label
- books/craftlibs: full tool surface dispatch, unknown = honest
  failure recorded

Isolated: tmp NM_HOME, in-memory DBs, fake adapters/HTTP. No
network, no credentials, no real traffic.
"""
from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from nomorals.core import department_learning as dl


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    dl.configure(home=str(tmp_path))
    yield tmp_path
    dl.configure(home="")


def counts(dept: str) -> dict:
    dl.flush(timeout=10.0)
    return dl.department_learning_stats(dept)["counts"]


def action(dept: str, name: str) -> dict:
    dl.flush(timeout=10.0)
    stats = dl.department_learning_stats(dept)
    for entry in stats["actions"]:
        if entry["action"] == name:
            return entry
    return {"action": name, "successes": 0, "failures": 0,
            "denied": 0, "last_label": ""}


def _db():
    from nomorals.storage.db import Database
    db = Database(":memory:")
    db.migrate()
    return db


# ---------------------------------------------------------------------------
# Standalone proofs: each department module, true labels land.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("dept", ["maps", "memory", "os", "social",
                                  "games", "wisdom"])
def test_learning_standalone_proof(home, dept):
    import importlib
    module = importlib.import_module(f"nomorals.{dept}.learning")
    proof = module.standalone_proof()
    assert proof["ok"] is True, proof
    assert proof["delta"] == {"success": 1, "errored": 1,
                              "denied": 1, "permission": 1}
    # permission is never success; denied is access-path only
    stats = dl.department_learning_stats(dept)
    assert stats["successes"] == 1
    assert stats["failures"] == 1  # errored only
    assert stats["access"]["denied"] == 1
    assert module.qa_self_check()["ok"] is True
    assert module.learning_stats()["stats"]["department"] == dept


def test_record_outcome_hot_path_is_fast(home):
    """Learning must not slow hot paths: in-memory + batched queue."""
    from nomorals.games.learning import record_outcome
    started = time.perf_counter()
    for _ in range(2000):
        record_outcome("game_move", True, detail="move applied")
    elapsed = time.perf_counter() - started
    assert elapsed < 2.0, f"2000 records took {elapsed:.2f}s"
    assert counts("games")["success"] == 2000


# ---------------------------------------------------------------------------
# Failure ledgers teach (all six departments).
# ---------------------------------------------------------------------------

def test_failure_ledgers_teach_true_labels(home):
    from nomorals.games import engine_failures, failures as gfail
    from nomorals.maps import failures as mapfail
    from nomorals.memory import failures as memfail
    from nomorals.os import resources_failures as osfail
    from nomorals.social import failures as socfail
    from nomorals.wisdom import failures as wisfail

    memfail.record_failure("memory.probe", RuntimeError("boom"))
    socfail.record_failure("social.probe", RuntimeError("boom"))
    gfail.record_failure("games.probe", RuntimeError("boom"))
    engine_failures.record_failure("games.engine_probe",
                                   RuntimeError("boom"))
    osfail.record_failure("os.probe", RuntimeError("boom"))
    mapfail.record_failure("maps.probe", RuntimeError("boom"))
    wisfail.record_failure("wisdom.probe", RuntimeError("boom"))
    # protective hold = denied; recovery = success, never failure
    memfail.record_failure("memory.hold", RuntimeError("held"),
                           label="denied")
    memfail.record_failure("memory.recovered", RuntimeError("back"),
                           label="success")

    for dept in ("memory", "social", "os", "maps", "wisdom"):
        assert counts(dept)["errored"] == 1, dept
    assert counts("games")["errored"] == 2
    mem = counts("memory")
    assert mem["denied"] == 1 and mem["success"] == 1


# ---------------------------------------------------------------------------
# Maps
# ---------------------------------------------------------------------------

def test_maps_geocode_reverse_pack_outcomes(home, tmp_path):
    from nomorals.maps.gazetteer import Gazetteer
    from nomorals.maps.packs import verify_pack_dir

    gaz = Gazetteer(tmp_path / "packs")
    result = gaz.search("nowhere-at-all-xyz")
    assert result.candidates == ()
    rev = gaz.reverse(0.0, 0.0)
    assert rev.candidates == ()
    with pytest.raises(Exception):
        verify_pack_dir(tmp_path / "no-pack")

    assert action("maps", "geocode")["failures"] == 1
    assert action("maps", "reverse_geocode")["failures"] == 1
    assert action("maps", "pack_verify")["failures"] == 1
    assert counts("maps")["success"] == 0


# ---------------------------------------------------------------------------
# Memory
# ---------------------------------------------------------------------------

def test_memory_outcomes_and_remember_many_index_bug(home):
    from nomorals.memory import MemoryManager

    ctx = SimpleNamespace(db=_db(), settings=None, router=None)
    mgr = MemoryManager(ctx, vector_backend="legacy")

    miss = mgr.recall("zzzqqq nonexistent topic xyzzy")
    assert len(miss.records) == 0  # empty store: honest miss
    rid = mgr.remember("Stephanie prefers API keys over OAuth",
                       kind="fact")
    assert rid
    assert mgr.remember("   ") == ""
    hits = mgr.recall("API keys OAuth")
    assert len(hits.records) >= 1
    assert mgr.forget(rid) == 1
    assert mgr.forget("no-such-id") == 0

    # Bug fixed: remember_many(index=False) was silently ignored
    # (always embedded + indexed). Now it must not embed at all.
    def _boom(texts):
        raise AssertionError("embed_many called despite index=False")
    mgr.embedder.embed_many = _boom
    ids = mgr.remember_many([("bulk one", "fact"),
                             ("bulk two", "fact")], index=False)
    assert len(ids) == 2

    assert action("memory", "remember")["successes"] == 1
    assert action("memory", "remember")["failures"] == 1
    assert action("memory", "recall")["successes"] >= 1
    assert action("memory", "forget")["successes"] == 1
    assert action("memory", "forget")["failures"] == 1
    assert action("memory", "remember_many")["successes"] == 1


# ---------------------------------------------------------------------------
# OS
# ---------------------------------------------------------------------------

def test_os_kernel_and_service_outcomes(home):
    from nomorals.core.events import EventBus
    from nomorals.os.kernel import OSKernel
    from nomorals.os.services import ServiceRegistry

    registry = ServiceRegistry()
    registry.register("probe", lambda: SimpleNamespace(),
                      autostart=True)
    registry.start_service("probe")
    assert registry.stop_service("probe") is True
    # owner-stopped: supervisor restart is denied, not incompetence
    with pytest.raises(RuntimeError):
        registry.restart("probe", supervisor=True)
    with pytest.raises(Exception):
        registry.start_service("no-such-service")

    kernel = OSKernel(bus=EventBus())
    kernel.start()
    assert kernel.started
    kernel.stop()
    kernel._record_restart("probe", 1, True, "")
    kernel._record_restart("probe", 2, False, "still down")
    kernel._journal_gave_up("probe", 5)

    assert action("os", "service_start")["successes"] >= 1
    assert action("os", "service_start")["failures"] == 1
    assert action("os", "service_stop")["successes"] >= 1
    assert action("os", "service_restart")["denied"] == 1
    assert action("os", "kernel_start")["successes"] == 1
    assert action("os", "kernel_stop")["successes"] == 1
    assert action("os", "supervise_restart")["successes"] == 1
    assert action("os", "supervise_restart")["failures"] == 1
    assert counts("os")["stale"] == 1  # gave up = stale failure


# ---------------------------------------------------------------------------
# Social
# ---------------------------------------------------------------------------

def test_social_publish_true_labels(home):
    from nomorals.social.base import (ERROR_AUTH, PlatformAdapter,
                                      PostResult)
    from nomorals.social.manager import SocialManager

    class _Ok(PlatformAdapter):
        name = "okplat"
        def post(self, account, content, **kw):
            return PostResult(platform=self.name, ok=True,
                              external_id="1")

    class _Auth(PlatformAdapter):
        name = "authplat"
        def post(self, account, content, **kw):
            return PostResult(platform=self.name, ok=False,
                              error="bad token",
                              error_code=ERROR_AUTH)

    ctx = SimpleNamespace(db=_db(), tools=None, extras={})
    mgr = SocialManager(ctx, adapters={"okplat": _Ok(),
                                       "authplat": _Auth()},
                        enforce_policy=False)
    mgr.connect("okplat", "@me")
    with pytest.raises(Exception):
        mgr.connect("okplat", "@me")  # duplicate
    mgr.connect("authplat", "@me")

    outcome = mgr.publish("hello", platforms=["okplat", "authplat"])
    assert len(outcome.posted) == 1 and len(outcome.failed) == 1
    row_id = mgr.schedule("later", "okplat", "@me",
                          at=time.time() + 3600)
    assert row_id

    assert action("social", "connect")["successes"] == 2
    assert action("social", "connect")["failures"] == 1
    pub = action("social", "publish_one")
    assert pub["successes"] == 1
    assert pub["denied"] == 1  # auth block = access path
    assert pub["failures"] == 0
    # queued is pending, never success
    assert counts("social")["pending"] == 1
    assert action("social", "schedule")["successes"] == 0


# ---------------------------------------------------------------------------
# Games
# ---------------------------------------------------------------------------

def test_games_start_move_fenced_outcomes(home):
    from nomorals.games.engine import GameEngine
    from nomorals.games.players import Player

    sent: list[str] = []
    engine = GameEngine(SimpleNamespace(db=_db()),
                        send=lambda chat, text: sent.append(text))
    ada = Player.from_sender("telegram", "456", "Ada")
    with pytest.raises(ValueError):
        engine.start("telegram:1", "no-such-game", ada)
    room, _msgs = engine.start("telegram:1", "wordchain", ada)
    assert room is not None
    # fenced: stale revision and out-of-turn/not-seated are denied
    stale = engine.move_fenced("telegram:1", "elephant", ada,
                               revision=room.revision + 99)
    assert stale.status == "stale"
    stranger = Player.from_sender("telegram", "999", "Eve")
    denied = engine.move_fenced("telegram:1", "elephant", stranger,
                                revision=room.revision)
    assert denied.status in ("not_player", "not_turn")

    assert action("games", "game_start")["successes"] == 1
    assert action("games", "game_start")["failures"] == 1
    assert counts("games")["stale"] == 1
    assert action("games", "game_move_fenced")["denied"] == 1
    engine.shutdown()


# ---------------------------------------------------------------------------
# Wisdom
# ---------------------------------------------------------------------------

def test_wisdom_ask_ingest_search_outcomes(home, tmp_path):
    from nomorals.wisdom import ArchiveIngestor, IngestError
    from nomorals.wisdom.keeper import WisdomKeeper

    ctx = SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=str(tmp_path)))
    keeper = WisdomKeeper(ctx)
    ans = keeper.ask("zzzqqq nothing in the corpus xyzzy")
    assert ans.passages == []

    ing = ArchiveIngestor(ctx)
    ing._robots = SimpleNamespace(allowed=lambda *a, **k: True)
    # answered-empty backends: honest [], NOT "every backend failed"
    ing._search_gutendex = lambda q, t, m: []
    results = ing.search("obscure text", sources=("gutendex",))
    assert results == []
    # every backend down: errored + raises
    def _down(q, t, m):
        raise IngestError(q, "backend down")
    ing._search_gutendex = _down
    with pytest.raises(IngestError):
        ing.search("obscure text", sources=("gutendex",))

    assert action("wisdom", "ask")["failures"] == 1
    search = action("wisdom", "search")
    assert search["failures"] == 2  # miss + errored
    assert counts("wisdom")["errored"] >= 1


def test_wisdom_ingest_text_success(home, tmp_path):
    from nomorals.wisdom import ArchiveIngestor

    ctx = SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=str(tmp_path)))
    ing = ArchiveIngestor(ctx)
    # register a seed entry then ingest direct text through keeper
    # corpus path used by ingest_text
    from nomorals.wisdom.corpus import ManifestEntry
    entry = ManifestEntry.from_dict({
        "slug": "probe-text", "title": "Probe", "tradition": "test",
        "canon_status": "esoteric", "translator": "",
        "source_url": "https://example.com/probe.txt",
        "license": "public-domain"})
    ing.corpus.register(entry)
    ing.ingest_text("probe-text",
                    "# Probe\n\n" + "wisdom probe passage. " * 40)
    assert action("wisdom", "ingest_text")["successes"] == 1


# ---------------------------------------------------------------------------
# Books + craftlibs full surfaces
# ---------------------------------------------------------------------------

class _Registry:
    def __init__(self):
        self.tools = {}

    def register(self, name, **kwargs):
        def deco(fn):
            self.tools[name] = fn
            return fn
        return deco


def test_books_department_full_surface(home):
    from nomorals.books.department import TOOL_SPEC, run_books_department
    from nomorals.tools.books_department import register

    registry = _Registry()
    register(registry)
    tool = registry.tools["books_department"]
    for act in TOOL_SPEC["actions"]:
        out = tool(act)
        assert out["ok"] is True, (act, out)
        assert out["action"] == act
    with pytest.raises(ValueError):
        run_books_department("nope")
    # dispatch outcomes recorded, unknown recorded as errored
    assert counts("books")["success"] >= len(TOOL_SPEC["actions"])
    assert counts("books")["errored"] >= 1


def test_craftlibs_department_full_surface(home):
    from nomorals.tools.craftlibs_department import ACTIONS, register

    registry = _Registry()
    register(registry)
    tool = registry.tools["craftlibs_department"]
    for act in ACTIONS:
        if act == "batch":
            continue  # covered below with explicit args
        out = tool(act)
        assert out["ok"] is True, (act, out)
    batch = tool("batch", "[]")
    assert batch["ok"] is True
    unknown = tool("nope")
    assert unknown["ok"] is False
    assert set(ACTIONS) <= set(unknown["actions"])
    assert counts("craftlibs")["success"] >= len(ACTIONS)
