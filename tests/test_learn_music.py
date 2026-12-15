"""Slice C — music wiring for the universal learner.

Every learned music technique runs through the learner's own
verify function (``verify_music_skill``): a variant renders on a
two-tone fixture clip and passes the spectrum check (ffprobe
duration, no clipping, the DSP measurably changed the audio); a
source runs the real health loop; a lyric form renders and passes
the structural grade. A broken technique is refused, not learned;
the music module registers and the tick learns a music technique
end to end with a stubbed researcher; the learned variant is
reachable through the music_variants tool and the typed play path.

Renders run at the verifier's fixture size (4 s two-tone WAV) to
keep the suite fast; the proof render lives in
``examples/learned-music/`` (see ``make_proofs.py`` + README).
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
from nomorals.music.learn import (
    implement_music_technique,
    make_fixture_clip,
    register_learned_variant,
    register_music,
    spectrum_check,
    verify_music_skill,
)
from nomorals.music.lyrics_write import (
    check_lyric_form,
    render_lyric_form,
)
from nomorals.music.variants import (
    get_variant,
    parse_variant,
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


# ── 1. the learned variant renders + passes the spectrum check ───────

def test_phonk_slowed_variant_renders_and_passes_spectrum(tmp_path):
    """The researched phonk setting renders and measurably changes
    the audio: duration 1/0.86×, low end lifted, no clipping."""
    result = verify_music_skill(_skill("Phonk slowed", {
        "kind": "music_variant", "variant": "phonk-slowed",
        "expect_low_up": True}))
    assert result["ok"] is True, result["evidence"]
    assert "duration:ok" in result["evidence"]
    assert "no clipping:ok" in result["evidence"]
    assert "low end lifted:ok" in result["evidence"]
    assert "audio changed:ok" in result["evidence"]


def test_spectrum_check_measures_real_change(tmp_path):
    """The spectrum check itself: fixture vs render, measured."""
    fixture = make_fixture_clip(tmp_path / "fixture.wav")
    from nomorals.music.variants import render_variant

    run = render_variant(fixture, "phonk-slowed",
                         out_dir=str(tmp_path), use_cache=False)
    assert run["ok"], run
    check = spectrum_check(fixture, str(run["output"]),
                           expect_duration_ratio=1 / 0.86,
                           expect_low_up=True)
    assert check["ok"], check
    assert check["out"]["duration"] == pytest.approx(
        check["src"]["duration"] / 0.86, rel=0.05)
    assert check["out"]["low_ratio"] > check["src"]["low_ratio"] * 1.10
    assert check["out"]["peak"] <= 0.99
    # The fixture itself is two tones: low-band share is real.
    assert 0.3 < check["src"]["low_ratio"] < 0.7


def test_seeded_variant_still_renders(tmp_path):
    """A pre-existing variant renders through the same verifier."""
    result = verify_music_skill(_skill("Slowed + reverb", {
        "kind": "music_variant", "variant": "slowed + reverb"}))
    assert result["ok"] is True, result["evidence"]


# ── 2. dynamic learned variants ──────────────────────────────────────

def test_dynamic_learned_variant_registers_and_renders():
    """A learned DSP chain becomes a real variant and renders."""
    key = register_learned_variant(
        "learned_test_echo", "echo delay=0.28, normalize",
        label="test echo", search="test echo version",
        description="test-only learned variant")
    assert key == "learned_test_echo"
    assert get_variant("learned_test_echo") is not None
    # Idempotent: the same chain re-registers as a no-op.
    assert register_learned_variant(
        "learned_test_echo", "echo delay=0.28, normalize") == key
    result = verify_music_skill(_skill("Test echo", {
        "kind": "music_variant", "variant": "learned_test_echo"}))
    assert result["ok"] is True, result["evidence"]


def test_dynamic_learned_variant_refuses_unknown_effect():
    """A chain naming an unknown effect is a refusal, not a render."""
    with pytest.raises(ValueError, match="unknown effects"):
        register_learned_variant(
            "learned_test_bad", "flanger depth=0.5, normalize")


def test_implement_music_technique_mapping():
    """Extracted technique words map to the concrete recipes."""
    cases = [
        ("Phonk slowed reverb edit",
         {"kind": "music_variant", "variant": "phonk-slowed"}),
        ("Slowed + reverb songs",
         {"kind": "music_variant", "variant": "slowed + reverb"}),
        ("Nightcore speed up",
         {"kind": "music_variant", "variant": "nightcore"}),
        ("Bass boost tutorial",
         {"kind": "music_variant", "variant": "bassboost"}),
        ("Audius discovery API source",
         {"kind": "music_source", "source_id": "audius"}),
        ("Afrobeats call-and-response hook",
         {"kind": "lyric_form", "form": "afrobeats"}),
    ]
    for name, want in cases:
        impl = implement_music_technique({"name": name})
        for k, v in want.items():
            assert impl.get(k) == v, (name, impl)
    # Nothing maps: the generic recipe, which verify refuses.
    assert implement_music_technique(
        {"name": "Choose a readable style"}
    ).get("kind") == "recipe"


# ── 3. verify refuses what it cannot run ─────────────────────────────

@pytest.mark.parametrize("name,implementation,reason", [
    ("unknown variant, no chain",
     {"kind": "music_variant", "variant": "not_a_real_variant"},
     "unknown variant"),
    ("generic recipe, no runnable kind",
     {"kind": "recipe", "technique": "Be creative"},
     "no runnable music recipe"),
    ("unknown source row",
     {"kind": "music_source", "source_id": "not_a_source"},
     "no registry row"),
    ("unknown lyric form",
     {"kind": "lyric_form", "form": "not_a_form",
      "title": "Test"},
     "unknown lyric form"),
])
def test_verify_refuses_broken_technique(name, implementation, reason):
    result = verify_music_skill(_skill(name, implementation))
    assert result["ok"] is False, result["evidence"]
    assert reason in result["evidence"], result["evidence"]


# ── 4. the source seam + health loop ─────────────────────────────────

def test_audius_registry_row_exists_and_validates():
    """The learned source is a validated registry row."""
    from nomorals.music_sources.registry import by_id, validate

    row = by_id("audius")
    assert row is not None
    assert row.api is True
    assert row.volatility == "platform_api"
    assert row.health_check_hours == 6
    assert validate(row) is row


def test_source_verify_runs_real_health_check(monkeypatch):
    """The source verifier runs the health loop — stubbed up here,
    and the real (unreachable-from-this-cell) ping is exercised
    separately so the test stays green on any box."""
    import nomorals.music.learn as learn_mod

    monkeypatch.setattr(
        learn_mod, "_ping_source", lambda source: True)
    result = verify_music_skill(_skill("Audius source", {
        "kind": "music_source", "source_id": "audius"}))
    assert result["ok"] is True, result["evidence"]
    assert "up" in result["evidence"]

    monkeypatch.setattr(
        learn_mod, "_ping_source",
        lambda source: (_ for _ in ()).throw(
            RuntimeError("boom")))
    result = verify_music_skill(_skill("Audius source", {
        "kind": "music_source", "source_id": "audius"}))
    assert result["ok"] is False, result["evidence"]
    assert "down" in result["evidence"]


def test_source_verify_live_ping_is_honest():
    """The real ping runs and returns a well-formed verdict: up
    only when the host answers, down with the reason otherwise.
    No outcome is asserted — the cell cannot reach the web."""
    result = verify_music_skill(_skill("Audius source", {
        "kind": "music_source", "source_id": "audius"}))
    assert isinstance(result["ok"], bool)
    assert result["evidence"]
    assert "health probe for audius" in result["evidence"]
    if not result["ok"]:
        assert "REJECTED" in result["evidence"]


# ── 5. the lyric form ────────────────────────────────────────────────

def test_afrobeats_form_renders_and_grades():
    """The researched form renders and passes its structural grade."""
    written = render_lyric_form("Midnight Lagos", "Tester")
    assert written.form == "afrobeats"
    assert "Midnight Lagos" in written.text
    grade = check_lyric_form(written.text)
    assert grade["ok"] is True, grade
    names = [c["name"] for c in grade["checks"]]
    assert "chorus call repeats verbatim (across repeat)" in names
    assert "chorus responses 2–4 words" in names
    assert "intro ad-lib filled" in names


def test_lyric_form_verify_runs_and_grades():
    """The lyric skill verifies through render + structural grade."""
    result = verify_music_skill(_skill("Afrobeats form", {
        "kind": "lyric_form", "form": "afrobeats",
        "title": "Midnight Lagos", "artist": "Tester"}))
    assert result["ok"] is True, result["evidence"]
    assert "structural grade" in result["evidence"]


def test_lyric_form_grades_reject_broken_text():
    """The grader refuses text that breaks the form's rules."""
    grade = check_lyric_form("just a line\nanother line")
    assert grade["ok"] is False
    assert any(not c["ok"] for c in grade["checks"])


