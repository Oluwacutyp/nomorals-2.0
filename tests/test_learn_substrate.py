"""Universal learning substrate — slice A tests (fully offline).

Every test runs against a tmp SQLite database with a stubbed
researcher (no network, no spine, no web).  The one place the real
researcher is exercised is the shape of its queries
(:func:`research_queries`), which needs no network either.
"""

import time

import pytest

from nomorals.cognition import living_learning as ll
from nomorals.cognition.strategies import (
    get_strategy,
    match_strategies,
    promote_lesson,
)
from nomorals.learning import (
    UniversalLearner,
    choose_next_area,
    learn_config,
    list_modules,
    register_module,
    run_learning_tick,
)
from nomorals.learning.demo import register_demo, verify_hello_skill
from nomorals.learning.extract import extract_techniques
from nomorals.learning.learner import feed_to_spine
from nomorals.learning.registry import LearnedRegistry
from nomorals.learning.research import Source, research_queries
from nomorals.storage.db import Database

# ── fixtures ─────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _isolate_module_registry():
    """Each test starts with an empty in-memory module registry.

    ``register_module`` writes to a process-global dict; without this
    a module registered by one test would leak into the next test's
    tick/surface assertions (persisted rows are already isolated by
    the per-test tmp DB)."""
    from nomorals.learning.registry import _MODULES

    saved = dict(_MODULES)
    _MODULES.clear()
    yield
    _MODULES.clear()
    _MODULES.update(saved)


def _db(tmp_path, name="learn.db"):
    return Database(str(tmp_path / name))


#: A stub researcher: two pages about greeting techniques, each with
#: a heading the extractor turns into a technique.
HELLO_SOURCES = [
    Source(
        url="https://example.test/hello-guide",
        title="The hello guide",
        text=(
            "# Say hello warmly\n"
            "Greet the room by name, then smile.\n"
            "\n"
            "## Wave hello\n"
            "Raise a hand and wave once, slowly.\n"),
        snippet="greeting techniques",
    ),
    Source(
        url="https://example.test/hello-more",
        title="More hellos",
        text=(
            "# Say hello warmly\n"
            "Greet the room by name, then smile.\n"
            "\n"
            "## Nod hello\n"
            "A short nod works when hands are full.\n"),
        snippet="more greeting techniques",
    ),
]


def stub_researcher(area, *, max_sources=0):
    assert area, "researcher must be given an area"
    out = list(HELLO_SOURCES)
    if max_sources:
        out = out[:int(max_sources)]
    return out


def _many_sources(n):
    return [
        Source(url=f"https://example.test/page-{i}",
               title=f"Page {i} about things",
               text=f"# Technique number {i}\nDo thing {i} well.\n")
        for i in range(n)
    ]


# ── 1. end-to-end pipeline with a stubbed researcher ────────────────

def test_pipeline_end_to_end_with_stubbed_researcher(tmp_path):
    db = _db(tmp_path)
    register_demo(db)  # demo module: verify runs the hello recipe
    learner = UniversalLearner(db, researcher=stub_researcher)
    report = learner.learn("hello skill demo", module="demo")
    assert report["error"] == ""
    assert report["researched"] == 2
    assert report["extracted"] == 3  # say hello warmly / wave / nod
    assert report["learned"] == 3
    assert report["rejected"] == 0
    assert sorted(report["skills"]) == sorted(
        ["Say hello warmly", "Wave hello", "Nod hello"])
    registry = LearnedRegistry(db)
    skill = registry.get_skill("demo", "Wave hello")
    assert skill is not None
    assert skill["status"] == "learned"
    assert skill["sources"], "a learned skill names its sources"
    assert any("example.test" in s["url"] for s in skill["sources"])
    assert skill["verification"]["ok"] is True
    assert skill["verification"]["evidence"], "evidence is recorded"
    assert skill["verify_path"] == "nomorals.learning.demo:verify_hello_skill"


def test_extraction_dedupes_and_cites_both_sources(tmp_path):
    drafts = extract_techniques(HELLO_SOURCES)
    names = [d["name"] for d in drafts]
    assert names.count("Say hello warmly") == 1
    warm = next(d for d in drafts if d["name"] == "Say hello warmly")
    assert len(warm["sources"]) == 2, "both sources cited"


# ── 2. a learned skill runs end to end (demo hello skill) ───────────

