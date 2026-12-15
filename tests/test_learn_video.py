"""Slice B — video-editing proof for the universal learner.

Every learned technique renders on a fixture clip and passes the
learner's own QA gate (``verify_video_skill``: self_review +
frames_vary); a broken technique is refused, not learned; the video
module registers and the tick learns a video technique end to end
with a stubbed researcher; the learned effects are reachable through
the studio brain tools.

Renders run at the verifier's fixture size (320x240 @ 24fps, 3 s)
to keep the suite fast; the 640x360 proof renders live in
``examples/learned-video/`` (see ``make_proofs.py`` + README).
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.learning import (
    UniversalLearner,
    list_modules,
    run_learning_tick,
)
from nomorals.learning.registry import LearnedRegistry
from nomorals.learning.research import Source
from nomorals.media.edit_engine.effects import list_effects
from nomorals.media.edit_engine.learn import (
    FIXTURE_BEATS,
    FIXTURE_WORDS,
    implement_video_technique,
    register_learned_effect,
    register_video,
    verify_video_skill,
)
from nomorals.storage.db import Database


@pytest.fixture(autouse=True)
def _isolate_module_registry():
    """Each test starts with an empty in-memory module registry."""
    from nomorals.learning.registry import _MODULES

    saved = dict(_MODULES)
    _MODULES.clear()
    yield
    _MODULES.clear()
    _MODULES.update(saved)


def _db(tmp_path, name="learn.db"):
    return Database(str(tmp_path / name))


def _skill(name, implementation):
    return {"name": name, "implementation": implementation}


def _effect(effect, params=None, fixture=None):
    impl = {"kind": "edit_engine_effect", "effect": effect,
            "params": params or {}}
    if fixture:
        impl["fixture"] = fixture
    return impl


# ── 1. one verify test per learned technique ─────────────────────────

#: (name, implementation) — one render + QA pass per technique.
LEARNED_TECHNIQUES = [
    ("caption pop (Hormozi)", _effect(
        "caption_pop", {"words": [dict(w) for w in FIXTURE_WORDS],
                        "style": "hormozi", "animate": "pop"})),
    ("caption bounce", _effect(
        "caption_pop", {"words": [dict(w) for w in FIXTURE_WORDS],
                        "style": "beast-bounce", "animate": "bounce"})),
    ("eased speed ramp", _effect(
        "velocity_ramp", {"ramps": [[0.0, 0.5, 1.0],
                                    [0.5, 2.0, 1.0, 0.4, "smooth"],
                                    [2.0, 3.0, 2.0]]})),
    ("freeze frame", _effect(
        "freeze_frame", {"time": 1.0, "duration": 0.8})),
    ("green screen", _effect("green_screen", {}, fixture="green")),
    ("background blur", _effect(
        "background_blur", {"radius": 12.0}, fixture="green")),
    ("VHS tracking", _effect("vhs", {})),
    ("pixelate", _effect("pixelate", {"size": 16})),
    ("edge glow", _effect("edge_glow", {})),
    ("posterize", _effect("posterize", {"levels": 4})),
    ("hue cycle", _effect("hue_cycle", {"period": 4.0})),
    ("drop flash", _effect(
        "drop_flash", {"beats": list(FIXTURE_BEATS)})),
    ("beat-sync auto-cut", {"kind": "beat_cut",
                            "beats": list(FIXTURE_BEATS), "n_clips": 2}),
    ("template velocity_edit", {"kind": "edit_template",
                                "template": "velocity_edit", "n_clips": 1}),
    ("template photo_dump", {"kind": "edit_template",
                             "template": "photo_dump", "n_clips": 2}),
    ("template lyric_video", {"kind": "edit_template",
                              "template": "lyric_video", "n_clips": 1}),
    ("template amv", {"kind": "edit_template",
                      "template": "amv", "n_clips": 2}),
]


@pytest.mark.parametrize("name,implementation", LEARNED_TECHNIQUES,
                         ids=[n for n, _ in LEARNED_TECHNIQUES])
def test_learned_technique_renders_and_passes_qa(name, implementation):
    """A learned technique renders on the fixture and passes QA."""
    result = verify_video_skill(_skill(name, implementation))
    assert result["ok"] is True, result["evidence"]
    assert "self_review passed=True" in result["evidence"]
    assert "frames_vary" in result["evidence"]


# ── 2. verify refuses what it cannot run ─────────────────────────────

@pytest.mark.parametrize("name,implementation,reason", [
    ("unknown effect, no filter",
     _effect("not_a_real_effect", {}), "unknown effect"),
    ("generic recipe, no runnable kind",
     {"kind": "recipe", "technique": "Be creative"},
     "no runnable video recipe"),
    ("dynamic effect, disallowed filter",
     {"kind": "dynamic_effect", "effect": "learned_movie",
      "filter": "movie='x.mp4'", "param_specs": {}},
     "not on the learned allowlist"),
    ("dynamic effect, undeclared placeholder",
     {"kind": "dynamic_effect", "effect": "learned_bad",
      "filter": "eq=brightness={nope}", "param_specs": {}},
     "no declared ParamSpec"),
])
def test_verify_refuses_broken_technique(name, implementation, reason):
    result = verify_video_skill(_skill(name, implementation))
    assert result["ok"] is False, result["evidence"]
    assert reason in result["evidence"], result["evidence"]


# ── 3. dynamic learned effects ───────────────────────────────────────

def test_dynamic_learned_effect_registers_and_renders():
    """A learned filter recipe becomes a real effect and renders."""
    effect = register_learned_effect(
        "learned_negate", "negate", param_specs={})
    assert effect == "learned_negate"
    assert "learned_negate" in list_effects()
    result = verify_video_skill(_skill("Negate", {
        "kind": "dynamic_effect", "effect": "learned_negate",
        "filter": "negate", "param_specs": {}}))
    assert result["ok"] is True, result["evidence"]


def test_implement_video_technique_mapping():
    """Extracted technique words map to the concrete recipes."""
    cases = [
        ("VHS Tracking", "vhs"),
        ("Hormozi-Style Captions", "caption_pop"),
        ("Freeze frame", "freeze_frame"),
        ("TikTok Green Screen Effect", "green_screen"),
        ("Background blur", "background_blur"),
        ("Pixelate effect", "pixelate"),
    ]
    for name, effect in cases:
        impl = implement_video_technique({"name": name})
        assert impl.get("effect") == effect, (name, impl)
    assert implement_video_technique(
        {"name": "CapCut Velocity Template"}
    ).get("template") == "velocity_edit"
    assert implement_video_technique(
        {"name": "How To Do Velocity Edits on Capcut"}
    ).get("effect") == "velocity_ramp"
    assert implement_video_technique(
        {"name": "Beat Sync Auto Cut"}
    ).get("kind") == "beat_cut"
    # Nothing maps: the generic recipe, which verify refuses.
    assert implement_video_technique(
        {"name": "Choose a readable style"}
    ).get("kind") == "recipe"


# ── 4. registration ──────────────────────────────────────────────────

def test_registration_video_module_visible_to_tick(tmp_path):
    """The video module registers with its interests + verify path."""
    db = _db(tmp_path)
    register_video(db)
    modules = list_modules(db)
    assert "video" in [m.name for m in modules]
    reg = next(m for m in modules if m.name == "video")
    assert "CapCut auto captions" in reg.interests
    assert "TikTok retro filters" in reg.interests
    assert reg.verify_path.endswith(":verify_video_skill")
    assert reg.implement_path.endswith(":implement_video_technique")


def test_learned_effects_are_in_the_registry(tmp_path):
    """The brain-visible effect list carries the learned effects."""
    for effect in ("caption_pop", "green_screen", "background_blur",
                   "vhs", "pixelate", "edge_glow", "posterize",
                   "hue_cycle", "drop_flash"):
        assert effect in list_effects(), effect


# ── 5. tick learns a video technique end to end ──────────────────────

def _vhs_researcher(area, max_sources=0):
    return [Source(
        url="https://example.test/vhs-guide",
        title="VHS tracking guide",
        text=("# VHS look\n"
              "Add tracking lines and noise for a retro tape feel.\n"
              "\n"
              "## Pixelate effect\n"
              "Blocky pixels sell the 80s look.\n"),
        snippet="retro video effects",
    )]


def test_tick_learns_video_technique_end_to_end(tmp_path):
    """The tick learns a video technique with a stubbed researcher."""
    db = _db(tmp_path)
    register_video(db)
    learner = UniversalLearner(db, researcher=_vhs_researcher)
    report = run_learning_tick(db, learner=learner)
    assert report["ok"] is True, report
    assert report["learned"] >= 1, report
    registry = LearnedRegistry(db)
    skill = registry.get_skill("video", "VHS look")
    assert skill is not None
    assert skill["status"] == "learned"
    assert skill["sources"], "a learned skill names its sources"
    assert skill["verification"]["ok"] is True
    assert skill["verification"]["evidence"]


# ── 6. studio surface ────────────────────────────────────────────────

def test_studio_apply_effect_reaches_learned_effect(tmp_path):
    """A learned effect is callable through the brain tool path."""
    from nomorals.media.edit_engine.learn import make_fixture_clip
    from nomorals.tools.registry import ToolRegistry

    fixture = make_fixture_clip(tmp_path / "fixture.mp4")
    context = SimpleNamespace(
        workspace=str(tmp_path),
        settings=SimpleNamespace(workspace_dir=str(tmp_path)),
        db=None, router=None)
    registry = ToolRegistry(context, default_grant_mode="all")
    registry.register_builtins()
    outcome = registry.call("studio_apply_effect", actor="test",
                            path=str(fixture), effect="pixelate",
                            params={"size": 16})
    assert outcome.ok, outcome.error
    assert Path(outcome.value["output"]).is_file()
    props = registry.call("studio_effect_properties", actor="test",
                          effect="vhs")
    assert props.ok, props.error
    assert props.value["effect"] == "vhs"
    templates = registry.call("studio_edit_template", actor="test")
    assert templates.ok, templates.error
    names = [t["name"] for t in templates.value["templates"]]
    assert "velocity_edit" in names
    assert "amv" in names