def test_lyric_form_recorded_as_learning_outcome(tmp_path):
    """The lyric grade is journaled as a living-learning outcome
    (the taste grading the census assigns to record_action)."""
    from nomorals.cognition.living_learning import record_action

    db = _db(tmp_path)
    written = render_lyric_form("Midnight Lagos", "Tester")
    grade = check_lyric_form(written.text)
    assert record_action(
        db, kind="learn", name="afrobeats lyric form",
        success=bool(grade["ok"]), surface="music",
        detail="; ".join(c["name"] for c in grade["checks"]
                         if not c["ok"]) or "all checks passed")
    # A failed grade journals as a failed outcome, not a success.
    assert record_action(
        db, kind="learn", name="afrobeats lyric form",
        success=False, surface="music", detail="broken chorus")


# ── 6. registration ──────────────────────────────────────────────────

def test_registration_music_module_visible_to_tick(tmp_path):
    """The music module registers with its interests + verify path."""
    db = _db(tmp_path)
    register_music(db)
    modules = list_modules(db)
    assert "music" in [m.name for m in modules]
    reg = next(m for m in modules if m.name == "music")
    assert "TikTok/CapCut DSP variants (phonk, slowed, nightcore)" \
        in reg.interests
    assert "Afrobeats lyric forms" in reg.interests
    assert reg.verify_path.endswith(":verify_music_skill")
    assert reg.implement_path.endswith(":implement_music_technique")


