"""Slice 17 — books: rewrite-from-start proof harness (B1) and the
universe graph view (B2), plus the fiction-engine fixes the harness
surfaced (murder-premise crash, identical Crime-arc briefs, fair-play
false positives on stopwords)."""

import json
from types import SimpleNamespace

import pytest

from nomorals.books.fiction import StoryState, engine_for
from nomorals.books.rewrite_proof import (
    RewriteProofError, build_fixture, fixture_from_novel,
    run_rewrite_proof)


# ── B1: rewrite-from-start proof ─────────────────────────────────────


def test_fixture_is_deterministic():
    a = build_fixture()
    b = build_fixture()
    assert a.characters == b.characters
    assert [c.text for c in a.chapters] == [c.text for c in b.chapters]
    assert len(a.characters) == 5  # detective + 4 suspects


def test_rewrite_proof_passes_with_template_writer():
    report = run_rewrite_proof(build_fixture())
    assert report["verdict"] == "pass"
    assert report["ok"] is True
    assert report["writer"] == "template"
    assert len(report["chapters"]) == 3
    for ch in report["chapters"]:
        assert ch["turn_recall"] >= 0.5, ch
        assert ch["character_recall"] >= 0.5, ch
        assert ch["validate_clean"] is True, ch
        assert ch["clues_planted"] >= 1, ch
        assert ch["words"] > 50, ch


def test_mystery_plan_arcs_murder_premise_no_longer_crashes():
    # Latent bug: plan_arcs referenced self._crimes (missing) instead of
    # self._CRIMES, so any premise containing "murder" crashed.
    engine = engine_for("mystery", 0)
    state = StoryState(slug="x", title="x",
                       premise="a murder at the gala", genre="mystery",
                       mode="novel")
    arcs = engine.plan_arcs("a murder at the gala", state)
    assert arcs and arcs[0].name == "The Crime"
    assert len(state.characters) == 5


def test_crime_arc_briefs_progress_across_chapters():
    engine = engine_for("mystery", 0)
    state = StoryState(slug="x", title="x",
                       premise="a locked-room murder", genre="mystery",
                       mode="novel")
    arcs = engine.plan_arcs("a locked-room murder", state)
    arc = arcs[0]
    briefs = [engine.chapter_brief(state, arc, n) for n in (1, 2, 3)]
    # Before slice 17 every chapter of the arc got the identical brief.
    assert len({tuple(b.must_happen) for b in briefs}) == 3
    assert "discovery" in briefs[0].must_happen[0]
    assert "alibi" in briefs[1].must_happen[0]
    assert "lie" in briefs[2].must_happen[0]


def test_fair_play_still_catches_a_real_leak():
    engine = engine_for("mystery", 0)
    state = StoryState(slug="x", title="x",
                       premise="a locked-room murder", genre="mystery",
                       mode="novel")
    arcs = engine.plan_arcs("a locked-room murder", state)
    state.total_planned = 11
    culprit = state.ledger["culprit"]
    method = state.ledger["method"]
    brief = engine.chapter_brief(state, arcs[0], 1)
    leak = (f"{culprit} did it, using {method}, and nobody suspected.")
    assert engine.validate(leak, state, brief), (
        "culprit + full method before the reveal must still flag")


def test_fair_play_ignores_a_single_common_word():
    # The old check flagged on ANY method word, so "only" (in "a rigged
    # lock that only opens from inside") counted as the method surfacing.
    engine = engine_for("mystery", 0)
    state = StoryState(slug="x", title="x",
                       premise="a locked-room murder", genre="mystery",
                       mode="novel")
    arcs = engine.plan_arcs("a locked-room murder", state)
    state.total_planned = 11
    culprit = state.ledger["culprit"]
    brief = engine.chapter_brief(state, arcs[0], 1)
    innocent = (f"{culprit} was only interviewed, like everyone else, "
                "and said nothing at all.")
    issues = engine.validate(innocent, state, brief)
    assert not any("fair-play" in issue for issue in issues), issues


def test_fixture_from_novel_without_bible_fails_honestly(tmp_path):
    context = SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=str(tmp_path)))
    with pytest.raises(RewriteProofError, match="no bible"):
        fixture_from_novel(context, "no-such-novel")


