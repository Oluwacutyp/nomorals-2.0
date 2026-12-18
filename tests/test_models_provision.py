"""One general command that installs every missing model.

The owner asked (2026-11-14): "I meant a command that generally
install every missing model." The per-area commands already exist
(``/character provision`` for the three character backends,
``/dj desk provision`` for madmom) — this suite pins the ONE command
that covers all of Devon's models: ``/models``.

Inventory (from the code, not a wishlist):

* characters — xtts / rvc / faceswap, delegated to
  ``characters.provision.provision_backends`` (never duplicated)
* DJ — madmom, delegated to ``media.dj_desk.provision_madmom``
* voice STT — faster-whisper / parakeet / whisper-cpp (profile order
  from ``audio.pipeline._STT_ORDER``)
* voice TTS — chatterbox / kokoro / piper / f5tts (profile order from
  ``audio.pipeline._TTS_ORDER``; xtts is the character backend)
* audio — librosa (beat detection / tempo / chroma), pinned
  ``librosa==0.11.0`` — 1.0.1 needs Python >=3.12 and numpy>=2.1
* voice-diarize — whisperx (diarized transcription), pinned
  ``whisperx==3.3.0`` — 3.4.2 needs numpy>=2.0.2 and pandas>=2.2.3;
  the pyannote diarization half stays gated on WHISPERX_HF_TOKEN
* image — sd15 (Stable Diffusion 1.5 weights) / ace-step (ACE-Step
  1.5 engine + weights)
* small ML — sklearn / lightgbm / xgboost / catboost
  (``llm.specialists.backend_available``)

Journal-trained learners (ladder jobs) are STATUS ONLY — they train
from journal rows, not downloads: rows held vs floor, trained or not
yet, never "installed". Codebeast and the big-merge specialists are
OUT OF SCOPE (separate programmes) and the report says so.

Every install/download is mocked here — no real pip installs, no real
weight downloads. The seams are module-level functions on
``nomorals.tools.models_provision`` (``_run``, ``_measure_box``,
``_detect_*``, the two delegates) patched per test.
"""

from __future__ import annotations

import json
import sys
import types

BIG_BOX = {"ok": True, "total_ram_gb": 16.0, "free_ram_gb": 10.0,
           "free_disk_gb": 120.0, "cpus": 8, "platform": "linux",
           "profile": "workstation", "detail": "big box"}

TINY_BOX = {"ok": True, "total_ram_gb": 0.5, "free_ram_gb": 0.4,
            "free_disk_gb": 0.5, "cpus": 1, "platform": "linux",
            "profile": "laptop", "detail": "tiny box"}

EXPECTED_BACKENDS = (
    "xtts", "rvc", "faceswap", "madmom",
    "faster-whisper", "parakeet", "whisper-cpp",
    "chatterbox", "kokoro", "piper", "f5tts",
    "librosa", "whisperx",
    "sd15", "ace-step", "rembg", "trellis", "unirig",
    "sklearn", "lightgbm", "xgboost", "catboost",
    "clamav",
)

EXPECTED_LEARNERS = (
    "character_dialogue", "character_tactics",
    "dj_sound_selection", "dj_cue_suggest",
    "npc_line_scorer", "npc_tactics",
    "pumpdesk_win", "error_triage", "morning_rank",
    "arena_narration",
)


def _ok_run(args, timeout=None, cwd=None):
    return types.SimpleNamespace(returncode=0, stdout="ok\n", stderr="")


def _fail_run(args, timeout=None, cwd=None):
    return types.SimpleNamespace(returncode=1, stdout="",
                                 stderr="boom")


def _modelsprov():
    import nomorals.tools.models_provision as mp

    return mp


def _control_models():
    from nomorals.audio.models import control_models

    return control_models


def _char_report(name, status="installed"):
    return {"ok": status in ("installed", "already-installed"),
            "status": status, "detail": f"{name} {status}",
            "steps": [f"{name}: ok"]}


# ── import is inert ────────────────────────────────────────────────────

