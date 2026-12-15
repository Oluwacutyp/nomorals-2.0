"""Slice 11 (census #10) — media sweep.

Covers the slice-11 work, each test naming the fix it proves:

* ``video_watch`` import bug (``from ..caps`` → ``from .caps``):
  the module — and its whole test file — could not even be imported.
* explore store ring caps → env-configurable knobs (``media/caps``,
  ``NM_EXPLORE_STORE_MAX_*``, 0 = keep all, the default).
* ``motion_studio`` brain tool (was unwired) + ``highlight_reel``
  brain tool (MediaHub had it, no tool reached it).
* DJ energy curves ``double_peak`` / ``sunrise`` as new options.
* ``RenderReport`` measured timings (``timings_ms`` / ``total_ms``)
  on real renders.
* CloudCam idle-placeholder export guard (tool refuses, no fake
  file) and vtuber ``say`` TTS honesty (off → named, no backend →
  named).
* CLI parsing for ``nm media scene-intel`` / ``nm media motion``.
* Façade: all 37 subpackages importable, 4 engines run.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

import pytest

from nomorals.media import MediaHub
from nomorals.media.caps import (
    max_explore_store_candidates,
    max_explore_store_claim_outcomes,
    max_explore_store_claims,
    max_explore_store_delivery_log,
    max_explore_store_eliminated_branches,
    max_explore_store_evidence_per_candidate,
    max_explore_store_niche_proposals,
    max_explore_store_observations,
    max_explore_store_shed,
    max_explore_store_sweeps,
)
from nomorals.media.dj_engine import (
    ENERGY_CURVES,
    TrackAnalysis,
    energy_curve,
    plan_energy_arc,
)
from nomorals.media.edit_engine.render import RenderReport
from nomorals.media.explore.store import ExploreStore

NEEDS_FFMPEG = pytest.mark.skipif(
    os.system("ffmpeg -hide_banner -version > /dev/null 2>&1") != 0,
    reason="ffmpeg not installed",
)


def _context(root: str | None = None) -> SimpleNamespace:
    root = root or tempfile.mkdtemp(prefix="s11-")
    from nomorals.storage.db import Database

    db = Database(":memory:")
    db.migrate()
    return SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=root),
        db=db, tools=None, router=None, gateway=None,
        _root=root,
    )


def _registry(context: SimpleNamespace) -> SimpleNamespace:
    fns: dict[str, Any] = {}

    def register(name: str, **kw: Any) -> Any:
        def deco(fn: Any) -> Any:
            fns[name] = fn
            return fn
        return deco

    return SimpleNamespace(context=context, register=register, fns=fns)


# ── 1. video_watch import bug ──────────────────────────────────────────────


class VideoWatchImportTests(unittest.TestCase):
    def test_module_imports_and_watch_is_honest_on_missing_file(self):
        from nomorals.media.video_watch import max_watch_frames, watch_video

        self.assertIsInstance(max_watch_frames(), int)
        out = watch_video("/definitely/not/a/real/video.mp4")
        self.assertEqual(out["status"], "unavailable")
        self.assertTrue(out.get("notes"))

    def test_frames_cap_env_knob(self):
        from nomorals.media.video_watch import max_watch_frames

        with mock.patch.dict(os.environ,
                             {"NM_MEDIA_WATCH_MAX_FRAMES": "3"}):
            self.assertEqual(max_watch_frames(), 3)
        with mock.patch.dict(os.environ,
                             {"NM_MEDIA_WATCH_MAX_FRAMES": "0"}):
            self.assertEqual(max_watch_frames(), 0)


# ── 2. explore store caps ──────────────────────────────────────────────────


class ExploreStoreCapsTests(unittest.TestCase):
    def test_defaults_keep_all_history(self):
        store = ExploreStore()
        for _ in range(70):
            store.begin_sweep(trigger="t")
        # old hard cap was 60 sweeps, silently dropped
        self.assertEqual(len(store._sweeps), 70)
        for _ in range(12):
            store.record_claim({"claim_key": f"c{_}"})
        self.assertEqual(len(store._claims), 12)

    def test_env_cap_trims_and_zero_means_unlimited(self):
        with mock.patch.dict(
                os.environ, {"NM_EXPLORE_STORE_MAX_SWEEPS": "2"}):
            self.assertEqual(max_explore_store_sweeps(), 2)
            store = ExploreStore()
            for _ in range(5):
                store.begin_sweep(trigger="t")
            self.assertEqual(len(store._sweeps), 2)
        with mock.patch.dict(
                os.environ, {"NM_EXPLORE_STORE_MAX_SWEEPS": "0"}):
            self.assertEqual(max_explore_store_sweeps(), 0)
            store = ExploreStore()
            for _ in range(5):
                store.begin_sweep(trigger="t")
            self.assertEqual(len(store._sweeps), 5)

    def test_all_store_resolvers_registered_and_live(self):
        resolvers = {
            "NM_EXPLORE_STORE_MAX_SWEEPS": max_explore_store_sweeps,
            "NM_EXPLORE_STORE_MAX_OBSERVATIONS":
                max_explore_store_observations,
            "NM_EXPLORE_STORE_MAX_CANDIDATES":
                max_explore_store_candidates,
            "NM_EXPLORE_STORE_MAX_SHED": max_explore_store_shed,
            "NM_EXPLORE_STORE_MAX_CLAIMS": max_explore_store_claims,
            "NM_EXPLORE_STORE_MAX_CLAIM_OUTCOMES":
                max_explore_store_claim_outcomes,
            "NM_EXPLORE_STORE_MAX_NICHE_PROPOSALS":
                max_explore_store_niche_proposals,
            "NM_EXPLORE_STORE_MAX_ELIMINATED_BRANCHES":
                max_explore_store_eliminated_branches,
            "NM_EXPLORE_STORE_MAX_DELIVERY_LOG":
                max_explore_store_delivery_log,
            "NM_EXPLORE_STORE_MAX_EVIDENCE_PER_CANDIDATE":
                max_explore_store_evidence_per_candidate,
        }
        from nomorals.core.limits import caps_status

        status = caps_status()
        # 106 (slice 6) + 10 explore-store knobs (slice 11); other
        # suites in the same process may register more, so this is a
        # floor, not an exact count.
        self.assertGreaterEqual(status["count"], 116)
        seen = {c["env_key"] for c in status["caps"]}
        for key, fn in resolvers.items():
            self.assertEqual(fn(), 0, key)  # default: keep all
            self.assertIn(key, seen, key)

    def test_candidate_pool_cap_evicts_oldest_only_when_set(self):
        store = ExploreStore()
        with mock.patch.dict(
                os.environ, {"NM_EXPLORE_STORE_MAX_CANDIDATES": "2"}):
            store.note_candidate("topic", "alpha", platform="x")
            store.note_candidate("topic", "beta", platform="x")
            store.note_candidate("topic", "gamma", platform="x")
            self.assertEqual(len(store._candidates), 2)
            self.assertNotIn(
                store.candidate_key("topic", "alpha", "x"),
                store._candidates)
        with mock.patch.dict(
                os.environ, {"NM_EXPLORE_STORE_MAX_CANDIDATES": "0"}):
            store2 = ExploreStore()
            for name in ("al", "be", "ga", "de"):
                store2.note_candidate("topic", name, platform="x")
            self.assertEqual(len(store2._candidates), 4)

    def test_evidence_cap(self):
        store = ExploreStore()
        with mock.patch.dict(os.environ,
                             {"NM_EXPLORE_STORE_MAX_EVIDENCE_PER_CANDIDATE":
                              "2"}):
            store.note_candidate("topic", "alpha", platform="x",
                                 evidence={"e": 1})
            store.note_candidate("topic", "alpha", platform="x",
                                 evidence={"e": 2})
            store.note_candidate("topic", "alpha", platform="x",
                                 evidence={"e": 3})
            key = store.candidate_key("topic", "alpha", "x")
            self.assertEqual(
                len(store._candidates[key]["evidence"]), 2)


# ── 3. motion_studio + highlight_reel brain tools ─────────────────────────


class MotionStudioToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ctx = _context()
        self.addCleanup(shutil.rmtree, self.ctx._root, True)
        self.reg = _registry(self.ctx)
        from nomorals.media import motion_studio

        motion_studio.register(self.reg)
        self.tool = self.reg.fns["motion_studio"]

    def test_status_lists_products_and_formats(self):
        out = self.tool(action="status")
        self.assertTrue(out["ok"])
        self.assertIn("montage", out["products"])
        self.assertIn("lyric_video", out["products"])
        self.assertIn("explainer", out["products"])
        self.assertIn("9:16", out["formats"])
        self.assertIn("total_entries", out)

    def test_ledger_returns_entries_list(self):
        # the ledger is a shared on-disk record (MEDIA_ROOT), not
        # per-test state — assert shape, not emptiness
        out = self.tool(action="ledger")
        self.assertTrue(out["ok"])
        self.assertIsInstance(out["entries"], list)
        for entry in out["entries"]:
            self.assertIn("kind", entry)

    def test_missing_args_fail_by_name(self):
        self.assertIn("error", self.tool(action="montage"))
        self.assertIn("error",
                      self.tool(action="montage", clips='["a.mp4"]'))
        self.assertIn("error", self.tool(action="lyric_video"))
        self.assertIn("error", self.tool(action="slideshow", images="[]"))
        self.assertIn("error", self.tool(action="explainer", scenes="[]"))

    def test_unknown_action_raises(self):
        from nomorals.core.errors import ToolError

        with self.assertRaises(ToolError):
            self.tool(action="nope")

    def test_bad_json_fails_by_name(self):
        # malformed JSON list args fail as an error dict, naming the
        # problem — never a crash, never a fake render
        out = self.tool(action="montage", clips="not-json", audio="x.mp3")
        self.assertFalse(out["ok"])
        self.assertIn("error", out)


class HighlightReelToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ctx = _context()
        self.addCleanup(shutil.rmtree, self.ctx._root, True)
        self.reg = _registry(self.ctx)
        from nomorals.tools import sceneintel

        sceneintel.register(self.reg)

    def test_tool_registered_and_missing_file_is_honest(self):
        self.assertIn("highlight_reel", self.reg.fns)
        out = self.reg.fns["highlight_reel"]("/no/such/video.mp4")
        self.assertFalse(out["ok"])
        self.assertTrue(out.get("error"))

    @NEEDS_FFMPEG
    def test_highlight_reel_on_real_video(self):
        from nomorals.media_edit.videos import run_ffmpeg

        src = Path(self.ctx._root) / "clip.mp4"
        run_ffmpeg(["-f", "lavfi", "-i",
                    "color=c=red:s=320x180:r=30:d=3",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", str(src)])
        out = self.reg.fns["highlight_reel"](str(src), target_s=2.0)
        self.assertTrue(out["ok"], out)
        self.assertIn("report", out)
        self.assertIn("events", out)


# ── 4. DJ curves ───────────────────────────────────────────────────────────


class DJCurvesTests(unittest.TestCase):
    def test_new_curves_registered(self):
        self.assertIn("double_peak", ENERGY_CURVES)
        self.assertIn("sunrise", ENERGY_CURVES)
        self.assertEqual(len(ENERGY_CURVES["double_peak"]), 10)
        self.assertEqual(len(ENERGY_CURVES["sunrise"]), 10)

    def test_double_peak_has_two_peaks(self):
        curve = energy_curve("double_peak", 10)
        self.assertEqual(curve[4], 1.0)  # first peak
        self.assertLess(curve[6], curve[4])  # breather dip
        self.assertGreater(curve[8], curve[6])  # second peak
        self.assertLess(curve[9], curve[8])  # cool-down

    def test_sunrise_is_monotonic_and_ends_at_peak(self):
        curve = energy_curve("sunrise", 10)
        self.assertEqual(curve, sorted(curve))
        self.assertEqual(curve[-1], 1.0)

    def test_plan_energy_arc_accepts_new_curves(self):
        tracks = [TrackAnalysis(title=f"t{i}", bpm=120 + i,
                                key="Am", mode="minor",
                                energy=0.2 + 0.08 * i,
                                duration_s=180.0)
                  for i in range(8)]
        for curve in ("double_peak", "sunrise"):
            ordered = plan_energy_arc(tracks, seed=3, curve=curve)
            self.assertEqual(len(ordered), 8)

    def test_hub_harmonic_journey_passes_curve_through(self):
        ctx = _context()
        self.addCleanup(shutil.rmtree, ctx._root, True)
        hub = MediaHub(ctx)
        tracks = [{"title": f"t{i}", "bpm": 120, "key": "Am",
                   "mode": "minor", "energy": 0.3 + 0.07 * i}
                  for i in range(6)]
        out = hub.harmonic_journey(tracks, curve="double_peak", seed=1)
        self.assertEqual(out["curve"], "double_peak")
        self.assertEqual(len(out["ordered"]), 6)


# ── 5. RenderReport timings ────────────────────────────────────────────────


class RenderReportTimingTests(unittest.TestCase):
    def test_report_carries_timings_fields(self):
        rep = RenderReport(output="x.mp4", bytes=10, duration=1.0)
        d = rep.to_dict()
        self.assertIn("timings_ms", d)
        self.assertIn("total_ms", d)
        self.assertEqual(d["timings_ms"], {})
        self.assertEqual(d["total_ms"], 0.0)

    @NEEDS_FFMPEG
    def test_real_render_measures_every_stage(self):
        from nomorals.media.edit_engine import Clip, Timeline, Track
        from nomorals.media.edit_engine.render import (
            assemble_segments, render_timeline)
        from nomorals.media_edit.videos import run_ffmpeg

        root = Path(tempfile.mkdtemp(prefix="s11-render-"))
        self.addCleanup(shutil.rmtree, root, True)
        src = root / "c.mp4"
        run_ffmpeg(["-f", "lavfi", "-i",
                    "color=c=red:s=320x180:r=30:d=2",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", str(src)])
        clip = Clip(path=str(src), id="c0", duration=2.0)
        asm = assemble_segments([clip], out=root / "asm.mp4",
                                workdir=root / "asm-w")
        self.assertIn("timings_ms", asm)
        for key in ("materialize_stills", "encode", "total"):
            self.assertIn(key, asm["timings_ms"])
            self.assertGreaterEqual(asm["timings_ms"][key], 0.0)
        self.assertGreaterEqual(
            asm["timings_ms"]["total"],
            asm["timings_ms"]["encode"])
        tl = Timeline(video=Track(kind="video", clips=[clip]),
                      width=320, height=180, fps=30)
        r = render_timeline(tl, out=root / "tl.mp4",
                            workdir=root / "tl-w")
        rep = r["render_report"]
        self.assertGreater(rep.total_ms, 0.0)
        for key in ("base_assemble", "overlays_composite", "audio",
                    "text", "finalize", "total"):
            self.assertIn(key, rep.timings_ms, key)
            self.assertGreaterEqual(rep.timings_ms[key], 0.0)
        self.assertGreaterEqual(rep.timings_ms["total"],
                                rep.timings_ms["base_assemble"])
        self.assertEqual(r["timings_ms"], rep.timings_ms)


# ── 6. cloudcam export guard + vtuber say honesty ─────────────────────────


class CloudCamGuardTests(unittest.TestCase):
    def test_idle_session_export_refuses_by_name(self):
        from nomorals.media.cloudcam import get_session
        from nomorals.media.cloudcam.errors import CloudCamError
        from nomorals.tools import cloudcam

        ctx = _context()
        self.addCleanup(shutil.rmtree, ctx._root, True)
        reg = _registry(ctx)
        cloudcam.register(reg)
        tool = reg.fns["cloudcam"]
        # fresh idle session: no frame staged, no points
        out = tool(action="start", node="s11idle",
                   params={"source": "idle"})
        self.assertTrue(out.get("ok"))
        with self.assertRaises(CloudCamError) as cm:
            tool(action="export", node="s11idle",
                 output=str(Path(ctx._root) / "idle.ply"))
        self.assertEqual(cm.exception.kind, "no_frame")
        self.assertFalse((Path(ctx._root) / "idle.ply").exists())
        # the placeholder grid still stages for the live view, but it
        # is marked placeholder — never exportable as a frame
        tick = tool(action="tick", node="s11idle")
        self.assertTrue(tick.get("placeholder"))
        get_session("s11idle").stop()

    def test_placeholder_grid_is_marked(self):
        from nomorals.media.cloudcam.stage import placeholder_grid

        grid = placeholder_grid(4, 3)
        self.assertTrue(grid.placeholder)
        self.assertEqual(grid.point_count, 0)


class VtuberSayTests(unittest.TestCase):
    def test_say_off_is_named_not_fake(self):
        from nomorals.media.vtuber.player import ActPlayer
        from nomorals.media.vtuber import Act, Character

        # ActPlayer._say path: TTS off → named reason, no audio file
        player = ActPlayer.__new__(ActPlayer)
        player._say_tts = "off"
        player._say_synthesizer = None
        out = player._speak("hello there")
        self.assertIsNone(out.get("audio"))
        self.assertIn("off", out.get("audio_error", ""))

    def test_say_auto_with_no_backend_is_honest(self):
        from nomorals.media.vtuber.player import ActPlayer

        player = ActPlayer.__new__(ActPlayer)
        player._say_tts = "auto"
        player._say_synthesizer = None
        with mock.patch(
                "nomorals.voice.standalone.backend_matrix",
                return_value={"tts": []}):
            out = player._speak("hello there")
        self.assertIsNone(out.get("audio"))
        self.assertIn("no TTS backend", out.get("audio_error", ""))


# ── 7. CLI parsing ─────────────────────────────────────────────────────────


class MediaCliTests(unittest.TestCase):
    def _parse_media(self, argv):
        from nomorals.cmdline.parser import _parser

        return _parser().parse_args(["media", *argv])

    def test_scene_intel_args(self):
        args = self._parse_media(
            ["scene-intel", "highlight", "clip.mp4", "--target", "30"])
        self.assertEqual(args.media_action, "scene-intel")
        self.assertEqual(args.scene_action, "highlight")
        self.assertEqual(args.src, "clip.mp4")
        self.assertEqual(args.target, 30.0)

    def test_motion_args(self):
        args = self._parse_media(["motion", "status"])
        self.assertEqual(args.media_action, "motion")
        self.assertEqual(args.motion_action, "status")
        args = self._parse_media(
            ["motion", "montage", "--clips", '["a.mp4"]',
             "--audio", "song.mp3", "--format", "16:9"])
        self.assertEqual(args.motion_action, "montage")
        self.assertEqual(args.audio, "song.mp3")
        self.assertEqual(args.format, "16:9")


# ── 8. façade / standalone census ──────────────────────────────────────────


class FacadeTests(unittest.TestCase):
    def test_all_subpackages_importable(self):
        from nomorals.media.standalone import SUBPACKAGES, engines

        self.assertEqual(len(SUBPACKAGES), 37)
        rows = engines()
        self.assertEqual(len(rows), 37)
        bad = [r["name"] for r in rows if not r["importable"]]
        self.assertEqual(bad, [])

    def test_four_engines_run(self):
        ctx = _context()
        self.addCleanup(shutil.rmtree, ctx._root, True)
        hub = MediaHub(ctx)
        song = hub.make_song("city lights at 2am", style="afrobeats",
                             seed=7)
        self.assertTrue(song.title)
        self.assertTrue(song.midi_path)
        self.assertEqual(len(hub.styles()), 32)
        status = hub.status()
        self.assertIn("backend", status)
        self.assertEqual(hub.queue(), [])
        # offline video search degrades to an honest empty result
        found = hub.find_video("amapiano tutorials", max_results=2)
        self.assertEqual(found["count"], 0)
        self.assertEqual(found["results"], [])

    def test_lazy_engine_access(self):
        import nomorals.media as media

        for name in ("imggen", "videogen", "edit_engine", "scene_intel",
                     "motion_studio", "trendclip", "vtuber"):
            self.assertIsNotNone(media.engine(name))


# ── 9. chat /media path case ───────────────────────────────────────────────


class ChatPathCaseTests(unittest.TestCase):
    """``/media scene-intel highlight <path>`` lowercased the whole
    tail before splitting, so a mixed-case Linux path missed the
    file. The subcommand still matches lowercased; only the path
    must come from the case-preserving split."""

    def test_highlight_path_keeps_case(self):
        from nomorals.agents.partner.runtime_media import (
            RuntimeMediaMixin,
        )

        calls: list[dict[str, Any]] = []

        class _Tools:
            def call(self, name, **kw):
                calls.append({"name": name, **kw})
                return SimpleNamespace(
                    ok=True,
                    value={"ok": True, "report": "REEL-PLAN"})

        class _Host(RuntimeMediaMixin):
            context = SimpleNamespace(tools=_Tools())

        _Host()._control_media(
            "scene-intel highlight /tmp/MyClip.MP4 30")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["name"], "highlight_reel")
        self.assertEqual(calls[0]["path"], "/tmp/MyClip.MP4")
        self.assertEqual(calls[0]["target_s"], 30.0)