def test_demo_hello_skill_runs(tmp_path):
    db = _db(tmp_path)
    register_demo(db)
    skill = {
        "name": "Say hello warmly",
        "module": "demo",
        "implementation": {
            "kind": "recipe", "technique": "Say hello warmly",
            "description": "Greet the room by name, then smile.",
        },
    }
    result = verify_hello_skill(skill)
    assert result["ok"] is True
    assert "hello" in result["evidence"].lower()
    # ... and through the learner it lands learned, not just claimed.
    learner = UniversalLearner(
        db, researcher=lambda area, max_sources=0: [Source(
            url="https://example.test/h",
            text="# Say hello warmly\nGreet the room by name.\n")])
    report = learner.learn("hello skill demo", module="demo")
    assert report["learned"] == 1
    assert LearnedRegistry(db).get_skill(
        "demo", "Say hello warmly")["status"] == "learned"


# ── 3. the learner refuses to claim a skill it cannot run ───────────

def _failing_verify(skill):
    return {"ok": False, "evidence": "render crashed: boom"}


def _raising_verify(skill):
    raise RuntimeError("verify exploded")


@pytest.mark.parametrize("verify,reason", [
    (_failing_verify, "render crashed"),
    (_raising_verify, "verify raised"),
])
def test_refuses_skill_it_cannot_run(tmp_path, verify, reason):
    db = _db(tmp_path)
    register_module("wobbly", interests=["wobbly things"],
                    verify=verify, db=db)
    learner = UniversalLearner(db, researcher=stub_researcher)
    report = learner.learn("wobbly things", module="wobbly")
    assert report["learned"] == 0
    assert report["rejected"] == 3
    assert all(reason in r["reason"] for r in report["refused"])
    assert report["skills"] == []
    registry = LearnedRegistry(db)
    for name in ("Say hello warmly", "Wave hello", "Nod hello"):
        skill = registry.get_skill("wobbly", name)
        assert skill is not None, "refusals are recorded too"
        assert skill["status"] == "rejected"
        assert skill["verification"]["ok"] is False


def test_refuses_skill_with_no_verify_function(tmp_path):
    db = _db(tmp_path)
    register_module("noverify", interests=["mystery area"], db=db)
    learner = UniversalLearner(db, researcher=stub_researcher)
    report = learner.learn("mystery area", module="noverify")
    assert report["learned"] == 0
    assert report["rejected"] == 3
    assert "no verify function" in report["refused"][0]["reason"]
    assert LearnedRegistry(db).skills(status="learned") == []


def test_refuses_skill_with_no_module_at_all(tmp_path):
    db = _db(tmp_path)
    learner = UniversalLearner(db, researcher=stub_researcher)
    report = learner.learn("unowned area")
    assert report["learned"] == 0 and report["rejected"] == 3
    assert LearnedRegistry(db).skills(status="learned") == []


_FLAKY_STATE = {"works": True}


def flaky_verify(skill):
    if _FLAKY_STATE["works"]:
        return {"ok": True, "evidence": "ran fine"}
    return {"ok": False, "evidence": "broke later"}


def test_reverify_demotes_a_skill_that_stopped_working(tmp_path):
    db = _db(tmp_path)
    _FLAKY_STATE["works"] = True
    register_module("flaky", interests=["flaky area"],
                    verify=flaky_verify, db=db)
    learner = UniversalLearner(db, researcher=lambda a, max_sources=0: [
        Source(url="https://example.test/f",
               text="# Flaky trick\nDo the flaky thing.\n")])
    assert learner.learn("flaky area", module="flaky")["learned"] == 1
    registry = LearnedRegistry(db)
    assert registry.get_skill("flaky", "Flaky trick")["status"] == "learned"
    _FLAKY_STATE["works"] = False
    out = registry.reverify("flaky", "Flaky trick")
    assert out["ok"] is False and out["status"] == "stale"
    assert registry.get_skill("flaky", "Flaky trick")["status"] == "stale"


# ── 4. a module plugs in with the documented minimal steps ──────────

def verify_widget_skill(skill):
    impl = skill.get("implementation") or {}
    if "widget" not in str(impl.get("description") or "").lower():
        return {"ok": False, "evidence": "not a widget technique"}
    return {"ok": True, "evidence": "widget skill ran on a fixture"}