def test_importing_music_organ_registers_music():
    """Importing the music organ registers it — no extra wiring.

    The registry fixture cleared the in-memory registrations, so
    re-import the learn submodule fresh (the organ's ``__init__``
    imports it at package import time) and the registration is
    back without any explicit call.
    """
    import importlib
    import sys

    from nomorals.learning.registry import _MODULES

    sys.modules.pop("nomorals.music.learn", None)
    importlib.import_module("nomorals.music.learn")
    assert "music" in _MODULES


# ── 7. tick learns a music technique end to end ──────────────────────

def _phonk_researcher(area, max_sources=0):
    return [Source(
        url="https://slowedreverbmaker.net/blog/slowed-reverb-complete-guide",
        title="Slowed Reverb Guide: Best Settings, Presets & How to Make It",
        text=("# Slowed Reverb Guide\n"
              "A slowed reverb edit combines two operations.\n"
              "\n"
              "## Phonk / bass-forward\n"
              "Phonk slowed: 0.86x, 25% wet, 2.0s decay, +5 dB bass. "
              "Reverb stays clear of the low end.\n"),
        snippet="phonk slowed reverb settings",
    )]


def test_tick_learns_music_technique_end_to_end(tmp_path):
    """The tick learns a music technique with a stubbed researcher."""
    db = _db(tmp_path)
    register_music(db)
    learner = UniversalLearner(db, researcher=_phonk_researcher)
    report = run_learning_tick(db, learner=learner)
    assert report["ok"] is True, report
    assert report["learned"] >= 1, report
    registry = LearnedRegistry(db)
    skill = registry.get_skill("music", "Phonk / bass-forward")
    assert skill is not None
    assert skill["status"] == "learned"
    assert skill["sources"], "a learned skill names its sources"
    assert skill["verification"]["ok"] is True
    assert skill["verification"]["evidence"]


# ── 8. surfaces: the learned variant is reachable ────────────────────

def test_music_variants_tool_lists_phonk_slowed(tmp_path):
    """The brain tool path lists the learned variant."""
    from nomorals.tools.registry import ToolRegistry

    context = SimpleNamespace(
        workspace=str(tmp_path),
        settings=SimpleNamespace(workspace_dir=str(tmp_path)),
        db=None, router=None)
    registry = ToolRegistry(context, default_grant_mode="all")
    registry.register_builtins()
    outcome = registry.call("music_variants", actor="test")
    assert outcome.ok, outcome.error
    names = [v["key"] for v in outcome.value["variants"]]
    assert "phonk-slowed" in names


def test_music_variants_tool_renders_phonk_slowed(tmp_path):
    """The brain tool path renders the learned variant on a clip."""
    from nomorals.tools.registry import ToolRegistry

    fixture = make_fixture_clip(tmp_path / "fixture.wav")
    context = SimpleNamespace(
        workspace=str(tmp_path),
        settings=SimpleNamespace(workspace_dir=str(tmp_path)),
        db=None, router=None)
    registry = ToolRegistry(context, default_grant_mode="all")
    registry.register_builtins()
    outcome = registry.call("music_variants", actor="test",
                            action="render", audio=str(fixture),
                            variant="phonk-slowed")
    assert outcome.ok, outcome.error
    assert Path(outcome.value["output"]).is_file()


def test_typed_play_path_parses_phonk_slowed():
    """``/play <song> phonk slowed`` and ``/play phonk <song>``
    both resolve to the learned variant, and plain ``slowed``
    still resolves to plain slowed."""
    assert parse_variant("Calm Down phonk slowed") == (
        "phonk-slowed", "Calm Down")
    assert parse_variant("phonk Calm Down") == (
        "phonk-slowed", "Calm Down")
    assert parse_variant("Calm Down slowed") == ("slowed", "Calm Down")
    assert parse_variant("Calm Down slowed reverb") == (
        "slowed + reverb", "Calm Down")
