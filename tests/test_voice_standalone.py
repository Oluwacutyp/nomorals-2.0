"""Voice standalone: caps (0 = unlimited), honest backend matrix,
prepare_vits wiring, brain-tool surface."""
import os
import unittest
from unittest import mock

from nomorals.voice import standalone
from nomorals.voice.cache import ConversionCache
from nomorals.voice.efficiency import SegmentCache
from nomorals.voice.longform import split_sentences
from nomorals.voice.model_files import IngestPolicy


class CapsTest(unittest.TestCase):
    def test_cache_unlimited_by_default(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            for var in ("NM_VOICE_CACHE_MAX_ENTRIES",
                        "NM_VOICE_CACHE_MAX_BYTES"):
                os.environ.pop(var, None)
            cache = ConversionCache(cache_dir="/tmp/nm-voice-test-cache")
        self.assertEqual(cache.max_entries, 0)
        self.assertEqual(cache.max_bytes, 0)

    def test_cache_env_bounds(self):
        with mock.patch.dict(os.environ,
                             {"NM_VOICE_CACHE_MAX_ENTRIES": "5",
                              "NM_VOICE_CACHE_MAX_BYTES": "99"}):
            cache = ConversionCache(cache_dir="/tmp/nm-voice-test-cache")
        self.assertEqual((cache.max_entries, cache.max_bytes), (5, 99))

    def test_longform_unlimited_by_default(self):
        text = " ".join(f"Sentence number {i} is here." for i in range(200))
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NM_VOICE_LONGFORM_MAX_CHARS", None)
            os.environ.pop("NM_VOICE_LONGFORM_TARGET_CHARS", None)
            self.assertEqual(split_sentences(text), [text])

    def test_longform_opt_in_chunking(self):
        text = " ".join(f"Sentence number {i} is here." for i in range(50))
        chunks = split_sentences(text, max_chars=200, target_chars=100)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(c) <= 200 for c in chunks))
        # nothing dropped
        self.assertEqual(" ".join(chunks).split(), text.split())

    def test_failure_ledger_unlimited_then_bounded(self):
        from nomorals.voice import failures
        failures.clear_failures()
        try:
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("NM_VOICE_FAILURE_LEDGER_MAX", None)
                for i in range(5):
                    failures.record_failure("t", ValueError(str(i)))
            self.assertEqual(len(failures.recent_failures(0)), 5)
            with mock.patch.dict(
                    os.environ, {"NM_VOICE_FAILURE_LEDGER_MAX": "2"}):
                failures.record_failure("t", ValueError("new"))
            kept = failures.recent_failures(0)
            self.assertEqual(len(kept), 2)
            self.assertEqual(kept[0].message, "new")
        finally:
            failures.clear_failures()

    def test_segment_cache_unlimited(self):
        from array import array
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NM_VOICE_SEGMENT_CACHE_MAX_ENTRIES", None)
            cache = SegmentCache()
        self.assertEqual(cache.max_entries, 0)
        cache.warm([(f"k{i}", array("h", [1]), 16000) for i in range(600)])
        self.assertEqual(len(cache._mem), 600)

    def test_livekit_queue_unbounded_by_default(self):
        from nomorals.voice.livekit_call import video_max_queue_frames
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NM_VOICE_LIVEKIT_VIDEO_QUEUE_FRAMES", None)
            self.assertEqual(video_max_queue_frames(), 0)
        with mock.patch.dict(
                os.environ, {"NM_VOICE_LIVEKIT_VIDEO_QUEUE_FRAMES": "8"}):
            self.assertEqual(video_max_queue_frames(), 8)

    def test_ingest_policy_protective_but_configurable(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NM_VOICE_MAX_AUDIO_BYTES", None)
            os.environ.pop("NM_VOICE_MAX_MODEL_BYTES", None)
            policy = IngestPolicy()
        self.assertEqual(policy.max_audio_bytes, 256 * 1024 * 1024)
        with mock.patch.dict(os.environ,
                             {"NM_VOICE_MAX_AUDIO_BYTES": "0",
                              "NM_VOICE_MAX_MODEL_BYTES": "0"}):
            policy = IngestPolicy()
        self.assertEqual((policy.max_audio_bytes,
                          policy.max_model_bytes), (0, 0))

    def test_pingpong_no_silent_truncation(self):
        import inspect

        from nomorals.voice import pingpong
        src = inspect.getsource(pingpong.synthesize_voice_reply)
        self.assertIn("NM_VOICE_NOTE_MAX_CHARS", src)
        self.assertNotIn("text = text[:600]", src)


class MatrixHonestyTest(unittest.TestCase):
    def _matrix(self, present, env=None, which=None):
        return standalone.backend_matrix(
            spec_fn=lambda name: name in present,
            env=env or {}, which_fn=which or (lambda exe: None),
            rvc_fn=lambda: {"ok": False, "method": "", "detail": ""})

    def test_nothing_installed_nothing_ready(self):
        matrix = self._matrix(set())
        for rows in matrix.values():
            for row in rows:
                self.assertNotEqual(row["state"], "ready", row)
                self.assertTrue(row["fix"], row)

    def test_key_gated_stt_not_ready_without_key(self):
        matrix = self._matrix({"assemblyai", "openai", "huggingface_hub"})
        stt = {r["name"]: r for r in matrix["stt"]}
        self.assertEqual(stt["assemblyai"]["state"], "needs_key")
        self.assertEqual(stt["whisper-api"]["state"], "needs_key")
        # package present is "installed", never "ready"
        self.assertEqual(stt["hf-stt"]["state"], "installed")
        matrix = self._matrix({"assemblyai"},
                              env={"ASSEMBLYAI_API_KEY": "x"})
        stt = {r["name"]: r for r in matrix["stt"]}
        self.assertEqual(stt["assemblyai"]["state"], "installed")

    def test_piper_needs_voice_file(self):
        matrix = self._matrix({"piper"})
        piper = next(r for r in matrix["tts"] if r["name"] == "piper")
        self.assertEqual(piper["state"], "needs_model")
        with mock.patch.object(standalone, "_piper_voice_present",
                               return_value=True):
            matrix = self._matrix({"piper"})
        piper = next(r for r in matrix["tts"] if r["name"] == "piper")
        self.assertEqual(piper["state"], "ready")

    def test_system_tts_ready_only_with_executable(self):
        matrix = self._matrix(set(), which=lambda exe: "/usr/bin/espeak-ng")
        system = next(r for r in matrix["tts"] if r["name"] == "system")
        self.assertEqual(system["state"], "ready")

    def test_status_shape_and_caps(self):
        result = standalone.status(spec_fn=lambda name: False, env={},
                                   which_fn=lambda exe: None)
        self.assertTrue(result["ok"])
        self.assertEqual(result["ready"]["tts"], [])
        envs = {c["env"] for c in result["caps"]}
        self.assertIn("NM_VOICE_CACHE_MAX_ENTRIES", envs)
        self.assertIn("NM_VOICE_FAILURE_LEDGER_MAX", envs)
        text = standalone.format_status(result)
        self.assertIn("fix:", text)


class WiringTest(unittest.TestCase):
    def test_prepare_vits_status(self):
        from nomorals.voice.prepare_vits import prepare_vits_status
        result = prepare_vits_status()
        self.assertIn(result["default_config"], result["configs"])
        self.assertIn("not vendored", result["sidecars"])

    def test_run_action_dispatch(self):
        self.assertTrue(standalone.run_action("caps")["ok"])
        self.assertTrue(standalone.run_action("efficiency")["ok"])
        self.assertTrue(standalone.run_action("emotion")["ok"])
        self.assertTrue(
            standalone.run_action("prepare_vits_status")["ok"])
        bad = standalone.run_action("nope")
        self.assertFalse(bad["ok"])
        self.assertIn("status", bad["actions"])

    def test_brain_tool_registers(self):
        from nomorals.tools.voice_standalone import register
        captured = {}

        class Registry:
            def register(self, name, **kw):
                def deco(fn):
                    captured[name] = fn
                    return fn
                return deco

        register(Registry())
        self.assertIn("voice_status", captured)
        result = captured["voice_status"](action="caps")
        self.assertTrue(result["ok"])


if __name__ == "__main__":
    unittest.main()
