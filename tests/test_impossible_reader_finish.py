"""Impossible-class reader FINISH: brain-wieldable, domain-true digestion,
digested synthesis, retrieval that survives scale, designed output.

Base gaps (main 4f0beb812): no brain tool (only the scheduler-internal
tick), kg.context_for titles-only, kg.recall LIMIT-400 window + raw
whitespace tokens, digest domain-blind (all 14 sources per topic, domain
inferred from source), no claim synthesis, str(dict) chat dumps, static
buttons, no ask/read/library verbs.
"""

from __future__ import annotations

from types import SimpleNamespace

from nomorals.agents.kg import KnowledgeGraph, knowledge_context
from nomorals.impossible.chat import control_impossible
from nomorals.storage.db import Database


def _ctx():
    db = Database(":memory:")
    db.migrate()
    return SimpleNamespace(db=db, settings=SimpleNamespace(), extras={})


def _hit(title, source="arXiv", abstract=""):
    return {"source": source, "status": "found", "title": title,
            "year": "2024", "doi": "10.1234/x",
            "url": "https://example.invalid/p", "abstract": abstract}


def _digestion(rows, sources=("arxiv",)):
    return {"query": "q", "results": {sources[0]: rows},
            "sources_read": list(sources), "sources_skipped_honest": [],
            "summary": "s"}


def _shelve(graph, rows, domain=None, claim_id="c1", problem="p"):
    from nomorals.impossible.library import shelve_digestion
    return shelve_digestion(graph, claim_id=claim_id, problem=problem,
                            digest_result=_digestion(rows), domain=domain)


# ---------------------------------------------------------- domain truth --

def test_infer_domains_maps_topics_to_registry_domains():
    from nomorals.impossible.sources import infer_domains
    assert "physics" in infer_domains("room-temperature superconductors")
    assert "chemistry" in infer_domains("green hydrogen catalysts")
    assert "healthcare" in infer_domains("mRNA vaccine advances")
    assert "computer_science" in infer_domains("quantum error correction code")
    assert infer_domains("zzzqqq nonsense") == []


def test_standing_topics_use_registry_domains():
    from nomorals.impossible.digest import STANDING_TOPICS
    from nomorals.impossible.sources import domains as registry_domains
    known = set(registry_domains())
    for domain, _topic in STANDING_TOPICS:
        assert domain in known, f"standing domain {domain!r} not in registry"


def test_digest_tick_reads_only_relevant_domains_and_shelves_true_domain(tmp_path):
    from nomorals.impossible import ImpossibleMadePossible
    from nomorals.impossible.digest import digest_tick
    from nomorals.impossible.library import retrieve_digested, shelve_digestion
    imp = ImpossibleMadePossible(ledger_path=tmp_path / "l.json",
                                 queue_path=tmp_path / "q.json",
                                 spec_dir=tmp_path / "s")
    ctx = _ctx()
    graph = KnowledgeGraph(ctx.db)
    seen = {}

    def digestion_fn(topic, domains=None):
        seen[topic] = domains
        return _digestion([_hit("Hydrogen catalyst breakthrough",
                                abstract="A catalyst splits water cheaply.")])

    def shelve_fn(*, claim_id, problem, digest_result, domain=None):
        return shelve_digestion(graph, claim_id=claim_id, problem=problem,
                                digest_result=digest_result, domain=domain)

    res = digest_tick(queue=imp.queue, ledger=imp.ledger,
                      prior_art_fn=lambda p: {"results": {}, "summary": ""},
                      digestion_fn=digestion_fn, shelve_fn=shelve_fn,
                      standing_topics=[("chemistry",
                                        "green hydrogen catalysts")],
                      max_seconds=30)
    assert res["standing"][0]["hits"] == 1
    assert seen["green hydrogen catalysts"] == ["chemistry"], \
        "tick must scope digestion to the topic's domain"
    rows = retrieve_digested(graph, "hydrogen catalyst", domain="chemistry")
    assert rows, "arXiv hit on a chemistry topic must shelve as chemistry"
    assert retrieve_digested(graph, "hydrogen catalyst",
                             domain="physics") == []


# ------------------------------------------------------- digested synthesis --

def test_summarize_digestion_extracts_claims_and_convergence():
    from nomorals.impossible.library import summarize_digestion
    dig = _digestion([
        _hit("Superconductor at 300K",
             abstract="Resistance vanished at 300K under pressure. "
                      "The sample was a hydride."),
        _hit("Hydride superconductivity review", source="OpenAlex",
             abstract="Hydride compounds show superconductivity near "
                      "room temperature under pressure."),
    ])
    out = summarize_digestion(dig)
    assert out["hits"] == 2
    claims = " ".join(c["claim"] for c in out["claims"])
    assert "Resistance vanished at 300K" in claims
    assert all(c["source"] and c["url"] for c in out["claims"])
    assert "pressure" in out["convergence"] or \
        "hydride" in out["convergence"]
    assert out["verdict"]


def test_ask_library_answers_with_claims_not_raw_dump():
    from nomorals.impossible.library import ask_library
    ctx = _ctx()
    graph = KnowledgeGraph(ctx.db)
    _shelve(graph, [_hit("Quantum entanglement in qubits",
                         abstract="Entanglement fidelity reached 99% "
                                  "in superconducting qubits.")],
            domain="physics")
    out = ask_library(graph, "quantum entanglement qubits")
    assert out["retrieval"] == "library"
    assert out["claims"] and "99%" in out["claims"][0]["claim"]
    assert out["provenance"]
    empty = ask_library(graph, "underwater basket weaving economics")
    assert empty["retrieval"] in ("empty", "library")
    if empty["retrieval"] == "empty":
        assert empty["claims"] == []
    assert ask_library(None, "x")["retrieval"] == "unavailable"


