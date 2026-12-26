"""Memory governance: H-32 (weights/trust) + H-33 (tombstones) regressions.

Before-state (verified live on 7b4649f): tune_weights({lexical:1000,...})
zeroed every other weight, tune_weights(inf) poisoned weights with nan,
infer_trust("clitool-evil")/unknown/empty all minted TRUSTED, and
consolidate() deleted 6/6 episodes with memory_archive empty and no
tombstone table. The granular memory_recall tool returned text="" and
memory_update could never find a record by id. The memory-maintenance
job was never registered and its maintain action did not exist.
"""

from __future__ import annotations

import math
import time

import pytest

from nomorals.core.config import MemorySettings
from nomorals.memory import MemoryManager
from nomorals.memory.base import TRUSTED, UNTRUSTED, infer_trust, trust_reason
from nomorals.storage.db import Database


class _Ctx:
    def __init__(self, db, settings=None):
        self.db = db
        self.settings = settings
        self.router = None


class _Settings:
    def __init__(self, **kw):
        self.memory = MemorySettings(**kw)
        self.embedding = None


@pytest.fixture()
def memory():
    db = Database(":memory:")
    db.migrate()
    mgr = MemoryManager(_Ctx(db), vector_backend="legacy")
    yield mgr
    db.close()


def _mgr(**kw):
    db = Database(":memory:")
    db.migrate()
    return MemoryManager(_Ctx(db, _Settings(**kw)), vector_backend="legacy"), db


# ── H-32: weights ────────────────────────────────────────────────────────

def test_tune_weights_bounded_and_step_limited(memory):
    out = memory.tune_weights(
        {"lexical": 1000, "semantic": 0, "recency": 0, "importance": 0},
        actor="reflector", reason="test")
    assert all(0.02 - 1e-6 <= v <= 0.70 + 1e-6 for v in out.values())
    assert abs(sum(out.values()) - 1.0) < 1e-4
    assert out["lexical"] > 0.15  # moved, but not to 1.0


def test_tune_weights_rejects_non_finite(memory):
    before = dict(memory.weights)
    detail = memory.tune_weights_detail(
        {"lexical": float("inf"), "semantic": float("nan"),
         "recency": "junk", "bogus": 1.0}, actor="reflector")
    assert detail["ok"]
    assert set(detail["rejected"]) == {"lexical", "semantic", "recency",
                                       "bogus"}
    assert all(math.isfinite(v) for v in memory.weights.values())
    assert memory.weights == before


def test_weight_audit_and_persistence(memory):
    memory.tune_weights({"lexical": 0.3}, actor="reflector",
                        reason="mission failed")
    history = memory.weight_history()
    assert len(history) == 1
    assert history[0]["actor"] == "reflector"
    assert history[0]["before"]["lexical"] == pytest.approx(0.15)
    # persisted: a fresh manager on the same DB loads tuned weights
    again = MemoryManager(_Ctx(memory.db), vector_backend="legacy")
    assert again.weights == memory.weights
    again.reset_weights(actor="test")
    assert again.weights["lexical"] == pytest.approx(0.15, abs=0.01)
    assert len(again.weight_history()) == 2


def test_weight_modes():
    mgr, db = _mgr(weight_mode="frozen")
    detail = mgr.tune_weights_detail({"lexical": 0.9})
    assert not detail["ok"] and mgr.weights["lexical"] == 0.15
    db.close()
    mgr, db = _mgr(weight_mode="unbounded", weight_max_step=0)
    out = mgr.tune_weights({"lexical": 1000, "semantic": 0,
                            "recency": 0, "importance": 0})
    assert out["lexical"] == pytest.approx(1.0)
    db.close()
    mgr, db = _mgr(weight_audit_mode="off")
    mgr.tune_weights({"lexical": 0.3})
    assert mgr.weight_history() == []
    db.close()


# ── H-32: trust ──────────────────────────────────────────────────────────

def test_trust_strict_spoof_shapes():
    assert infer_trust(source="cli") == TRUSTED
    assert infer_trust(source="cli:remember") == TRUSTED
    assert infer_trust(source="clitool-evil") == UNTRUSTED
    assert infer_trust(source="user:command") == TRUSTED
    assert infer_trust(source="user:tool-x") == UNTRUSTED
    assert infer_trust(source="anything-unknown") == UNTRUSTED
    assert infer_trust(source="") == UNTRUSTED
    assert infer_trust(source="tool:browser") == UNTRUSTED
    assert infer_trust(source="consolidation") == TRUSTED
    # legacy mode reproduces the old behaviour exactly
    assert infer_trust(source="clitool-evil", mode="legacy") == TRUSTED
    assert infer_trust(source="", mode="legacy") == TRUSTED
    # explicit / permissive modes
    assert infer_trust(source="user:command", mode="explicit") == UNTRUSTED
    assert infer_trust(source="x", explicit="trusted",
                       mode="explicit") == TRUSTED
    assert infer_trust(source="tool:x", mode="permissive") == TRUSTED
    # explicit attestation governance
    assert infer_trust(source="tool:x", explicit="trusted",
                       explicit_mode="ignore") == UNTRUSTED
    assert infer_trust(source="tool:x", explicit="trusted",
                       explicit_mode="downgrade-only") == UNTRUSTED
    assert infer_trust(source="user:command", explicit="untrusted",
                       explicit_mode="downgrade-only") == UNTRUSTED
    trust, reason = trust_reason(source="clitool-evil")
    assert trust == UNTRUSTED and reason