def test_import_performs_no_work(monkeypatch):
    import subprocess

    calls = []
    monkeypatch.setattr(subprocess, "run",
                        lambda *a, **k: calls.append(a) or _ok_run(a))
    mp = _modelsprov()
    assert mp.BACKENDS == EXPECTED_BACKENDS
    assert calls == []


# ── inventory ──────────────────────────────────────────────────────────

def test_inventory_lists_every_backend(monkeypatch):
    mp = _modelsprov()
    monkeypatch.setattr(mp, "_measure_box", lambda: dict(BIG_BOX))
    got = [row["id"] for row in mp.inventory()]
    assert got == list(EXPECTED_BACKENDS)


def test_inventory_marks_installed_honestly(monkeypatch):
    mp = _modelsprov()
    monkeypatch.setattr(mp, "_measure_box", lambda: dict(BIG_BOX))
    for name in EXPECTED_BACKENDS:
        monkeypatch.setattr(mp, f"_detect_{name.replace('-', '_')}",
                            lambda: False)
    rows = {row["id"]: row for row in mp.inventory()}
    assert all(not row["installed"] for row in rows.values())
    monkeypatch.setattr(mp, "_detect_piper", lambda: True)
    rows = {row["id"]: row for row in mp.inventory()}
    assert rows["piper"]["installed"] is True
    assert rows["kokoro"]["installed"] is False


def test_rembg_detector_needs_cached_model(monkeypatch, tmp_path):
    """rembg is installed only when the package AND the cached
    profile-default model are present — the package alone still
    downloads ~800 MB on first use, so it must not read as installed."""
    mp = _modelsprov()
    monkeypatch.setattr(mp, "_module_present", lambda m: False)
    assert mp._detect_rembg() is False
    monkeypatch.setattr(mp, "_module_present", lambda m: m == "rembg")
    monkeypatch.setenv("U2NET_HOME", str(tmp_path / "u2net-home"))
    assert mp._detect_rembg() is False  # package yes, model no
    from nomorals.media_edit.segment import default_model

    model = default_model()
    model_dir = tmp_path / "u2net-home"
    model_dir.mkdir()
    (model_dir / f"{model}.onnx").write_bytes(b"fake-model")
    assert mp._detect_rembg() is True


def test_rembg_provision_entry(monkeypatch):
    """The models command knows rembg: inventory row, pip spec, and a
    warm load that downloads the model (the install)."""
    mp = _modelsprov()
    monkeypatch.setattr(mp, "_measure_box", lambda: dict(BIG_BOX))
    rows = {row["id"]: row for row in mp.inventory()}
    row = rows["rembg"]
    assert row["family"] == "image"
    assert row["installed"] is False  # no rembg on this box
    spec = mp._ENGINE_INSTALL["rembg"]
    assert spec["pip"] == "rembg" and spec["module"] == "rembg"
    assert "new_session" in spec["warm"] and "default_model" in spec["warm"]


def test_inventory_follows_profile_orders():
    mp = _modelsprov()
    stt_termux = [row["id"] for row in mp.inventory(profile="termux")
                  if row["family"] == "voice-stt"]
    assert stt_termux == ["parakeet", "whisper-cpp", "faster-whisper"]
    stt_laptop = [row["id"] for row in mp.inventory(profile="laptop")
                  if row["family"] == "voice-stt"]
    assert stt_laptop == ["faster-whisper", "parakeet", "whisper-cpp"]
    tts_termux = [row["id"] for row in mp.inventory(profile="termux")
                  if row["family"] == "voice-tts" and row["in_profile"]]
    assert tts_termux == ["chatterbox", "piper", "kokoro"]
    # f5tts is listed (the inventory is complete) but not for termux.
    f5 = [row for row in mp.inventory(profile="termux")
          if row["id"] == "f5tts"][0]
    assert f5["in_profile"] is False


# ── bare command provisions all missing ────────────────────────────────

