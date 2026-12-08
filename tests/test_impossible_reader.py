"""Impossible-class reader: the digestion loop implemented and actually live.

Owner correction 2026-12-07: the reader is the Impossible class reader —
it mines real sources across physics/chemistry/biology and the likes, digests
them for real into its own Library, retrievable by the brain. NOT a link
reader (that was the reliability lane's wrong turn).

Offline suite stays offline (no live fetch): live liveness of the sources is
proven by prove/probe_sources.py + prove/probe_sources.log (11/14 free sources
FOUND live; Semantic Scholar 429 rate-limited; Gutendex + PatentsView no
route from this box; fetchers verified shape-correct, nothing faked).

The scheduled digest + KG shelving + brain retrieval below IS the Science
Digest loop made real (2026-10-21 order) — no duplicate module: the digest
runs on schedule, digested knowledge lands in the graph as Impossible's own
Library (provenance-marked), and the brain retrieves it via knowledge_context.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from nomorals.agents.kg import KnowledgeGraph, knowledge_context
from nomorals.agents.scheduler import Scheduler
from nomorals.impossible import ImpossibleMadePossible
from nomorals.impossible import digest as digest_mod
from nomorals.impossible import sources as sources_mod
from nomorals.impossible.chat import control_impossible
from nomorals.impossible.digest import digest_tick
from nomorals.storage.db import Database

# ---------------------------------------------------------------- helpers --

def _ctx(**kw):
    db = Database(":memory:")
    db.migrate()
    tools = SimpleNamespace(
        call=lambda tool, capabilities=None, **kw2: SimpleNamespace(
            ok=True, value="ok", error=None))
    ctx = SimpleNamespace(db=db, tools=tools, settings=SimpleNamespace(),
                          extras={})
    for k, v in kw.items():
        setattr(ctx, k, v)
    return ctx


def _imp(tmp_path):
    return ImpossibleMadePossible(ledger_path=tmp_path / "ledger.json",
                                  queue_path=tmp_path / "queue.json",
                                  spec_dir=tmp_path / "specs")


def _fake_hit(title, source="arXiv"):
    return {"source": source, "status": "found", "title": title,
            "year": "2024", "doi": "10.1234/fake-digest",
            "url": "https://example.invalid/paper",
            "abstract": "Quantum entanglement in superconducting qubits "
                        "measured with high fidelity."}


def _fake_digestion(problem):
    return {"query": problem,
            "results": {"arxiv": [_fake_hit(
                "Quantum entanglement in superconducting qubits"),
                _fake_hit("Room-temperature superconductors: a review")]},
            "sources_read": ["arxiv"], "sources_skipped_honest": [],
            "summary": "2 digestion hits across 1 free sources read "
                       "(0 key-gated/manual listed honestly)."}


def _fake_prior_art(problem):
    return {"query": problem, "results": {}, "summary": "no prior-art hits"}


class _StubRegistry:
    """Tool-registry stub: records register() calls, both forms."""

    def __init__(self, context):
        self.context = context
        self.fns: dict[str, object] = {}

    def register(self, name, fn=None, **kw):
        if fn is None:
            def deco(f):
                self.fns[name] = f
                return f
            return deco
        self.fns[name] = fn
        return fn


# ------------------------------------------------------------- §1 sources --

def test_registry_counts():
    assert len(sources_mod.SOURCES) == 24
    access = [v["access"] for v in sources_mod.SOURCES.values()]
    assert access.count("free") == 14
    assert access.count("needs_key") == 5
    assert access.count("manual") == 5


def test_every_free_source_has_resolvable_fetcher():
    from nomorals.impossible import prior_art as _pa
    for key, entry in sources_mod.SOURCES.items():
        if entry["access"] != "free":
            continue
        fetcher = entry.get("fetcher")
        assert fetcher is not None, f"{key} is free but has no fetcher"
        if fetcher.startswith("prior_art:"):
            assert hasattr(_pa, fetcher.split(":", 1)[1]), \
                f"{key} fetcher {fetcher} missing in prior_art"
        else:
            assert fetcher in sources_mod._LOCAL_FETCHERS, \
                f"{key} fetcher {fetcher} not wired locally"


def test_key_gated_and_manual_never_report_found():
    for key, entry in sources_mod.SOURCES.items():
        if entry["access"] == "free":
            continue
        rows = sources_mod.fetch_from_source(key, "quantum entanglement", 2)
        assert rows
        for row in rows:
            assert row.get("status") != "found", \
                f"{key} reported found without fetching"
            assert row.get("status") in ("needs_key", "manual")


def test_free_fetchers_parse_real_shapes(monkeypatch):
    canned = {
        "doaj": {"results": [{"bibjson": {
            "title": "Quantum entanglement review", "year": "2024",
            "identifier": [{"type": "doi", "id": "10.1234/doaj"}],
            "link": [{"type": "fulltext", "url": "https://example.invalid/doaj"}]}}]},
        "chembl": {"molecules": [{"pref_name": "Caffeine",
                                   "molecule_chembl_id": "CHEMBL113",
                                   "molecule_properties": {"full_mwt": 194.19},
                                   "molecule_structures": {"canonical_smiles": "CN1C=NC2=C1C(=O)N(C)C(=O)N2C"}}]},
        "wikipedia": {"query": {"search": [
            {"title": "Photosynthesis",
             "snippet": "Photosynthesis is a system of biological processes."}]}},
    }

    def _fake_get_json(url):
        if "doaj.org" in url:
            return canned["doaj"]
        if "chembl" in url:
            return canned["chembl"]
        if "wikipedia.org" in url:
            return canned["wikipedia"]
        raise AssertionError(f"unexpected url in offline test: {url}")

    monkeypatch.setattr("nomorals.impossible.prior_art._get_json",
                        _fake_get_json)
    for key, want_title in (("doaj", "Quantum entanglement review"),
                            ("chembl", "Caffeine"),
                            ("wikipedia", "Photosynthesis")):
        rows = sources_mod.fetch_from_source(key, "test", 2)
        assert any(r.get("status") == "found" for r in rows), \
            f"{key} parsed no found rows"
        assert want_title in [r.get("title") for r in rows
                              if r.get("status") == "found"]


# ------------------------------------------------- §2 tick persists + runs --

def test_digest_tick_shelves_hits_into_library(tmp_path):
    from nomorals.impossible.library import shelve_digestion
    imp = _imp(tmp_path)
    # Concrete enough to pass the class's underspecified gate — a vague
    # question returns needs_clarification and is never enqueued.
    imp.submit("Design a room-temperature superconductor material that "
               "carries 100A at 300K", fetch_prior_art=False)
    ctx = _ctx()
    graph = KnowledgeGraph(ctx.db)

    def _shelve_fn(claim_id, problem, digest_result):
        return shelve_digestion(graph, claim_id=claim_id, problem=problem,
                                digest_result=digest_result)

    res = digest_tick(queue=imp.queue, ledger=imp.ledger,
                      prior_art_fn=_fake_prior_art,
                      digestion_fn=_fake_digestion,
                      shelve_fn=_shelve_fn, max_seconds=30)
    assert len(res["problems_moved"]) == 1
    assert "arxiv" in res["digestion_sources_read"]
    found = graph.recall("quantum entanglement superconducting qubits",
                         limit=5)
    assert any("Quantum entanglement in superconducting qubits"
               in (n.get("label") or "") for n in found), \
        "shelved digest not retrievable from the graph"
    block = knowledge_context(ctx, "quantum entanglement in "
                                   "superconducting qubits")
    assert "Quantum entanglement in superconducting qubits" in block


def test_digest_tick_standing_pass_with_empty_queue(tmp_path):
    from nomorals.impossible.library import shelve_digestion
    imp = _imp(tmp_path)
    ctx = _ctx()
    graph = KnowledgeGraph(ctx.db)

    def _shelve_fn(claim_id, problem, digest_result):
        return shelve_digestion(graph, claim_id=claim_id, problem=problem,
                                digest_result=digest_result)

    res = digest_tick(queue=imp.queue, ledger=imp.ledger,
                      prior_art_fn=_fake_prior_art,
                      digestion_fn=_fake_digestion,
                      shelve_fn=_shelve_fn,
                      standing_topics=[("physics", "quantum entanglement")],
                      max_seconds=30)
    assert res["problems_checked"] == 0
    assert res.get("standing"), "empty queue must still digest"
    assert res["standing"][0]["domain"] == "physics"
    assert res["standing"][0]["hits"] > 0
    found = graph.recall("quantum entanglement superconducting qubits",
                         limit=5)
    assert found, "standing digest shelved nothing retrievable"


def test_shelved_hit_carries_provenance():
    from nomorals.impossible.library import retrieve_digested, shelve_digestion
    ctx = _ctx()
    graph = KnowledgeGraph(ctx.db)
    out = shelve_digestion(graph, claim_id="c123",
                           problem="Can room-temperature superconductors exist?",
                           digest_result=_fake_digestion("x"))
    assert out["shelved"] == 2
    rows = retrieve_digested(graph, "quantum entanglement superconducting")
    assert rows
    row = rows[0]
    for field in ("source", "url", "doi", "domain", "claim_id"):
        assert row.get(field), f"shelved row missing {field}"
    assert row["claim_id"] == "c123"


# ----------------------------------------------------------- §3 physics -----

def test_physics_ask_returns_shelved_digests():
    from nomorals.impossible.library import shelve_digestion
    from nomorals.impossible.physics import ask_physics
    ctx = _ctx()
    graph = KnowledgeGraph(ctx.db)
    shelve_digestion(graph, claim_id="c123",
                     problem="Can room-temperature superconductors exist?",
                     digest_result=_fake_digestion("x"))
    out = ask_physics("Can room-temperature superconductors exist?",
                      graph=graph)
    assert out["retrieved"], "physics ask found no shelved digest"
    assert "Quantum entanglement in superconducting qubits" in json.dumps(out["retrieved"])
    assert "gate_verdict" in json.dumps(out["gate"])
    assert out["provenance"], "no provenance urls on physics answer"


def test_physics_ask_without_graph_is_honest():
    from nomorals.impossible.physics import ask_physics
    out = ask_physics("Can room-temperature superconductors exist?",
                      graph=None)
    assert out["retrieval"] == "unavailable"
    assert "gate_verdict" in json.dumps(out["gate"])


def test_physics_sources_are_real_registry_entries():
    from nomorals.impossible.physics import physics_sources
    rows = physics_sources()
    assert rows
    assert all("physics" in s["domains"] for s in rows)
    assert "arxiv" in [s["key"] for s in rows]


# -------------------------------------------------- §4 schedule + tool -----

def test_ensure_digest_job_registers_idempotently():
    sched = Scheduler(_ctx())
    job1 = digest_mod.ensure_impossible_digest_job(sched)
    assert job1 and job1.get("id")
    row = sched._find("impossible digest")
    assert row is not None
    payload = json.loads(row["payload"])
    assert row["payload_kind"] == "tool"
    assert payload.get("tool") == "__impossible_digest_tick__"
    assert row["kind"] == "every"
    assert float(row["spec"]) == 6 * 3600
    jobs = [j for j in sched.list_jobs() if j.get("name") == "impossible digest"]
    assert len(jobs) == 1
    assert jobs[0]["spec"] == "every 21600s"
    job2 = digest_mod.ensure_impossible_digest_job(sched)
    assert job2.get("id") == job1.get("id")
    jobs2 = [j for j in sched.list_jobs() if j.get("name") == "impossible digest"]
    assert len(jobs2) == 1, "second ensure must not duplicate the job"


def test_digest_tool_registered():
    from nomorals.tools import autonomy as autonomy_tools
    stub = _StubRegistry(SimpleNamespace(settings=SimpleNamespace()))
    autonomy_tools.register(stub)
    assert "__impossible_digest_tick__" in stub.fns


def test_digest_tool_runs_tick(tmp_path, monkeypatch):
    from nomorals.tools import autonomy as autonomy_tools
    ctx = SimpleNamespace(settings=SimpleNamespace(workspace_dir=str(tmp_path)),
                          extras={})
    stub = _StubRegistry(ctx)
    autonomy_tools.register(stub)
    fn = stub.fns["__impossible_digest_tick__"]

    def _fake_tick(**kw):
        return {"tick_seconds": 0.1, "problems_checked": 0,
                "problems_moved": [], "digestion_sources_read": [],
                "standing": [{"domain": "physics",
                              "topic": "quantum entanglement",
                              "hits": 2, "sources": ["arxiv"]}]}

    monkeypatch.setattr("nomorals.impossible.digest.digest_tick", _fake_tick)
    out = fn()
    assert out.get("ok")
    assert out["tick"]["standing"][0]["domain"] == "physics"


def test_runtime_registers_digest_job_at_startup():
    runtime = Path(__file__).resolve().parent.parent \
        / "nomorals" / "agents" / "partner" / "runtime.py"
    assert "ensure_impossible_digest_job" in runtime.read_text()


# ------------------------------------------------------------- §5 chat ------

def test_chat_digest_verb_runs_tick(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "nomorals.impossible.core.ImpossibleMadePossible.digest",
        lambda self, **kw: {"tick_seconds": 0.5, "problems_checked": 1,
                            "problems_moved": [{"claim_id": "abc"}],
                            "digestion_sources_read": ["arxiv"],
                            "standing": []})
    reply = control_impossible("/impossible digest")
    assert "problems_checked" in reply
    assert "arxiv" in reply


def test_chat_physics_verb_answers_from_library():
    from nomorals.impossible.library import shelve_digestion
    ctx = _ctx()
    graph = KnowledgeGraph(ctx.db)
    shelve_digestion(graph, claim_id="c123",
                     problem="Can room-temperature superconductors exist?",
                     digest_result=_fake_digestion("x"))
    reply = control_impossible(
        "/impossible physics Can room-temperature superconductors exist?",
        graph=graph)
    assert "Quantum entanglement in superconducting qubits" in reply
    assert "http" in reply