# ------------------------------------------------------------ kg retrieval --

def test_recall_survives_graph_bigger_than_400_nodes():
    ctx = _ctx()
    graph = KnowledgeGraph(ctx.db)
    for i in range(450):
        node = graph.upsert_node(f"filler entity {i}", type="entity",
                                 properties={"n": i})
        # accessed fillers push shelved facts out of the old window
        ctx.db.execute(
            "UPDATE kg_nodes SET access_count=? WHERE id=?", (50, node.id))
    _shelve(graph, [_hit("Room-temperature superconductors review",
                         abstract="Superconductors at ambient pressure.")],
            domain="physics")
    found = graph.recall("room-temperature superconductors?", limit=5)
    assert any("superconductors" in (n.get("label") or "").lower()
               for n in found), "shelved fact buried past the 400 window"


def test_knowledge_context_carries_abstract_and_source():
    ctx = _ctx()
    graph = KnowledgeGraph(ctx.db)
    _shelve(graph, [_hit("Quantum entanglement in qubits",
                         abstract="Entanglement fidelity reached 99% "
                                  "in superconducting qubits.")],
            domain="physics")
    block = knowledge_context(ctx, "quantum entanglement in qubits")
    assert "99%" in block, "brain context must carry the digested abstract"
    assert "arXiv" in block, "brain context must carry provenance source"


# -------------------------------------------------------------- brain tool --

class _StubRegistry:
    def __init__(self, context):
        self.context = context
        self.fns = {}
        self.specs = {}

    def register(self, name, fn=None, **kw):
        self.specs[name] = kw
        if fn is None:
            def deco(f):
                self.fns[name] = f
                return f
            return deco
        self.fns[name] = fn
        return fn


def test_brain_tool_registered_with_live_inventory_description():
    from nomorals.tools import impossible as imp_tools
    stub = _StubRegistry(SimpleNamespace(settings=SimpleNamespace()))
    imp_tools.register(stub)
    assert "impossible" in stub.fns
    desc = stub.specs["impossible"].get("description") or ""
    for word in ("ask", "read", "library", "physics"):
        assert word in desc.lower()


def test_brain_tool_ask_and_library_round_trip(tmp_path):
    from nomorals.tools import impossible as imp_tools
    ctx = SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=str(tmp_path)), extras={})
    stub = _StubRegistry(ctx)
    imp_tools.register(stub)
    fn = stub.fns["impossible"]
    # seed the tool's own Library through its read path with a fake fetcher
    import nomorals.impossible.sources as sources_mod
    orig = sources_mod.digest_sources
    sources_mod.digest_sources = lambda q, **kw: _digestion(
        [_hit("Quantum entanglement in qubits",
              abstract="Entanglement fidelity reached 99% in qubits.")])
    try:
        read = fn(action="read", query="quantum entanglement qubits")
    finally:
        sources_mod.digest_sources = orig
    assert read["ok"] and read["shelved"] == 1
    assert read["claims"] and "99%" in read["claims"][0]["claim"]
    ask = fn(action="ask", query="quantum entanglement qubits")
    assert ask["ok"] and ask["claims"]
    lib = fn(action="library", query="entanglement")
    assert lib["ok"] and lib["rows"]
    src = fn(action="sources", domain="physics")
    assert src["ok"] and any(s["key"] == "arxiv" for s in src["sources"])


def test_registry_module_list_includes_impossible():
    from pathlib import Path
    text = (Path(__file__).resolve().parent.parent
            / "nomorals" / "tools" / "registry.py").read_text()
    assert '"impossible"' in text


# ---------------------------------------------------------------- chat -----

def test_chat_ask_read_library_verbs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    ctx = _ctx()
    graph = KnowledgeGraph(ctx.db)
    _shelve(graph, [_hit("Quantum entanglement in qubits",
                         abstract="Entanglement fidelity reached 99% "
                                  "in superconducting qubits.")],
            domain="physics")
    reply = control_impossible(
        "/impossible ask what do we know about quantum entanglement qubits",
        graph=graph)
    assert "99%" in reply
    assert "{" not in reply.splitlines()[0], "verdict-first, not a dict dump"
    lib = control_impossible("/impossible library entanglement", graph=graph)
    assert "Quantum entanglement in qubits" in lib
    import nomorals.impossible.sources as sources_mod
    monkeypatch.setattr(
        sources_mod, "digest_sources",
        lambda q, **kw: _digestion(
            [_hit("Perovskite solar cell record",
                  abstract="Perovskite cells hit 33% efficiency.")]))
    read = control_impossible(
        "/impossible read perovskite solar cells", graph=graph)
    assert "33%" in read and "shelved" in read.lower()


def test_chat_status_and_charter_are_not_dict_dumps(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    charter = control_impossible("/impossible charter")
    assert not charter.strip().startswith("{")
    status = control_impossible("/impossible status nope123")
    assert not status.strip().startswith("{")


def test_buttons_are_content_derived():
    from nomorals.social.chat.tgbot_buttons import personal_buttons_for
    digest_reply = "Digest tick done. shelved=4 sources read: arxiv."
    rows = personal_buttons_for(digest_reply, "/impossible digest")
    flat = [data for row in (rows or []) for _label, data in row]
    assert any("library" in d for d in flat)
    assert any("sources" in d for d in flat)
    physics_reply = "Physics verdict. Nothing shelved yet on this."
    rows = personal_buttons_for(physics_reply, "/impossible physics warp")
    flat = [data for row in (rows or []) for _label, data in row]
    assert any(d == "impossible digest" for d in flat)