def test_novel_rewrite_proof_tool_registered():
    from nomorals.books.tools import register
    from nomorals.tools.registry import ToolRegistry

    registry = ToolRegistry()
    register(registry)
    for name in ("novel_rewrite_proof", "novel_universe_graph"):
        assert registry.get(name) is not None, name
    out = registry.get("novel_rewrite_proof").fn()
    assert out["verdict"] == "pass"
    assert out["writer"] == "template"


# ── B2: universe graph ───────────────────────────────────────────────


def _engine_with_workspace(tmp_path):
    from nomorals.books.novel_engine import NovelEngine

    context = SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=str(tmp_path)))
    return NovelEngine(context)


def _write_bible(tmp_path, slug, title, characters, threads, rules):
    from nomorals.books.bible import (
        BibleCharacter, PlotThread, StoryBible)

    bible = StoryBible(
        story_slug=slug, title=title,
        characters=[BibleCharacter(name=name, role=role)
                    for name, role in characters],
        threads=[PlotThread(id=f"t{i}", summary=s, heat=5.0)
                 for i, s in enumerate(threads)],
        world_rules=list(rules),
        chapters_digested=10)
    path = tmp_path / "books" / "bibles"
    path.mkdir(parents=True, exist_ok=True)
    (path / f"{slug}.json").write_text(
        json.dumps(bible.to_dict()), encoding="utf-8")
    return bible


def test_universe_graph_shared_cast_and_edges(tmp_path):
    engine = _engine_with_workspace(tmp_path)
    (tmp_path / "books").mkdir(parents=True, exist_ok=True)
    (tmp_path / "books" / "universes.json").write_text(json.dumps({
        "universes": [{
            "id": "trilogy", "name": "Shared Universe",
            "members": ["vampire-sys", "dragon-sys", "werewolf-sys"],
            "linked_at": "2026-12-14T00:00:00Z"}]}), encoding="utf-8")
    _write_bible(
        tmp_path, "vampire-sys", "My Vampire System",
        [("Quinn", "protagonist"), ("Layla", "supporting"),
         ("Vorden", "supporting")],
        ["Quinn must hide what he is becoming from his classmates"],
        ["vampires hide among humans"])
    _write_bible(
        tmp_path, "dragon-sys", "My Dragon System",
        [("Ray", "protagonist"), ("Quinn", "supporting"),
         ("Layla", "supporting")],
        ["Ray must hide what he is becoming from his classmates"],
        ["vampires hide among humans"])
    # werewolf-sys: no bible yet — listed honestly, no invented links.
    graph = engine.universe_graph()
    assert graph["ok"] is True
    assert graph["universe_count"] == 1
    uni = graph["universes"][0]
    assert uni["name"] == "Shared Universe"
    assert [m["slug"] for m in uni["members"]] == [
        "vampire-sys", "dragon-sys", "werewolf-sys"]
    member_by_slug = {m["slug"]: m for m in uni["members"]}
    assert member_by_slug["werewolf-sys"]["bible"] is False
    assert member_by_slug["werewolf-sys"]["cast"] == []
    assert member_by_slug["vampire-sys"]["chapters_digested"] == 10
    shared = {row["name"]: row["members"] for row in uni["shared_cast"]}
    assert set(shared) == {"Quinn", "Layla"}
    assert set(shared["Quinn"]) == {"vampire-sys", "dragon-sys"}
    assert uni["shared_rules"] == [
        {"rule": "vampires hide among humans",
         "members": ["vampire-sys", "dragon-sys"]}]
    assert uni["shared_threads"], "the shared hide-what-he-is thread"
    edge_vias = {e["via"] for e in uni["edges"]}
    assert "character:Quinn" in edge_vias
    assert "character:Layla" in edge_vias


def test_universe_graph_slug_filter_and_unknown_slug(tmp_path):
    engine = _engine_with_workspace(tmp_path)
    (tmp_path / "books").mkdir(parents=True, exist_ok=True)
    (tmp_path / "books" / "universes.json").write_text(json.dumps({
        "universes": [{
            "id": "u1", "name": "One", "members": ["a", "b"],
            "linked_at": ""},
            {"id": "u2", "name": "Two", "members": ["c", "d"],
             "linked_at": ""}]}), encoding="utf-8")
    out = engine.universe_graph("c")
    assert out["ok"] is True
    assert out["universe_count"] == 1
    assert out["universes"][0]["id"] == "u2"
    missing = engine.universe_graph("nope")
    assert missing["ok"] is False
    assert "not in any shared universe" in missing["reason"]
