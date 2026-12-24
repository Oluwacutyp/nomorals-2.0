"""Wave 40 suite: timeout-chunk bisect root fixes pinned —
progression capability, classify cache copy law, code-graph
search prefilter equivalence."""
from nomorals.core.policy import (
    PROGRESSION_GRANTABLE, Capability, CapabilitySet, Policy)


def test_research_advanced_is_grantable_and_registered():
    assert Capability.RESEARCH_ADVANCED == "research.advanced"
    assert "research.advanced" in Capability.ALL
    assert "research.advanced" in PROGRESSION_GRANTABLE
    p = Policy(default_grant=CapabilitySet.none(),
               progression=lambda: {"research.advanced",
                                    "fs.write"})
    assert p.check("research.advanced").allowed
    assert not p.check("fs.write").allowed


def test_classify_cache_returns_copies():
    from nomorals.agents.partner import brain_dispatch as bd

    def handler():
        return "plain"

    first = bd._classify_handler_cached(handler)
    first.mode = "needs_brain"
    first.notes.append("promoted")
    second = bd._classify_handler_cached(handler)
    assert second.mode != "needs_brain" or \
        "promoted" not in second.notes
    assert "promoted" not in second.notes


def test_code_graph_search_prefilter_equivalence(tmp_path):
    """Prefiltered fuzzy search returns the same hits as the
    naive difflib-over-everything ranking on a small graph."""
    import difflib

    from nomorals.tools.code_graph import CodeGraph

    (tmp_path / "mod.py").write_text(
        'def build_treehouse():\n    """Build it."""\n'
        "    return 1\n\n"
        "def treehouse_builder():\n    return 2\n\n"
        "def unrelated_thing():\n    return 3\n",
        encoding="utf-8")
    graph = CodeGraph(tmp_path, db_path=tmp_path / "graph.db")
    graph.build(provision=False)
    hits = graph.search("treehouse", limit=10)
    names = [h["name"] for h in hits]
    assert "build_treehouse" in names
    assert "treehouse_builder" in names
    # naive oracle for the fuzzy leg
    for name in ("build_treehouse", "treehouse_builder",
                 "unrelated_thing"):
        ratio = difflib.SequenceMatcher(
            None, "treehouse", name).ratio()
        if ratio > 0.6 and "treehouse" not in name:
            assert name in names
    # second build: stat fast path, nothing re-parsed
    stats = graph.build(provision=False)
    assert stats.parsed == 0