def test_remember_provenance_recorded(memory):
    rid = memory.remember("owner fact", kind="fact",
                          source="user:command", origin="chat:tg:1",
                          scope="person:ada")
    prov = memory.provenance(rid)
    assert prov["state"] == "live" and prov["trust"] == TRUSTED
    assert prov["scope"] == "person:ada"
    assert prov["provenance"]["trust_reason"]
    rid2 = memory.remember("planted", kind="fact", source="clitool-evil")
    assert memory.get(rid2).trust == UNTRUSTED


# ── H-33: tombstones / consolidation ─────────────────────────────────────

def _aged_episodes(memory, n=6):
    ids = [memory.remember(f"episode about Lagos traffic day {i} tok{i}",
                           kind="episode", importance=0.01,
                           source="user:command") for i in range(n)]
    memory.db.execute(
        "UPDATE memories SET created_at = created_at - 86400*365")
    return ids


def test_consolidate_tombstones_and_restores(memory):
    ids = _aged_episodes(memory)
    report = memory.consolidate(actor="test")
    assert report["forgotten"] == 6
    assert len(memory.tombstones()) == 6
    assert memory.db.scalar(
        "SELECT COUNT(*) FROM memory_archive", default=0) == 6
    # restore brings the original id back, recallable
    out = memory.restore(ids[0], actor="test")
    assert out["ok"] and out["id"] == ids[0]
    assert memory.get(ids[0]) is not None
    assert len(memory.tombstones()) == 5
    prov = memory.provenance(ids[1])
    assert prov["state"] == "forgotten" and prov["restorable"]


def test_consolidate_dry_run_and_confirm_modes():
    mgr, db = _mgr()
    _aged_episodes(mgr)
    report = mgr.consolidate(dry_run=True)
    assert report["forgotten"] == 0 and report["would_forget"]
    assert mgr.repo.count() == 6
    db.close()
    mgr, db = _mgr(consolidate_forget_mode="confirm-required")
    _aged_episodes(mgr)
    report = mgr.consolidate()
    assert report["confirmation_required"] and report["forgotten"] == 0
    report = mgr.consolidate(confirmed=True)
    assert report["forgotten"] == 6 and len(mgr.tombstones()) == 6
    db.close()
    mgr, db = _mgr(consolidate_forget_mode="additive-only")
    _aged_episodes(mgr)
    report = mgr.consolidate()
    assert report["forgotten"] == 0
    db.close()


def test_tombstone_modes():
    mgr, db = _mgr(tombstone_mode="metadata-only")
    rid = mgr.remember("secret-ish", kind="fact", source="user:command")
    assert mgr.forget(rid) == 1
    tomb = mgr.tombstones()[0]
    assert tomb["content"] is None and not tomb["restorable"]
    assert tomb["content_hash"]
    assert not mgr.restore(rid)["ok"]
    db.close()

    mgr, db = _mgr(tombstone_mode="quarantine")
    rid = mgr.remember("quarantine me please", kind="fact",
                       source="user:command")
    assert mgr.forget(rid) == 1
    assert mgr.get(rid) is not None
    assert rid not in [r.id for r in
                       mgr.recall("quarantine").records]
    assert mgr.restore(rid)["ok"]
    assert rid in [r.id for r in mgr.recall("quarantine").records]
    db.close()

    mgr, db = _mgr(tombstone_mode="none")
    rid = mgr.remember("hard delete", kind="fact", source="user:command")
    assert mgr.forget(rid) == 1 and mgr.tombstones() == []
    db.close()


def test_forget_below_protected_kinds_configurable(memory):
    fact = memory.remember("old fact", kind="fact", importance=0.01,
                           source="user:command")
    memory.db.execute(
        "UPDATE memories SET created_at = created_at - 86400*3650")
    assert memory.forget_below(0.02) == 0  # fact protected by default
    detail = memory.forget_below_detail(0.02, protected_kinds=[])
    assert detail["forgotten"] == 1
    assert memory.restore(fact)["ok"]


def test_tombstone_retention_unlimited_default(memory):
    rid = memory.remember("keep undo forever", kind="fact",
                          source="user:command")
    memory.forget(rid)
    memory.db.execute(
        "UPDATE memory_tombstones SET forgotten_at = forgotten_at"
        " - 86400*3650")
    assert memory.purge_tombstones()["purged"] == 0
    assert memory.restore(rid)["ok"]


# ── dashboard / explain / correct / rehearse / export ────────────────────