def test_module_plug_in_documented_minimal_steps(tmp_path):
    """The exact snippet from docs/LEARNING_SUBSTRATE.md, verbatim
    in shape: one registration call + one verify function."""
    db = _db(tmp_path)

    from nomorals.learning import register_module

    register_module(
        "widget",
        interests=["widget tricks"],
        verify=verify_widget_skill,
        db=db,
    )
    names = [m.name for m in list_modules(db)]
    assert "widget" in names
    reg = next(m for m in list_modules(db) if m.name == "widget")
    assert reg.interests == ["widget tricks"]
    assert reg.verify_path.endswith(":verify_widget_skill")
    learner = UniversalLearner(db, researcher=lambda a, max_sources=0: [
        Source(url="https://example.test/w",
               text="# Widget spin\nSpin the widget twice.\n")])
    report = learner.learn("widget tricks", module="widget")
    assert report["learned"] == 1
    assert report["skills"] == ["Widget spin"]


# ── 5. the tick picks a new area without being told ─────────────────

def test_tick_picks_next_area_itself(tmp_path):
    db = _db(tmp_path)
    register_module("alpha", interests=["alpha area"],
                    verify=verify_hello_skill, db=db)
    register_module("beta", interests=["beta area"],
                    verify=verify_hello_skill, db=db)
    learner = UniversalLearner(db, researcher=stub_researcher)
    first = run_learning_tick(db, learner=learner)
    assert first["ok"] is True
    assert first["area"] in ("alpha area", "beta area")
    assert first["source"] == "interest"
    assert first["learned"] == 3
    # The second tick must pick the OTHER area — not re-learn the
    # first one, and not ask anyone.
    second = run_learning_tick(db, learner=learner)
    assert second["area"] in ("alpha area", "beta area")
    assert second["area"] != first["area"]
    assert second["learned"] == 3


def test_tick_rotates_within_one_module(tmp_path):
    db = _db(tmp_path)
    register_module("solo", interests=["first area", "second area"],
                    verify=verify_hello_skill, db=db)
    learner = UniversalLearner(db, researcher=stub_researcher)
    first = run_learning_tick(db, learner=learner)
    assert first["area"] == "first area"
    # The first interest was just attempted, so the second tick
    # skips it (hour gate) and rotates to the next interest.
    second = run_learning_tick(db, learner=learner)
    assert second["area"] == "second area"


def test_tick_idles_honestly_with_nothing_registered(tmp_path):
    db = _db(tmp_path)
    assert choose_next_area(db) is None
    report = run_learning_tick(db, researcher=stub_researcher)
    assert report["ok"] is True
    assert report["area"] == ""
    assert report["learned"] == 0
    assert "nothing to learn" in report["note"]


def test_tick_falls_back_to_the_research_frontier(tmp_path):
    db = _db(tmp_path)
    registry = LearnedRegistry(db)
    registry.add_frontier("neighbouring area",
                          "https://example.test/n")
    picked = choose_next_area(db)
    assert picked == {"area": "neighbouring area", "module": "",
                      "source": "frontier"}


# ── 6. unlimited default — no cap enforced ─────────────────────────

def test_unlimited_defaults_and_no_cap_enforced(tmp_path):
    cfg = learn_config()
    assert cfg["max_sources"] == 0, "0 = unlimited is the default"
    assert cfg["max_techniques"] == 0
    db = _db(tmp_path)
    register_demo(db)
    learner = UniversalLearner(
        db, researcher=lambda a, max_sources=0: _many_sources(25))
    report = learner.learn("hello skill demo", module="demo")
    assert report["researched"] == 25, "no cap truncated the research"
    assert report["extracted"] == 25
    assert report["learned"] == 25
    # And a configured cap is honoured when the owner sets one
    # (the researcher receives the cap; the learner enforces the
    # technique cap itself).
    learner2 = UniversalLearner(
        db, researcher=lambda a, max_sources=0: (
            _many_sources(25)[:int(max_sources)] if max_sources
            else _many_sources(25)))
    report2 = learner2.learn("hello skill demo", module="demo",
                             max_sources=5, max_techniques=3)
    assert report2["researched"] == 5
    assert report2["extracted"] == 3


def test_research_queries_are_open_not_a_topic_list():
    queries = research_queries("capcut speed ramps")
    assert len(queries) == 3
    assert all("capcut speed ramps" in q for q in queries)
    assert research_queries("") == []


# ── 7. ported strategies: promote + match + transfer ───────────────

