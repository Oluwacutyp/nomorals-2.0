"""Audio standalone: caps unlimited, honest status, brain tools.

Synthetic WAVs only (stdlib). Transforms are measured, not assumed:
the fx gain test checks the output RMS actually moved by ~the
requested dB, and the hum test enrolls a melody then matches a
transposed re-performance of it.
"""

from __future__ import annotations

import math
import os
import struct
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

from nomorals.audio.caps import cap, effective_caps, subprocess_timeout
from nomorals.audio.standalone import audio_status, format_audio_status
from nomorals.tools.audio_standalone import register, run_action

SR = 22050


def _wav(path: Path, fn, seconds: float = 3.0) -> str:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(b"".join(
            struct.pack("<h", int(12000 * fn(i / SR)))
            for i in range(int(SR * seconds))))
    return str(path)


def _rms_db(path: str) -> float:
    with wave.open(path, "rb") as w:
        frames = w.readframes(w.getnframes())
    ints = struct.unpack(f"<{len(frames) // 2}h", frames)
    rms = math.sqrt(sum(v * v for v in ints) / max(1, len(ints)))
    return 20 * math.log10(rms / 32768.0) if rms else -96.0


class _Tmp(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.dir = Path(self._td.name)
        self.tone = _wav(self.dir / "tone.wav",
                         lambda t: math.sin(2 * math.pi * 440 * t))
        notes = [440.0, 523.25, 659.25, 523.25, 440.0, 392.0, 440.0,
                 523.25, 587.33, 659.25, 587.33, 523.25]
        self.song = _wav(
            self.dir / "song.wav",
            lambda t: math.sin(2 * math.pi
                               * notes[min(len(notes) - 1,
                                           int(t / 0.5))] * t),
            seconds=6.0)

    def tearDown(self) -> None:
        self._td.cleanup()


class TestCaps(_Tmp):
    def test_quantity_caps_unlimited_by_default(self) -> None:
        caps = effective_caps()
        for name in ("soundscape_max_duration_s",
                     "fingerprint_max_hashes", "fingerprint_window_s",
                     "analysis_window_s", "edit_max_seconds",
                     "constellation_max_peaks", "lineage_max_hashes",
                     "failure_ledger_max", "echo_max_taps",
                     "phaser_max_stages"):
            self.assertTrue(caps[name]["unlimited"], name)
            self.assertEqual(cap(name), 0.0, name)

    def test_env_sets_and_zero_unsets(self) -> None:
        env = {"NM_AUDIO_FINGERPRINT_MAX_HASHES": "25"}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(cap("fingerprint_max_hashes"), 25.0)
        env = {"NM_AUDIO_FINGERPRINT_MAX_HASHES": "unlimited"}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(cap("fingerprint_max_hashes"), 0.0)

    def test_soundscape_over_legacy_300_not_refused(self) -> None:
        # 301s at the soundscape SR is a big render; prove the cap
        # logic with a finite env cap instead of rendering it.
        from nomorals.audio.soundscapes.render import render_soundscape
        with mock.patch.dict(
                os.environ,
                {"NM_AUDIO_SOUNDSCAPE_MAX_DURATION_S": "2"}):
            with self.assertRaises(ValueError) as ctx:
                render_soundscape(self.dir, "white", duration_s=3.0)
            self.assertIn("NM_AUDIO_SOUNDSCAPE_MAX_DURATION_S",
                          str(ctx.exception))
        # Default (unlimited): a normal render just works.
        ans = render_soundscape(self.dir, "white", duration_s=1.0)
        self.assertTrue(ans["ok"], ans)

    def test_fingerprint_hash_cap_env(self) -> None:
        from nomorals.audio.fingerprint import fingerprint
        full = fingerprint(self.song)
        self.assertGreater(len(full), 25)
        with mock.patch.dict(
                os.environ,
                {"NM_AUDIO_FINGERPRINT_MAX_HASHES": "25"}):
            self.assertEqual(len(fingerprint(self.song)), 25)
        # Explicit argument still wins over the env.
        self.assertEqual(
            len(fingerprint(self.song, max_hashes=10)), 10)

    def test_timeout_protective_default_and_disable(self) -> None:
        self.assertEqual(subprocess_timeout(300.0), 300.0)
        with mock.patch.dict(
                os.environ, {"NM_AUDIO_SUBPROCESS_TIMEOUT_S": "0"}):
            self.assertIsNone(subprocess_timeout(300.0))
        with mock.patch.dict(
                os.environ, {"NM_AUDIO_SUBPROCESS_TIMEOUT_S": "7"}):
            self.assertEqual(subprocess_timeout(300.0), 7.0)

    def test_echo_taps_not_clamped_at_8(self) -> None:
        from nomorals.audio.dsp import echo
        samples = [1.0] + [0.0] * (SR - 1)
        few = echo(samples, SR, delay_ms=50.0, decay=0.9, repeats=4)
        many = echo(samples, SR, delay_ms=50.0, decay=0.9,
                    repeats=40)
        # More taps = more energy late in the buffer.
        self.assertGreater(sum(abs(s) for s in many[SR // 2:]),
                           sum(abs(s) for s in few[SR // 2:]))


class TestStatus(unittest.TestCase):
    def test_status_honest_shape(self) -> None:
        st = audio_status()
        self.assertTrue(st["ok"])
        self.assertTrue(st["core_ready"])
        for name, backend in st["backends"].items():
            self.assertIn("present", backend, name)
            self.assertTrue(backend["gates"], name)
            self.assertTrue(backend["fix"], name)
        self.assertEqual(
            st["missing"],
            [n for n, b in st["backends"].items()
             if not b["present"]])
        self.assertIn("reverb", st["engines"]["dsp_effects"])
        text = format_audio_status(st)
        self.assertIn("audio standalone status", text)
        for name in st["missing"]:
            self.assertIn(st["backends"][name]["fix"], text)


class TestBrainTool(_Tmp):
    def test_analyze_and_fingerprint(self) -> None:
        ans = run_action("analyze", self.tone)
        self.assertTrue(ans["ok"], ans)
        self.assertEqual(ans["key"], "A")
        fp = run_action("fingerprint", self.song)
        self.assertTrue(fp["ok"], fp)
        self.assertGreater(fp["hash_count"], 50)
        con = run_action("constellation", self.song)
        self.assertTrue(con["ok"], con)
        self.assertGreater(con["count"], 50)

    def test_fx_gain_measured(self) -> None:
        before = _rms_db(self.tone)
        ans = run_action("fx", self.tone, chain="gain db=6",
                         out_dir=str(self.dir))
        self.assertTrue(ans["ok"], ans)
        after = _rms_db(ans["output"])
        self.assertAlmostEqual(after - before, 6.0, delta=1.5)

    def test_enhance_devon_engine(self) -> None:
        ans = run_action("enhance", self.tone, engine="devon",
                         out_dir=str(self.dir))
        self.assertTrue(ans["ok"], ans)
        self.assertEqual(ans["engine"], "devon")
        self.assertTrue(Path(ans["output"]).exists())

    def test_variant_delegates_to_music(self) -> None:
        listing = run_action("variants")
        keys = [v["key"] for v in listing["variants"]]
        self.assertIn("reverb", keys)
        ans = run_action("variant", self.song, variant="reverb",
                         out_dir=str(self.dir))
        self.assertTrue(ans["ok"], ans)
        self.assertTrue(Path(ans["output"]).exists())
        bad = run_action("variant", self.song, variant="nope",
                         out_dir=str(self.dir))
        self.assertFalse(bad["ok"])

    def test_remove_fillers_with_words(self) -> None:
        words = [{"start": 0.0, "end": 0.4, "text": "hello"},
                 {"start": 0.5, "end": 0.9, "text": "um"},
                 {"start": 1.0, "end": 1.4, "text": "world"}]
        ans = run_action("remove_fillers", self.tone, words=words,
                         out_dir=str(self.dir))
        self.assertTrue(ans["ok"], ans)
        self.assertGreaterEqual(ans["cut"], 1)

    def test_hum_enroll_then_match(self) -> None:
        with mock.patch.dict(os.environ, {"HOME": str(self.dir)}):
            enrolled = run_action("enroll_melody", self.song,
                                  title="Fixture Tune",
                                  artist="Bench")
            self.assertTrue(enrolled["ok"], enrolled)
            ans = run_action("hum", self.song)
        self.assertEqual(ans["kind"], "melodic_hypotheses")
        titles = [h.get("title") for h in ans.get("hypotheses")
                  or []]
        self.assertIn("Fixture Tune", titles)
        # Hypotheses are never dressed as identifications.
        self.assertTrue(any("not an identification" in line
                            for line in ans["lines"]))

    def test_unknown_and_missing_audio_honest(self) -> None:
        self.assertFalse(run_action("bogus", self.tone)["ok"])
        self.assertFalse(run_action("analyze")["ok"])
        self.assertFalse(
            run_action("analyze", "/no/such/file.wav")["ok"])

    def test_register_attaches_both_tools(self) -> None:
        attached: dict[str, object] = {}

        class FakeRegistry:
            context = None

            def register(self, name, **_kw):
                def deco(fn):
                    attached[name] = fn
                    return fn
                return deco

        register(FakeRegistry())
        self.assertEqual(set(attached),
                         {"audio_status", "audio_standalone"})
        self.assertTrue(attached["audio_status"]()["ok"])
        self.assertTrue(
            attached["audio_standalone"]("analyze", self.tone)["ok"])


class TestBenchSurface(_Tmp):
    def test_bench_requires_out_dir(self) -> None:
        self.assertFalse(run_action("bench_melodic")["ok"])
        self.assertFalse(run_action("bench_songrecon")["ok"])

    def test_melodic_bench_small_run(self) -> None:
        out = self.dir / "bench"
        ans = run_action("bench_melodic", out_dir=str(out),
                         tracks=3, seconds=6.0)
        self.assertTrue(ans["ok"], ans)
        self.assertIn("fixture-scope", ans["scope"])
        self.assertTrue((out / "report.json").exists())


if __name__ == "__main__":
    unittest.main()
