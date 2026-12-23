"""Wave 11C: music/audio/media_edit/craft departments to God tier.

Hermetic: no network, credentials, downloads or real traffic.
"""
from __future__ import annotations

import threading
import time

import pytest

DEPTS = ["music", "audio", "media_edit", "craft"]


def _dept(name):
    import importlib
    return importlib.import_module(f"nomorals.{name}.department")


@pytest.mark.parametrize("name", DEPTS)
def test_department_registry_complete(name):
    dept = _dept(name)
    matrix = dept.capability_matrix()
    assert matrix["uncovered"] == []
    assert matrix["modules_uncovered"] == []
    assert dept.TOOL_SPEC["name"] == f"{name}_department"
    runner = getattr(dept, f"run_{name}_department")
    assert runner("capabilities")["uncovered"] == []
    assert runner("bogus")["ok"] is False


@pytest.mark.parametrize("name", DEPTS)
def test_department_qa_demo_parallel(name):
    dept = _dept(name)
    qa = dept.qa_self_check()
    assert qa["ok"], [c for c in qa["checks"] if not c["ok"]]
    assert dept.demo()["ok"] is True
    parallel = dept.parallel_proof()
    assert parallel["ok"] and parallel["per_key_fifo"]
    assert parallel["failure_isolated"]
    assert parallel["owner_wait_s"] < 0.25


@pytest.mark.parametrize("name", DEPTS)
def test_department_speed_and_backends_honest(name):
    dept = _dept(name)
    speed = dept.speed_proof()
    assert speed["ok"] and speed["items"] == 24
    backends = dept.backend_status()
    assert "ok" in backends and "missing" in backends


def test_music_settings_invalid_env_never_crashes(monkeypatch):
    from nomorals.music.settings import MusicSettings
    monkeypatch.setenv("NM_MUSIC_MAX_TRACKS", "abc")
    monkeypatch.setenv("NM_MUSIC_MAX_LIBRARY_ENTRIES", "0")
    monkeypatch.setenv("NM_MUSIC_MAX_CONCURRENT", "-5")
    settings = MusicSettings.from_env()
    assert settings.max_tracks is None
    assert settings.max_library_entries is None
    assert settings.resolve_concurrency() >= 4
    monkeypatch.setenv("NM_MUSIC_MAX_CONCURRENT", "7")
    monkeypatch.setenv("NM_MUSIC_MAX_TRACKS", "3")
    settings = MusicSettings.from_env()
    assert settings.resolve_concurrency() == 7
    assert settings.max_tracks == 3


def test_music_jamendo_detail_not_inverted(monkeypatch):
    from nomorals.music.sources import source_status
    monkeypatch.setenv("NM_JAMENDO_CLIENT_ID", "x")
    row = next(r for r in source_status() if r["id"] == "jamendo")
    assert row["configured"] is True
    assert "UNCONFIGURED" not in row["detail"]
    monkeypatch.delenv("NM_JAMENDO_CLIENT_ID")
    row = next(r for r in source_status() if r["id"] == "jamendo")
    assert row["configured"] is False
    assert "UNCONFIGURED" in row["detail"]


def test_audio_dsp_finite_honesty():
    from nomorals.audio.dsp import gain_db, normalize_peak, resample
    assert list(gain_db([0.5], 8000, db=float("nan"))) == [0.5]
    assert list(gain_db([0.5], 8000, db=float("inf"))) == [0.5]
    out = normalize_peak([float("inf"), 0.5])
    assert out[1] != 0
    with pytest.raises(ValueError):
        resample([0.1, 0.2], 0, 8000)
    with pytest.raises(ValueError):
        resample([0.1, 0.2], 8000, -1)


