"""Slice 37 — in-handler progress milestones + mid-pipeline cancel.

Proves, per pipeline, that a running chat job sees real stage notes
and that a stop mid-pipeline returns an honest partial result instead
of a finished-looking one. All fakes are injected at the subsystem
seam; nothing here touches Telegram/WhatsApp or the network.
"""

from __future__ import annotations

import math
import struct
import tempfile
import unittest
import wave
from array import array
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SR = 22050


def _click_track(bpm: float, seconds: float = 2.0) -> array:
    n = int(SR * seconds)
    out = array("d", [0.0]) * n
    beat_n = int(SR * 60.0 / bpm)
    for start in range(0, n, beat_n):
        for i in range(min(2205, n - start)):
            t = i / SR
            out[start + i] += math.exp(-t * 60.0) * math.sin(
                2 * math.pi * 180.0 * t)
    return out


def _write_wav(path: str, samples: array) -> str:
    with wave.open(path, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(SR)
        f.writeframes(struct.pack(f"<{len(samples)}h",
                                  *(int(s * 20000) for s in samples)))
    return path


# ── mix renders ──────────────────────────────────────────────────────

class MixProgressCancelTest(unittest.TestCase):
    def _descriptor(self, tmp: str):
        from nomorals.media.mix_surface import MixDescriptor, MixTrack

        paths = []
        for i, bpm in enumerate((100.0, 120.0, 90.0)):
            p = str(Path(tmp) / f"t{i}.wav")
            _write_wav(p, _click_track(bpm))
            paths.append(p)
        return MixDescriptor(
            id="slice37", title="slice37 mix",
            tracks=[MixTrack(path=p, title=f"track {i}",
                             bpm=bpm)
                    for i, (p, bpm) in enumerate(
                        zip(paths, (100.0, 120.0, 90.0)))])

    def test_progress_notes_per_track_and_full_render(self):
        from nomorals.media.mix_surface import render_mix

        with tempfile.TemporaryDirectory() as tmp:
            notes: list[str] = []
            desc = self._descriptor(tmp)
            out = str(Path(tmp) / "mix.wav")
            result = render_mix(
                desc, out_path=out,
                checkpoint_path=str(Path(tmp) / "ckpt.json"),
                progress=notes.append, cancel=lambda: False)
            assert result.cancelled is False
            assert result.audio_path is not None
            assert Path(out).is_file()
            assert notes == ["mix: track 1/3 — track 0",
                             "mix: track 2/3 — track 1",
                             "mix: track 3/3 — track 2"]

    def test_cancel_after_first_track_is_partial_not_finished(self):
        from nomorals.media.mix_surface import render_mix

        with tempfile.TemporaryDirectory() as tmp:
            notes: list[str] = []
            calls = {"n": 0}

            def _cancel():
                calls["n"] += 1
                return calls["n"] > 1

            desc = self._descriptor(tmp)
            out = str(Path(tmp) / "mix.wav")
            result = render_mix(
                desc, out_path=out,
                checkpoint_path=str(Path(tmp) / "ckpt.json"),
                progress=notes.append, cancel=_cancel)
            assert result.cancelled is True
            assert result.audio_path is None
            assert not Path(out).is_file()
            assert result.completed_indices == [0]
            assert notes == ["mix: track 1/3 — track 0"]
            # The checkpoint already holds the finished track, so a
            # re-render resumes instead of restarting.
            resumed = render_mix(
                desc, out_path=out,
                checkpoint_path=str(Path(tmp) / "ckpt.json"),
                resume=True, progress=lambda n: None,
                cancel=lambda: False)
            assert resumed.resumed_from_checkpoint is True
            assert resumed.cancelled is False
            assert Path(out).is_file()


# ── video watch ──────────────────────────────────────────────────────

class VideoWatchProgressCancelTest(unittest.TestCase):
    def _watch(self, **kw):
        import nomorals.media.video_watch as vw

        def _probe(path):
            return {"duration": 10.0, "fps": 30.0,
                    "streams": [{"type": "video"}, {"type": "audio"}]}

        def _sample(source, count, tmp):
            out = []
            for i in range(count):
                p = str(Path(tmp) / f"f{i}.jpg")
                Path(p).write_bytes(b"frame-bytes")
                out.append((i * 0.5, p))
            return out

        def _describe(frame, question):
            return {"summary": "a cat sits",
                    "key_text": "", "notable_elements": [],
                    "scene_type": "indoor"}

        def _transcribe(path):
            return {"text": "heard words", "language": "en"}

        def _audio(source, tmp):
            return str(Path(tmp) / "audio.wav")

        with mock.patch.object(vw, "video_probe", _probe):
            return vw.watch_video(
                "/tmp/fake.mp4", sample_fn=_sample,
                describe_fn=_describe, transcribe_fn=_transcribe,
                audio_fn=_audio, **kw)

    def test_progress_notes_and_full_watch(self):
        notes: list[str] = []
        result = self._watch(progress=notes.append,
                             cancel=lambda: False)
        assert result["cancelled"] is False
        assert len(result["frames"]) == 6
        assert result["transcript"] == "heard words"
        assert any("frame(s) sampled" in n for n in notes)
        assert any("frame 1/" in n for n in notes)
        assert any("transcrib" in n for n in notes)

    def test_cancel_after_first_frame_keeps_partial_frames(self):
        notes: list[str] = []
        calls = {"n": 0}

        def _cancel():
            calls["n"] += 1
            return calls["n"] > 1

        result = self._watch(progress=notes.append, cancel=_cancel)
        assert result["cancelled"] is True
        assert len(result["frames"]) == 1
        assert result.get("transcript") in (None, "")
        assert "stopped" in " ".join(result.get("limits") or [])


# ── video brief ──────────────────────────────────────────────────────

class VideoBriefCancelTest(unittest.TestCase):
    def test_cancel_before_transcription_is_honest_and_saves_nothing(self):
        from nomorals.media.video_brief import brief_video

        saved: list = []
        notes: list[str] = []

        class _Store:
            def save(self, brief):
                saved.append(brief)

        result = brief_video(
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            caption_fetcher=lambda vid: {"words": None,
                                         "reason": "no captions"},
            download_fn=lambda ref: "/tmp/fake-talk.mp4",
            transcribe_fn=lambda path: (_ for _ in ()).throw(
                AssertionError("transcription must not run after cancel")),
            store=_Store(), progress=notes.append,
            cancel=lambda: True)
        assert result.ok is False
        assert result.cancelled is True
        assert "stopped" in result.reason.lower()
        assert saved == []
        assert any("caption" in n for n in notes)

    def test_stage_notes_cover_download_and_build(self):
        from nomorals.media.video_brief import brief_video

        notes: list[str] = []

        class _Store:
            def save(self, brief):
                pass

        words = [{"start": t, "end": t + 0.4, "text": w}
                 for t, w in enumerate(
                     "hello world this is a long enough transcript "
                     "to build a brief from with several sentences "
                     "about the video content and its meaning".split())]
        result = brief_video(
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            caption_fetcher=lambda vid: {"words": None,
                                         "reason": "no captions"},
            download_fn=lambda ref: "/tmp/fake-talk.mp4",
            transcribe_fn=lambda path: words,
            store=_Store(), progress=notes.append,
            cancel=lambda: False)
        assert result.cancelled is False
        assert result.ok is True
        assert any("download" in n for n in notes)
        assert any("transcri" in n for n in notes)


# ── QC matrix ────────────────────────────────────────────────────────

class QcMatrixCancelTest(unittest.TestCase):
    def test_progress_per_variant_and_cancel_keeps_finished_only(self):
        import nomorals.media.videogen.qc as qc

        rendered: list[str] = []

        def _fake_render(variant, **kw):
            rendered.append(variant["name"])
            return {"status": "rendered", "name": variant["name"],
                    "path": "/tmp/fake.mp4"}

        variants = [{"name": "v1"}, {"name": "v2"}, {"name": "v3"}]
        calls = {"n": 0}

        def _cancel():
            calls["n"] += 1
            return calls["n"] > 1

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(qc, "_render_variant", _fake_render), \
                    mock.patch.object(qc, "_qc_one", return_value={
                        "measure": {"measurements": {}},
                        "gate": {"ship": True, "axes": {}},
                        "contact_sheet": {}}):
                notes: list[str] = []
                report = qc.render_matrix(
                    prompt="a cat", variants=variants,
                    out_dir=tmp, progress=notes.append, cancel=_cancel)
        assert report["cancelled"] is True
        assert report["cancelled_after"] == 1
        assert [v["name"] for v in report["variants"]] == ["v1"]
        assert rendered == ["v1"]
        assert notes == ["video qc: variant 1/3 — v1…"]
        assert report["winner"] in (None, "v1")


# ── videogen generate ────────────────────────────────────────────────

class VideogenCancelTest(unittest.TestCase):
    def test_cancel_before_dispatch_writes_nothing(self):
        from nomorals.media.videogen import VideogenError, generate

        with self.assertRaises(VideogenError) as ctx:
            generate("a cat", backend="motion", cancel=lambda: True,
                     progress=lambda n: None)
        assert "cancelled" in str(ctx.exception).lower()
        assert "nothing was written" in str(ctx.exception)

    def test_motion_path_reports_progress(self):
        import nomorals.media.videogen.pipeline as pipe

        notes: list[str] = []

        def _fake_motion(prompt, **kw):
            if kw.get("progress_cb"):
                kw["progress_cb"](1, 10)
            return "/tmp/fake.mp4", "fake motion"

        with mock.patch.object(pipe, "_motion_fallback", _fake_motion):
            result = pipe.generate(
                "a cat", backend="motion", progress=notes.append,
                cancel=lambda: False)
        assert result.path == "/tmp/fake.mp4"
        assert any("motion" in n or "backend" in n for n in notes)


# ── provision ────────────────────────────────────────────────────────

class ProvisionCancelTest(unittest.TestCase):
    def _driver(self, tmp: str):
        import os

        from nomorals.accounts.provisioning import ProvisionDriver
        from nomorals.accounts.vault import CredentialVault
        from nomorals.storage.db import Database

        db = Database(os.path.join(tmp, "test.db"))
        db.migrate()
        vault = CredentialVault(db, master_passphrase="test-pass")
        return ProvisionDriver(
            vault, open_tab=lambda url: mock.Mock(),
            environ={})

    def test_cancel_before_drive_fetches_nothing(self):
        from nomorals.accounts.provisioning import ProvisionOutcome

        with tempfile.TemporaryDirectory() as tmp:
            driver = self._driver(tmp)
            notes: list[str] = []
            result = driver.provision(
                "hf", progress=notes.append, cancel=lambda: True)
            assert result.outcome is ProvisionOutcome.CANCELLED
            assert "nothing was fetched" in result.message
            assert any("checking" in n for n in notes)

    def test_unknown_service_is_not_cancel(self):
        from nomorals.accounts.provisioning import ProvisionOutcome

        with tempfile.TemporaryDirectory() as tmp:
            driver = self._driver(tmp)
            result = driver.provision(
                "no-such-service", cancel=lambda: False)
            assert result.outcome is ProvisionOutcome.SERVICE_UNKNOWN


# ── backup ───────────────────────────────────────────────────────────

class BackupCancelTest(unittest.TestCase):
    def _coordinator(self, tmp: str):
        from nomorals.backup.coordinator import BackupCoordinator

        root = Path(tmp) / "root"
        (root / "data").mkdir(parents=True)
        (root / "data" / "nomorals.db").write_bytes(b"")
        (root / "note.txt").write_text("hello")
        work = Path(tmp) / "work"
        work.mkdir()
        return BackupCoordinator(root=root, work_dir=work,
                                 vault=object())

    def test_stage_notes_and_cancel_after_snapshot(self):
        import nomorals.backup.coordinator as coord

        with tempfile.TemporaryDirectory() as tmp:
            notes: list[str] = []
            coord_obj = self._coordinator(tmp)
            with mock.patch.object(
                    coord, "load_backup_key",
                    return_value=b"k" * 32):
                result = coord_obj.run_backup(
                    prune=False, progress=notes.append,
                    cancel=lambda: True)
            assert result["cancelled"] is True
            assert result["stopped_after"] == "snapshot"
            assert result["shipped"] is False
            assert any("snapshot" in n for n in notes)
            # A stopped generation exists on disk without a manifest.
            gen = Path(tmp) / "work" / result["backup_id"]
            assert gen.is_dir()
            assert not (gen / "manifest.json").exists()

    def test_full_run_with_no_connector_queues_honestly(self):
        import nomorals.backup.coordinator as coord

        with tempfile.TemporaryDirectory() as tmp:
            notes: list[str] = []
            coord_obj = self._coordinator(tmp)
            with mock.patch.object(
                    coord, "load_backup_key",
                    return_value=b"k" * 32):
                result = coord_obj.run_backup(
                    prune=False, progress=notes.append,
                    cancel=lambda: False)
            assert result.get("cancelled") is not True
            assert result["queued"] is True
            assert any("snapshot" in n for n in notes)
            assert any("encrypt" in n for n in notes)


# ── OSINT campaign ───────────────────────────────────────────────────

class OsintCampaignCancelTest(unittest.TestCase):
    def _runner(self):
        from nomorals.agents.osint_graph import (
            CampaignRunner, IdentityGraph)

        ctx = SimpleNamespace(db=None)
        graph = IdentityGraph(ctx)
        sources = {
            "handle": lambda v: f"profile of {v} links @other",
            "domain": lambda v: "nothing here",
        }
        return CampaignRunner(graph, sources, max_steps=10)

    def test_progress_per_entity_and_cancel_keeps_findings(self):
        runner = self._runner()
        notes: list[str] = []
        calls = {"n": 0}

        def _cancel():
            calls["n"] += 1
            return calls["n"] > 1

        result = runner.run(
            [("handle", "alice"), ("handle", "bob")],
            progress=notes.append, cancel=_cancel)
        assert result["cancelled"] is True
        assert result["stopped"] == "cancelled"
        assert len(notes) >= 1
        assert result.get("findings") or result.get("entities")

    def test_full_walk_without_cancel(self):
        runner = self._runner()
        notes: list[str] = []
        result = runner.run(
            [("handle", "alice")], progress=notes.append,
            cancel=lambda: False)
        assert result.get("cancelled") is not True
        assert len(notes) >= 1


# ── director shoot ───────────────────────────────────────────────────

class DirectorShootProgressTest(unittest.TestCase):
    def _director(self, tmp: str):
        from nomorals.media.director.production import Director

        generated: list[str] = []

        def _gen(prompt, **kw):
            generated.append(prompt)
            from nomorals.media.videogen import VideoResult
            return VideoResult(path="/tmp/shot.mp4", engine="motion",
                               routed="motion", note="fake")

        director = Director(context=SimpleNamespace(workspace=tmp),
                            generate_fn=_gen, root=str(Path(tmp) / "dir"))
        director.generated = generated
        return director

    def _production(self, director, tmp: str):
        from nomorals.media.director.production import (
            Production, Screenplay, Shot)

        prod = Production(
            id="prod1", title="Test", style_pack="neutral",
            screenplay=Screenplay(title="Test", scenes=[]),
            shots=[Shot(id="1.1", scene_number=1, index=0,
                        kind="wide", description="a field",
                        duration_s=2.0, characters=["a cat"]),
                   Shot(id="1.2", scene_number=1, index=1,
                        kind="close", description="the cat",
                        duration_s=2.0, characters=["a cat"])],
            dir=str(Path(tmp) / "dir" / "prod1"))
        Path(prod.dir).mkdir(parents=True, exist_ok=True)
        director.save(prod)
        return prod

    def test_per_shot_notes_and_full_shoot(self):
        with tempfile.TemporaryDirectory() as tmp:
            director = self._director(tmp)
            self._production(director, tmp)
            notes: list[str] = []
            prod = director.shoot(
                "prod1", qa=False, progress=notes.append,
                cancel=lambda: False)
            assert notes == ["director: shot 1/2 — 1.1…",
                             "director: shot 2/2 — 1.2…"]
            assert all(s.status == "generated" for s in prod.shots)
            assert len(director.generated) == 2

    def test_cancel_between_shots_leaves_rest_unshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            director = self._director(tmp)
            self._production(director, tmp)
            notes: list[str] = []
            calls = {"n": 0}

            def _cancel():
                calls["n"] += 1
                return calls["n"] > 1

            prod = director.shoot(
                "prod1", qa=False, progress=notes.append,
                cancel=_cancel)
            assert prod.shots[0].status == "generated"
            assert prod.shots[1].status != "generated"
            assert len(director.generated) == 1
            assert any("stopped after 1/2" in n for n in notes)


if __name__ == "__main__":
    unittest.main()
