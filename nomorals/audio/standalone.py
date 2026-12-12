"""Standalone status for the audio package — honest backend report.

One call answers: what can this box actually do with audio right
now, what is missing, and exactly how to fix each missing piece.
Nothing here guesses: a backend is ``present`` only when the binary
is on PATH or the module imports; every missing backend names the
capability it gates and the install/config fix. The pure-Python
core (DSP, fingerprint, melodic, soundscapes, edit) needs none of
them — WAV in, WAV out, stdlib only — so ``core_ready`` is true
even on a bare box, and the report says which surfaces degrade
instead of pretending they work.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
from typing import Any

from .caps import effective_caps

__all__ = ["audio_status", "format_audio_status"]


def _module_present(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:  # noqa: BLE001 - a broken finder is "missing"
        return False


def _backends() -> dict[str, dict[str, Any]]:
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    numpy = _module_present("numpy")
    whisper = _module_present("faster_whisper")
    pyannote = _module_present("pyannote.audio")
    audd = bool(os.environ.get("AUDD_API_TOKEN", "").strip())
    return {
        "ffmpeg": {
            "present": bool(ffmpeg), "path": ffmpeg or "",
            "gates": "decoding non-WAV audio (mp3/ogg/m4a), "
                     "ffmpeg enhance engine, splice/normalize renders",
            "fix": "install ffmpeg and put it on PATH "
                   "(Windows: winget install Gyan.FFmpeg)",
        },
        "ffprobe": {
            "present": bool(ffprobe), "path": ffprobe or "",
            "gates": "duration probing of non-WAV files",
            "fix": "ships with ffmpeg — install ffmpeg",
        },
        "numpy": {
            "present": numpy, "path": "",
            "gates": "fast FFT paths (localmax peaks, spectral gate, "
                     "reverb convolution); pure-Python fallback works",
            "fix": "pip install numpy",
        },
        "faster_whisper": {
            "present": whisper, "path": "",
            "gates": "transcript editing / filler removal from raw "
                     "audio (word-timed STT); passing words= works "
                     "without it",
            "fix": "pip install faster-whisper",
        },
        "pyannote": {
            "present": pyannote, "path": "",
            "gates": "speaker diarization in the voice pipeline",
            "fix": "pip install pyannote.audio",
        },
        "audd": {
            "present": audd, "path": "",
            "gates": "external commercial-catalogue song recognition "
                     "(local fingerprint + melodic work without it)",
            "fix": "set AUDD_API_TOKEN (https://dashboard.audd.io)",
        },
    }


def audio_status() -> dict[str, Any]:
    """Full honest status: backends, engines, effective caps."""
    backends = _backends()
    from .dsp import CHAIN_PRESETS, EFFECTS
    from .edit import EFFECTS_NAMES

    engines = {
        "dsp_effects": sorted(EFFECTS),
        "fx_names": list(EFFECTS_NAMES),
        "chain_presets": sorted(CHAIN_PRESETS),
        "fingerprint": "constellation hashes + local catalog "
                       "(nomorals.audio.fingerprint)",
        "melodic": "melody extraction + catalog hypotheses, "
                   "hum/cover intake (nomorals.audio.melodic)",
        "edit": "enhance / fx / silences / fillers / transcript-edit "
                "/ duck (nomorals.audio.edit)",
        "analysis": "analyze + understand_audio "
                    "(nomorals.audio.fingerprint/understanding)",
        "soundscapes": "generative renders "
                       "(nomorals.audio.soundscapes)",
        "benchmarks": "songrecon_bench + melodic_bench, fixture-"
                      "scope, via the audio_standalone brain tool",
    }
    missing = [name for name, b in backends.items()
               if not b["present"]]
    return {
        "ok": True,
        # The stdlib core always works; missing backends degrade
        # named surfaces, they do not take the package down.
        "core_ready": True,
        "backends": backends,
        "missing": missing,
        "engines": engines,
        "caps": effective_caps(),
        "note": ("core DSP/fingerprint/melodic/edit/soundscapes run "
                 "on stdlib alone; missing backends degrade only "
                 "the surfaces named in their 'gates' field"),
    }


def format_audio_status(status: dict[str, Any] | None = None) -> str:
    """Human-readable status block for chat/CLI surfaces."""
    st = status or audio_status()
    lines = ["🎧 audio standalone status",
             f"core ready: {st['core_ready']} (stdlib DSP/fingerprint/"
             "melodic/edit/soundscapes)"]
    for name, b in st["backends"].items():
        mark = "✅" if b["present"] else "❌"
        lines.append(f"{mark} {name}"
                     + (f" ({b['path']})" if b["path"] else ""))
        if not b["present"]:
            lines.append(f"   gates: {b['gates']}")
            lines.append(f"   fix: {b['fix']}")
    capped = {k: v for k, v in st["caps"].items()
              if not v["unlimited"] and v["value"] != "site_default"}
    lines.append("caps: all unlimited"
                 if not capped else
                 "finite caps: " + ", ".join(
                     f"{k}={v['value']} ({v['env']})"
                     for k, v in capped.items()))
    return "\n".join(lines)