def test_audio_pipeline_degraded_named(tmp_path):
    from nomorals.audio.dsp import write_mono_wav
    from nomorals.audio.pipeline import VoicePipeline
    wav = tmp_path / "a.wav"
    write_mono_wav(wav, [0.1] * 800, 8000)
    result = VoicePipeline().run(
        wav, {"denoise": False, "transcribe": False,
              "master": True, "workdir": str(tmp_path)})
    assert result["ok"] is True
    assert "degraded" in result
    missing = VoicePipeline().run(tmp_path / "nope.wav", {})
    assert missing["ok"] is False and missing["stage"] == "input"


def test_media_validate_ops_params():
    from nomorals.media_edit.images import MediaEditError, validate_ops
    assert validate_ops([{"op": "resize", "width": 10,
                          "height": 10}])
    for bad in ([{"op": "resize", "width": -1, "height": 10}],
                [{"op": "blur", "radius": float("inf")}],
                [{"op": "thumbnail", "size": 0}]):
        with pytest.raises(MediaEditError):
            validate_ops(bad)


def test_media_jobs_parallel_no_serial_queue():
    from nomorals.media_edit.jobs import JobManager
    mgr = JobManager(workers=4)
    gate = threading.Event()
    started = []

    def blocker(progress):
        started.append(1)
        gate.wait(5)
        return {"output": "x"}

    ids = [mgr.submit("video", f"b{i}", blocker) for i in range(4)]
    deadline = time.time() + 5
    while len(started) < 4 and time.time() < deadline:
        time.sleep(0.02)
    assert len(started) == 4  # all run at once, none queued serially
    gate.set()
    assert all(mgr.wait(j, timeout=5)["status"] == "done"
               for j in ids)
    assert mgr.metrics()["terminal"]["done"] >= 4


def test_media_jobs_interactive_jumps_background():
    from nomorals.media_edit.jobs import JobManager
    mgr = JobManager(workers=2)
    gate = threading.Event()
    order = []

    def blocker(progress):
        gate.wait(5)
        return {"output": "x"}

    # Occupy standard lane; background must not take the last worker.
    mgr.submit("video", "std", blocker, priority="standard")
    bg = mgr.submit("video", "bg",
                    lambda p: order.append("bg") or {"output": "b"},
                    priority="background")
    time.sleep(0.3)
    assert order == []  # owner reserve held
    owner = mgr.submit(
        "video", "owner",
        lambda p: order.append("owner") or {"output": "o"},
        priority="interactive")
    assert mgr.wait(owner, timeout=5)["status"] == "done"
    assert order == ["owner"]
    gate.set()
    assert mgr.wait(bg, timeout=5)["status"] == "done"


def test_media_jobs_failure_and_cancel_labels():
    from nomorals.media_edit.jobs import JobManager
    mgr = JobManager(workers=2)
    bad = mgr.submit("image", "bad",
                     lambda p: (_ for _ in ()).throw(
                         RuntimeError("boom")))
    info = mgr.wait(bad, timeout=5)
    assert info["status"] == "failed" and "boom" in info["error"]
    assert mgr.metrics()["terminal"]["failed"] >= 1


def test_craft_run_ok_field_and_levels_honesty():
    from nomorals.craft.levels import cap_claim, derive_level, LevelFacts
    assert cap_claim("L5", []) == 0
    assert derive_level(LevelFacts()).level is None
    # run_goal's ok contract is exercised via department QA; here we
    # pin the refusal path: no db -> CraftRunError before opening.
    from nomorals.craft.run import CraftRunError, run_goal
    with pytest.raises(CraftRunError):
        run_goal("build a thing", db=None, library=None, grants=None)


@pytest.mark.parametrize("name", DEPTS)
def test_tool_file_registers(name):
    import importlib
    tool = importlib.import_module(f"nomorals.tools.{name}_department")
    registered = {}

    class FakeRegistry:
        def register(self, tool_name, **kwargs):
            def deco(fn):
                registered[tool_name] = fn
                return fn
            return deco

    tool.register(FakeRegistry())
    assert f"{name}_department" in registered
    assert registered[f"{name}_department"]("capabilities")[
        "uncovered"] == []