def _mock_all_missing(monkeypatch, mp):
    monkeypatch.setattr(mp, "_measure_box", lambda: dict(BIG_BOX))
    monkeypatch.setattr(mp, "_run", _ok_run)
    for name in EXPECTED_BACKENDS:
        monkeypatch.setattr(mp, f"_detect_{name.replace('-', '_')}",
                            lambda: False)
    # TRELLIS.2's GPU gate and its clone/setup/warm-load provisioner
    # are stubbed here like the character delegate and madmom — the
    # real gate + provisioner have their own suite (test_trellis.py).
    monkeypatch.setitem(mp._GATES, "trellis",
                        lambda box: (True, "mock GPU"))
    monkeypatch.setattr(
        mp, "_provision_trellis",
        lambda box: {"ok": True, "status": "installed",
                     "detail": "trellis installed",
                     "steps": ["trellis: ok"]})
    # UniRig's GPU gate and its clone/env/pip/download provisioner
    # are stubbed the same way — the real gate + provisioner have
    # their own suite (test_unirig.py).
    monkeypatch.setitem(mp._GATES, "unirig",
                        lambda box: (True, "mock GPU"))
    monkeypatch.setattr(mp, "_gpu_gate_reason", lambda name, box: "")
    monkeypatch.setattr(
        mp, "_provision_unirig",
        lambda box: {"ok": True, "status": "installed",
                     "detail": "unirig installed",
                     "steps": ["unirig: ok"]})
    # ClamAV's package-manager install + EICAR probe are stubbed the
    # same way — the real provisioner has its own suite
    # (test_gapfix_av_provision.py).
    monkeypatch.setattr(
        mp, "_provision_clamav",
        lambda box: {"ok": True, "status": "installed",
                     "detail": "clamav installed",
                     "steps": ["clamav: ok"]})
    monkeypatch.setattr(
        mp, "_char_provision_backends",
        lambda backends=None, force=False: {
            "ok": True, "box": dict(BIG_BOX),
            "backends": {b: _char_report(b) for b in
                         (backends or ("xtts", "rvc", "faceswap"))}})
    monkeypatch.setattr(
        mp, "_madmom_provision",
        lambda dest=None: {"ok": True, "path": "/tmp/madmom",
                           "steps": ["madmom: ok"]})
    # Unified-registry extras: detector says missing, installer is a
    # mocked success (real delegates have their own suites/probes).
    monkeypatch.setattr(mp, "_detect_entry", lambda entry: (False, "missing (mocked)"))
    monkeypatch.setattr(
        mp, "_install_entry",
        lambda entry, run=None, pip_install=None, **kw: {
            "ok": True, "status": "installed",
            "detail": f"{entry.id} installed", "steps": []})
    monkeypatch.setattr(
        mp, "_delegate_install",
        lambda name, entry, context=None, box=None, repair=False: {
            "ok": True, "status": "installed",
            "detail": f"{entry.id} installed", "steps": []})
    monkeypatch.setattr(
        mp, "_provision_sd15",
        lambda box: {"ok": True, "status": "installed",
                     "detail": "sd15 installed", "steps": []})
    monkeypatch.setattr(
        mp, "_provision_ace_step",
        lambda box: {"ok": True, "status": "installed",
                     "detail": "ace-step installed", "steps": []})
    monkeypatch.setattr(
        mp, "_provision_house_entry",
        lambda context=None, box=None, repair=False: {
            "ok": True, "status": "installed",
            "detail": "house installed", "steps": []})


def test_bare_provisions_all_missing(monkeypatch):
    mp = _modelsprov()
    _mock_all_missing(monkeypatch, mp)
    result = mp.provision_models()
    got = result["backends"]
    # Bare provision covers the default working set only: the 28
    # opt-in entries install by explicit name, never by install-all.
    assert sorted(got) == sorted(set(mp.ALL_IDS) - set(mp.OPT_IN_IDS))
    # Everything installable on this box installed; hardware-gated
    # items report unavailable/skipped honestly (ok=False then, with
    # the verdict naming why) instead of fake success.
    assert all(rep["status"] in ("installed", "already-installed", "status",
                                 "unavailable", "skipped")
               for rep in got.values())
    assert result["ok"] is all(
        rep["status"] not in ("failed", "unavailable")
        for rep in got.values())
    assert "verdict:" in result["verdict"]


