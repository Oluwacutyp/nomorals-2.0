"""Caps sweep, slice 29: remaining enforced constants (round 7) +
dead-constant cleanup.

Converts 18 hardcoded constants into the registered cap registry —
media 4 (videogen codegen HTML bytes, studio-color LUT size,
typography preview size, videogen narration layout passes), codews 8
(compute query chars [registration-only] + pow, explain command
chars + fragments [registration-only] + subst depth, man-corpus
excerpt + man-text chars, run output cap), arena 4 (researcher
dedupe days, SOTA organs, tick budget, survey budget), agents 2
(osint-graph max-steps + time-budget entry clamps). Also fixes the
resolver-wide ``limit or 8`` in media/resolver.py (an explicit 0 is
now unlimited; only None falls back to 8) and the stale
DAILY_STREAK_CAP display in social/site.py (the page now reads the
live per-group cap; the constant is deleted). Then deletes 102
provably-unused dead constants plus DAILY_STREAK_CAP (103 total),
with a guard test so they cannot silently regrow.

Every enforcement point was verified at 0: first-N sites go through
``core.limits.take`` (0 = all); clip/gate sites gain a ``cap and
...`` guard; excerpt slices go through a helper that returns the
text whole at 0 (``[:0]`` would empty it); the OSINT runner takes
None sentinels for unlimited steps/time (``steps >= 0`` and
``elapsed > 0`` would stop a campaign instantly); the arena tick
takes ``deadline=None`` at 0 (``monotonic() + 0`` is already past)
and the survey already treats a 0 ``deadline_s`` as unbounded; the
resolver fans out with a 10**18 sentinel at 0 because per-source
adapters take limit literally (``[:limit]`` / API params).

Registry: 844 -> 862 caps (218 unlimited unchanged, protective
249 -> 257).
"""

from __future__ import annotations

import ast
import importlib
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from nomorals.core.limits import cap_value, registered_caps
from nomorals.tools.core_surfaces import CAP_OWNER_MODULES, caps_data

# (module, attribute, env key, default, protective, area,
#  registry module when the first registrant lives elsewhere)
SLICE29_SPECS: tuple[tuple[str, str, str, int | float, bool, str, str | None], ...] = (
    # media (4)
    ("nomorals.media.videogen.codegen", "_HTML_MAX_BYTES",
     "NM_MEDIA_VIDEOGEN_CODEGEN_MAX_HTML_BYTES", 2_000_000, True, "media", None),
    ("nomorals.media.studio_color", "_MAX_LUT_SIZE",
     "NM_MEDIA_STUDIO_COLOR_MAX_LUT_SIZE", 256, True, "media", None),
    ("nomorals.media.typography.service", "_PREVIEW_MAX_SIZE",
     "NM_MEDIA_TYPOGRAPHY_PREVIEW_MAX_SIZE", 28, False, "media", None),
    ("nomorals.media.videogen.narration", "_MAX_LAYOUT_PASSES",
     "NM_MEDIA_VIDEOGEN_NARRATION_MAX_LAYOUT_PASSES", 3, False, "media", None),
    # codews (8)
    ("nomorals.codews.compute", "_MAX_QUERY_CHARS",
     "NM_CODEWS_MAX_QUERY_CHARS", 500, False, "codews", None),
    ("nomorals.codews.compute", "_MAX_POW",
     "NM_CODEWS_MAX_POW", 1000, True, "codews", None),
    ("nomorals.codews.explain", "_MAX_COMMAND_CHARS",
     "NM_CODEWS_MAX_COMMAND_CHARS", 4000, False, "codews", None),
    ("nomorals.codews.explain", "_MAX_FRAGMENTS",
     "NM_CODEWS_MAX_FRAGMENTS", 200, False, "codews", None),
    ("nomorals.codews.explain", "_MAX_SUBST_DEPTH",
     "NM_CODEWS_MAX_SUBST_DEPTH", 10, True, "codews", None),
    ("nomorals.codews.man_corpus", "_MAX_EXCERPT_CHARS",
     "NM_CODEWS_MAX_EXCERPT_CHARS", 600, False, "codews", None),
    ("nomorals.codews.man_corpus", "_MAX_MAN_TEXT_CHARS",
     "NM_CODEWS_MAX_MAN_TEXT_CHARS", 500_000, True, "codews", None),
    ("nomorals.codews.run", "_OUTPUT_CAP",
     "NM_CODEWS_OUTPUT_CAP", 20_000, False, "codews", None),
    # arena (4)
    ("nomorals.agents.arena_researcher.loop", "DEFAULT_DEDUPE_DAYS",
     "NM_ARENA_RESEARCHER_DEDUPE_DAYS", 14, False, "arena", None),
    ("nomorals.agents.arena_researcher.loop", "DEFAULT_SOTA_ORGANS",
     "NM_ARENA_RESEARCHER_SOTA_ORGANS", 2, False, "arena", None),
    ("nomorals.agents.arena_researcher.loop", "DEFAULT_TICK_BUDGET_S",
     "NM_ARENA_TICK_BUDGET_S", 240.0, True, "arena", None),
    ("nomorals.agents.arena_researcher.loop", "DEFAULT_SURVEY_BUDGET_S",
     "NM_ARENA_SURVEY_BUDGET_S", 120.0, True, "arena", None),
    # agents (2)
    ("nomorals.agents.osint_graph", "_MAX_STEPS",
     "NM_AGENTS_OSINT_GRAPH_MAX_STEPS", 200, False, "agents", None),
    ("nomorals.agents.osint_graph", "_MAX_TIME_BUDGET_S",
     "NM_AGENTS_OSINT_GRAPH_TIME_BUDGET_MAX_S", 1800.0, True, "agents", None),
)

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


