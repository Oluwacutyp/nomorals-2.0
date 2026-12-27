"""One command that installs every missing model.

The owner asked (2026-11-14): "I meant a command that generally
install every missing model." The per-area commands already exist
(``/character provision`` for the three character backends,
``/dj desk provision`` for madmom) — this module is the ONE command
that covers all of Devon's models: ``/models``.

Inventory (from the code, not a wishlist):

* characters — xtts / rvc / faceswap, DELEGATED to
  ``characters.provision.provision_backends`` (never duplicated)
* DJ — madmom, DELEGATED to ``media.dj_desk.provision_madmom``
* voice STT — faster-whisper / parakeet / whisper-cpp, profile order
  from ``audio.pipeline._STT_ORDER``
* voice TTS — chatterbox / kokoro / piper / f5tts, profile order from
  ``audio.pipeline._TTS_ORDER`` (xtts is the character backend)
* audio — librosa (beat detection / tempo / chroma for the
  content-edit engine, the DJ desk and the motion visualizer).
  Pinned ``librosa==0.11.0``: librosa 1.0.1 needs Python >=3.12 and
  numpy>=2.1 (measured from its PyPI metadata 2026-11-14) — it
  cannot install on EC2's Python <=3.11 and would force a numpy
  upgrade on this box. 0.11.0 is the newest librosa that runs on the
  owner's stack (Python >=3.8, numpy>=1.22.3).
* voice-diarize — whisperx (diarized transcription: word-timed STT +
  speaker diarization via ``integrations.stt.transcribe_diarized``).
  Pinned ``whisperx==3.3.0``: whisperx 3.4.2 needs numpy>=2.0.2 and
  pandas>=2.2.3 (measured from its PyPI metadata 2026-11-14) — it
  cannot install on the owner's stack. 3.3.0 is the newest whisperx
  that runs on it (Python >=3.9,<3.13, no numpy pin). The warm load
  installs the transcription model (``base``, the rung's default);
  the pyannote diarization model stays gated on WHISPERX_HF_TOKEN
  with the speaker-diarization-3.1 EULA accepted — the status and
  the provision report say so, they never pretend diarization works
  without the token.
* image — sd15 (Stable Diffusion 1.5 weights) / ace-step (ACE-Step
  1.5 engine + weights)
* image-3d — trellis (TRELLIS.2 image-to-3D, 4B, textured GLB + PBR),
  unirig (UniRig auto-rigging, skeleton + skinning, FBX out),
  GPU-gated: Linux + NVIDIA GPU (24 GB+ VRAM trellis, 8 GB+ VRAM
  unirig), honestly refuses on EC2/phone — see
  ``media.trellis.gpu_gate`` / ``media.unirig.gpu_gate``
* small ML — sklearn / lightgbm / xgboost / catboost, via
  ``llm.specialists.backend_available``
* security — clamav (ClamAV antivirus engine: the ``clamscan``
  binary + virus database, installed via the platform package
  manager and verified by a real ``clamscan --version`` + an EICAR
  probe through the antivirus organ itself)

Journal-trained learners (the ladder's data-owned jobs) are STATUS
ONLY — they train from journal rows, not downloads. ``learner_status``
reports rows held vs the job's floor and trained-or-not-yet, never
"installed".

Codebeast and the big-merge specialists are OUT OF SCOPE (separate
programmes) — the report says so, it does not fold them in.

Same shape as the character provision: explicit only (importing this
module installs nothing), per-backend report dicts, never raises, an
honest box check with floors naming measured numbers. No real
downloads happen in tests — the seams are the module-level ``_run``,
``_measure_box``, ``_detect_*`` functions and the two delegates.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from ..audio.pipeline import _STT_ORDER, _TTS_ORDER, detect_profile
from ..characters import provision as _char_provision
from ..characters.store import default_character_dir
from ..core.gpu import detect_gpu
from ..llm.specialists import backend_available, default_models_dir
from ..media import dj_desk as _dj_desk
from ..media import trellis as _trellis
from ..media import unirig as _unirig
from ..media.ace_step import CHECKPOINT_ENV
from ..media.dj_engine import read_feedback_log
from ..media.imggen import registry as _imggen_registry

# NOTE: nomorals.voice.fetch is imported lazily inside _piper_voice_path:
# importing the nomorals.voice package runs its __init__, which probes
# the CPU (platform.processor() shells out to `uname -p`). The
# orchestrator's import must stay inert.

_log = logging.getLogger(__name__)

#: The two delegates — module attributes so tests can replace them.
_char_provision_backends = _char_provision.provision_backends
_madmom_provision = _dj_desk.provision_madmom
_measure_box = _char_provision._measure_box

#: Installable backends, in install order.
BACKENDS: tuple[str, ...] = (
    "xtts", "rvc", "faceswap", "madmom",
    "faster-whisper", "parakeet", "whisper-cpp",
    "chatterbox", "kokoro", "piper", "f5tts",
    "librosa", "whisperx",
    "sd15", "ace-step", "rembg", "trellis", "unirig",
    "sklearn", "lightgbm", "xgboost", "catboost",
    "clamav",
)

#: Per-backend hardware gates: name -> callable(box) -> (ok, reason).
#: A failing gate reports "unavailable" before the disk/RAM floor
#: check — the gate names the measured numbers, so a refusal on a
#: weak host says exactly what is missing. Only backends whose real
#: floor is hardware (not disk/RAM) carry a gate.
_GATES: dict[str, Any] = {
    "trellis": _trellis.gpu_gate,
    "unirig": _unirig.gpu_gate,
}

#: Order-name (as the pipeline spells it) -> backend id.
_ORDER_TO_BACKEND = {
    "parakeet-onnx": "parakeet",
    "whisper-cpp": "whisper-cpp",
    "faster-whisper": "faster-whisper",
    "chatterbox": "chatterbox",
    "kokoro": "kokoro",
    "piper": "piper",
    "xtts": "xtts",
    "f5tts": "f5tts",
}

#: family, label, download MB, disk floor GB, RAM floor GB.
_BACKEND_INFO: dict[str, dict[str, Any]] = {
    "xtts": {"family": "characters",
             "label": "XTTS v2 voice cloning (Coqui)",
             "size_mb": 1800, "disk_gb": 3.0, "ram_gb": 4.0},
    "rvc": {"family": "characters",
            "label": "RVC voice swap engine",
            "size_mb": 50, "disk_gb": 1.0, "ram_gb": 2.0},
    "faceswap": {"family": "characters",
                 "label": "face swap (InsightFace inswapper + GFPGAN)",
                 "size_mb": 880, "disk_gb": 3.0, "ram_gb": 2.0},
    "madmom": {"family": "dj",
               "label": "madmom beat tracker (DJ desk)",
               "size_mb": 60, "disk_gb": 1.0, "ram_gb": 2.0},
    "faster-whisper": {"family": "voice-stt",
                       "label": "faster-whisper STT (large-v3-turbo)",
                       "size_mb": 850, "disk_gb": 2.0, "ram_gb": 2.0},
    "parakeet": {"family": "voice-stt",
                 "label": "Parakeet TDT 0.6B v3 STT (onnx-asr)",
                 "size_mb": 640, "disk_gb": 2.0, "ram_gb": 2.0},
    "whisper-cpp": {"family": "voice-stt",
                    "label": "whisper.cpp STT (base GGUF)",
                    "size_mb": 150, "disk_gb": 1.0, "ram_gb": 2.0},
    "chatterbox": {"family": "voice-tts",
                   "label": "Chatterbox TTS",
                   "size_mb": 2000, "disk_gb": 2.0, "ram_gb": 2.0},
    "kokoro": {"family": "voice-tts",
               "label": "Kokoro TTS",
               "size_mb": 300, "disk_gb": 1.0, "ram_gb": 2.0},
    "piper": {"family": "voice-tts",
              "label": "Piper TTS + en_US-lessac-medium voice",
              "size_mb": 100, "disk_gb": 1.0, "ram_gb": 1.0},
    "f5tts": {"family": "voice-tts",
              "label": "F5-TTS voice cloning",
              "size_mb": 1000, "disk_gb": 2.0, "ram_gb": 2.0},
    "librosa": {"family": "audio",
                "label": "librosa audio analysis (beat detection, "
                         "tempo, chroma)",
                # Measured 2026-11-14 (pip download set): the wheel is
                # 0.25 MB; the fresh download is ~123 MB — the bulk is
                # llvmlite 57 MB + scipy 34 MB + numpy 16 MB +
                # scikit-learn 9 MB. Boxes that already carry
                # numpy/scipy/scikit-learn download only the rest.
                "size_mb": 125, "disk_gb": 1.0, "ram_gb": 2.0},
    "whisperx": {"family": "voice-diarize",
                 "label": "WhisperX diarized transcription "
                          "(word-timed STT + speaker diarization)",
                 # Measured 2026-11-14: wheel 15.71 MB (PyPI) + the
                 # base model 138.5 MB (Systran/faster-whisper-base
                 # model.bin, HF API). Torch rides along with the pip
                 # install as shared infra — the disk floor (2 GB)
                 # covers it, the size is the backend's own download.
                 "size_mb": 160, "disk_gb": 2.0, "ram_gb": 2.0},
    "sd15": {"family": "image",
             "label": "Stable Diffusion 1.5 weights",
             "size_mb": 4300, "disk_gb": 6.0, "ram_gb": 2.0},
    "ace-step": {"family": "image",
                 "label": "ACE-Step 1.5 music engine + weights",
                 "size_mb": 15000, "disk_gb": 16.0, "ram_gb": 4.0},
    "trellis": {"family": "image-3d",
                "label": "TRELLIS.2 image-to-3D (4B, textured GLB + PBR)",
                "size_mb": 12000, "disk_gb": 20.0, "ram_gb": 4.0},
    "unirig": {"family": "image-3d",
               "label": "UniRig auto-rigging (skeleton + skinning, "
                        "FBX out)",
               # Checkpoints alone are ~5.8 GB (measured from the HF
               # API); the torch/spconv/flash_attn conda env adds
               # several GB more.
               "size_mb": 10000, "disk_gb": 14.0, "ram_gb": 4.0},
    "rembg": {"family": "image",
              "label": "rembg background removal (profile-default model)",
              # Measured 2026-12-14: pip install pulls onnxruntime
              # (~80 MB with deps); the model is profile-dependent —
              # u2netp 4.7 MB on termux, birefnet-general ~800 MB
              # elsewhere — and downloads on first session, so the
              # warm load is the install.  Without this backend,
              # /imgedit bg-remove and POST /v1/devon/removebg
              # honestly 503.
              "size_mb": 800, "disk_gb": 2.0, "ram_gb": 1.0},
    "sklearn": {"family": "small-ml",
                "label": "scikit-learn (small-ML default)",
                "size_mb": 30, "disk_gb": 1.0, "ram_gb": 1.0},
    "lightgbm": {"family": "small-ml",
                 "label": "LightGBM (small-ML gradient boosting)",
                 "size_mb": 10, "disk_gb": 1.0, "ram_gb": 1.0},
    "xgboost": {"family": "small-ml",
               "label": "XGBoost (small-ML gradient boosting)",
               "size_mb": 100, "disk_gb": 1.0, "ram_gb": 1.0},
    "catboost": {"family": "small-ml",
                 "label": "CatBoost (small-ML gradient boosting)",
                 "size_mb": 100, "disk_gb": 1.0, "ram_gb": 1.0},
    "clamav": {"family": "security",
               "label": "ClamAV antivirus engine (clamscan)",
               # Allowance for the package + virus database (Debian:
               # the package plus a fresh database fit comfortably
               # inside 200 MB).
               "size_mb": 200, "disk_gb": 1.0, "ram_gb": 1.0},
}

#: pip package + import module + warm-load snippet per engine backend.
#: The warm load is the install: it downloads the weights the backend
#: needs, so a provisioned backend works on first use.
_ENGINE_INSTALL: dict[str, dict[str, str]] = {
    "faster-whisper": {
        "pip": "faster-whisper>=1.1,<2", "module": "faster_whisper", "extra_pip": "av>=11,<14",
        "warm": ("from faster_whisper import WhisperModel; "
                 "WhisperModel('large-v3-turbo', device='cpu', "
                 "compute_type='int8')")},
    "parakeet": {
        "pip": "onnx-asr[cpu,hub]", "module": "onnx_asr",
        "warm": ("import onnx_asr; "
                 "onnx_asr.load_model('nemo-parakeet-tdt-0.6b-v3')")},
    "whisper-cpp": {
        "pip": "pywhispercpp", "module": "pywhispercpp",
        "warm": ("from pywhispercpp.model import Model; Model('base')")},
    "chatterbox": {
        "pip": "chatterbox-tts", "module": "chatterbox",
        "warm": ("from chatterbox.tts_turbo import ChatterboxTurboTTS; "
                 "ChatterboxTurboTTS.from_pretrained(device='cpu')")},
    "kokoro": {
        "pip": "kokoro", "module": "kokoro",
        "warm": ("from kokoro import KPipeline; "
                 "KPipeline(lang_code='a')")},
    "f5tts": {
        "pip": "f5-tts", "module": "f5_tts",
        "warm": ("from f5_tts.api import F5TTS; "
                 "F5TTS(model='F5TTS_v1_Base')")},
    "librosa": {
        # Pinned: 1.0.1 needs Python >=3.12 and numpy>=2.1 — it cannot
        # install on EC2 and would force a numpy upgrade here.
        # 0.11.0 is the newest librosa on the owner's stack. No
        # weights to download: the warm load proves the installed
        # librosa actually runs the rung's calls (beat_track +
        # frames_to_time on a synthetic tone), not just that it
        # imports.
        "pip": "librosa==0.11.0", "module": "librosa",
        "warm": ("import librosa, numpy as np; "
                 "assert callable(getattr(librosa.beat, 'beat_track', "
                 "None)); "
                 "assert callable(getattr(librosa, 'frames_to_time', "
                 "None)); "
                 "sr = 22050; "
                 "t = np.linspace(0, 2, 2 * sr, endpoint=False); "
                 "y = (0.5 * np.sin(2 * np.pi * 440.0 * t)"
                 ").astype(np.float64); "
                 "tempo, frames = librosa.beat.beat_track(y=y, sr=sr); "
                 "librosa.frames_to_time(frames, sr=sr)")},
    "whisperx": {
        # Pinned: 3.4.2 needs numpy>=2.0.2 and pandas>=2.2.3 — it
        # cannot install on the owner's stack. 3.3.0 is the newest
        # whisperx on it. The warm load is the rung's own call
        # (integrations/stt.transcribe_diarized, model "base" is its
        # default) — it downloads the base model (~139 MB). The
        # pyannote diarization half stays token-gated; see the note
        # appended in provision_models.
        "pip": "whisperx==3.3.0", "module": "whisperx",
        "warm": ("import whisperx; "
                 "whisperx.load_model('base', device='cpu', "
                 "compute_type='int8')")},
    "sklearn": {"pip": "scikit-learn", "module": "sklearn", "warm": ""},
    "lightgbm": {"pip": "lightgbm", "module": "lightgbm", "warm": ""},
    "xgboost": {"pip": "xgboost", "module": "xgboost", "warm": ""},
    "catboost": {"pip": "catboost", "module": "catboost", "warm": ""},
    "rembg": {
        "pip": "rembg", "module": "rembg",
        # The warm load IS the install: creating a session downloads
        # the profile-default model (u2netp on termux, ~4.7 MB;
        # birefnet-general elsewhere, ~800 MB) into the rembg model
        # cache.  Warming a fixed model would leave the default call
        # downloading on first use — the exact failure this backend
        # exists to remove.
        "warm": ("from nomorals.media_edit.segment import default_model; "
                 "from rembg import new_session; "
                 "new_session(default_model())")},
}

#: SD1.5 weights on Hugging Face (public, ungated).
_SD15_REPO = "runwayml/stable-diffusion-v1-5"
_SD15_FILE = "v1-5-pruned-emaonly.safetensors"

#: Default Piper voice (the backend's own default).
_PIPER_DEFAULT_VOICE = "en_US-lessac-medium"

#: ACE-Step repo clone target — the layout ace_step.py itself expects
#: (``~/ACE-Step-1.5/checkpoints`` is its repo-default weights dir).
def _ace_repo_dir() -> Path:
    from ..core.paths import nm_path
    env = (os.environ.get("NM_ACE_STEP_DIR") or "").strip()
    return Path(env).expanduser() if env else nm_path("ACE-Step-1.5")


_ACE_REPO_DIR = _ace_repo_dir()  # legacy handle; prefer _ace_repo_dir()

#: Learner jobs: the ladder's data-owned jobs. ``store`` is the
#: ModelStore job name (None = no versioned model: online or
#: synthetic), ``prefix`` matches per-instance jobs in the store,
#: ``floor`` is the job's declared min_examples.
LEARNER_JOBS: tuple[dict[str, Any], ...] = (
    {"job": "character_dialogue", "store": None, "prefix": "character-line:",
     "floor": 30},
    {"job": "character_tactics", "store": None, "prefix": "tactics:",
     "floor": 40},
    {"job": "dj_sound_selection", "store": None, "prefix": None,
     "floor": 30},
    {"job": "dj_cue_suggest", "store": "dj_cue_suggest", "prefix": None,
     "floor": 30},
    {"job": "npc_line_scorer", "store": None, "prefix": "npc-line:",
     "floor": 30},
    {"job": "npc_tactics", "store": None, "prefix": "tactics:",
     "floor": 40},
    {"job": "pumpdesk_win", "store": "pumpdesk-win", "prefix": None,
     "floor": 30},
    {"job": "error_triage", "store": "error-triage", "prefix": None,
     "floor": 30},
    {"job": "morning_rank", "store": "morning-rank", "prefix": None,
     "floor": 30},
    {"job": "arena_narration", "store": "narration-line", "prefix": None,
     "floor": 30},
)

OUT_OF_SCOPE_NOTE = (
    "Unified registry: legacy backends + brain GGUFs (incl. codebeast) "
    "+ embeddings, ffmpeg/tesseract/espeak, TTS/STT extras, lipsync, "
    "house, fonts, kaggle. Big-merge specialists install through their "
    "own programmes.")


# ── seams ────────────────────────────────────────────────────────────

def _run(args: list[str], timeout: int | None = None,
         cwd: str | Path | None = None) -> Any:
    """Subprocess seam. ``cwd`` is real: trellis/unirig/ace call sites
    pass it (the missing parameter made those rungs TypeError always)."""
    return subprocess.run(args, capture_output=True, text=True,
                          timeout=timeout,
                          cwd=str(cwd) if cwd is not None else None)


def _pin_override(package: str) -> str:
    """NM_PROVISION_PINS=name=spec,… / provisioning.pins override.

    Env wins, then settings (``provisioning.pins``), per ``_config``.
    """
    raw = _config()["pins"] or ""
    for part in raw.split(","):
        if "=" in part:
            name, spec = part.split("=", 1)
            base = package.split("[")[0].split(">")[0].split("<")[0].split("=")[0].strip().lower()
            if name.strip().lower() == base and spec.strip():
                return spec.strip()
    return package


def _pip(package: str, steps: list[str], repair: bool = False) -> bool:
    """pip install one package (pin-overridable). True on rc 0.

    ``repair=True`` adds ``--force-reinstall`` so a corrupt or
    half-installed package is actually re-laid, not just re-checked.
    """
    package = _pin_override(package)
    argv = [sys.executable, "-m", "pip", "install", "-q"]
    if repair:
        argv.append("--force-reinstall")
    argv.append(package)
    proc = _run(argv, timeout=1200)
    steps.append(f"pip install {package}: rc={proc.returncode}")
    if proc.returncode != 0:
        steps.append(f"pip stderr: {(proc.stderr or '')[-300:]}")
    return proc.returncode == 0


def _verify_import(module: str, steps: list[str]) -> bool:
    """Import check in a clean interpreter. True on rc 0."""
    proc = _run([sys.executable, "-c", f"import {module}"],
                timeout=300)
    steps.append(f"import {module}: rc={proc.returncode}")
    return proc.returncode == 0


def _gpu_note() -> str:
    """Suffix for a provision report when local generation needs a GPU
    this box does not have — "" when a local GPU is present.

    Delegates to the shared detector (:mod:`nomorals.core.gpu`):
    ACE-Step generation runs locally, so only the local path counts.
    """
    try:
        if detect_gpu().path == "local":
            return ""
    except Exception:  # noqa: BLE001 — a failed probe is "no GPU"
        pass
    return " — generation needs an NVIDIA GPU, none detected here"


def _report(ok: bool, status: str, detail: str,
            steps: list[str] | None = None) -> dict[str, Any]:
    return {"ok": ok, "status": status, "detail": detail,
            "steps": list(steps or [])}


# ── detection ────────────────────────────────────────────────────────

# ── fast, weights-aware detection ────────────────────────────────────
# Import-only detectors lied: weights deleted/corrupt still read
# "installed" and were skipped forever. Detectors now check the
# module spec (no subprocess) AND the weights on disk, cached briefly
# so status is fast. Env-variant models (FASTER_WHISPER_MODEL etc.)
# are the ones provisioned and detected.

#: Detect caches: _cached_detect keeps (detector, measured_at,
#: result) per name in _DETECT_FN_CACHE — the detector
#: function object itself, compared with `is`, never id()
#: (a freed lambda's id is reused by the next one; the
#: strong ref also stops CPython reusing a dead lambda's
#: id). _detect_any keeps (cached_at, installed) per plain
#: name in _DETECT_CACHE.
_DETECT_CACHE: dict = {}
_DETECT_TTL_S = 30.0


def _module_present(module: str) -> bool:
    import importlib.util
    try:
        return importlib.util.find_spec(module) is not None
    except Exception:  # noqa: BLE001
        return False


def _hf_hub_dir() -> Path:
    """Mirror huggingface_hub's own hub-cache resolution (detection only).

    huggingface_hub 2.7.0 ``constants.py:160-190`` (installed source):
    ``HF_HUB_CACHE`` is the cache dir itself, used verbatim, falling
    back to the legacy ``HUGGINGFACE_HUB_CACHE`` (also verbatim);
    otherwise the default cache is ``$HF_HOME/hub``, where ``HF_HOME``
    is the env var, else ``$XDG_CACHE_HOME/huggingface``, else
    ``~/.cache/huggingface``. The only caller is ``_hub_weights()`` —
    detection only; downloads land wherever the libraries put them.
    (An empty env value counts as unset here, as everywhere in this
    file; the library would join an empty ``XDG_CACHE_HOME`` into a
    relative path, which is not a contract worth mirroring.)
    """
    for var in ("HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE"):
        value = (os.environ.get(var) or "").strip()
        if value:
            return Path(os.path.expandvars(os.path.expanduser(value)))
    hf_home = (os.environ.get("HF_HOME") or "").strip()
    if hf_home:
        home = Path(os.path.expandvars(os.path.expanduser(hf_home)))
    else:
        xdg = (os.environ.get("XDG_CACHE_HOME") or "").strip()
        base = Path(xdg).expanduser() if xdg else Path.home() / ".cache"
        home = base / "huggingface"
    return home / "hub"


def _hub_weights(repo: str, min_bytes: int = 1_000_000) -> bool:
    base = _hf_hub_dir() / ("models--" + repo.replace("/", "--"))
    try:
        return base.is_dir() and any(
            f.is_file() and f.stat().st_size >= min_bytes
            for f in base.rglob("*"))
    except OSError:
        return False


def _env_variant_warm(name: str, warm: str) -> str:
    """Provision the env-configured model variant, not just the default."""
    variants = {
        "faster-whisper": ("FASTER_WHISPER_MODEL", "large-v3-turbo"),
        "parakeet": ("PARAKEET_MODEL", "nemo-parakeet-tdt-0.6b-v3"),
        "whisper-cpp": ("WHISPERCPP_MODEL", "base"),
        "f5tts": ("F5TTS_MODEL", "F5TTS_v1_Base"),
        "whisperx": ("WHISPERX_MODEL", "base"),
    }
    if name in variants:
        env, default = variants[name]
        model = (os.environ.get(env) or "").strip()
        if model and model != default:
            return warm.replace(default, model)
    return warm


def _detect_engine(name: str, module: str, repos: tuple = (),
                   min_bytes: int = 1_000_000) -> bool:
    if not _module_present(module):
        return False
    if not repos:
        return True
    return any(_hub_weights(r, min_bytes) for r in repos)



def _detect_xtts() -> bool:
    try:
        return bool(_char_provision.backend_status()["xtts"]["installed"])
    except Exception:  # noqa: BLE001 - detection is best-effort
        return False


def _detect_rvc() -> bool:
    try:
        return bool(_char_provision.backend_status()["rvc"]["installed"])
    except Exception:  # noqa: BLE001 - detection is best-effort
        return False


def _detect_faceswap() -> bool:
    try:
        return bool(
            _char_provision.backend_status()["faceswap"]["installed"])
    except Exception:  # noqa: BLE001 - detection is best-effort
        return False


def _detect_madmom() -> bool:
    try:
        return bool(_dj_desk.madmom_available()[0])
    except Exception:  # noqa: BLE001 - detection is best-effort
        return False


def _detect_faster_whisper() -> bool:
    return _detect_engine("faster-whisper", "faster_whisper",
        ("Systran/faster-whisper-large-v3-turbo", "Systran/faster-whisper-base")) or (_module_present("faster_whisper") and bool((os.environ.get("FASTER_WHISPER_MODEL") or "").strip()) and _hub_weights("Systran/faster-whisper-" + os.environ["FASTER_WHISPER_MODEL"].strip()))


def _detect_rembg() -> bool:
    """rembg counts as installed only when the profile-default model
    is cached.

    The pip package alone is not enough: the first
    ``remove_background`` call downloads the model (~800 MB for the
    laptop/workstation default, birefnet-general), so a box with the
    package but no cached model still fails offline.  rembg 2.x
    caches models at ``<home>/models/<model>/<model>.onnx`` under
    ``~/.rembg`` (``$REMBG_HOME`` overrides it); the pre-2.x flat
    layout ``~/.u2net/<model>.onnx`` (``$U2NET_HOME``) is still read
    by rembg, so it counts too.  The same location the warm load in
    ``_ENGINE_INSTALL["rembg"]`` populates, so provisioning and
    detection agree.
    """
    if not _module_present("rembg"):
        return False
    try:
        from ..media_edit.segment import default_model

        model = str(default_model() or "u2net")
    except Exception:  # noqa: BLE001 - detection is best-effort
        model = "u2net"
    homes: list[Path] = []
    for env_name in ("REMBG_HOME", "U2NET_HOME"):
        raw = (os.environ.get(env_name) or "").strip()
        if raw:
            homes.append(Path(raw).expanduser())
    homes.append(Path.home() / ".rembg")
    homes.append(Path.home() / ".u2net")
    fname = f"{model}.onnx"
    for home in homes:
        if (home / "models" / model / fname).is_file():
            return True
        if (home / fname).is_file():
            return True
    return False


def _detect_parakeet() -> bool:
    return _detect_engine("parakeet", "onnx_asr", ("istupakov/parakeet-tdt-0.6b-v3-onnx",))


def _pywhispercpp_models_dirs() -> tuple[Path, ...]:
    """Candidate pywhispercpp model dirs, newest first (detection only).

    pywhispercpp 1.5.1: ``MODELS_DIR = Path(user_data_dir('pywhispercpp'))
    / 'models'`` — ``$XDG_DATA_HOME/pywhispercpp/models`` when
    ``XDG_DATA_HOME`` is set (platformdirs honours only an absolute
    value), else ``~/.local/share/pywhispercpp/models``. Import the
    library's own ``MODELS_DIR`` when the library is importable;
    older releases used ``~/.cache/pywhispercpp/models``, kept here
    as a fallback only.
    """
    dirs: list[Path] = []
    try:
        from pywhispercpp.constants import MODELS_DIR
        dirs.append(Path(MODELS_DIR))
    except Exception:  # noqa: BLE001 - library absent or unimportable
        pass
    xdg = (os.environ.get("XDG_DATA_HOME") or "").strip()
    if xdg and Path(xdg).is_absolute():
        dirs.append(Path(xdg) / "pywhispercpp" / "models")
    else:
        dirs.append(Path.home() / ".local" / "share" / "pywhispercpp" / "models")
    dirs.append(Path.home() / ".cache" / "pywhispercpp" / "models")
    seen: set[Path] = set()
    unique: list[Path] = []
    for d in dirs:
        if d not in seen:
            seen.add(d)
            unique.append(d)
    return tuple(unique)


def _detect_whisper_cpp() -> bool:
    if not _module_present("pywhispercpp"):
        return False
    for models_dir in _pywhispercpp_models_dirs():
        try:
            if any(models_dir.glob("*.bin")):
                return True
        except OSError:
            continue
    return _hub_weights("ggerganov/whisper.cpp", 10_000_000)


def _detect_chatterbox() -> bool:
    return _detect_engine("chatterbox", "chatterbox", ("ResembleAI/chatterbox",))


def _detect_kokoro() -> bool:
    return _detect_engine("kokoro", "kokoro", ("hexgrad/Kokoro-82M",))


def _detect_f5tts() -> bool:
    return _detect_engine("f5tts", "f5_tts", ("SWivid/F5-TTS",))


def _detect_librosa() -> bool:
    return _module_present("librosa")


def _detect_whisperx() -> bool:
    return _detect_engine("whisperx", "whisperx", ("Systran/faster-whisper-base",))


def _piper_voice_path() -> Path:
    """Where the default Piper voice lives (backend's own resolution)."""
    from ..voice.fetch import default_cache_dir

    explicit = (os.environ.get("PIPER_VOICE", "") or "").strip()
    if explicit:
        return Path(explicit)
    base = (os.environ.get("PIPER_VOICES_DIR", "") or "").strip()
    if base:
        return Path(base) / f"{_PIPER_DEFAULT_VOICE}.onnx"
    from ..core.paths import nm_path
    candidates = [
        nm_path("models", "piper-voices", f"{_PIPER_DEFAULT_VOICE}.onnx"),
        Path(default_cache_dir("piper")) / f"{_PIPER_DEFAULT_VOICE}.onnx",
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    return candidates[0]


def _detect_piper() -> bool:
    try:
        voice = _piper_voice_path()
        if not (voice.is_file() and voice.stat().st_size > 100_000):
            return False
        return _module_present("piper") or bool(shutil.which("piper"))
    except Exception:  # noqa: BLE001 - detection is best-effort
        return False


def _detect_sd15() -> bool:
    """A loadable SD1.5 entry in the image registry."""
    try:
        return any(e.get("model_class") == "sd15" and e.get("loadable")
                   for e in _imggen_registry.list_models())
    except Exception:  # noqa: BLE001 - detection is best-effort
        return False


def _ace_weights_dir() -> Path | None:
    """Where ACE-Step weights live, if anywhere yet."""
    env = (os.environ.get(CHECKPOINT_ENV, "") or "").strip()
    from ..core.paths import nm_path
    candidates = ([Path(env)] if env else [])
    candidates += [
        nm_path("models", "acestep-1.5"),
        _ace_repo_dir() / "checkpoints",
    ]
    for cand in candidates:
        if cand.is_dir():
            return cand
    return None


def _ace_state() -> str:
    """missing | engine-only | installed (weights present)."""
    weights = _ace_weights_dir()
    if weights is not None and any(
            p.suffix in (".safetensors", ".ckpt", ".pt", ".bin")
            for p in weights.iterdir()):
        return "installed"
    if (_ace_repo_dir() / "pyproject.toml").is_file():
        return "engine-only"
    return "missing"


def _detect_ace_step() -> bool:
    return _ace_state() == "installed"


def _detect_trellis() -> bool:
    try:
        return bool(_trellis.is_installed())
    except Exception:  # noqa: BLE001 - detection is best-effort
        return False


def _detect_unirig() -> bool:
    try:
        return bool(_unirig.is_installed())
    except Exception:  # noqa: BLE001 - detection is best-effort
        return False


def _detect_sklearn() -> bool:
    try:
        return bool(backend_available("gradboost")[0])
    except Exception:  # noqa: BLE001 - detection is best-effort
        return False


def _detect_lightgbm() -> bool:
    try:
        return bool(backend_available("lightgbm")[0])
    except Exception:  # noqa: BLE001 - detection is best-effort
        return False


def _detect_xgboost() -> bool:
    try:
        return bool(backend_available("xgboost")[0])
    except Exception:  # noqa: BLE001 - detection is best-effort
        return False


def _detect_catboost() -> bool:
    try:
        return bool(backend_available("catboost")[0])
    except Exception:  # noqa: BLE001 - detection is best-effort
        return False


def _detect_clamav() -> bool:
    """clamscan on PATH. The detector is the install check: a
    present binary with a working database is what the provision
    verifier proves, so presence alone is only "installed", never
    "working" — the EICAR probe decides that."""
    try:
        return bool(shutil.which("clamscan"))
    except Exception:  # noqa: BLE001 - detection is best-effort
        return False


_DETECTORS: dict[str, Any] = {
    "xtts": _detect_xtts, "rvc": _detect_rvc,
    "faceswap": _detect_faceswap, "madmom": _detect_madmom,
    "faster-whisper": _detect_faster_whisper,
    "parakeet": _detect_parakeet, "whisper-cpp": _detect_whisper_cpp,
    "chatterbox": _detect_chatterbox, "kokoro": _detect_kokoro,
    "piper": _detect_piper, "f5tts": _detect_f5tts,
    "librosa": _detect_librosa, "whisperx": _detect_whisperx,
    "sd15": _detect_sd15, "ace-step": _detect_ace_step,
    "trellis": _detect_trellis, "unirig": _detect_unirig,
    "rembg": _detect_rembg,
    "sklearn": _detect_sklearn, "lightgbm": _detect_lightgbm,
    "xgboost": _detect_xgboost, "catboost": _detect_catboost,
}


_DETECT_FN_CACHE: dict[str, tuple[Any, float, bool]] = {}


def _cached_detect(name: str) -> bool:
    import time as _time
    ttl = float(os.environ.get("NM_PROVISION_DETECT_TTL_S") or _DETECT_TTL_S)
    detector = _detector(name)
    hit = _DETECT_FN_CACHE.get(name)
    # The entry keeps a strong reference to the detector it was
    # measured with. `is` (not id()) is what makes a patched detector
    # take effect — and the strong ref is what stops CPython reusing
    # a dead lambda's id for a new one inside the TTL, which used to
    # return stale results flakily in the test suite.
    if hit and hit[0] is detector and ttl > 0 and (_time.monotonic() - hit[1]) < ttl:
        return hit[2]
    try:
        result = bool(detector())
    except Exception:  # noqa: BLE001
        result = False
    _DETECT_FN_CACHE[name] = (detector, _time.monotonic(), result)
    return result


def _invalidate_detect_cache(name: str | None = None) -> None:
    if name is None:
        _DETECT_CACHE.clear()
        _DETECT_FN_CACHE.clear()
    else:
        _DETECT_CACHE.pop(name, None)
        _DETECT_FN_CACHE.pop(name, None)


def _detector(name: str) -> Any:
    """The current ``_detect_*`` for a backend.

    Resolved off the module globals at call time (not the _DETECTORS
    snapshot above) so a patched detector takes effect — the tests
    patch ``models_provision._detect_<name>`` per test.
    """
    fn_name = "_detect_" + name.replace("-", "_")
    return globals().get(fn_name) or _DETECTORS[name]


# ── inventory ────────────────────────────────────────────────────────

def _profile_order(profile: str) -> dict[str, list[str]]:
    """Voice backends in this profile's preference order, mapped to ids."""
    out: dict[str, list[str]] = {"voice-stt": [], "voice-tts": []}
    for order, key in ((_STT_ORDER, "voice-stt"),
                       (_TTS_ORDER, "voice-tts")):
        for name in order.get(profile, ()):
            backend = _ORDER_TO_BACKEND.get(name)
            if backend and backend not in out[key]:
                out[key].append(backend)
    return out


def inventory(profile: str | None = None) -> list[dict[str, Any]]:
    """Every installable backend: installed?, in this profile's order?

    Voice rows follow the profile's preference order; every other
    family follows BACKENDS order. Backends outside the profile's
    order are still listed (``in_profile`` False) — the inventory is
    complete, the install is profile-gated.
    """
    box = _measure_box()
    prof = (profile or box.get("profile") or detect_profile() or "pc")
    orders = _profile_order(prof)
    rows: list[dict[str, Any]] = []

    def _row(name: str) -> dict[str, Any]:
        info = _BACKEND_INFO[name]
        fam = info["family"]
        in_profile = True
        if fam in ("voice-stt", "voice-tts"):
            in_profile = name in orders[fam]
        try:
            installed = _cached_detect(name)
        except Exception:  # noqa: BLE001 - a detector never kills inventory
            installed = False
        detail = ""
        if name == "ace-step":
            state = _ace_state()
            if state == "engine-only":
                detail = ("engine installed, weights download on first "
                          "generation")
        if name == "trellis":
            detail = _trellis.install_detail()
        if name == "unirig":
            detail = _unirig.install_detail()
        if name == "whisperx" and installed:
            # The transcription model is installed; the diarization
            # half stays gated on the token + EULA. Say so on the
            # status line, never pretend diarization works without it.
            detail = ("transcription ready — diarization needs "
                      "WHISPERX_HF_TOKEN with the pyannote/"
                      "speaker-diarization-3.1 EULA accepted")
        return {"id": name, "family": fam, "label": info["label"],
                "installed": installed, "in_profile": in_profile,
                "size_mb": info["size_mb"], "disk_gb": info["disk_gb"],
                "ram_gb": info["ram_gb"], "detail": detail}

    # Families in BACKENDS first-appearance order; voice rows follow the
    # profile's preference order inside their family (xtts is listed
    # once, under characters — the TTS order's xtts is the same backend).
    families: list[str] = []
    for name in BACKENDS:
        fam = _BACKEND_INFO[name]["family"]
        if fam not in families:
            families.append(fam)
    for fam in families:
        if fam in ("voice-stt", "voice-tts"):
            for name in orders[fam]:
                if name == "xtts":
                    continue
                rows.append(_row(name))
            for name in BACKENDS:
                if (_BACKEND_INFO[name]["family"] == fam
                        and name not in orders[fam] and name != "xtts"):
                    rows.append(_row(name))
        else:
            for name in BACKENDS:
                if _BACKEND_INFO[name]["family"] == fam:
                    rows.append(_row(name))
    return rows


def backend_status() -> dict[str, dict[str, Any]]:
    """Installed? per backend. Never raises."""
    out: dict[str, dict[str, Any]] = {}
    for row in inventory():
        out[row["id"]] = {"installed": row["installed"],
                          "detail": row["detail"]
                          or ("installed" if row["installed"]
                              else "not installed")}
    return out


# ── provisioners ─────────────────────────────────────────────────────

def _provision_engine(name: str, box: dict[str, Any],
                      *, repair: bool = False) -> dict[str, Any]:
    """pip install + warm load (downloads weights) + import verify.

    ``repair=True`` force-reinstalls the pip packages (``--force-
    reinstall``) and re-runs the warm load, so a corrupt install is
    actually re-laid instead of re-checked.
    """
    spec = _ENGINE_INSTALL[name]
    steps: list[str] = []
    if spec.get("extra_pip") and not _pip(spec["extra_pip"], steps,
                                          repair=repair):
        return _report(False, "failed",
                       f"pip install {spec['extra_pip']} failed", steps)
    if not _pip(spec["pip"], steps, repair=repair):
        return _report(False, "failed",
                       f"pip install {spec['pip']} failed", steps)
    warm = _env_variant_warm(name, spec.get("warm") or "")
    if warm:
        proc = _run([sys.executable, "-c", warm], timeout=1200)
        steps.append(f"warm load: rc={proc.returncode}")
        if proc.returncode != 0:
            steps.append(f"warm stderr: {(proc.stderr or '')[-300:]}")
            return _report(False, "failed",
                           f"{name} weights did not download", steps)
    if not _verify_import(spec["module"], steps):
        return _report(False, "failed",
                       f"{spec['module']} still not importable", steps)
    return _report(True, "installed", f"{name} installed", steps)


def _provision_piper(box: dict[str, Any]) -> dict[str, Any]:
    """Piper engine + the default voice. Termux uses the prebuilt binary."""
    steps: list[str] = []
    profile = str(box.get("profile") or "")
    if profile != "termux" and not _pip("piper-tts", steps):
        return _report(False, "failed", "pip install piper-tts failed",
                       steps)
    if profile == "termux":
        steps.append("termux: prebuilt piper binary, no pip install")
    if not _verify_import("huggingface_hub", steps) and not _pip(
            "huggingface-hub", steps):
            return _report(False, "failed",
                           "huggingface_hub is needed to fetch the voice",
                           steps)
    fetch = ("from nomorals.voice.fetch import fetch_piper_voice; "
             f"fetch_piper_voice({_PIPER_DEFAULT_VOICE!r})")
    proc = _run([sys.executable, "-c", fetch], timeout=900)
    steps.append(f"fetch voice {_PIPER_DEFAULT_VOICE}: rc={proc.returncode}")
    if proc.returncode != 0:
        steps.append(f"fetch stderr: {(proc.stderr or '')[-300:]}")
        return _report(False, "failed",
                       f"voice {_PIPER_DEFAULT_VOICE} did not download",
                       steps)
    if profile == "termux":
        # Termux uses the prebuilt binary — there is no piper module
        # to import; verify the binary or the voice instead.
        import shutil as _sh
        steps.append(f"termux piper binary: {_sh.which('piper') or 'not on PATH (voice-only)'}")
    elif not _verify_import("piper", steps):
        return _report(False, "failed", "piper still not importable",
                       steps)
    voice = _piper_voice_path()
    check = _run([sys.executable, "-c",
                  f"import os; raise SystemExit(0 if os.path.isfile({str(voice)!r}) else 1)"],
                 timeout=60)
    if check.returncode != 0:
        return _report(False, "failed",
                       f"voice file missing at {voice}", steps)
    return _report(True, "installed",
                   f"piper installed, voice {_PIPER_DEFAULT_VOICE} ready",
                   steps)


def _provision_sd15(box: dict[str, Any]) -> dict[str, Any]:
    """SD1.5 via imggen's own exact-bytes provisioner (never the
    duplicate snapshot download this module used to carry)."""
    steps: list[str] = []
    try:
        from ..media.imggen.provision import ensure_stock_checkpoint
        entry = ensure_stock_checkpoint()
    except Exception as exc:  # noqa: BLE001
        return _report(False, "failed", f"sd15 provision failed: {exc}", steps)
    steps.append(f"registry entry: {entry.get('path') or entry.get('name')}")
    if not _detect_sd15():
        return _report(False, "failed",
                       "weights landed but registry cannot load them", steps)
    return _report(True, "installed", "sd15 weights installed (exact-bytes verified)",
                   steps)


def _provision_ace_step(box: dict[str, Any]) -> dict[str, Any]:
    """ACE-Step 1.5: clone + uv sync. Weights download on first run."""
    steps: list[str] = []
    import shutil

    if not shutil.which("git"):
        return _report(False, "unavailable",
                       "git is not on this box — ACE-Step clones from "
                       "github.com/ace-step/ACE-Step-1.5", steps)
    repo = _ace_repo_dir()
    repo.parent.mkdir(parents=True, exist_ok=True)
    if (repo / "pyproject.toml").is_file():
        steps.append("repo already present, skipping clone")
    else:
        proc = _run(["git", "clone", "--depth", "1",
                     "https://github.com/ace-step/ACE-Step-1.5",
                     str(repo)], timeout=900)
        steps.append(f"git clone: rc={proc.returncode}")
        if proc.returncode != 0:
            steps.append(f"clone stderr: {(proc.stderr or '')[-300:]}")
            return _report(False, "failed", "ACE-Step clone failed", steps)
    uv = shutil.which("uv")
    if not uv:
        if not _pip("uv", steps):
            return _report(False, "failed",
                           "uv is needed to sync ACE-Step", steps)
        uv = "uv"
    proc = _run([str(uv), "sync"], timeout=1800, cwd=repo)
    steps.append(f"uv sync: rc={proc.returncode}")
    if proc.returncode != 0:
        steps.append(f"sync stderr: {(proc.stderr or '')[-300:]}")
        return _report(False, "failed", "ACE-Step uv sync failed", steps)
    # Verify the engine actually landed in the repo (uv sync used to
    # run in the process cwd and report installed unverified).
    if not (repo / "pyproject.toml").is_file():
        return _report(False, "failed",
                       f"ACE-Step repo missing at {repo} after sync", steps)
    steps.append(f"verified repo at {repo}")
    gpu_note = _gpu_note()
    weights_mode = (os.environ.get("NM_PROVISION_ACE_WEIGHTS")
                    or "install").strip().lower()
    if weights_mode == "defer":
        return _report(True, "installed",
                       "ACE-Step engine installed; weights deferred by "
                       f"config (NM_PROVISION_ACE_WEIGHTS=defer){gpu_note}",
                       steps)
    if _ace_state() != "installed":
        # Weights option (default install): warm via the repo's own
        # checkpoint download entry when present; honest failure else.
        proc = _run([str(uv), "run", "python", "-c",
                     "from acestep.pipeline_ace_step import ACEStepPipeline; "
                     "ACEStepPipeline(checkpoint_dir='checkpoints')"],
                    timeout=3600, cwd=repo)
        steps.append(f"weights warm load: rc={proc.returncode}")
        if proc.returncode != 0:
            steps.append(f"weights stderr: {(proc.stderr or '')[-300:]}")
            return _report(False, "failed",
                           "ACE-Step engine installed but weights did not "
                           "download (set NM_PROVISION_ACE_WEIGHTS=defer "
                           "to defer them explicitly)", steps)
    return _report(True, "installed",
                   f"ACE-Step engine + weights installed in {repo}{gpu_note}",
                   steps)


def _provision_trellis(box: dict[str, Any]) -> dict[str, Any]:
    """TRELLIS.2: clone --recursive + setup.sh + warm load.

    Upstream's own install: ``git clone --recursive`` then
    ``. ./setup.sh --new-env --basic --flash-attn --nvdiffrast
    --nvdiffrec --cumesh --o-voxel --flexgemm`` (conda env
    ``trellis2``, torch 2.6.0 + CUDA 12.4). The warm load is the
    ``from_pretrained`` call — it downloads the ~8 GB TRELLIS.2-4B
    weights. The GPU gate already ran in ``provision_models``; it is
    re-checked here so a direct call refuses too.
    """
    steps: list[str] = []
    import shutil

    gate_ok, gate_reason = _trellis.gpu_gate(box)
    if not gate_ok:
        return _report(False, "unavailable", gate_reason, steps)
    if not shutil.which("git"):
        return _report(False, "unavailable",
                       "git is not on this box — TRELLIS.2 clones from "
                       "github.com/microsoft/TRELLIS.2", steps)
    if not shutil.which("conda"):
        return _report(False, "unavailable",
                       "conda is not on this box — upstream's setup.sh "
                       "creates the trellis2 env with it", steps)
    repo = _trellis.trellis_dir()
    if (repo / "trellis2" / "pipelines"
            / "trellis2_image_to_3d.py").is_file():
        steps.append("repo already present, skipping clone")
    else:
        proc = _run(["git", "clone", "--recursive",
                     _trellis.TRELLIS_REPO, str(repo)], timeout=900)
        steps.append(f"git clone --recursive: rc={proc.returncode}")
        if proc.returncode != 0:
            steps.append(f"clone stderr: {(proc.stderr or '')[-300:]}")
            return _report(False, "failed", "TRELLIS.2 clone failed",
                           steps)
    setup = (". ./setup.sh --new-env --basic --flash-attn "
             "--nvdiffrast --nvdiffrec --cumesh --o-voxel --flexgemm")
    proc = _run(["bash", "-lc", f"cd {repo} && {setup}"], timeout=3600)
    steps.append(f"setup.sh: rc={proc.returncode}")
    if proc.returncode != 0:
        steps.append(f"setup stderr: {(proc.stderr or '')[-300:]}")
        return _report(False, "failed",
                       "TRELLIS.2 setup.sh failed — see the steps above",
                       steps)
    warm = ("from trellis2.pipelines import "
            "Trellis2ImageTo3DPipeline; "
            "Trellis2ImageTo3DPipeline.from_pretrained("
            f"{_trellis.TRELLIS_HF_REPO!r})")
    python = _trellis._trellis_python()
    if python is None:
        return _report(False, "failed",
                       "the trellis2 conda env did not appear after "
                       "setup.sh", steps)
    proc = _run([*python, "-c", warm], timeout=3600, cwd=repo)
    steps.append(f"warm load (downloads ~8 GB weights): "
                 f"rc={proc.returncode}")
    if proc.returncode != 0:
        steps.append(f"warm stderr: {(proc.stderr or '')[-300:]}")
        return _report(False, "failed",
                       "TRELLIS.2-4B weights did not download", steps)
    if not _trellis.is_installed():
        return _report(False, "failed",
                       "weights downloaded but the install cannot be "
                       "verified", steps)
    return _report(True, "installed",
                   f"TRELLIS.2 installed in {repo} — "
                   f"image-to-3D via /models trellis, GLB out", steps)


def _provision_unirig(box: dict[str, Any]) -> dict[str, Any]:
    """UniRig: clone + conda env + pip stack + checkpoint download.

    Upstream's own install: ``git clone`` then ``conda create -n
    UniRig python=3.11``, then torch/torchvision, ``pip install -r
    requirements.txt``, spconv + torch_scatter/torch_cluster (CUDA
    matched), numpy==1.26.4. The warm load is upstream's own
    ``src/inference/download.py`` — it downloads both checkpoints
    (~5.8 GB) from VAST-AI/UniRig. The GPU gate already ran in
    ``provision_models``; it is re-checked here so a direct call
    refuses too.
    """
    steps: list[str] = []
    import shutil

    gate_ok, gate_reason = _unirig.gpu_gate(box)
    if not gate_ok:
        return _report(False, "unavailable", gate_reason, steps)
    if not shutil.which("git"):
        return _report(False, "unavailable",
                       "git is not on this box — UniRig clones from "
                       "github.com/VAST-AI-Research/UniRig", steps)
    if not shutil.which("conda"):
        return _report(False, "unavailable",
                       "conda is not on this box — upstream creates the "
                       "UniRig env with it", steps)
    repo = _unirig.unirig_dir()
    scripts = repo / "launch" / "inference"
    if (scripts / "generate_skeleton.sh").is_file():
        steps.append("repo already present, skipping clone")
    else:
        proc = _run(["git", "clone",
                     _unirig.UNIRIG_REPO, str(repo)], timeout=900)
        steps.append(f"git clone: rc={proc.returncode}")
        if proc.returncode != 0:
            steps.append(f"clone stderr: {(proc.stderr or '')[-300:]}")
            return _report(False, "failed", "UniRig clone failed",
                           steps)
    python = _unirig._unirig_python()
    if python is None:
        return _report(False, "failed",
                       "conda is present but no UniRig env exists yet",
                       steps)
    envs = _run(["conda", "env", "list"], timeout=120)
    if _unirig.UNIRIG_CONDA_ENV not in (envs.stdout or ""):
        proc = _run(["conda", "create", "-n", _unirig.UNIRIG_CONDA_ENV,
                     "python=3.11", "-y"], timeout=1800)
        steps.append(f"conda create: rc={proc.returncode}")
        if proc.returncode != 0:
            steps.append(f"create stderr: {(proc.stderr or '')[-300:]}")
            return _report(False, "failed",
                           "UniRig conda env creation failed", steps)
        python = _unirig._unirig_python()
    pip_installs = [
        ["torch", "torchvision"],
        ["-r", str(repo / "requirements.txt")],
        ["numpy==1.26.4"],
    ]
    for spec in pip_installs:
        proc = _run([*python, "-m", "pip", "install", "-q", *spec],
                    timeout=1800, cwd=repo)
        steps.append(f"pip install {' '.join(spec)}: "
                     f"rc={proc.returncode}")
        if proc.returncode != 0:
            steps.append(f"pip stderr: {(proc.stderr or '')[-300:]}")
            return _report(False, "failed",
                           f"pip install {' '.join(spec)} failed", steps)
    # CUDA-matched extras (README): spconv + torch_scatter /
    # torch_cluster from the PyG wheel index. The CUDA version comes
    # from the env's own torch — never guessed.
    cuda = _run([*python, "-c",
                 "import torch; print(torch.version.cuda or '')"],
                timeout=300)
    cuda_ver = (cuda.stdout or "").strip()
    if cuda.returncode == 0 and cuda_ver:
        cu = cuda_ver.replace(".", "")
        torch_ver = _run([*python, "-c",
                          "import torch; print(torch.__version__"
                          ".split('+')[0])"], timeout=300)
        torch_v = (torch_ver.stdout or "").strip()
        extras = [f"spconv-cu{cu}"]
        if torch_v:
            pyg = (f"https://data.pyg.org/whl/torch-{torch_v}"
                   f"+cu{cu}.html")
            proc = _run([*python, "-m", "pip", "install", "-q",
                         "torch_scatter", "torch_cluster",
                         "-f", pyg, "--no-cache-dir"],
                        timeout=1800, cwd=repo)
            steps.append(f"pip install torch_scatter torch_cluster "
                         f"(cu{cu}): rc={proc.returncode}")
            if proc.returncode != 0:
                steps.append(f"pip stderr: {(proc.stderr or '')[-300:]}")
                return _report(False, "failed",
                               "torch_scatter/torch_cluster install "
                               "failed", steps)
        proc = _run([*python, "-m", "pip", "install", "-q", *extras],
                    timeout=1800, cwd=repo)
        steps.append(f"pip install {' '.join(extras)}: "
                     f"rc={proc.returncode}")
        if proc.returncode != 0:
            steps.append(f"pip stderr: {(proc.stderr or '')[-300:]}")
            return _report(False, "failed",
                           f"pip install {' '.join(extras)} failed — "
                           f"see the flash-attn/spconv notes in the "
                           f"UniRig README", steps)
    else:
        steps.append("CUDA version unknown — skipping CUDA-matched "
                     "extras (spconv, torch_scatter, torch_cluster)")
    warm = ("from src.inference.download import download; "
            f"download({_unirig.UNIRIG_SKELETON_CKPT!r}); "
            f"download({_unirig.UNIRIG_SKIN_CKPT!r})")
    proc = _run([*python, "-c", warm], timeout=3600, cwd=repo)
    steps.append("warm load (downloads ~5.8 GB checkpoints): "
                 f"rc={proc.returncode}")
    if proc.returncode != 0:
        steps.append(f"warm stderr: {(proc.stderr or '')[-300:]}")
        return _report(False, "failed",
                       "UniRig checkpoints did not download", steps)
    if not _unirig.is_installed():
        return _report(False, "failed",
                       "checkpoints downloaded but the install cannot "
                       "be verified", steps)
    return _report(True, "installed",
                   f"UniRig installed in {repo} — "
                   f"auto-rigging via /models unirig, FBX out", steps)


def _provision_clamav(box: dict[str, Any]) -> dict[str, Any]:
    """ClamAV: install via the platform package manager, then verify
    by a real ``clamscan --version`` + an EICAR probe through the
    antivirus organ itself (``core.antivirus.scan_file`` with
    engine="clamav").

    Installers, in try order per platform — every manager found on
    PATH is tried in turn; a failed install records its stderr tail
    and the report names the exact command to run by hand. Non-root
    Unix runs the install under ``sudo -n`` (asks nothing, fails fast
    when it cannot authenticate) so the run never hangs on a password
    prompt. ``freshclam`` refreshes the virus database after install;
    a failed refresh is recorded but does not fail the run on its own
    — the EICAR probe is the arbiter (a stale database that still
    flags EICAR is a working engine). A box with no package manager
    at all answers "unavailable" with the manual command.
    """
    from ..core import antivirus as _av

    steps: list[str] = []
    if _detect_clamav():
        return _report(True, "already-installed",
                       "clamscan already installed", steps)
    platform = str(box.get("platform") or sys.platform or "").lower()
    if platform.startswith("win"):
        candidates = [
            ("winget", ["winget", "install", "--id", "ClamAV.ClamAV",
                        "-e", "--accept-source-agreements",
                        "--accept-package-agreements"]),
            ("choco", ["choco", "install", "clamav", "-y"]),
        ]
        manual = ("winget install --id ClamAV.ClamAV -e "
                  "--accept-source-agreements "
                  "--accept-package-agreements")
    elif platform == "darwin":
        candidates = [("brew", ["brew", "install", "clamav"])]
        manual = "brew install clamav"
    else:
        candidates = [
            ("apt-get", ["apt-get", "install", "-y", "clamav"]),
            ("dnf", ["dnf", "install", "-y", "clamav"]),
            ("yum", ["yum", "install", "-y", "clamav"]),
            ("pkg", ["pkg", "install", "-y", "clamav"]),
        ]
        manual = "sudo apt-get install -y clamav"
    available = [(label, argv) for label, argv in candidates
                 if shutil.which(argv[0])]
    if not available:
        tried = ", ".join(label for label, _ in candidates)
        return _report(False, "unavailable",
                       f"no package manager found on this box "
                       f"(tried: {tried}) — install ClamAV by hand: "
                       f"{manual}", steps)
    sudo_prefix: list[str] = []
    if not platform.startswith("win") and platform != "darwin":
        try:
            is_root = os.geteuid() == 0
        except AttributeError:  # noqa: BLE001 - no geteuid on Windows
            is_root = True
        if not is_root and shutil.which("sudo"):
            sudo_prefix = ["sudo", "-n"]
    installed = False
    last_err = ""
    for label, argv in available:
        proc = _run([*sudo_prefix, *argv], timeout=1200)
        steps.append(f"{' '.join(argv)}: rc={proc.returncode}")
        if proc.returncode == 0:
            installed = True
            break
        last_err = (proc.stderr or "").strip()[-300:]
        steps.append(f"{label} stderr: {last_err}")
    if not installed:
        return _report(False, "failed",
                       "ClamAV install failed"
                       + (f" — {last_err}" if last_err else "")
                       + f" — run it by hand: {manual}", steps)
    proc = _run([*sudo_prefix, "freshclam"], timeout=600)
    steps.append(f"freshclam: rc={proc.returncode}")
    if proc.returncode != 0:
        steps.append(f"freshclam stderr: {(proc.stderr or '')[-300:]}")
    proc = _run(["clamscan", "--version"], timeout=60)
    version_line = ((proc.stdout or "").strip().splitlines() or [""])[0]
    steps.append(f"clamscan --version: rc={proc.returncode}"
                 + (f" ({version_line})" if version_line else ""))
    if proc.returncode != 0 or \
            "clamav" not in (proc.stdout or "").lower():
        return _report(False, "failed",
                       "clamscan installed but --version did not "
                       "report a ClamAV version", steps)
    # Re-probe so a stale detection cache (from before the install)
    # cannot lie about the engine; a failed probe is data — the
    # EICAR probe below is the arbiter either way.
    with contextlib.suppress(Exception):
        _av.detect_antivirus(refresh=True)
    with tempfile.TemporaryDirectory(prefix="clamav-probe-") as td:
        probe = Path(td) / "eicar.com"
        probe.write_bytes(_av.EICAR_STRING.encode("ascii"))
        verdict = _av.scan_file(probe, engine="clamav")
    if verdict.verdict != "infected":
        return _report(False, "failed",
                       "clamscan runs but did not flag the EICAR "
                       "test file — the install is broken "
                       f"({verdict.detail})", steps)
    return _report(True, "installed",
                   f"ClamAV installed — {version_line}, EICAR probe "
                   f"detected ({verdict.threat})", steps)


def _config_gate() -> str:
    return (os.environ.get("NM_PROVISION_PROFILE_GATE") or "respect").strip().lower()


# ── the command ──────────────────────────────────────────────────────

def _floor_refusal(name: str, box: dict[str, Any],
                   disk_left: float) -> dict[str, Any]:
    info = _BACKEND_INFO[name]
    return _report(False, "unavailable",
                   f"needs {info['disk_gb']} GB free disk and "
                   f"{info['ram_gb']} GB RAM; box has {disk_left} GB disk "
                   f"free and {box.get('total_ram_gb', '?')} GB RAM total")


def _provision_legacy(backends: Any = None, *,
                     box: dict[str, Any] | None = None,
                     force: bool = False, repair: bool = False) -> dict[str, Any]:
    """Provision the named backends (default: every missing one).

    Returns ``{"ok", "box", "backends", "learners"}`` in the character
    provision's report shape, plus the learners' status. Never raises
    — a backend that blows up reports ``failed``.
    """
    wanted = list(BACKENDS if backends is None else backends)
    box = dict(box) if box is not None else _measure_box()
    profile = str(box.get("profile") or detect_profile() or "pc")
    orders = _profile_order(profile)
    in_profile = {
        name: (True if _BACKEND_INFO[name]["family"]
               not in ("voice-stt", "voice-tts")
               else name in orders[_BACKEND_INFO[name]["family"]])
        for name in BACKENDS}
    try:
        disk_left = float(box.get("free_disk_gb") or 0)
    except (TypeError, ValueError):
        disk_left = 0.0
    try:
        total_ram = float(box.get("total_ram_gb") or 0)
    except (TypeError, ValueError):
        total_ram = 0.0

    reports: dict[str, dict[str, Any]] = {}
    unknown = [b for b in wanted if b not in _BACKEND_INFO]
    char_to_provision: list[str] = []
    for name in wanted:
        if name in unknown:
            continue
        info = _BACKEND_INFO[name]
        if not in_profile[name] and not force and _config_gate() != "force":
            reports[name] = _report(
                False, "skipped",
                f"not in the {profile} profile's order — skipped "
                "(force overrides)")
            continue
        try:
            installed = _cached_detect(name)
        except Exception:  # noqa: BLE001 - a detector never kills the run
            installed = False
        if installed and not force and not repair:
            reports[name] = _report(True, "already-installed",
                                    f"{name} already installed")
            continue
        gate = _GATES.get(name)
        if gate is not None:
            gate_ok, gate_reason = gate(box)
            if not gate_ok:
                reports[name] = _report(False, "unavailable", gate_reason)
                continue
        if total_ram < info["ram_gb"] or disk_left < info["disk_gb"]:
            reports[name] = _floor_refusal(name, box, disk_left)
            continue
        if name in ("xtts", "rvc", "faceswap"):
            # Floor-checked above; the delegate installs the batch.
            char_to_provision.append(name)
            continue
        try:
            if name == "madmom":
                raw = _madmom_provision()
                if raw.get("ok"):
                    reports[name] = _report(True, "installed",
                                            "madmom installed",
                                            raw.get("steps") or [])
                else:
                    reports[name] = _report(
                        False, "failed",
                        str(raw.get("error") or "madmom provision failed"),
                        raw.get("steps") or [])
            elif name == "piper":
                reports[name] = _provision_piper(box)
            elif name == "clamav":
                reports[name] = _provision_clamav(box)
            elif name == "sd15":
                reports[name] = _provision_sd15(box)
            elif name == "ace-step":
                reports[name] = _provision_ace_step(box)
            elif name == "trellis":
                reports[name] = _provision_trellis(box)
            elif name == "unirig":
                reports[name] = _provision_unirig(box)
            elif name in _ENGINE_INSTALL:
                reports[name] = _provision_engine(name, box, repair=repair)
                if name == "whisperx" and reports[name].get("ok"):
                    # The warm load installed the transcription model
                    # only. The diarization half needs a Hugging Face
                    # token with the pyannote EULA accepted — say so
                    # in the report, never pretend it works without it.
                    reports[name]["steps"].append(
                        "diarization needs WHISPERX_HF_TOKEN with the "
                        "pyannote/speaker-diarization-3.1 EULA accepted")
            else:
                reports[name] = _report(False, "failed",
                                        f"no provisioner for {name}")
        except Exception as exc:  # noqa: BLE001 - a backend never kills
            _log.debug("models provision %s failed", name, exc_info=True)
            reports[name] = _report(False, "failed",
                                    f"provision crashed: {exc}")
        # Cumulative: bytes are spent by the attempt, success or not
        # (partial downloads occupy disk too).
        disk_left = max(0.0, disk_left - info["size_mb"] / 1024.0)
    # Characters go through their own provisioner, once, for the batch
    # that passed this command's floor check (the delegate re-checks
    # its own floors too — the two agree by construction). repair=True
    # threads force through so the delegate re-lays the backends
    # instead of short-circuiting on "already installed".
    if char_to_provision:
        try:
            char_result = _char_provision_backends(char_to_provision,
                                                   force=repair)
            for b in char_to_provision:
                disk_left = max(0.0, disk_left
                                - _BACKEND_INFO[b]["size_mb"] / 1024.0)
                rep = (char_result.get("backends") or {}).get(b)
                if rep is None:
                    continue
                reports[b] = _report(
                    bool(rep.get("ok")), str(rep.get("status") or "failed"),
                    str(rep.get("detail") or ""),
                    list(rep.get("steps") or []))
        except Exception as exc:  # noqa: BLE001 - a delegate never kills
            _log.debug("models character provision failed", exc,
                       exc_info=True)
            for b in char_to_provision:
                if b not in reports:
                    reports[b] = _report(False, "failed",
                                         f"character provision crashed: "
                                         f"{exc}")
    ok = bool(reports) and all(
        r["ok"] or r["status"] == "skipped" for r in reports.values()) \
        and not unknown
    result: dict[str, Any] = {"ok": ok, "box": box, "backends": reports,
                              "learners": learner_status()}
    if unknown:
        result["error"] = "unknown backend(s): " + ", ".join(unknown)
    return result


def models_report_text(result: dict[str, Any]) -> str:
    """Plain-text per-backend report for the chat reply."""
    box = result.get("box") or {}
    lines = ["📦 models — every missing model"]
    if box:
        lines.append(
            f"box: {box.get('total_ram_gb', '?')} GB RAM "
            f"({box.get('free_ram_gb', '?')} GB free), "
            f"{box.get('free_disk_gb', '?')} GB disk free, "
            f"profile {box.get('profile') or '?'}")
    for name in ALL_IDS:
        rep = (result.get("backends") or {}).get(name)
        if rep is None:
            continue
        lines.append(f"• {name}: {rep.get('status')} — "
                     f"{rep.get('detail')}")
        for step in rep.get("steps") or []:
            lines.append(f"    {step}")
    learners = result.get("learners") or []
    if learners:
        lines.append("")
        lines.append("learners — status only, they train from journals:")
        for row in learners:
            lines.append(f"• {row['job']}: {row['status']} — "
                         f"{row['detail']}")
    if result.get("error"):
        lines.append(str(result["error"]))
    if result.get("verdict"):
        lines.append(str(result["verdict"]))
    lines.append("")
    lines.append(OUT_OF_SCOPE_NOTE)
    lines.append("XTTS speaks only for the owner's own characters "
                 "(private use only). Face swap runs outside the game "
                 "only — NPCs get no faces.")
    lines.append(_trellis.TRELLIS_TERMS_NOTE)
    lines.append(_unirig.UNIRIG_TERMS_NOTE)
    return "\n".join(lines)


def status_text() -> str:
    """Installed vs missing per model, plus the learners' status."""
    rows = inventory()
    lines = ["📦 models — status"]
    for row in rows:
        state = "installed" if row["installed"] else "missing"
        extra = f" — {row['detail']}" if row["detail"] else ""
        lines.append(f"• {row['id']}: {state}{extra}")
    lines.append("")
    lines.append("learners — status only, they train from journals:")
    for row in learner_status():
        lines.append(f"• {row['job']}: {row['status']} — {row['detail']}")
    lines.append("")
    lines.append(OUT_OF_SCOPE_NOTE)
    return "\n".join(lines)


# ── journal-trained learners: status only ────────────────────────────

def _failure_grades_path() -> Path:
    """The error-triage grade journal — the learner's own path.

    Mirrors agents/failure_models.DEFAULT_GRADES_PATH (pinned by test).
    """
    override = (os.environ.get("NM_FAILURE_GRADES") or "").strip()
    if override:
        return Path(os.path.expanduser(override))
    from ..core.paths import nm_path
    return nm_path("failure_grades.jsonl")


def _npc_learn_dir() -> Path:
    """The NPC line journal dir — the learner's own path.

    Mirrors games/npc_learn._default_npc_dir (pinned by test).
    """
    override = (os.environ.get("NM_NPC_LEARN_DIR") or "").strip()
    if override:
        return Path(os.path.expanduser(override))
    from ..core.paths import nm_path
    return nm_path("npc_learn")


def _tactics_dir() -> Path:
    """The combat-policy journal dir — the learner's own path.

    Mirrors games/npc_learn._default_tactics_dir.
    """
    override = (os.environ.get("NM_TACTICS_DIR") or "").strip()
    if override:
        return Path(os.path.expanduser(override))
    from ..core.paths import nm_path
    return nm_path("tactics")


def _narration_learn_dir() -> Path:
    """The narration journal dir — the learner's own path.

    Mirrors games/narration_learn._default_narration_dir (pinned by test).
    """
    override = (os.environ.get("NM_NARRATION_LEARN_DIR") or "").strip()
    if override:
        return Path(os.path.expanduser(override))
    from ..core.paths import nm_path
    return nm_path("narration_learn")


def _pumpdesk_dir() -> Path:
    """The PumpDesk desk dir — the learner's own path.

    Mirrors agents/pumpdesk/store.pumpdesk_dir (pinned by test).
    """
    override = (os.environ.get("NOMORALS_PUMPDESK_DIR", "") or "").strip()
    if override:
        return Path(override)
    from ..core.paths import nm_path
    return nm_path("pumpdesk")


def _character_learn_dir() -> Path | None:
    """Per-character learn docs — characters/learn.LearnStore's dir."""
    try:
        return Path(default_character_dir()) / "learn"
    except Exception:  # noqa: BLE001 - status is best-effort
        return None


def _count_jsonl(path: Path) -> int | None:
    """Non-empty lines in a JSONL journal. None when it cannot be read."""
    try:
        if not path.is_file():
            return 0
        count = 0
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    count += 1
        return count
    except Exception:  # noqa: BLE001 - status is best-effort
        return None


def _count_json_docs(directory: Path | None, key: str,
                     graded_key: str | None = None) -> int | None:
    """Entries across a dir of JSON journal docs.

    ``graded_key`` counts only entries carrying that key (the fit's
    input); without it, every entry counts. Missing dir = 0.
    """
    if directory is None:
        return None
    try:
        if not directory.is_dir():
            return 0
        total = 0
        for path in sorted(directory.glob("*.json")):
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001 - a corrupt doc is skipped
                continue
            if not isinstance(doc, dict):
                continue
            entries = doc.get(key) or []
            if graded_key is None:
                total += len(entries)
            else:
                total += sum(1 for e in entries
                             if isinstance(e, dict)
                             and e.get(graded_key) is not None)
        return total
    except Exception:  # noqa: BLE001 - status is best-effort
        return None


def _morning_rank_rows() -> int | None:
    """Per-briefing section history rows (briefing_engagement table).

    Read-only sqlite count against the app's database file; the file
    must already exist (never created by a status read) and the table
    must exist. None = unknown.
    """
    try:
        from ..core.config import load_settings

        db_path = load_settings().db_path
    except Exception:  # noqa: BLE001 - status is best-effort
        return None
    try:
        if not Path(db_path).is_file():
            return None
        uri = f"file:{db_path}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=10)
        try:
            row = conn.execute(
                "SELECT COUNT(*) FROM briefing_engagement").fetchone()
            return int(row[0]) if row else 0
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 - status is best-effort
        return None


def _dj_taste_rows() -> int | None:
    """DJ taste feedback rows (compose rows are not taste judgments)."""
    try:
        rows = read_feedback_log()
        return sum(1 for r in rows if r.get("source") != "compose")
    except Exception:  # noqa: BLE001 - status is best-effort
        return None


def _store_manifest(job: str) -> dict[str, Any]:
    """The versioned store's manifest for one job ({} when untrained)."""
    try:
        path = Path(default_models_dir()) / job / "manifest.json"
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:  # noqa: BLE001 - no manifest = not trained
        return {}


def _trained_instances(prefix: str) -> list[dict[str, Any]]:
    """Trained per-instance models (character-line:/npc-line:/tactics:)."""
    out: list[dict[str, Any]] = []
    try:
        base = Path(default_models_dir())
        if not base.is_dir():
            return out
        for job_dir in sorted(base.iterdir()):
            if not job_dir.is_dir():
                continue
            if not job_dir.name.startswith(prefix.rstrip(":")):
                continue
            manifest = _store_manifest(job_dir.name)
            if int(manifest.get("latest") or 0) > 0:
                out.append({"job": job_dir.name,
                            "version": int(manifest["latest"]),
                            "n_rows": int(manifest.get("n_rows") or 0)})
    except Exception:  # noqa: BLE001 - status is best-effort
        return out
    return out


def _learner_rows(job: str) -> int | None:
    """Journal rows held for one learner job. None = unknown."""
    if job == "error_triage":
        return _count_jsonl(_failure_grades_path())
    if job == "pumpdesk_win":
        return _count_jsonl(_pumpdesk_dir() / "pump_calls.jsonl")
    if job == "morning_rank":
        return _morning_rank_rows()
    if job == "dj_sound_selection":
        return _dj_taste_rows()
    if job == "npc_line_scorer":
        return _count_json_docs(_npc_learn_dir(), "entries",
                                graded_key="grade")
    if job == "arena_narration":
        return _count_json_docs(_narration_learn_dir(), "entries",
                                graded_key="grade")
    if job in ("npc_tactics", "character_tactics"):
        return _count_json_docs(_tactics_dir(), "rounds")
    if job == "character_dialogue":
        return _count_json_docs(_character_learn_dir(), "entries")
    if job == "dj_cue_suggest":
        return None  # synthetic rows, fitted on demand
    return None


def learner_status(store: Any = None) -> list[dict[str, Any]]:
    """Status per journal-trained learner. Never raises.

    Each row: job, floor, rows held (None = unknown), trained?,
    version/score when a model exists, status, detail. No learner is
    ever "installed" — they train from data, not downloads.
    """
    rows: list[dict[str, Any]] = []
    for spec in LEARNER_JOBS:
        job = spec["job"]
        floor = int(spec["floor"])
        held = _learner_rows(job)
        trained = False
        version = 0
        score = None
        instances: list[dict[str, Any]] = []
        if spec.get("store"):
            manifest = _store_manifest(str(spec["store"]))
            version = int(manifest.get("latest") or 0)
            trained = version > 0
            if trained:
                report = manifest.get("report") or {}
                score = report.get("score")
        if spec.get("prefix"):
            instances = _trained_instances(str(spec["prefix"]))
            if instances and not trained:
                trained = True
                version = max(i["version"] for i in instances)
        if trained:
            if instances:
                detail = (f"trained — {len(instances)} instance(s), "
                          f"latest v{version}")
            else:
                detail = f"trained — v{version}"
                if score is not None:
                    detail += f", held-out {score}"
            if held is not None:
                detail += f", {held} journal rows held"
            status = "trained"
        elif held is None:
            if job == "dj_cue_suggest":
                status = "not trained yet"
                detail = (f"synthetic rows — fitted on demand, "
                          f"floor {floor}")
            else:
                status = "unknown"
                detail = (f"not trained yet — journal rows unknown, "
                          f"floor {floor}")
        else:
            status = "not trained yet"
            detail = f"{held}/{floor} journal rows held"
        rows.append({"job": job, "floor": floor, "rows": held,
                     "trained": trained, "version": version,
                     "score": score, "instances": instances,
                     "status": status, "detail": detail})
    return rows


# ── unified registry orchestration (provisioning round) ──────────────
# BACKENDS (legacy 23) + provisioning_registry.EXTRA_ENTRIES = the ONE
# registry /models orchestrates. Verbs: status/plan/install/force/
# repair/verify/uninstall/purge/update. Lock, progress, cancel,
# cumulative disk at the NM_HOME volume, honest verdict.

from .provisioning_registry import EXTRA_ENTRIES as _EXTRA_ENTRIES
from .provisioning_registry import detect_entry as _detect_entry
from .provisioning_registry import entry_by_id as _entry_by_id
from .provisioning_registry import install_entry as _install_entry
from .provisioning_registry import purge_entry as _purge_entry
from .provisioning_registry import verify_entry as _verify_entry

EXTRA_IDS: tuple[str, ...] = tuple(e.id for e in _EXTRA_ENTRIES)
# One id, one row: a registry entry that re-registers a legacy
# backend (rembg did) must not double-count in plan/install-all or
# render twice. Legacy BACKENDS win — they carry the richer
# detector/installer — and first occurrence wins within each list.
ALL_IDS: tuple[str, ...] = tuple(dict.fromkeys(BACKENDS + EXTRA_IDS))
#: Opt-in entries: skipped by install-all (bare /models, provision
#: with no names, the "all" keyword) and excluded from plan totals.
#: Installable only by explicit name. See ProvisionEntry.opt_in.
OPT_IN_IDS: frozenset[str] = frozenset(
    e.id for e in _EXTRA_ENTRIES if e.opt_in)
_ALIASES = {a: e.id for e in _EXTRA_ENTRIES for a in e.aliases}
_ALIASES.update({"all": "all", "everything": "all"})


def _config():
    """Provisioning options: env wins, then settings, then defaults."""
    cfg = {"profile_gate": "respect", "verify_depth": "smoke",
           "concurrency": 1, "timeout_s": 0.0, "purge_mode": "both",
           "auto_provision": "ask", "house_binding": "binding",
           "ace_weights": "install", "health_interval_hours": 24.0,
           "pins": "", "floors": ""}
    try:
        from ..core import config as _cfg_mod
        _loaded = getattr(_cfg_mod, "_SETTINGS", None) or getattr(
            _cfg_mod, "_settings", None)
        if _loaded is None:
            raise LookupError("settings not loaded yet; env/defaults carry")
        prov = _loaded.provisioning
        for key in cfg:
            if hasattr(prov, key):
                cfg[key] = getattr(prov, key)
    except Exception:  # noqa: BLE001 - defaults carry
        pass
    env_map = {"profile_gate": "NM_PROVISION_PROFILE_GATE",
               "verify_depth": "NM_PROVISION_VERIFY_DEPTH",
               "concurrency": "NM_PROVISION_CONCURRENCY",
               "timeout_s": "NM_PROVISION_TIMEOUT_S",
               "purge_mode": "NM_PROVISION_PURGE_MODE",
               "auto_provision": "NM_PROVISION_AUTO",
               "house_binding": "NM_HOUSE_BINDING",
               "ace_weights": "NM_PROVISION_ACE_WEIGHTS",
               "health_interval_hours": "NM_PROVISION_HEALTH_INTERVAL_HOURS",
               "pins": "NM_PROVISION_PINS",
               "floors": "NM_PROVISION_FLOORS"}
    for key, env in env_map.items():
        raw = (os.environ.get(env) or "").strip()
        if raw:
            cfg[key] = raw
    try:
        cfg["concurrency"] = max(0, int(cfg["concurrency"]))  # 0 = unlimited
    except (TypeError, ValueError):
        cfg["concurrency"] = 1
    for key in ("timeout_s", "health_interval_hours"):
        try:
            cfg[key] = float(cfg[key])
        except (TypeError, ValueError):
            cfg[key] = 0.0
    return cfg


def resolve_names(names: Any = None) -> tuple[list[str], list[str]]:
    """(resolved ids, unknown names). Unknown is NEVER silently filtered.

    Opt-in entries are skipped by install-all: bare ``None`` and the
    ``all``/``everything`` keywords resolve to the default working set
    only. An opt-in entry installs only when named explicitly.
    """
    if names is None:
        return [i for i in ALL_IDS if i not in OPT_IN_IDS], []
    if isinstance(names, str):
        names = names.replace(",", " ").split()
    out: list[str] = []
    unknown: list[str] = []
    for raw in names or []:
        name = str(raw).strip().lower()
        if not name:
            continue
        if name in ("all", "everything"):
            for item in ALL_IDS:
                if item not in out and item not in OPT_IN_IDS:
                    out.append(item)
            continue
        name = _ALIASES.get(name, name)
        if name in ALL_IDS:
            if name not in out:
                out.append(name)
        else:
            unknown.append(str(raw))
    return out, unknown


def registry_rows() -> list[dict[str, Any]]:
    """The unified registry as data (legacy derived + extra entries)."""
    rows = []
    for name in BACKENDS:
        info = _BACKEND_INFO[name]
        rows.append({"id": name, "family": info["family"],
                     "label": info["label"], "size_mb": info["size_mb"],
                     "disk_gb": info["disk_gb"], "ram_gb": info["ram_gb"],
                     "source": "legacy backend (models_provision)",
                     "kind": "legacy", "key_env": [], "status_only": False,
                     "opt_in": False})
    for e in _EXTRA_ENTRIES:
        rows.append({"id": e.id, "family": e.family, "label": e.label,
                     "size_mb": e.size_mb, "disk_gb": e.disk_gb,
                     "ram_gb": e.ram_gb, "source": e.source, "kind": e.kind,
                     "key_env": list(e.key_env),
                     "status_only": e.status_only, "notes": e.notes,
                     "opt_in": e.opt_in})
    return rows


def _floor_override(name: str, disk_gb: float, ram_gb: float):
    raw = _config()["floors"] or ""
    for part in raw.split(","):
        bits = part.split(":")
        if len(bits) == 3 and bits[0].strip() == name:
            try:
                return float(bits[1]), float(bits[2])
            except ValueError:
                pass
    return disk_gb, ram_gb


def _row_for(name: str) -> dict[str, Any]:
    for row in registry_rows():
        if row["id"] == name:
            disk, ram = _floor_override(name, row["disk_gb"], row["ram_gb"])
            return {**row, "disk_gb": disk, "ram_gb": ram}
    raise KeyError(name)


def _detect_any(name: str) -> tuple[bool, str]:
    if name in BACKENDS:
        return _cached_detect(name), ""
    entry = _entry_by_id(name)
    if entry is None:
        return False, "unknown"
    import time as _time
    ttl = float(os.environ.get("NM_PROVISION_DETECT_TTL_S") or _DETECT_TTL_S)
    hit = _DETECT_CACHE.get(name)
    if hit and ttl > 0 and (_time.monotonic() - hit[0]) < ttl:
        return hit[1], ""
    ok, detail = _detect_entry(entry)
    _DETECT_CACHE[name] = (_time.monotonic(), ok)
    return ok, detail


def _gpu_gate_reason(name: str, box: dict[str, Any]) -> str:
    entry = _entry_by_id(name)
    if entry is not None and entry.gpu_vram_gb:
        try:
            info = detect_gpu()
            if info.path == "local" and info.vram_gb >= entry.gpu_vram_gb:
                return ""
            return (f"needs NVIDIA GPU with {entry.gpu_vram_gb} GB VRAM; "
                    f"detected path={info.path} vram={info.vram_gb} GB")
        except Exception as exc:  # noqa: BLE001
            return f"GPU probe failed: {exc}"
    gate = _GATES.get(name)
    if gate is not None:
        ok, reason = gate(box)
        return "" if ok else reason
    return ""


def _names_include_all(names: Any) -> bool:
    """True for a bare plan/provision and for the all/everything keyword."""
    if names is None:
        return True
    if isinstance(names, str):
        names = names.replace(",", " ").split()
    return any(str(n).strip().lower() in ("all", "everything")
               for n in (names or []))


def plan_models(names: Any = None, *, box: dict[str, Any] | None = None,
                force_profile: bool = False) -> dict[str, Any]:
    """Dry-run: per-item source/gate/skip reason + cumulative disk."""
    wanted, unknown = resolve_names(names)
    box = dict(box) if box is not None else _measure_box()
    from ..core.paths import disk_free_gb
    # Disk is measured at the NM_HOME volume; a caller-supplied box
    # (tests) keeps its measured number.
    disk_left = float(box.get("free_disk_gb") or 0) if box.get("free_disk_gb") \
        else disk_free_gb()
    total_ram = float(box.get("total_ram_gb") or 0)
    profile = str(box.get("profile") or detect_profile() or "pc")
    orders = _profile_order(profile)
    gate_mode = "force" if force_profile else _config()["profile_gate"]
    rows, total_mb, to_install = [], 0.0, 0
    for name in wanted:
        row = _row_for(name)
        installed, detail = _detect_any(name)
        action, reason = "install", ""
        if row["status_only"]:
            action, reason = "status", "status only — trains from journals"
        elif installed:
            action, reason = "skip", "already installed"
        elif row["family"] in ("voice-stt", "voice-tts") and name in BACKENDS \
                and name not in orders[row["family"]] and gate_mode != "force":
            action = "skip"
            reason = (f"not in the {profile} profile's order "
                      "(--force / NM_PROVISION_PROFILE_GATE=force overrides)")
        else:
            gate_reason = _gpu_gate_reason(name, box)
            if gate_reason:
                action, reason = "unavailable", gate_reason
            elif total_ram and total_ram < row["ram_gb"]:
                action = "unavailable"
                reason = f"needs {row['ram_gb']} GB RAM; box has {total_ram} GB"
            elif disk_left < max(row["disk_gb"], row["size_mb"] / 1024.0):
                action = "unavailable"
                reason = (f"cumulative disk: needs {row['disk_gb']} GB floor / "
                          f"{row['size_mb'] / 1024:.2f} GB download; "
                          f"{disk_left:.2f} GB left at NM_HOME volume")
            else:
                disk_left -= row["size_mb"] / 1024.0
                total_mb += row["size_mb"]
                to_install += 1
        rows.append({**row, "installed": installed, "action": action,
                     "reason": reason, "detail": detail})
    # Opt-in entries are never in the install totals; they are listed
    # anyway on a bare / all plan so it still shows what exists and
    # what it costs. (Explicitly named opt-in entries are already in
    # `wanted` above; a named plan stays about the names asked for.)
    if _names_include_all(names):
        for name in sorted(OPT_IN_IDS):
            if name in wanted:
                continue
            row = _row_for(name)
            installed, detail = _detect_any(name)
            rows.append({**row, "installed": installed, "action": "opt-in",
                         "reason": ("opt-in — install by explicit name: "
                                    f"/models install {name}"),
                         "detail": detail})
    return {"ok": not unknown and not any(
                r["action"] == "unavailable" for r in rows),
            "box": box, "profile": profile,
            "rows": rows, "unknown": unknown,
            "total_download_mb": total_mb, "to_install": to_install,
            "disk_left_gb": round(disk_left, 2),
            "error": ("unknown backend(s): " + ", ".join(unknown)) if unknown else ""}


def plan_text(plan: dict[str, Any]) -> str:
    lines = ["📦 models — plan (dry-run, nothing installed)"]
    box = plan.get("box") or {}
    lines.append(f"box: {box.get('total_ram_gb', '?')} GB RAM, "
                 f"{box.get('free_disk_gb', '?')} GB disk free, "
                 f"profile {plan.get('profile')}")
    for row in plan.get("rows") or []:
        lines.append(f"• {row['id']}: {row['action']} — {row['label']} "
                     f"({row['size_mb'] / 1024:.2f} GB, {row['source']})"
                     + (f" — {row['reason']}" if row["reason"] else ""))
    lines.append(f"total to download: {plan['total_download_mb'] / 1024:.2f} GB "
                 f"across {plan['to_install']} item(s); "
                 f"disk left after: {plan['disk_left_gb']} GB")
    optin = [r for r in plan.get("rows") or [] if r["action"] == "opt-in"]
    if optin:
        lines.append(f"opt-in (not in the total above — install by explicit "
                     f"name, {len(optin)} item(s), "
                     f"{sum(r['size_mb'] for r in optin) / 1024:.1f} GB nominal):")
        for row in optin:
            state = "installed" if row["installed"] else "missing"
            lines.append(f"• {row['id']}: opt-in, {state} — {row['label']} "
                         f"({row['size_mb'] / 1024:.2f} GB)")
    if plan.get("error"):
        lines.append(plan["error"])
    lines.append("install: `/models install`")
    lines.append("install one: `/models install <name>`")
    return "\n".join(lines)


class _ProvisionLock:
    """Cross-process lock so two /models runs never interleave."""

    def __enter__(self):
        from ..core.filelock import lock_exclusive_nb
        from ..core.paths import nm_home
        home = nm_home()
        home.mkdir(parents=True, exist_ok=True)
        self._fh = open(home / "provisioning.lock", "a+")
        self.acquired = lock_exclusive_nb(self._fh.fileno())
        return self

    def __exit__(self, *exc):
        from ..core.filelock import unlock
        try:
            if getattr(self, "acquired", False):
                unlock(self._fh.fileno())
        finally:
            self._fh.close()
        return False


def _purge_entry_paths(entry: Any, steps: list[str]) -> None:
    """Repair helper: delete a delegate entry's bytes so its installer
    re-fetches instead of short-circuiting on existing files."""
    try:
        from .provisioning_registry import purge_entry as _purge
        rep = _purge(entry)
        steps.append(f"repair: purged — {rep.get('detail')}")
    except Exception as exc:  # noqa: BLE001 - purge failure is a note
        steps.append(f"repair: purge failed ({exc}) — continuing anyway")


_VOSK_MODEL_URL = ("https://alphacephei.com/vosk/models/"
                   "vosk-model-small-en-us-0.15.zip")


def _install_vosk_model(entry: Any, *, repair: bool = False) -> dict[str, Any]:
    """Download + extract the named Vosk model (the stt-vosk runtime's
    model). The zip is fetched through ``core.provision.ensure_resource``
    (resume + validation); extraction is into the registry dest dir."""
    import zipfile

    from ..core.paths import nm_path
    steps: list[str] = []
    dest = nm_path(entry.dest) if entry.dest else nm_path(
        "models/vosk/small-en-us-0.15")
    zip_path = dest.parent / "vosk-model-small-en-us-0.15.zip"
    if repair:
        _purge_entry_paths(entry, steps)
        try:
            zip_path.unlink(missing_ok=True)
        except OSError:
            pass
    if (dest / "final.mdl").is_file() and not repair:
        return _report(True, "already-installed",
                       f"Vosk model present: {dest}", steps)
    try:
        from ..core.provision import ResourceSpec, ensure_resource
        spec = ResourceSpec(
            name="vosk-model-small-en-us-0.15",
            urls=(_VOSK_MODEL_URL,),
            dest=zip_path,
            validate=lambda p: (zipfile.is_zipfile(p)
                                or "not a zip archive"),
        )
        facts = ensure_resource(spec)
        steps.append(f"downloaded {facts.get('bytes', 0) / 1e6:.1f} MB "
                     f"({'already' if facts.get('already') else 'fetched'})")
        dest.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(dest.parent)
        # The zip carries a top-level dir of the same name; flatten it.
        inner = dest.parent / "vosk-model-small-en-us-0.15"
        if inner.is_dir() and inner != dest:
            import shutil as _sh
            if dest.exists():
                _sh.rmtree(dest, ignore_errors=True)
            inner.rename(dest)
        ok = (dest / "final.mdl").is_file()
        return _report(ok, "installed" if ok else "failed",
                       f"Vosk model in {dest}" if ok
                       else "extracted model has no final.mdl", steps)
    except Exception as exc:  # noqa: BLE001 - a failed fetch is a report
        return _report(False, "failed",
                       f"Vosk model download failed: {exc}", steps)


def _delegate_install(name: str, entry: Any, *, context: Any = None,
                      box: dict[str, Any] | None = None,
                      repair: bool = False) -> dict[str, Any]:
    delegate = entry.delegate
    steps: list[str] = []
    try:
        if delegate == "soundfont":
            from ..media.synth_backend import install_soundfont
            path = install_soundfont()
            return _report(True, "installed", f"soundfont installed: {path}", steps)
        if delegate == "facemesh":
            from ..media.facemesh.provision import ensure_mediapipe, ensure_model
            ensure_mediapipe(install=True)
            path = ensure_model(download=True)
            return _report(True, "installed", f"facemesh model: {path}", steps)
        if delegate == "stableanimator":
            from ..media.directed.animator import stableanimator_provision
            result = stableanimator_provision(box=box)
            return _report(bool(result.get("ok")),
                           str(result.get("status") or "failed"),
                           str(result.get("detail") or ""),
                           list(result.get("steps") or []))
        if delegate == "rvc-hubert":
            from ..voice import rvc_models
            if repair:
                _purge_entry_paths(entry, steps)
            path = rvc_models.install_hubert_asset(
                progress=lambda m: steps.append("hubert: " + m))
            return _report(True, "installed", f"HuBERT asset: {path}", steps)
        if delegate == "rvc-miku":
            from ..voice import rvc_models
            if repair:
                _purge_entry_paths(entry, steps)
            path = rvc_models.install_rvc_model(
                "Miku", progress=lambda m: steps.append("miku: " + m))
            return _report(True, "installed", f"Miku voice model: {path}", steps)
        if delegate == "sam":
            from ..media.imggen.mask_provision import _SamInstaller
            from ..media.imggen.masks import mask_status
            if repair:
                _purge_entry_paths(entry, steps)
            installer = _SamInstaller()
            facts = installer.install(mask_status())
            detail = ("SAM ViT-B checkpoint installed"
                      if facts else "SAM checkpoint already present")
            return _report(True, "installed", detail, steps)
        if delegate == "realesrgan":
            from ..media_edit import _model_cache as _mc
            from ..media_edit.upscale import MODELS as _SR_MODELS
            if repair:
                _purge_entry_paths(entry, steps)
            got = []
            for info in _SR_MODELS.values():
                path = _mc.model_path(info["file"], url=info["url"],
                                     size_mb=info["size_mb"])
                got.append(str(path))
            return _report(True, "installed",
                           "Real-ESRGAN weights: " + ", ".join(got), steps)
        if delegate == "vosk-model":
            return _install_vosk_model(entry, repair=repair)
        if delegate == "lipsync":
            from ..media.directed.lipsync import BACKENDS as LS
            from ..media.directed.lipsync import provision_backends
            result = provision_backends(list(LS))
            return _report(bool(result.get("ok")),
                           "installed" if result.get("ok") else "failed",
                           "lip-sync backends provisioned (see steps)",
                           [f"{k}: {v.get('status')}" for k, v in
                            (result.get("backends") or {}).items()])
        if delegate.startswith("voice-fetch:"):
            from ..voice.fetch import fetch_model
            if repair:
                _purge_entry_paths(entry, steps)
                # The fetch cache lives outside NM_HOME purge paths
                # (voice_models/<name> under NM_HOME by default) — clear
                # it directly so snapshot_download re-fetches.
                try:
                    import shutil as _sh

                    from ..voice.fetch import default_cache_dir
                    _sh.rmtree(default_cache_dir(
                        delegate.split(":", 1)[1]), ignore_errors=True)
                    steps.append("repair: cleared voice-fetch cache dir")
                except Exception as exc:  # noqa: BLE001 - best effort
                    steps.append(f"repair: cache clear failed ({exc})")
            path = fetch_model(delegate.split(":", 1)[1])
            return _report(True, "installed", f"{name} weights: {path}", steps)
        if delegate == "comfyui":
            from ..core.paths import nm_path
            dest = nm_path("comfyui")
            if not (dest / "main.py").is_file():
                if not shutil.which("git"):
                    return _report(False, "unavailable",
                                   "git not on PATH — /models git first", steps)
                proc = _run(["git", "clone", "--depth", "1",
                             "https://github.com/comfyanonymous/ComfyUI",
                             str(dest)], timeout=1800)
                steps.append(f"git clone: rc={proc.returncode}")
                if proc.returncode != 0:
                    return _report(False, "failed", "ComfyUI clone failed", steps)
            proc = _run([sys.executable, "-m", "pip", "install", "-q",
                         "-r", str(dest / "requirements.txt")],
                        timeout=1800, cwd=dest)
            steps.append(f"pip requirements: rc={proc.returncode}")
            ok = proc.returncode == 0 and (dest / "main.py").is_file()
            return _report(ok, "installed" if ok else "failed",
                           f"ComfyUI in {dest}", steps)
        if delegate == "fonts":
            from ..media.typography import fontpack
            result = fontpack.ensure_font_pack()
            ok = result.get("status") in ("stocked", "partial")
            return _report(ok, "installed" if ok else "failed",
                           str(result.get("detail") or result), steps)
        if delegate == "house":
            return _provision_house_entry(context=context, box=box,
                                          repair=repair)
    except Exception as exc:  # noqa: BLE001
        return _report(False, "failed", f"{name} delegate failed: {exc}", steps)
    return _report(False, "failed", f"no delegate for {name}", steps)


def _start_house_llama_server(steps: list[str]) -> tuple[bool, str]:
    """GGUF fallback, step 3: start llama-server on the house's
    standard-tier GGUF (brain-qwen3.5-4b) so the provision retry has a
    local model to ping. Returns (ok, detail). A healthy server already
    owning the port counts as started — the manager says so itself.
    A start that cannot be done safely (no binary, no weights, port
    held by a foreign process) reports the wall instead of pretending.
    """
    try:
        from ..core.paths import nm_path
        from ..llm.local_server import GGUFServerManager, find_gguf
        dest = nm_path("models/brain/qwen3.5-4b")
        gguf = find_gguf("qwen3.5-4b", dest)
        if not gguf:
            return False, (f"no Qwen3.5-4B GGUF under {dest} — install "
                           "brain-qwen3.5-4b first, then start llama-server "
                           "on it manually")
        mgr = GGUFServerManager(cache_dir=str(dest))
        diag = mgr.start(gguf)
        steps.append(f"llama-server start: ok={diag.ok} — "
                     f"{'; '.join(diag.hints or diag.problems) or diag.url}")
        if diag.ok:
            return True, (f"llama-server serving at {diag.url or mgr.base_url} "
                          f"(pid {diag.pid or '?'})")
        problems = "; ".join(diag.problems) or "unknown start failure"
        hints = "; ".join(diag.hints)
        return False, (f"llama-server would not start: {problems}"
                       + (f" — {hints}" if hints else ""))
    except Exception as exc:  # noqa: BLE001 - a failed start is a report
        return False, f"llama-server start failed: {exc}"


def _provision_house_entry(*, context: Any = None,
                           box: dict[str, Any] | None = None,
                           repair: bool = False) -> dict[str, Any]:
    """House actually provisions: per-role local models first (through
    the registry), then assign + ping-verify from answering models;
    when nothing answers, pull an Ollama model (or start llama-server
    on the local GGUF) and retry — never just report the empty roster.
    """
    steps: list[str] = []
    try:
        from ..agents.partner.runtime_meta import (
            DevonHouseProvisioner,
            _literary_house,
            _provision_house,
        )
        from ..books.literary_house import LiteraryHouse
        # 1. The house's per-role local models, through the registry
        # first: the small tier's 0.6B + the standard tier's 4B GGUFs
        # (strong tier keeps the broker/provider default; Qwen4 is the
        # opt-in alternative, selected per role via
        # NM_LITERARY_MODEL_<ROLE> — never installed here unasked).
        role_models = sorted({m for m in LiteraryHouse.ROLE_MODELS.values()
                              if m})
        for name in ["llama-server", *role_models]:
            entry = _entry_by_id(name)
            rep = _install_entry(entry, run=_run, pip_install=_pip,
                                 repair=repair)
            steps.append(f"{name}: {rep.get('status')} — {rep.get('detail')}")
        house = _literary_house(context)
        adapter = DevonHouseProvisioner(context)
        report = _provision_house(house, adapter)
        ok_count = int((report.get("summary") or {}).get("ok") or 0)
        total = int((report.get("summary") or {}).get("personas") or 0)
        if ok_count:
            return _report(True, "installed",
                           f"house provisioned: {ok_count}/{total} roles verified",
                           steps + list(adapter.notes))
        steps.append("nothing answering — provisioning a local model for the house")
        # 2. Ollama pull when the server is reachable.
        pulled = _install_entry(_entry_by_id("ollama-model"), run=_run,
                                pip_install=_pip)
        steps.append(f"ollama-model: {pulled.get('status')} — {pulled.get('detail')}")
        if pulled.get("ok"):
            adapter2 = DevonHouseProvisioner(context)
            report = _provision_house(house, adapter2)
            ok_count = int((report.get("summary") or {}).get("ok") or 0)
            if ok_count:
                return _report(True, "installed",
                               f"house provisioned after Ollama pull: "
                               f"{ok_count}/{total} roles verified", steps)
        # 3. Local GGUF + llama-server: actually START the server this
        # time (the old code provisioned the weights and then told the
        # owner to start it by hand), then retry the provision.
        started, start_detail = _start_house_llama_server(steps)
        steps.append(f"llama-server: {start_detail}")
        if started:
            adapter3 = DevonHouseProvisioner(context)
            report = _provision_house(house, adapter3)
            ok_count = int((report.get("summary") or {}).get("ok") or 0)
            if ok_count:
                return _report(True, "installed",
                               f"house provisioned after llama-server start: "
                               f"{ok_count}/{total} roles verified", steps)
        return _report(False, "unavailable",
                       "house: no answering model yet — " + start_detail +
                       "; start llama-server on the GGUF (or Ollama) and "
                       "re-run `/model house`",
                       steps)
    except Exception as exc:  # noqa: BLE001
        return _report(False, "failed", f"house provision failed: {exc}", steps)


def _install_any(name: str, box: dict[str, Any], *, context: Any = None,
                 force: bool = False, repair: bool = False) -> dict[str, Any]:
    if name in BACKENDS:
        result = _provision_legacy([name], box=box, force=force,
                                   repair=repair)
        return (result.get("backends") or {}).get(
            name, _report(False, "failed", f"no report for {name}"))
    entry = _entry_by_id(name)
    if entry.status_only:
        return _report(True, "status", "status only — trains from journals")
    if entry.kind == "delegate":
        return _delegate_install(name, entry, context=context, box=box,
                                 repair=repair)
    return _install_entry(entry, run=_run, pip_install=_pip,
                          timeout=_config()["timeout_s"], repair=repair)


def _verdict(reports: dict[str, dict[str, Any]]) -> tuple[bool, str]:
    counts: dict[str, int] = {}
    for rep in reports.values():
        counts[rep.get("status", "?")] = counts.get(rep.get("status", "?"), 0) + 1
    bad = sum(counts.get(s, 0) for s in ("failed", "unavailable"))
    skipped = counts.get("skipped", 0)
    ok = bad == 0
    parts = ", ".join(f"{n} {s}" for s, n in sorted(counts.items()))
    verdict = f"verdict: {'OK' if ok else 'INCOMPLETE'} — {parts}"
    if skipped:
        verdict += " (skipped = profile gate; force overrides)"
    if counts.get("unavailable"):
        verdict += " (unavailable = hardware/disk floor on this box, named per item)"
    return ok, verdict


def provision_models(backends: Any = None, *,
                     box: dict[str, Any] | None = None,
                     force: bool = False, repair: bool = False,
                     context: Any = None, progress: Any = None,
                     cancel: Any = None) -> dict[str, Any]:
    """Install the named items (default: EVERYTHING in the registry).

    ``force`` overrides the profile gate and reinstalls present items;
    ``repair`` reinstalls corrupt/partial items (detector-failing).
    Locked against concurrent runs; ``progress(name, rep)`` and a
    ``cancel`` callable/event are honoured between items.
    """
    wanted, unknown = resolve_names(backends)
    box = dict(box) if box is not None else _measure_box()
    if unknown:
        return {"ok": False, "box": box, "backends": {},
                "learners": learner_status(),
                "error": "unknown backend(s): " + ", ".join(unknown)
                         + " — names are: " + ", ".join(ALL_IDS),
                "verdict": "verdict: INCOMPLETE — unknown name(s), nothing installed"}
    plan = plan_models(wanted, box=box, force_profile=force)
    plan_by_id = {r["id"]: r for r in plan["rows"]}
    reports: dict[str, dict[str, Any]] = {}
    with _ProvisionLock() as lock:
        if not lock.acquired:
            return {"ok": False, "box": box, "backends": {},
                    "learners": learner_status(),
                    "error": "another provisioning run holds the lock",
                    "verdict": "verdict: INCOMPLETE — locked by a concurrent run"}
        # Legacy character batch keeps its delegate shape.
        legacy = [n for n in wanted if n in BACKENDS]
        extra = [n for n in wanted if n not in BACKENDS]
        # Plan-gated legacy items are reported by the legacy engine
        # itself (profile/floor/gate); extra items use the plan.
        if legacy:
            legacy_result = _provision_legacy(legacy, box=box, force=force,
                                              repair=repair)
            reports.update(legacy_result.get("backends") or {})
            for name in legacy:
                if progress:
                    progress(name, reports.get(name) or {})
        def _one_extra(name: str) -> tuple[str, dict[str, Any]]:
            if cancel is not None and (cancel() if callable(cancel)
                                       else cancel.is_set()):
                return name, _report(False, "cancelled",
                                     "cancelled by operator")
            row = plan_by_id[name]
            if row["action"] == "skip" and not force and not repair:
                rep = _report(True, "already-installed",
                              f"{name} already installed")
            elif row["action"] == "status":
                rep = _report(True, "status", row["reason"])
            elif row["action"] == "unavailable" and not force:
                rep = _report(False, "unavailable", row["reason"])
            else:
                rep = _install_any(name, box, context=context, force=force,
                                   repair=repair)
                _invalidate_detect_cache(name)
            return name, rep

        concurrency = int(_config()["concurrency"])
        if concurrency == 1 or len(extra) <= 1:
            for name in extra:
                _n, rep = _one_extra(name)
                reports[_n] = rep
                if progress:
                    progress(_n, rep)
        else:
            # Independent extra items in parallel; 0 = unlimited.
            from concurrent.futures import as_completed

            from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
            workers = len(extra) if concurrency == 0 else concurrency
            with ThreadPoolExecutor(max_workers=workers, work_kind="io") as pool:  # model downloads/install io
                futures = [pool.submit(_one_extra, n) for n in extra]
                for fut in as_completed(futures):
                    _n, rep = fut.result()
                    reports[_n] = rep
                    if progress:
                        progress(_n, rep)
    ok, verdict = _verdict(reports)
    return {"ok": ok, "box": box, "backends": reports,
            "learners": learner_status(), "verdict": verdict,
            "plan": plan}


def verify_models(names: Any = None, *, depth: str | None = None,
                  box: dict[str, Any] | None = None) -> dict[str, Any]:
    wanted, unknown = resolve_names(names)
    depth = depth or _config()["verify_depth"]
    reports = {}
    for name in wanted:
        if name in BACKENDS:
            installed = _cached_detect(name)
            detail = "detector (module+weights)" if installed else "not installed"
            if installed and depth in ("smoke", "full") and name in _ENGINE_INSTALL:
                warm = _env_variant_warm(name, _ENGINE_INSTALL[name].get("warm") or "")
                if warm:
                    proc = _run([sys.executable, "-c", warm], timeout=900)
                    ok = proc.returncode == 0
                    reports[name] = _report(ok, "verified" if ok else "failed",
                                            f"smoke {'passed' if ok else 'failed'}")
                    continue
            reports[name] = _report(installed,
                                    "verified" if installed else "missing", detail)
        else:
            reports[name] = _verify_entry(_entry_by_id(name), run=_run, depth=depth)
    ok, verdict = _verdict({k: {**v, "ok": v["ok"]} for k, v in reports.items()})
    ok = all(r["ok"] for r in reports.values()) and not unknown
    return {"ok": ok, "backends": reports, "unknown": unknown,
            "verdict": verdict.replace("INCOMPLETE", "INCOMPLETE")}


_LEGACY_PURGE_PATHS = {
    "sd15": ("imggen",), "ace-step": ("ACE-Step-1.5", "models/acestep-1.5"),
    "trellis": ("trellis",), "unirig": ("unirig",),
    "madmom": ("dj/madmom-venv",),
    "piper": ("models/piper-voices", "voice_models/piper"),
}


def purge_models(names: Any = None, *, mode: str | None = None) -> dict[str, Any]:
    """Uninstall/purge: bytes under NM_HOME (+ orphan .part sweep)."""
    wanted, unknown = resolve_names(names)
    mode = mode or _config()["purge_mode"]
    reports = {}
    with _ProvisionLock() as lock:
        if not lock.acquired:
            return {"ok": False, "backends": {},
                    "error": "another provisioning run holds the lock"}
        for name in wanted:
            if mode == "rows":
                reports[name] = _report(True, "purged",
                                        "rows-only mode: bytes kept by config")
                continue
            if name in BACKENDS:
                from .provisioning_registry import ProvisionEntry
                fake = ProvisionEntry(
                    id=name, family="", label=name,
                    purge_paths=_LEGACY_PURGE_PATHS.get(name, ()))
                reports[name] = _purge_entry(fake)
                if name == "piper":
                    voice = _piper_voice_path()
                    if voice.is_file():
                        voice.unlink()
                        Path(str(voice) + ".json").unlink(missing_ok=True)
                        reports[name]["detail"] += f"; removed voice {voice}"
            else:
                reports[name] = _purge_entry(_entry_by_id(name))
            _invalidate_detect_cache(name)
    return {"ok": not unknown, "backends": reports, "unknown": unknown}


def update_report(names: Any = None) -> dict[str, Any]:
    """Drift report: installed vs registry expectation, key health, disk."""
    wanted, unknown = resolve_names(names)
    rows = []
    for name in wanted:
        row = _row_for(name)
        installed, detail = _detect_any(name)
        drift = ""
        if installed and row["size_mb"]:
            drift = "present (size is nominal; verify for smoke proof)"
        elif not installed and not row["status_only"]:
            drift = "missing — /models install " + name
        rows.append({**row, "installed": installed, "detail": detail,
                     "drift": drift})
    from ..core.paths import disk_free_gb, nm_home
    return {"ok": not unknown, "rows": rows, "unknown": unknown,
            "disk_free_gb": round(disk_free_gb(), 2),
            "nm_home": str(nm_home()), "keys": key_health()}


def key_health() -> list[dict[str, Any]]:
    """Per-service key presence (never values) for the provision registry."""
    try:
        from ..accounts.provisioning import PROVISION_REGISTRY
        return [{"service": svc.id, "display": svc.display,
                 "env_keys": list(svc.env_keys),
                 "present": any(os.environ.get(k) for k in svc.env_keys),
                 "validator": svc.validator or ""}
                for svc in PROVISION_REGISTRY.values()]
    except Exception as exc:  # noqa: BLE001
        return [{"service": "?", "display": f"registry unavailable: {exc}",
                 "env_keys": [], "present": False, "validator": ""}]


def status_rows(names: Any = None) -> list[dict[str, Any]]:
    wanted, _unknown = resolve_names(names)
    rows = []
    for name in wanted:
        row = _row_for(name)
        installed, detail = _detect_any(name)
        rows.append({**row, "installed": installed, "detail": detail})
    return rows


def full_status_text(names: Any = None) -> str:
    rows = status_rows(names)
    box = _measure_box()
    lines = ["📦 models — status (unified registry)",
             f"box: {box.get('total_ram_gb', '?')} GB RAM, "
             f"{box.get('free_disk_gb', '?')} GB disk free, "
             f"profile {box.get('profile') or '?'}"]
    total = sum(r["size_mb"] for r in rows)
    have = sum(r["size_mb"] for r in rows if r["installed"])
    for row in rows:
        state = "installed" if row["installed"] else "missing"
        opt = " (opt-in — install by explicit name)" if row.get("opt_in") else ""
        lines.append(f"• {row['id']}: {state}{opt} — {row['label']} "
                     f"({row['size_mb'] / 1024:.2f} GB)"
                     + (f" — {row['detail']}" if row["detail"] else ""))
    lines.append(f"registry total: {total / 1024:.1f} GB nominal; "
                 f"installed: {have / 1024:.1f} GB nominal")
    lines.append("plan: `/models plan`")
    lines.append("install all missing: `/models install`")
    lines.append("verify: `/models verify`")
    return "\n".join(lines)


def ensure_provisioning_job(scheduler: Any) -> list[dict[str, Any]]:
    """Housekeeping beat: key validation / drift / disk accounting."""
    hours = _config()["health_interval_hours"]
    name = "provisioning health"
    have = {j.get("name") for j in scheduler.list_jobs()}
    if hours <= 0:
        return [{"name": name, "scheduled": False,
                 "detail": "disabled (NM_PROVISION_HEALTH_INTERVAL_HOURS=0)"}]
    if name in have:
        return [{"name": name, "already_scheduled": True}]
    spec = f"every {max(1, int(hours))}h" if hours >= 1 else "every 1h"
    job = scheduler.add(name, spec, "tool",
                        {"tool": "__provisioning_tick__", "args": {}},
                        routine=True, overlap_policy="skip")
    return [{"name": name, "scheduled": True, "job_id": job.get("id")}]


def provisioning_tick() -> dict[str, Any]:
    """The routine tick body: drift + key health + disk, no installs."""
    report = update_report()
    missing = [r["id"] for r in report["rows"]
               if not r["installed"] and not r["status_only"]]
    dead_keys = [k["service"] for k in report["keys"] if not k["present"]]
    return {"ok": True, "missing": missing, "keys_missing": dead_keys,
            "disk_free_gb": report["disk_free_gb"],
            "detail": f"{len(missing)} missing, {len(dead_keys)} key(s) absent, "
                      f"{report['disk_free_gb']} GB free at NM_HOME"}


def register(registry: Any) -> None:
    """Brain tools: Devon provisions herself (capability-gated)."""
    from ..core.policy import Capability

    @registry.register(
        "provisioning_status",
        description="Unified provisioning status: every model/backend/"
                    "binary in the registry, installed or missing, sizes, "
                    "disk. Use before installing anything.",
        capability=Capability.SYS_CONFIG)
    def provisioning_status(names: str = "") -> dict[str, Any]:
        return {"ok": True, "report": full_status_text(names or None),
                "rows": status_rows(names or None)}

    @registry.register(
        "provisioning_plan",
        description="Dry-run provisioning plan: per-item source, gate/skip "
                    "reasons, cumulative disk at NM_HOME, total GB.",
        capability=Capability.SYS_CONFIG)
    def provisioning_plan(names: str = "") -> dict[str, Any]:
        plan = plan_models(names or None)
        return {"ok": plan["ok"], "report": plan_text(plan), "plan": plan}

    @registry.register(
        "provisioning_install",
        description="Install missing models/backends/binaries (default: "
                    "everything in the unified registry; or named items). "
                    "force=true overrides profile gate/reinstalls.",
        capability=Capability.EXEC_INSTALL)
    def provisioning_install(names: str = "", force: bool = False) -> dict[str, Any]:
        result = provision_models(names or None, force=force)
        return {"ok": result["ok"], "report": models_report_text(result),
                "verdict": result.get("verdict", "")}

    @registry.register(
        "provisioning_verify",
        description="Verify installed items with real smoke probes "
                    "(depth quick|smoke|full).",
        capability=Capability.SYS_CONFIG)
    def provisioning_verify(names: str = "", depth: str = "") -> dict[str, Any]:
        result = verify_models(names or None, depth=depth or None)
        return {"ok": result["ok"], "backends": result["backends"],
                "verdict": result["verdict"]}

    @registry.register(
        "provisioning_key_health",
        description="Which provisionable services have keys present "
                    "(presence only, never values).",
        capability=Capability.SYS_CONFIG)
    def provisioning_key_health() -> dict[str, Any]:
        return {"ok": True, "keys": key_health()}

    @registry.register(
        "__provisioning_tick__",
        description="Scheduler-internal provisioning health tick.",
        capability=Capability.SYS_CONFIG)
    def __provisioning_tick__() -> dict[str, Any]:
        return provisioning_tick()