def test_single_backend_install_only(monkeypatch):
    mp = _modelsprov()
    _mock_all_missing(monkeypatch, mp)
    result = mp.provision_models(["piper"])
    assert sorted(result["backends"]) == ["piper"]
    assert result["backends"]["piper"]["status"] == "installed"


def test_unknown_backend_reported(monkeypatch):
    mp = _modelsprov()
    _mock_all_missing(monkeypatch, mp)
    result = mp.provision_models(["nope"])
    assert result["ok"] is False
    assert "nope" in (result.get("error") or "")


# ── honest box check ───────────────────────────────────────────────────

def test_unmet_floor_refuses_with_numbers(monkeypatch):
    mp = _modelsprov()
    monkeypatch.setattr(mp, "_measure_box", lambda: dict(TINY_BOX))
    monkeypatch.setattr(mp, "_run", _ok_run)
    for name in EXPECTED_BACKENDS:
        monkeypatch.setattr(mp, f"_detect_{name.replace('-', '_')}",
                            lambda: False)
    # TRELLIS.2's GPU gate is the hardware floor: mock only the probe
    # (no real nvidia-smi/torch subprocess), keep the gate logic real —
    # on this tiny Linux box it refuses with the measured numbers.
    # UniRig shares TRELLIS.2's probe (one GPU probe in the codebase),
    # so the same mock covers its gate too.
    monkeypatch.setattr(
        mp._trellis, "probe_gpu",
        lambda: {"has_gpu": False, "name": "", "vram_gb": 0.0,
                 "source": "", "detail": "no NVIDIA GPU detected"})
    monkeypatch.setattr(
        mp._unirig, "_trellis_probe_gpu",
        lambda: {"has_gpu": False, "name": "", "vram_gb": 0.0,
                 "source": "", "detail": "no NVIDIA GPU detected"})
    calls = []
    monkeypatch.setattr(
        mp, "_char_provision_backends",
        lambda backends=None, force=False: calls.append("char") or {"ok": True,
                                                       "box": dict(TINY_BOX),
                                                       "backends": {}})
    monkeypatch.setattr(
        mp, "_madmom_provision",
        lambda dest=None: calls.append("madmom") or {"ok": True,
                                                     "path": "", "steps": []})
    result = mp.provision_models()
    assert result["ok"] is False
    # Nothing was installed: the delegates were never called, no pip ran.
    assert calls == []
    for name, rep in result["backends"].items():
        if name == "f5tts":
            # The tiny box is a laptop profile — f5tts is not in the
            # laptop order, so the profile skip fires before the floor.
            assert rep["status"] == "skipped", name
            continue
        assert rep["status"] in ("unavailable", "skipped", "status",
                                         "already-installed"), name


def test_failed_pip_reports_failed_not_installed(monkeypatch):
    mp = _modelsprov()
    monkeypatch.setattr(mp, "_measure_box", lambda: dict(BIG_BOX))
    monkeypatch.setattr(mp, "_run", _fail_run)
    monkeypatch.setattr(mp, "_detect_kokoro", lambda: False)
    result = mp.provision_models(["kokoro"])
    rep = result["backends"]["kokoro"]
    assert rep["status"] == "failed"
    assert rep["ok"] is False


# ── learners are status only ───────────────────────────────────────────