def test_strategies_promote_match_transfer(tmp_path):
    db = _db(tmp_path)
    rec = promote_lesson(
        db,
        lesson={"kind": "learn", "name": "video:beat_pulse",
                "n": 12, "rate": 0.9, "bound": 0.7},
        tactic="cut on the beat; a cut costs nothing and a missed "
               "beat costs the whole clip",
        domains=["video"], tags=["beat", "cut"], kinds=["learn"],
        origin_domain="video")
    assert rec is not None and rec["name"] == "video:beat_pulse"
    assert get_strategy(db, "video:beat_pulse")["tactic"].startswith(
        "cut on the beat")
    # Same-domain match.
    matched = match_strategies(db, domain="video", tags=["beat"])
    assert matched and matched[0]["name"] == "video:beat_pulse"
    assert matched[0]["transferred"] is False
    # Cross-domain transfer: the tactic proposes itself to music,
    # flagged as transferred.
    moved = match_strategies(db, domain="music", tags=["beat", "cut"])
    assert moved and moved[0]["name"] == "video:beat_pulse"
    assert moved[0]["transferred"] is True
    assert "tag:beat" in moved[0]["match_reasons"]


# ── 8. learned skills feed the living-learning spine ───────────────

def test_learned_skill_feeds_spine_and_digest(tmp_path):
    db = _db(tmp_path)
    register_demo(db)
    learner = UniversalLearner(db, researcher=stub_researcher)
    report = learner.learn("hello skill demo", module="demo")
    assert report["learned"] == 3
    # The strategy is there synchronously (promote_lesson is a
    # direct write), and the digest the brain reads carries it.
    digest = ll.digest_for_brain(db)
    assert "Learned strategies" in digest
    assert "Say hello warmly" in digest
    # The journal row lands async (record_action's default) — poll
    # like the living-learning tests do.
    deadline = time.time() + 10
    while time.time() < deadline:
        grades = ll.grade_slices(db, kind="learn")
        if any(g["name"].startswith("demo:") for g in grades):
            break
        time.sleep(0.1)
    grades = {g["name"]: g for g in ll.grade_slices(db, kind="learn")}
    assert any(name.startswith("demo:") for name in grades), (
        "learned skills must be journaled as action:learn outcomes")


def test_feed_to_spine_is_fail_open(tmp_path):
    # No db at all: nothing raises, nothing is claimed.
    assert feed_to_spine(None, {"module": "demo",
                                "name": "Hello"}) == {
        "journaled": False, "strategy": None}
    # A skill with no name/module: same.
    db = _db(tmp_path)
    assert feed_to_spine(db, {})["strategy"] is None


# ── 9. surfaces: /learn system text ─────────────────────────────────

def test_system_surface_status_skills_modules(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from nomorals.learn.chat import control_learn

    db = _db(tmp_path)
    ctx = SimpleNamespace(db=db)
    assert "no learning runs yet" in control_learn(
        "system status", context=ctx)
    assert "no modules plugged in yet" in control_learn(
        "system modules", context=ctx)
    register_demo(db)
    assert "demo" in control_learn("system modules", context=ctx)
    assert "no skills recorded" in control_learn(
        "system skills", context=ctx)


def test_system_surface_teach_uses_stubbed_researcher(
        tmp_path, monkeypatch):
    from types import SimpleNamespace

    from nomorals.learn.chat import control_learn

    monkeypatch.setattr(
        "nomorals.learning.learner.default_research", stub_researcher)
    db = _db(tmp_path)
    register_demo(db)
    ctx = SimpleNamespace(db=db)
    text = control_learn("system teach hello skill demo demo",
                         context=ctx)
    assert "3 learned" in text
    assert "Say hello warmly" in text
    assert "0 refused" in text
    assert "learned skills: 3" in control_learn(
        "system status", context=ctx)


def test_system_surface_teach_refusal_is_plain(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from nomorals.learn.chat import control_learn

    monkeypatch.setattr(
        "nomorals.learning.learner.default_research", stub_researcher)
    db = _db(tmp_path)
    ctx = SimpleNamespace(db=db)
    text = control_learn("system teach hello skill demo", context=ctx)
    assert "0 learned" in text
    assert "3 refused" in text
    assert "no verify function" in text


def test_learn_without_context_uses_standalone_registry(tmp_path,
                                                        monkeypatch):
    """Chat/CLI without a db falls back to the standalone file —
    never to a junk path, never a crash."""
    from nomorals.learn.chat import control_learn

    standalone = str(tmp_path / "standalone-learning.db")
    monkeypatch.setattr(
        "nomorals.learning.registry.default_registry_path",
        lambda: standalone)
    text = control_learn("system status")
    assert "learned skills: 0" in text
    assert "no learning runs yet" in text