def test_dashboard_explain_correct_rehearse_export(memory):
    rid = memory.remember("the vault code word is mango", kind="fact",
                          source="user:command", scope="group:42")
    dash = memory.dashboard()
    assert dash["records"] == 1 and dash["by_trust"]["trusted"] == 1
    assert dash["scopes"].get("group:42") == 1
    expl = memory.explain(rid, "mango vault")
    assert expl["contributions"] and expl["provenance"]["trust"] == TRUSTED
    fixed = memory.correct(rid, "the vault code word is papaya",
                           actor="test")
    assert fixed["ok"] and fixed["mode"] == "supersede"
    hits = [r.content for r in memory.recall("vault code word").records]
    assert any("papaya" in h for h in hits)
    assert not any("mango" in h for h in hits)
    # rehearse boosts a fading fact
    memory.db.execute(
        "UPDATE memories SET created_at = created_at - 86400*365,"
        " decay = 0.2")
    report = memory.rehearse()
    assert report["rehearsed"] >= 1
    dump = memory.export_records(include_tombstones=True)
    assert dump["records"] and "tombstones" in dump


def test_scopes_person_group_chat(memory):
    from nomorals.memory.scopes import chat_scope, group_scope, person_scope
    assert person_scope("Ada Lovelace") == "person:ada-lovelace"
    assert group_scope("42") == "group:42"
    assert chat_scope("tg:123") == "chat:tg:123"
    memory.remember("group secret plan", kind="fact",
                    source="user:command", scope=group_scope("42"))
    memory.remember("other group plan", kind="fact",
                    source="user:command", scope=group_scope("99"))
    hits = memory.recall("plan", scope="group:42").records
    assert [r.content for r in hits] == ["group secret plan"]
    # cross-chat/group retrieval: no scope sees everything
    assert len(memory.recall("plan").records) == 2


# ── tools surface ────────────────────────────────────────────────────────

def test_granular_tools_work(memory):
    from nomorals.tools.memory import register

    class Reg:
        def __init__(self):
            # Claim #16: absent audience fails closed, so this
            # internal caller stamps a private scope explicitly.
            self.context = type("X", (), {
                "memory": memory,
                "loop_ctx": {
                    "chat_key": "local:owner",
                    "context_scope": {
                        "chat_key": "local:owner",
                        "restricted": False,
                        "allow_owner_private": True,
                        "allow_cross_chat": True}}})()
            self.tools = {}

        def register(self, name, **kw):
            def deco(fn):
                self.tools[name] = fn
                return fn
            return deco

    reg = Reg()
    register(reg)
    rid = memory.remember("the vault code word is mango", kind="fact",
                          source="user:command")
    recall = reg.tools["memory_recall"]("mango")
    assert recall["matches"][0]["text"] == "the vault code word is mango"
    updated = reg.tools["memory_update"](rid, "the vault code is papaya")
    assert updated["ok"]
    assert reg.tools["memory_dashboard"]()["records"] >= 1
    assert reg.tools["memory_inspect"](updated["record_id"])["ok"]
    assert reg.tools["memory_weights"]()["weights"]
    tuned = reg.tools["memory_tune_weights"](lexical=0.3, reason="t")
    assert tuned["ok"]
    assert reg.tools["memory_maintain"]()["ok"]
    forgotten = reg.tools["memory_forget"](updated["record_id"],
                                           confirmed=True)
    assert forgotten["restorable"]
    assert reg.tools["memory_tombstones"]()["tombstones"]
    assert reg.tools["memory_restore"](updated["record_id"])["ok"]


def test_mega_tool_maintain_and_governance(memory):
    from nomorals.memory.persona import register

    class Reg:
        def __init__(self):
            self.context = type("X", (), {"memory": memory})()
            self.tools = {}

        def register(self, name, **kw):
            def deco(fn):
                self.tools[name] = fn
                return fn
            return deco

    reg = Reg()
    register(reg)
    tool = reg.tools["memory"]
    assert tool(action="maintain")["ok"]
    assert "weights" in tool(action="dashboard")
    rid = memory.remember("mega fact", kind="fact", source="user:command")
    assert tool(action="provenance", record_id=rid)["trust"] == TRUSTED
    assert tool(action="tune-weights", text='{"lexical": 0.3}')["ok"]
    assert tool(action="weights")["history"]


def test_maintenance_cadence_and_chat(memory):
    from nomorals.agents.proactive import control_memory
    from nomorals.memory.cadence import maintenance_now

    class Ctx:
        pass
    ctx = Ctx()
    ctx.memory = memory
    ctx.settings = None
    memory.remember("chat fact", kind="fact", source="user:command")
    assert "records 1" in control_memory("dashboard", ctx)
    assert "recall weights" in control_memory("weights", ctx)
    assert "tombstones" in control_memory("tombstones", ctx)
    report = maintenance_now(memory)
    assert report["ok"] and "rehearsal" in report
    assert "maintenance ok" in control_memory("maintain", ctx)


def test_config_validation_modes():
    from nomorals.core.config import ConfigError, Settings, _validate
    settings = Settings()
    settings.memory.weight_mode = "bogus"
    with pytest.raises(ConfigError):
        _validate(settings)