def test_learners_report_status_never_installed(monkeypatch, tmp_path):
    mp = _modelsprov()
    monkeypatch.setenv("NM_MODELS_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("NM_FAILURE_GRADES", str(tmp_path / "grades.jsonl"))
    monkeypatch.setenv("NM_NPC_LEARN_DIR", str(tmp_path / "npc"))
    monkeypatch.setenv("NOMORALS_PUMPDESK_DIR", str(tmp_path / "pump"))
    rows = mp.learner_status()
    assert [row["job"] for row in rows] == list(EXPECTED_LEARNERS)
    for row in rows:
        assert row["status"] != "installed", row["job"]
        assert row["status"] in ("not trained yet", "trained",
                                 "unknown"), row["job"]
        assert row["floor"] in (30, 40), row["job"]
        assert row["rows"] is None or row["rows"] >= 0, row["job"]
    # Empty journals: not trained yet, 0 rows held.
    by_job = {row["job"]: row for row in rows}
    assert by_job["error_triage"]["rows"] == 0
    assert by_job["error_triage"]["status"] == "not trained yet"


def test_learner_rows_counted_from_journals(monkeypatch, tmp_path):
    mp = _modelsprov()
    grades = tmp_path / "grades.jsonl"
    grades.write_text("\n".join(
        json.dumps({"site": "x", "real": True}) for _ in range(5)) + "\n")
    monkeypatch.setenv("NM_FAILURE_GRADES", str(grades))
    monkeypatch.setenv("NM_MODELS_DIR", str(tmp_path / "models"))
    rows = {row["job"]: row for row in mp.learner_status()}
    assert rows["error_triage"]["rows"] == 5
    assert rows["error_triage"]["status"] == "not trained yet"
    assert "5/30" in rows["error_triage"]["detail"]


def test_learner_trained_model_reported(monkeypatch, tmp_path):
    mp = _modelsprov()
    models_dir = tmp_path / "models" / "error-triage"
    models_dir.mkdir(parents=True)
    (models_dir / "manifest.json").write_text(json.dumps({
        "job": "error-triage", "latest": 2, "backend": "gradboost",
        "trained_at": 1700000000.0, "n_rows": 45,
        "report": {"score": 0.81, "baseline_score": 0.5}}))
    monkeypatch.setenv("NM_MODELS_DIR", str(tmp_path / "models"))
    rows = {row["job"]: row for row in mp.learner_status()}
    rep = rows["error_triage"]
    assert rep["status"] == "trained"
    assert rep["version"] == 2
    assert rep["score"] == 0.81


# ── journal paths pinned to the learners' own paths ────────────────────

def test_journal_paths_match_learner_modules():
    mp = _modelsprov()
    from nomorals.agents.failure_models import DEFAULT_GRADES_PATH
    from nomorals.agents.pumpdesk.store import pumpdesk_dir
    from nomorals.games.narration_learn import _default_narration_dir
    from nomorals.games.npc_learn import _default_npc_dir

    assert str(mp._failure_grades_path()) == DEFAULT_GRADES_PATH
    assert str(mp._pumpdesk_dir()) == pumpdesk_dir()
    assert str(mp._npc_learn_dir()) == str(_default_npc_dir())
    assert str(mp._narration_learn_dir()) == str(_default_narration_dir())


# ── control surface ────────────────────────────────────────────────────

def test_control_status_reports_installed_vs_missing(monkeypatch):
    mp = _modelsprov()
    _mock_all_missing(monkeypatch, mp)
    monkeypatch.setattr(mp, "_detect_piper", lambda: True)
    monkeypatch.setattr(mp, "_detect_kokoro", lambda: True)
    text = _control_models()("status")
    assert "installed" in text
    assert "missing" in text
    assert "piper" in text and "kokoro" in text


def test_control_bare_means_all(monkeypatch):
    mp = _modelsprov()
    _mock_all_missing(monkeypatch, mp)
    text = _control_models()("")
    assert "models" in text.lower()
    for name in ("xtts", "madmom", "faster-whisper", "sd15", "sklearn"):
        assert name in text, name


def test_control_names_out_of_scope(monkeypatch):
    # Codebeast / big-merge specialists are IN scope now (unified
    # registry) — the report names them as provisionable.
    mp = _modelsprov()
    _mock_all_missing(monkeypatch, mp)
    text = _control_models()("")
    assert "codebeast" in text.lower()


def test_control_unknown_arg_is_usage_not_crash(monkeypatch):
    mp = _modelsprov()
    _mock_all_missing(monkeypatch, mp)
    text = _control_models()("nope")
    assert "nope" in text
    assert "/models" in text


def test_control_learners_lists_jobs(monkeypatch, tmp_path):
    monkeypatch.setenv("NM_MODELS_DIR", str(tmp_path / "models"))
    text = _control_models()("learners")
    for job in EXPECTED_LEARNERS:
        assert job in text, job


# ── librosa + whisperx wiring ────────────────────────────────────────

def test_new_backends_registered():
    mp = _modelsprov()
    assert "librosa" in mp.BACKENDS and "whisperx" in mp.BACKENDS
    # Audio families sit between the voice rows and image.
    fams = []
    for name in mp.BACKENDS:
        fam = mp._BACKEND_INFO[name]["family"]
        if fam not in fams:
            fams.append(fam)
    assert fams.index("audio") > fams.index("voice-tts")
    assert fams.index("voice-diarize") > fams.index("audio")
    assert fams.index("image") > fams.index("voice-diarize")
    for name in ("librosa", "whisperx"):
        info = mp._BACKEND_INFO[name]
        assert info["label"] and info["size_mb"] > 0
        assert info["disk_gb"] >= 1.0 and info["ram_gb"] >= 1.0
        spec = mp._ENGINE_INSTALL[name]
        assert spec["pip"] and spec["module"] and spec["warm"]
        assert mp._detector(name) is getattr(mp, f"_detect_{name}")
    assert mp._BACKEND_INFO["librosa"]["family"] == "audio"
    assert mp._BACKEND_INFO["whisperx"]["family"] == "voice-diarize"


def test_new_backends_pinned_to_owner_stack_versions():
    """The pins are the compatibility decision, not decoration.

    librosa 1.0.1 needs Python >=3.12 and numpy>=2.1; whisperx 3.4.2
    needs numpy>=2.0.2 and pandas>=2.2.3 (both measured from PyPI
    metadata 2026-11-14) — neither installs on the owner's stack, so
    the pins must stay at the newest versions that do.
    """
    mp = _modelsprov()
    assert mp._ENGINE_INSTALL["librosa"]["pip"] == "librosa==0.11.0"
    assert mp._ENGINE_INSTALL["whisperx"]["pip"] == "whisperx==3.3.0"


def test_new_backends_provision_via_engine_path(monkeypatch):
    mp = _modelsprov()
    monkeypatch.setattr(mp, "_measure_box", lambda: dict(BIG_BOX))
    calls = []
    monkeypatch.setattr(mp, "_run",
                        lambda a, timeout=None, cwd=None: calls.append(a)
                        or _ok_run(a))
    monkeypatch.setattr(mp, "_detect_librosa", lambda: False)
    monkeypatch.setattr(mp, "_detect_whisperx", lambda: False)
    result = mp.provision_models(["librosa", "whisperx"])
    assert result["ok"] is True
    for name in ("librosa", "whisperx"):
        assert result["backends"][name]["status"] == "installed", name
    pip_calls = [a for a in calls if a[:3] == [sys.executable, "-m", "pip"]]
    assert any("librosa==0.11.0" in a for a in pip_calls)
    assert any("whisperx==3.3.0" in a for a in pip_calls)


def test_whisperx_provision_notes_token(monkeypatch):
    mp = _modelsprov()
    monkeypatch.setattr(mp, "_measure_box", lambda: dict(BIG_BOX))
    monkeypatch.setattr(mp, "_run", _ok_run)
    monkeypatch.setattr(mp, "_detect_whisperx", lambda: False)
    result = mp.provision_models(["whisperx"])
    rep = result["backends"]["whisperx"]
    assert rep["status"] == "installed"
    assert any("WHISPERX_HF_TOKEN" in s for s in rep["steps"])
    assert any("pyannote" in s for s in rep["steps"])


def test_whisperx_inventory_detail_names_token(monkeypatch):
    mp = _modelsprov()
    monkeypatch.setattr(mp, "_measure_box", lambda: dict(BIG_BOX))
    monkeypatch.setattr(mp, "_detect_whisperx", lambda: True)
    row = [r for r in mp.inventory() if r["id"] == "whisperx"][0]
    assert row["installed"] is True
    assert "WHISPERX_HF_TOKEN" in row["detail"]
    assert "pyannote" in row["detail"]


def test_replaced_detector_is_consulted_not_stale_cache():
    """_cached_detect keys by the detector itself, never id().

    A detector patched in, cached, then replaced by a new
    function object must be consulted again: id() is unique only
    among live objects, and a freed lambda's id is reused by the
    next lambda of the same size. The full file used to fail
    test_whisperx_inventory_detail_names_token deterministically:
    an earlier test's ``lambda: False`` died, the inventory
    test's ``lambda: True`` reused its id, and the stale cached
    False answered without the new detector ever running.
    Direct assignment (not monkeypatch — its undo stack keeps
    the old lambdas alive and hides the reuse) with no
    allocation between the free and the next patch reproduces
    the reuse every time on the old key.
    """
    mp = _modelsprov()
    original = mp._detect_whisperx
    try:
        for i in range(5):
            mp._invalidate_detect_cache("whisperx")
            mp._detect_whisperx = lambda: False  # noqa: E731
            assert mp._cached_detect("whisperx") is False
            # Free the False lambda, then patch True with no
            # allocation in between: the new lambda reuses the
            # dead one's id, so an id-keyed cache serves the
            # stale False without ever calling it.
            mp._detect_whisperx = original
            mp._detect_whisperx = lambda: True  # noqa: E731
            assert mp._cached_detect("whisperx") is True, i
    finally:
        mp._detect_whisperx = original
        mp._invalidate_detect_cache("whisperx")


def test_librosa_warm_failure_reports_failed(monkeypatch):
    mp = _modelsprov()
    monkeypatch.setattr(mp, "_measure_box", lambda: dict(BIG_BOX))

    def _run(args, timeout=None, cwd=None):
        # pip install + import verify pass; only the warm load fails.
        if args[:2] == [sys.executable, "-c"] and "beat_track" in " ".join(args):
            return _fail_run(args)
        return _ok_run(args)

    monkeypatch.setattr(mp, "_run", _run)
    monkeypatch.setattr(mp, "_detect_librosa", lambda: False)
    result = mp.provision_models(["librosa"])
    rep = result["backends"]["librosa"]
    assert rep["status"] == "failed"
    assert rep["ok"] is False


def test_control_single_new_backend(monkeypatch):
    mp = _modelsprov()
    _mock_all_missing(monkeypatch, mp)
    text = _control_models()("librosa")
    assert "librosa" in text
    assert "installed" in text
    text = _control_models()("whisperx")
    assert "whisperx" in text
    assert "WHISPERX_HF_TOKEN" in text


# ── registry wiring ────────────────────────────────────────────────────

def test_registry_wiring():
    from nomorals.social.chat.control import (
        COMMAND_DETAILS,
        CONTROL_COMMANDS,
        LIST_GROUPS,
        LIST_ONELINERS,
        help_text,
        list_catalog,
    )

    assert CONTROL_COMMANDS["models"] == (0, None)
    page = COMMAND_DETAILS["models"]
    assert page["what"] and page["usage"] and page["example"]
    assert LIST_ONELINERS["models"]
    slots = [g for g, kinds in LIST_GROUPS if "models" in kinds]
    assert len(slots) == 1
    assert "/models" in help_text()
    assert "/models" in list_catalog()


def test_dispatch_branch_and_tour_denylist():
    from pathlib import Path

    repo = Path(__file__).resolve().parent.parent
    runtime = (repo / "nomorals" / "agents" / "partner"
               / "runtime.py").read_text()
    assert 'kind == "models"' in runtime
    meta = (repo / "nomorals" / "agents" / "partner"
            / "runtime_meta.py").read_text()
    assert '"models"' in meta