# ── registry completeness ────────────────────────────────────────────

def test_registry_totals_after_slice29():
    """844 -> 862: +4 media, +8 codews, +4 arena, +2 agents.
    Unlimited 218 unchanged, protective 249 -> 257.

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


def test_slice29_specs_registered_with_right_defaults():
    specs = {s.env_key: s for s in registered_caps()}
    assert len(SLICE29_SPECS) == 18
    for module, _attr, key, default, protective, area, reg_module in SLICE29_SPECS:
        assert key in specs, key
        assert specs[key].default == default, key
        assert specs[key].area == area, key
        assert specs[key].protective == protective, key
        assert specs[key].module == (reg_module or module), key


def test_slice29_keys_in_env_map():
    from nomorals.core.config import _ENV_MAP

    missing = [key for _m, _a, key, _d, _p, _ar, _r in SLICE29_SPECS
               if key not in _ENV_MAP]
    assert missing == [], missing
    for _m, _a, key, _d, _p, _ar, _r in SLICE29_SPECS:
        assert _ENV_MAP[key].startswith("direct:"), key


def test_owner_modules_cover_slice29():
    for module, _attr, _key, _d, _p, _ar, _r in SLICE29_SPECS:
        assert module in CAP_OWNER_MODULES, module


def test_slice29_knobs_resolve(monkeypatch):
    """Every knob: default / env override / 0 = unlimited."""
    for _m, _a, key, default, _p, _ar, _r in SLICE29_SPECS:
        monkeypatch.delenv(key, raising=False)
        assert cap_value(key, default) == default, key
        monkeypatch.setenv(key, str(default + 1))
        assert cap_value(key, default) == default + 1, key
        monkeypatch.setenv(key, "0")
        assert cap_value(key, default) == 0, key


# ── env -> module constant (fresh interpreter: import-time binding) ──

def _probe_constants_in_subprocess(env_overrides: dict[str, str]):
    env = dict(os.environ)
    env.update(env_overrides)
    script = (
        "import importlib, json\n"
        "specs = " + repr([(m, a) for m, a, _k, _d, _p, _ar, _r
                           in SLICE29_SPECS]) + "\n"
        "out = {}\n"
        "for mod, attr in specs:\n"
        "    obj = importlib.import_module(mod)\n"
        "    for part in attr.split('.'):\n"
        "        obj = getattr(obj, part)\n"
        "    out[mod + '.' + attr] = obj\n"
        "print(json.dumps(out))\n"
    )
    proc = subprocess.run([sys.executable, "-c", script], env=env,
                          capture_output=True, text=True, timeout=900)
    assert proc.returncode == 0, proc.stderr[-2000:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_env_sets_module_constants():
    overrides = {key: str(default + 1)
                 for _m, _a, key, default, _p, _ar, _r in SLICE29_SPECS}
    got = _probe_constants_in_subprocess(overrides)
    assert len(got) == len(SLICE29_SPECS)
    for module, attr, key, default, _p, _ar, _r in SLICE29_SPECS:
        assert got[f"{module}.{attr}"] == default + 1, key


def test_env_zero_unlimits_module_constants():
    overrides = {key: "0"
                 for _m, _a, key, _d, _p, _ar, _r in SLICE29_SPECS}
    got = _probe_constants_in_subprocess(overrides)
    for module, attr, key, _d, _p, _ar, _r in SLICE29_SPECS:
        assert got[f"{module}.{attr}"] == 0, key


# ── behavioural 0-probes ─────────────────────────────────────────────

def test_codegen_html_bytes_refusal_at_zero(monkeypatch):
    """A >2MB scene is refused at the default cap and passes the
    size check at 0 (it then fails opening the page — no browser
    here — which proves the refusal itself is gone)."""
    from nomorals.media.videogen import codegen
    from nomorals.media.videogen.codegen import HtmlFrameSession, VideogenError

    big = "<html><body>" + "x" * (2_000_000 + 1) + "</body></html>"
    session = HtmlFrameSession(service=None)
    with pytest.raises(VideogenError, match="too large"):
        session.frame(big, "", 0.0, 1280, 720)
    monkeypatch.setattr(codegen, "_HTML_MAX_BYTES", 0)
    with pytest.raises(VideogenError, match="could not open"):
        session.frame(big, "", 0.0, 1280, 720)


def test_studio_color_lut_size_at_zero(monkeypatch):
    """A lattice past the cap is refused at the default 256 and at
    a lowered cap, and accepted at 0."""
    from nomorals.media import studio_color
    from nomorals.media.studio_color import CubeLUT, StudioColorError

    with pytest.raises(StudioColorError, match="out of range"):
        CubeLUT.from_function(300, lambda r, g, b: (r, g, b))
    monkeypatch.setattr(studio_color, "_MAX_LUT_SIZE", 10)
    with pytest.raises(StudioColorError, match="out of range"):
        CubeLUT.from_function(40, lambda r, g, b: (r, g, b))
    monkeypatch.setattr(studio_color, "_MAX_LUT_SIZE", 0)
    lut = CubeLUT.from_function(40, lambda r, g, b: (r, g, b))
    assert lut.size == 40


def test_typography_preview_size_at_zero(monkeypatch, tmp_path):
    """A preview render clamps the font size to 28 by default and
    never clamps at 0; a full render never clamps either way."""
    from PIL import ImageFont

    from nomorals.media.typography import service as typo_service
    from nomorals.media.typography.fontparse import FontFace
    from nomorals.media.typography.selection import Selection
    from nomorals.media.typography import shaping

    seen: list[int] = []
    real_load = shaping.load_font

    def _fake_load(path, size, face_index=0):
        seen.append(int(size))
        return ImageFont.load_default()

    monkeypatch.setattr(shaping, "load_font", _fake_load)
    svc = typo_service.TypographyService(store_dir=tmp_path / "typo")
    face = FontFace(family="Fake", path="/nonexistent.ttf",
                    face_index=0, file_id="fake")
    sel = Selection(face=face, intent="text", pin="")
    svc.preview_text("hi", size=100, selection=sel)
    assert seen[-1] == 28
    monkeypatch.setattr(typo_service, "_PREVIEW_MAX_SIZE", 0)
    svc.preview_text("hi", size=100, selection=sel)
    assert seen[-1] == 100
    svc._render("hi", size=100, preview=False, selection=sel)
    assert seen[-1] == 100


def _silent_wav(path, seconds: float, rate: int = 22050) -> None:
    import wave

    frames = int(seconds * rate)
    with wave.open(str(path), "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(rate)
        fh.writeframes(b"\x00\x00" * frames)


def test_narration_layout_passes_at_zero(monkeypatch, tmp_path):
    """0 layout passes converge to the same final duration as 100
    passes (and longer than 1 pass, which stops mid-relaxation)."""
    from nomorals.media.videogen import narration

    def _tts(text, out_path):
        _silent_wav(out_path, 10.0)
        return {"ok": True, "path": out_path, "backend": "fake"}

    segs = [{"text": "one", "step": 0}, {"text": "two", "step": 1}]

    def _run(passes):
        monkeypatch.setattr(narration, "_MAX_LAYOUT_PASSES", passes)
        out = narration.synthesize_narration(
            segs, duration=5.0, out_dir=str(tmp_path), tts_fn=_tts)
        assert out["ok"] is True
        return float(out["duration"])

    one = _run(1)
    zero = _run(0)
    many = _run(100)
    assert zero > one
    assert abs(zero - many) < 1e-6


def test_codews_pow_at_zero(monkeypatch):
    """2**1001 is refused at the default 1000 exponent and computed
    at 0."""
    import ast as _ast

    from nomorals.codews import compute as codews_compute

    node = _ast.parse("2**1001", mode="eval").body
    with pytest.raises(ValueError, match="exponent out of range"):
        codews_compute._eval_exact(node)
    monkeypatch.setattr(codews_compute, "_MAX_POW", 0)
    assert codews_compute._eval_exact(node) == 2 ** 1001


def test_codews_subst_depth_at_zero(monkeypatch):
    """At the depth ceiling _substitutions_in returns nothing; at 0
    the same depth expands fully."""
    from nomorals.codews import explain as codews_explain

    word = "$($(true))"
    assert codews_explain._substitutions_in(word, 0, 10) == []
    monkeypatch.setattr(codews_explain, "_MAX_SUBST_DEPTH", 0)
    out = codews_explain._substitutions_in(word, 0, 11)
    assert [f.role for f in out].count("substitution") == 2


def test_codews_excerpt_and_output_cap_at_zero(monkeypatch):
    """Excerpts truncate at 600 and runner output at 20000 by
    default; both stay whole at 0."""
    from nomorals.codews import man_corpus, run as codews_run

    long = "x" * 1000
    assert len(man_corpus._excerpt(long)) == 600
    monkeypatch.setattr(man_corpus, "_MAX_EXCERPT_CHARS", 0)
    assert man_corpus._excerpt(long) == long
    text = "y" * 30000
    assert codews_run._cap(text).endswith("[output truncated]")
    monkeypatch.setattr(codews_run, "_OUTPUT_CAP", 0)
    assert codews_run._cap(text) == text


def test_arena_resolvers_at_zero(monkeypatch):
    """Dedupe / tick / survey / SOTA resolvers: defaults, env
    values, and 0 = unlimited (never-refile / no deadline /
    mine every organ)."""
    from nomorals.agents.arena_researcher import loop as arena_loop

    for key in ("NM_ARENA_RESEARCHER_DEDUPE_DAYS",
                "NM_ARENA_TICK_BUDGET_S",
                "NM_ARENA_SURVEY_BUDGET_S",
                "NM_ARENA_RESEARCHER_SOTA_ORGANS"):
        monkeypatch.delenv(key, raising=False)
    assert arena_loop.arena_dedupe_days() == 14
    assert arena_loop.arena_tick_budget() == 240.0
    assert arena_loop.arena_survey_budget() == 120.0
    assert arena_loop.arena_sota_organs() == 2
    monkeypatch.setenv("NM_ARENA_RESEARCHER_DEDUPE_DAYS", "30")
    monkeypatch.setenv("NM_ARENA_TICK_BUDGET_S", "200")
    monkeypatch.setenv("NM_ARENA_SURVEY_BUDGET_S", "30")
    monkeypatch.setenv("NM_ARENA_RESEARCHER_SOTA_ORGANS", "7")
    assert arena_loop.arena_dedupe_days() == 30
    assert arena_loop.arena_tick_budget() == 200.0
    assert arena_loop.arena_survey_budget() == 30.0
    assert arena_loop.arena_sota_organs() == 7
    monkeypatch.setenv("NM_ARENA_RESEARCHER_DEDUPE_DAYS", "0")
    monkeypatch.setenv("NM_ARENA_TICK_BUDGET_S", "0")
    monkeypatch.setenv("NM_ARENA_SURVEY_BUDGET_S", "0")
    monkeypatch.setenv("NM_ARENA_RESEARCHER_SOTA_ORGANS", "0")
    assert arena_loop.arena_dedupe_days() == 0
    assert arena_loop.arena_tick_budget() == 0.0
    assert arena_loop.arena_survey_budget() == 0.0
    assert arena_loop.arena_sota_organs() == 0


def test_arena_dedupe_zero_never_refiles(monkeypatch):
    """days=0 makes every filed finding recent (cutoff 0.0), so
    nothing is ever refiled; days=14 drops a 100-day-old filing."""
    import time

    from nomorals.agents.arena_researcher import loop as arena_loop

    rows = [{"source": "arena_researcher",
             "created_at": time.time() - 100 * 86400,
             "claim_ids": ["c1"]}]

    class FakeQueue:
        def __init__(self, context):
            pass

        def list(self, **kw):
            return rows

    monkeypatch.setattr("nomorals.agents.upgrade_queue.UpgradeQueue",
                        FakeQueue)
    assert arena_loop._recent_proposal_keys(object(), 14) == set()
    assert arena_loop._recent_proposal_keys(object(), 0) == {"c1"}


def test_arena_sota_zero_mines_every_organ(monkeypatch):
    """sota_organs=0 mines every ranked organ; 1 mines one. The
    constructor keeps an explicit 0 (it is unlimited, not 'none')."""
    import time

    from nomorals.agents.arena_researcher import loop as arena_loop

    class FakePipeline:
        # _mine_sota calls run(query, context=..., specialists=...).
        @staticmethod
        def run(query, **kw):
            assert "state of the art" in query
            return {"claims": [{"claim": "sota for test"}]}

    monkeypatch.setattr(
        "nomorals.agents.research_digest.ResearchPipeline", FakePipeline)
    loop = arena_loop.ArenaResearcher.__new__(arena_loop.ArenaResearcher)
    loop.context = None
    loop.sota_organs = 0
    _ok, count, claims = loop._mine_sota(["one", "two", "three"])
    assert (count, len(claims)) == (3, 3)
    loop.sota_organs = 1
    _ok, count, claims = loop._mine_sota(["one", "two", "three"])
    assert (count, len(claims)) == (1, 1)
    loop.sota_organs = 3
    mined, count, claims = loop._mine_sota(
        ["one", "two", "three"], deadline=time.monotonic() - 1.0)
    assert (mined, count, claims) == (False, 0, {})


def test_osint_campaign_step_and_budget_clamps_at_zero(monkeypatch):
    """The entry clamps (200 steps / 1800s) let the caller's values
    stand at 0; the runner itself takes 0 as unlimited."""
    from nomorals.agents import osint_graph

    captured: dict[str, object] = {}

    class FakeRunner:
        def __init__(self, graph, sources, **kw):
            captured.update(kw)

        def run(self, seeds, **kw):
            return {"ok": True}

    class FakeRegistry:
        def __init__(self):
            self.fns: dict[str, object] = {}
            self.context = None

        def register(self, name, **kw):
            def deco(fn):
                self.fns[name] = fn
                return fn
            return deco

    reg = FakeRegistry()
    osint_graph.register(reg)
    fn = reg.fns["osint_campaign"]
    monkeypatch.setattr(osint_graph, "_production_sources",
                        lambda ctx: {})
    monkeypatch.setattr(osint_graph, "CampaignRunner", FakeRunner)
    monkeypatch.setattr(osint_graph, "_MAX_STEPS", 200)
    monkeypatch.setattr(osint_graph, "_MAX_TIME_BUDGET_S", 1800.0)
    fn(seeds="phone:+123456", max_steps="500", time_budget="5000")
    assert captured.get("max_steps") == 200
    assert captured.get("time_budget") == 1800.0
    monkeypatch.setattr(osint_graph, "_MAX_STEPS", 0)
    monkeypatch.setattr(osint_graph, "_MAX_TIME_BUDGET_S", 0.0)
    fn(seeds="phone:+123456", max_steps="500", time_budget="5000")
    assert captured.get("max_steps") == 500
    assert captured.get("time_budget") == 5000.0
    fn(seeds="phone:+123456", max_steps="0", time_budget="0")
    assert captured.get("max_steps") == 0
    assert captured.get("time_budget") == 0.0


def test_osint_runner_zero_is_unlimited():
    """max_steps=0 / time_budget=0 walk until the worklist is
    exhausted; a finite max_steps stops on budget."""
    from nomorals.agents.osint_graph import CampaignRunner

    class FakeGraph:
        def ingest(self, output, label):
            return []

        def stats(self):
            return {}

        def clusters(self):
            return []

        def timeline(self, limit=30):
            return []

    # Sources keyed by entity kind; the runner walks a -> b -> c
    # only when ingest yields new entities — emulate that here by
    # returning the next kind's value through the graph stub.
    class ChainGraph(FakeGraph):
        def ingest(self, output, label):
            nxt = {"a": "b", "b": "c"}.get(output.strip())
            if nxt is None:
                return []
            from nomorals.agents.osint_graph import Entity
            return [Entity(kind="k", value=nxt)]

    sources = {"k": lambda v: v}
    out = CampaignRunner(ChainGraph(), sources, max_steps=0,
                         max_entities=100, time_budget=0).run([("k", "a")])
    assert out["stopped"] == "exhausted"
    assert out["entities_investigated"] == 3
    out = CampaignRunner(ChainGraph(), sources, max_steps=2,
                         max_entities=100, time_budget=300.0).run([("k", "a")])
    assert out["stopped"] == "budget"
    assert out["entities_investigated"] == 2


def test_resolver_limit_zero_is_unlimited(monkeypatch):
    """search_candidates_detailed: limit=None falls back to 8, an
    explicit 0 returns every candidate, a finite limit truncates."""
    from nomorals.media.resolver import ResolvedAudio, SourceResolver

    # The per-kind sweep cap (default 3) would bind before the limit
    # under test, so raise it for this probe.
    monkeypatch.setenv("NM_MEDIA_RESOLVER_SWEEP_PER_SOURCE_CAP", "100")

    def _cands(prefix, n):
        return [ResolvedAudio(ok=True, path_or_url=f"https://x/{prefix}{i}",
                              title=f"{prefix}{i}", artist="a",
                              kind="url", source_name="test")
                for i in range(n)]

    resolver = SourceResolver()
    for name in dir(resolver):
        if name.endswith("_search_many"):
            monkeypatch.setattr(resolver, name, lambda q, limit: [])
    monkeypatch.setattr(resolver, "_mp3pm_search_many",
                        lambda q, limit: _cands("mp3pm", 5))
    monkeypatch.setattr(resolver, "_soundcloud_search_many",
                        lambda q, limit: _cands("sc", 5))
    got, _attempts = resolver.search_candidates_detailed("test", limit=0)
    assert len(got) == 10
    got, _attempts = resolver.search_candidates_detailed("test", limit=2)
    assert len(got) == 2
    got, _attempts = resolver.search_candidates_detailed("test", limit=None)
    assert len(got) == 8


def test_streak_display_reads_live_group_cap():
    """The economy page shows the group's own daily_streak_cap
    ('no cap' when unlimited) — never the deleted +25 constant —
    and the same for the earn caps."""
    from nomorals.social.site import economy_page_html

    class FakeEconomy:
        def __init__(self, limits):
            self._limits = limits

        def limit(self, group_key, key):
            return self._limits.get(key)

    class FakeSurface:
        def __init__(self, limits):
            self.economy = FakeEconomy(limits)

        def economy_health(self, group_key):
            return {"treasury": 100, "circulating": 50, "holders": 3,
                    "top_share": 0.5, "active_7d": 2, "jackpot": 0,
                    "policy": {}}

        def reserved_treasury(self, group_key):
            return 0

        def estate_catalog(self, group_key):
            return []

    html = economy_page_html(FakeSurface({}), "g1")
    assert "no cap — the bonus keeps growing with the streak" in html
    assert "up to +25" not in html
    assert "Earn caps: no cap · no cap" in html
    html = economy_page_html(
        FakeSurface({"daily_streak_cap": 10, "earn_daily": 200,
                     "earn_weekly": 800}), "g1")
    assert "up to +10" in html
    assert "Earn caps: 200 sparks/day · 800 sparks/week" in html


# ── dead-constant cleanup ────────────────────────────────────────────

#: Every constant deleted in this slice (102 from the dead-constant
#: adjudication + DAILY_STREAK_CAP, whose only use was a stale
#: display string). Each was verified repo-wide word-grep clean
#: before deletion: zero references outside its defining file, or a
#: borderline case where a live registered knob already carries the
#: value (LIVE_VIEW_MAX_SHOTS -> NM_BROWSER_LIVEVIEW_MAX_SHOTS,
#: MAX_GRID_ROUNDS -> NM_BROWSER_CLICK_GRID_ROUNDS, MAX_APPS ->
#: NM_STUDIO_MAX_APPS, MAX_EASE_POINTS -> NM_MEDIA_EASE_MAX_POINTS,
#: DEFAULT_MAX_ACTORS -> NM_MEDIA_SPAWN_MAX_ACTORS, RATE_LIMIT_PER_HOUR
#: -> definition-only legacy with no enforcement site).
DELETED_DEAD: tuple[tuple[str, str], ...] = (
    ("nomorals.agents.orchestration.loop", "DEFAULT_MAX_THINK_CHARS"),
    ("nomorals.browser.click_solver", "MAX_GRID_ROUNDS"),
    ("nomorals.browser.daemon", "_MAX_BUFFERED_EVENTS"),
    ("nomorals.browser.daemon", "_MAX_FRAME"),
    ("nomorals.browser.liveview", "LIVE_VIEW_MAX_SHOTS"),
    ("nomorals.browser.navigator", "DEFAULT_MAX_NODES"),
    ("nomorals.browser.recipe_replay", "_MAX_WAIT_S"),
    ("nomorals.browser.service", "_SNAPSHOT_MAX_CHARS"),
    ("nomorals.browser.slider_solver", "MAX_DRAGS_PER_CHALLENGE"),
    ("nomorals.browser.snapshot", "MAX_ASSETS"),
    ("nomorals.browser.snapshot", "MAX_ASSET_BYTES"),
    ("nomorals.browser.snapshot", "MAX_ASSET_TOTAL_BYTES"),
    ("nomorals.characters.character", "MAX_REFLECTIONS"),
    # Rebase onto main 7b6a339: MAX_MESSAGES dropped from this list —
    # main's partner/group_context.py defines MAX_MESSAGES = 40 as a
    # live constant (default for max_messages), so the name is not
    # globally deleted on this chain even though cart_recovery's copy
    # is still gone. List is 102 names on the rebased tree.
    ("nomorals.community.token_economy", "VELOCITY_MAX_EARNS"),
    ("nomorals.community.token_economy", "VELOCITY_MAX_TRANSFERS"),
    ("nomorals.connectors.slack", "MAX_MESSAGE_CHARS"),
    ("nomorals.connectors.twilio", "MAX_SMS_CHARS"),
    ("nomorals.connectors.x", "MAX_TWEET_CHARS"),
    ("nomorals.craftlibs.ai.conformance", "MAX_POLLS"),
    ("nomorals.craftlibs.ai.draft", "MAX_ENDPOINT_BYTES"),
    ("nomorals.craftlibs.ai.draft", "MAX_KEY_BYTES"),
    ("nomorals.craftlibs.ai.endpoint", "MAX_ENDPOINT_LEN"),
    ("nomorals.craftlibs.ai.ids", "MAX_ID_LEN"),
    ("nomorals.craftlibs.ai.payload", "MAX_URI_LEN"),
    ("nomorals.craftlibs.ai.store", "MAX_CUSTOM_TOOLS"),
    ("nomorals.games.games.ambitious", "UPGRADE_MAX"),
    ("nomorals.games.math_class", "OPEN_DUEL_TTL"),
    ("nomorals.games.math_commands", "JOIN_FAIL_LIMIT"),
    ("nomorals.games.math_economy", "TEACH_UPVOTE_CAP"),
    ("nomorals.games.telemetry", "RAISE_MAX_AVG_DURATION_S"),
    ("nomorals.games.trivia_forge", "BANK_CAP"),
    ("nomorals.games.whatsapp_format", "WA_CHUNK_LIMIT"),
    ("nomorals.integrations.market_data", "_OHLCV_TTL"),
    ("nomorals.integrations.market_data", "_QUOTE_TTL"),
    ("nomorals.integrations.mqtt_client", "_BACKOFF_CAP"),
    ("nomorals.location.live", "MAX_SHARE_S"),
    ("nomorals.media.animation.easing", "MAX_EASE_POINTS"),
    ("nomorals.media.animation.easing", "MAX_EASE_Y"),
    ("nomorals.media.animation.model", "MAX_LAYER_DEPTH"),
    ("nomorals.media.animation.model", "MAX_SYMBOL_DEPTH"),
    ("nomorals.media.blender_live", "DEFAULT_MAX_ITERATIONS"),
    ("nomorals.media.cad.solver", "MAX_CONSTRAINTS"),
    ("nomorals.media.cad.solver", "MAX_EVAL_WORK"),
    ("nomorals.media.cad.solver", "MAX_NULL_COLS"),
    ("nomorals.media.cad.solver", "MAX_PARAMS"),
    ("nomorals.media.cad.solver", "MAX_RANK_WORK"),
    ("nomorals.media.cad.solver", "MAX_ROWS"),
    ("nomorals.media.cloudcam.protocol", "MAX_POINTS_PER_FRAME"),
    ("nomorals.media.cloudcam.protocol", "MAX_POINTS_PER_PACKET"),
    ("nomorals.media.contentops.autopost", "MAX_JOURNAL_RUNS"),
    ("nomorals.media.contentops.stock", "MAX_CLIP_BYTES"),
    ("nomorals.media.design.collab", "MAX_KEY_LEN"),
    ("nomorals.media.director.watchvideo", "SAMPLE_FPS_CAP"),
    ("nomorals.media.dj_mixdrop", "MAX_MIX_MINUTES"),
    ("nomorals.media.edit_engine.mask_track", "MAX_TRACK_FRAMES"),
    ("nomorals.media.edit_engine.render", "MAX_PER_FRAME_FRAMES"),
    ("nomorals.media.edit_engine.spawn", "DEFAULT_MAX_ACTORS"),
    ("nomorals.media.effects.aep", "MAX_CHUNKS"),
    ("nomorals.media.effects.lut", "MAX_LATTICE"),
    ("nomorals.media.explore.engine", "MAX_EXEMPLAR_FETCHES_PER_SWEEP"),
    ("nomorals.media.facemesh.capture", "MAX_DETECT_WIDTH"),
    ("nomorals.media.imggen.codecard", "MAX_WRAP_COLUMNS"),
    ("nomorals.media.imggen.upscale", "MAX_CLASSICAL_SCALE"),
    ("nomorals.media.material.eval", "PREVIEW_CAP"),
    ("nomorals.media.mocap.kinect_bridge", "DEFAULT_MAX_FRAMES"),
    ("nomorals.media.mocap.state", "MAX_DELTAS"),
    ("nomorals.media.photo_editor.effects", "MAX_REACH"),
    ("nomorals.media.photo_editor.psd", "MAX_CHANNELS"),
    ("nomorals.media.resolver", "SWEEP_PER_SOURCE_CAP"),
    ("nomorals.media.show.web", "MAX_EXPORT_FRAMES"),
    ("nomorals.media.show.web", "MAX_EXPORT_SIZE"),
    ("nomorals.media.sound.model", "MAX_CLIPS"),
    ("nomorals.media.textures.model", "MAX_LAYERS"),
    ("nomorals.media.textures.model", "MAX_SETS"),
    ("nomorals.media.trellis", "TRELLIS_SIMPLIFY_LIMIT"),
    ("nomorals.media.vector.svg", "MAX_ELEMENTS"),
    ("nomorals.media.video_watch", "MAX_FRAMES"),
    ("nomorals.media_edit.captions", "_MAX_EVENT_SECS"),
    ("nomorals.media_edit.captions", "_MAX_WORDS_PER_EVENT"),
    ("nomorals.planning.estimates", "_MAX_MC_ITERATIONS"),
    ("nomorals.security.audit_repo", "_MAX_HISTORY_BYTES_PER_COMMIT"),
    ("nomorals.security.audit_repo", "_MAX_HISTORY_COMMITS"),
    ("nomorals.security.audit_web", "MAX_REQUESTS_PER_SCAN"),
    ("nomorals.security.bughunter.hackerone", "_MAX_PAGES"),
    ("nomorals.security.verdict", "TEXT_SCAN_CAP"),
    ("nomorals.social.adapters.postiz", "RATE_LIMIT_PER_HOUR"),
    ("nomorals.studio.ids", "MAX_APP_ID"),
    ("nomorals.studio.ids", "MAX_EXTENSION_ID"),
    ("nomorals.studio.manifest", "MAX_APPS"),
    ("nomorals.studio.palette", "MAX_OVERRIDE_APPS"),
    ("nomorals.studio.palette", "MAX_TOKENS_PER_APP"),
    ("nomorals.studio.panel", "_MAX_BLOCKS"),
    ("nomorals.studio.panel", "_MAX_LABEL"),
    ("nomorals.studio.panel", "_MAX_TEXT"),
    ("nomorals.studio.paths", "MAX_SEGMENT_BYTES"),
    ("nomorals.ta.feeds", "_COINBASE_MAX_CANDLES"),
    ("nomorals.tools.mcp_client", "DEFAULT_MAX_SERVERS"),
    ("nomorals.travel.refresh", "_MAX_DROPPED_FRACTION"),
    ("nomorals.travel.refresh", "_MAX_ROWS"),
    ("nomorals.vision.critique_bridge", "IDENTICAL_MAX_FRACTION"),
    ("nomorals.voice.livekit_call", "VIDEO_MAX_QUEUE_FRAMES"),
    ("nomorals.community.group_economy", "DAILY_STREAK_CAP"),
)

#: Dead constants deliberately kept, with the reason each stays.
#: A kept name must still exist — the guard test below asserts the
#: truly-unused set equals exactly this list, so a new dead
#: constant (or a kept one that stops being referenced) fails.
KEPT_DEAD: tuple[tuple[str, str, str], ...] = (
    # docs/MEDIA_EDIT_VOICE.md promises the name stays importable.
    ("nomorals.audio.lineage", "SCAN_MAX_HASHES",
     "documented as legacy, promised importable"),
    # documents-area documented defaults (tests/test_documents_slice12.py
    # allowlist); enforcement lives in documents/limits.py.
    ("nomorals.documents.indd.model", "MAX_GROUP_DEPTH",
     "documented default, docstrings reference the name"),
    ("nomorals.documents.indd.model", "MAX_ITEM_DEPTH",
     "documented default, docstrings reference the name"),
    ("nomorals.documents.ocr", "_DEFAULT_MAX_PAGES",
     "documented default; live knob NM_DOCUMENTS_OCR_MAX_PAGES"),
    # Named as live values in docs/HEALTH_LIFE_PEOPLE.md.
    ("nomorals.health.challenges", "_MAX_FREEZES",
     "named in feature doc; knob NM_HEALTH_MAX_FREEZES registered"),
    ("nomorals.health.form", "_MAX_FRAMES",
     "named in feature doc; knob NM_HEALTH_FORM_MAX_FRAMES registered"),
    # Named in docs/LEGAL_SCAM_SECURITY.md.
    ("nomorals.legal.research", "_MAX_VARIANTS",
     "named in feature doc; knob NM_LEGAL_MAX_RESEARCH_VARIANTS registered"),
    # Legacy defaults for registered knobs, used by tests.
    ("nomorals.media.contentops.templates", "MAX_TOPICS_PER_APPLY",
     "legacy default for NM_MEDIA_TEMPLATES_MAX_TOPICS_PER_APPLY"),
    ("nomorals.media.imggen.codecard", "MAX_CODE_LINES",
     "legacy default for NM_MEDIA_CODECARD_MAX_CODE_LINES"),
    ("nomorals.media.imggen.timing", "MAX_SAMPLES",
     "legacy default for NM_MEDIA_TIMING_MAX_SAMPLES"),
    # Slice 32: the live knobs moved to call-time resolution, so
    # these constants are legacy defaults only (kept importable).
    ("nomorals.media.cad.solver", "MAX_ITER",
     "legacy default for NM_MEDIA_CAD_MAX_ITER; solve() resolves "
     "the knob at call time"),
    ("nomorals.media.imggen.flux", "T5_MAX_TOKENS",
     "legacy default for NM_MEDIA_T5_MAX_TOKENS; encode() resolves "
     "the knob at call time"),
    # Comment explicitly keeps the legacy names for importers.
    ("nomorals.media_edit.videos", "FFMPEG_TIMEOUT",
     "legacy name kept for importers; now means unlimited"),
    # Promised-but-unused adapter ceiling (admin_members_full).
    ("nomorals.social.chat.group_roster_diff", "FULL_LIST_CAP",
     "promised adapter ceiling, pinned by slice-25 test exclusion"),
)


def test_deleted_dead_constants_are_gone():
    """102 deleted names: no module attribute, no word anywhere in
    nomorals/ source (comments/docstrings included)."""
    repo = Path(__file__).resolve().parent.parent / "nomorals"
    for module, name in DELETED_DEAD:
        obj = importlib.import_module(module)
        assert not hasattr(obj, name), f"{module}.{name}"
    # Word-grep the whole tree: a deleted name must not survive
    # even as a docstring or comment mention — with one exception:
    # group_economy.py keeps a comment recording that
    # DAILY_STREAK_CAP was deleted (the deletion record itself).
    word = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")
    survivors: list[str] = []
    for path in repo.rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        names = set(word.findall(path.read_text(errors="ignore")))
        for module, name in DELETED_DEAD:
            if name in names:
                survivors.append(f"{name} in {path.relative_to(repo)}")
    assert survivors == [
        "DAILY_STREAK_CAP in community/group_economy.py"], survivors


def test_kept_dead_constants_still_exist():
    import ast

    repo = Path(__file__).resolve().parent.parent
    for module, name, _reason in KEPT_DEAD:
        try:
            obj = importlib.import_module(module)
        except Exception:  # noqa: BLE001 - torch-gated modules
            # Slice 32: flux needs PyTorch, which this cell lacks —
            # verify the assignment exists in the source instead of
            # importing the module.
            path = repo / (module.replace(".", "/") + ".py")
            tree = ast.parse(path.read_text())
            assert any(
                isinstance(node, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == name
                        for t in node.targets)
                for node in tree.body), f"{module}.{name}"
            continue
        assert hasattr(obj, name), f"{module}.{name}"


#: The union-scan name shape from slices 26/28 (identical to
#: legacy_classify3.py's ``union`` predicate): a module-level numeric
#: constant whose name looks like a cap.
_CAP_NAME = re.compile(
    r"^(?:MAX_|_MAX)|_(?:MAX|LIMIT|CAP|TIMEOUT|TTL|MIN)$|_(?:MAX|CAP|LIMIT)_")


def _num_value(node):
    """A numeric literal, including a negated one (``-5``)."""
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(
                node.value, bool):
            return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        value = _num_value(node.operand)
        return -value if value is not None else None
    return None


def _truly_unused_dead_constants() -> set[tuple[str, str]]:
    """Re-run the dead-constant classifier (legacy_classify3.py)
    over nomorals/: a module-level (``tree.body``) numeric
    cap-pattern constant with zero Name loads anywhere in its own
    file and zero word mentions in any other nomorals/ file.
    Tests/docs are excluded from the word index — a test-only or
    doc-only reference does not make a constant live, which is
    exactly how the 114 were classified before this slice deleted
    102 of them. Returns (module, name) pairs."""
    repo = Path(__file__).resolve().parent.parent / "nomorals"
    files = [p for p in repo.rglob("*.py") if "__pycache__" not in p.parts]
    # Word index: file -> set of words.
    word_re = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")
    words: dict[Path, set[str]] = {}
    for path in files:
        try:
            words[path] = set(word_re.findall(path.read_text(errors="ignore")))
        except OSError:
            words[path] = set()
    dead: set[tuple[str, str]] = set()
    for path in files:
        try:
            tree = ast.parse(path.read_text(errors="ignore"))
        except (SyntaxError, ValueError):
            continue
        parts = list(path.relative_to(repo).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        module = "nomorals." + ".".join(parts)
        loads: Counter[str] = Counter()
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                loads[node.id] += 1
        for node in tree.body:
            targets: list[str] = []
            value = None
            if isinstance(node, ast.Assign):
                targets = [t.id for t in node.targets
                           if isinstance(t, ast.Name)]
                value = _num_value(node.value)
            elif isinstance(node, ast.AnnAssign) and isinstance(
                    node.target, ast.Name):
                targets = [node.target.id]
                value = (_num_value(node.value)
                         if node.value is not None else None)
            for name in targets:
                if value is None or not _CAP_NAME.search(name):
                    continue
                if loads.get(name, 0) > 0:
                    continue
                # Word mentions in any other nomorals/ file? A real
                # user (import or attribute use) is always a word
                # mention, so this subsumes the import analysis.
                mentioned = any(
                    name in words[other] for other in files if other != path)
                if mentioned:
                    continue
                dead.add((module, name))
    return dead


def test_dead_constant_guard():
    """A reintroduced dead constant fails here: the truly-unused
    set must equal exactly the 14 deliberately-kept names."""
    dead = _truly_unused_dead_constants()
    kept = {(module, name) for module, name, _reason in KEPT_DEAD}
    assert dead == kept, (
        f"new dead constants: {sorted(dead - kept)}; "
        f"kept constants no longer dead (referenced or removed): "
        f"{sorted(kept - dead)}")
