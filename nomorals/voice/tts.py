"""Universal TTS: swappable free/open-source neural backends, one interface.

Port of the owner's universal_tts.py (from the main branch upload),
integrated with the framework:

- Backends: **Chatterbox** (best free cloning — MIT, blind-test
  winner vs ElevenLabs, 23 languages, native ``[laugh]``/``[chuckle]``/
  ``[cough]`` tags on Turbo/Nano, Nano runs 3× realtime on CPU),
  **F5-TTS** (highest-fidelity single-shot cloning — MIT code but
  CC-BY-NC pretrained checkpoints), **OmniVoice** (600+ languages,
  Apache-2.0, RTF 0.025), **Qwen3-TTS** (expressive Apache-2.0,
  native ``[laugh]``/``[sigh]`` tags, 0.6B CPU-friendly), **Bark**
  (best tag/non-speech support), **XTTS v2** (best cloning quality,
  NON-COMMERCIAL CPML license), **Kokoro** (lightest, CPU-friendly,
  Apache-2.0 — commercial OK), **Piper** (best on-device phone TTS,
  ONNX/CPU, MIT), **CosyVoice** (multilingual + instruction-driven
  paralinguistics: laughter, breaths, emphasis — MIT, fetched from
  HuggingFace), **Orpheus** (LLM-class expressivity, native
  ``<laugh>``/``<sigh>``/``<cough>`` tags, zero-shot cloning —
  Apache-2.0), **Dia** (nari-labs dialogue model, native ``(laughs)``
  / ``(coughs)`` / ``(sneezes)`` non-verbals — Apache-2.0, GPU-only),
  **hf-endpoint** (Fish Audio S2 via HF serverless, no local weights),
  **system** (the OS's own speech service — ``say``/``espeak-ng``/
  PowerShell System.Speech — pure stdlib, zero pip packages, dead-last
  fallback so the module works with nothing installed).
  Each is lazy-imported; nothing breaks when a backend is not installed.
- A tag system for emotion / pauses / non-speech sounds that the AI can
  use directly in its own text: [happy] [whisper] [laughs] [pause:300] …
- The **director** (``nomorals/voice/director.py``) turns plain text
  into a performance script — 30 vocal bursts (laughs, giggles, coughs,
  sneezes, sighs, gasps, yawns, whistles, …), 53 emotion tags, fillers,
  stutters, pauses, emphasis, pacing — and each backend renders the
  canonical markup in its own native vocabulary. ``UniversalTTS.perform()``
  is the one-call path: text in, human-sounding wav out.
- Voice profiles persisted to disk. Clone operations are audit-logged.
  Multiple reference samples per voice are blended where the backend
  supports it (XTTS averages the embeddings).
- A mood bridge: the partner's mood system maps straight into tags.
- Pure-stdlib WAV writing (no scipy); numpy is only touched by the
  backends themselves, never at import time.

Install one backend on the phone:
    pip install piper-tts                          # Piper (CPU, MIT)
    python -m piper.download_voices en_US-lessac-medium
    # — or on Termux, where piper-tts's espeak-ng phonemizer build can
    #   fight you, the battle-tested path (used by Termux voice bots in
    #   production, e.g. aleksbuss/termux-voice-bot):
    #   1. prebuilt aarch64 piper binary from rhasspy/piper releases
    #      (piper_linux_aarch64.tar.gz), plus
    #   2. nm voice fetch --backend piper --voice en_US-lessac-medium
    #      (pulls .onnx + .onnx.json from huggingface.co/rhasspy/piper-voices
    #      into PIPER_VOICES_DIR)
    #   — or the one-click wrapper: pip install termux-tts && termux-tts install
    pip install kokoro                             # Kokoro (CPU)
    pip install chatterbox-tts                     # Chatterbox (MIT)
    pip install qwen-tts                           # Qwen3-TTS (0.6B)
    pip install f5-tts                             # F5-TTS (needs ref clip)
    pip install TTS                                # XTTS v2
    pip install cosyvoice                          # CosyVoice
    pip install orpheus-speech                     # Orpheus (GPU)
    pip install omnivoice                          # OmniVoice (GPU)
    pip install git+https://github.com/suno-ai/bark.git   # Bark
    nm voice fetch --backend cosyvoice              # pull the weights
"""
from __future__ import annotations

import importlib.util
import json
import logging
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import wave
from array import array
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, List, Optional

from .director import CANONICAL_BURSTS
from ..core.text import safe_filename
from .failures import record_failure
from .lifecycle import LifecyclePolicy, ModelLifecycleManager
from .model_files import validate_model_file, validate_reference_audio

_log = logging.getLogger(__name__)


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> None:
    """Record one voice outcome into department learning.

    Success AND failure both teach under their true label via the
    shared contract (``core.department_learning``); lazy import,
    fail-open, never blocks or breaks synthesis.
    """
    try:
        from ..core.department_learning import record_outcome as _shared

        _shared("voice", action, success, detail=detail,
                latency_ms=latency_ms, status=status)
    except Exception:  # noqa: BLE001 — learning never breaks work
        pass

__all__ = [
    "VoiceProfile",
    "VoiceLibrary",
    "Segment",
    "TagProcessor",
    "mood_to_tagged_text",
    "available_backends",
    "select_backends",
    "BACKEND_CAPABILITIES",
    "probe_reference_audio",
    "voice_print",
    "voice_print_distance",
    "UniversalTTS",
    "write_wav",
]

# ----------------------------------------------------
# VOICE PROFILE
# ----------------------------------------------------


@dataclass
class VoiceProfile:
    """A voice you can generate speech in.

    ``reference_audio_path`` is only needed for cloning backends (XTTS);
    Bark/Kokoro use built-in preset voices instead.
    Clone operations are audit-logged (voice name, timestamp, backend).
    """

    name: str
    reference_audio_path: Optional[str] = None
    preset_id: Optional[str] = None   # for Bark/Kokoro built-in voices
    language: str = "en"
    description: str = ""
    #: Transcript of the reference clip. Zero-shot backends (CosyVoice)
    #: need it to clone; XTTS does not.
    prompt_text: str = ""
    #: Which backend family cloned/provides this voice ("xtts",
    #: "chatterbox", "piper", …). Recorded at clone/upload time; the
    #: engine uses it to enforce audience licensing — an XTTS-cloned
    #: voice may only serve the private audience, structurally.
    backend: str = ""
    #: Extra reference clips for the same voice. Cloning backends that
    #: accept several samples (XTTS averages the speaker embeddings)
    #: blend them; single-sample backends use the first clip.
    extra_samples: list = field(default_factory=list)
    #: Acoustic voice-print of the reference clip, computed at upload by
    #: :func:`voice_print` — mean F0, spectral centroid, ZCR, energy,
    #: plus a clone-quality verdict. Powers ``/voice match`` and the
    #: clone-time quality gate. Empty for preset (non-cloned) voices.
    voice_print: dict = field(default_factory=dict)
    #: Ingest validation record for the reference clip, written by
    #: :func:`validate_reference_audio` at upload (Wave 3b): sniffed
    #: format, byte size, SHA-256, parsed rate/channels/duration.
    #: Empty for profiles registered without a validated ingest.
    ingest: dict = field(default_factory=dict)

    def validate_for_cloning(self, backend: str = "unknown") -> None:
        """Validate voice for cloning (audit-logged, no consent gate)."""
        self.audit_clone(backend)

    def audit_clone(self, backend: str) -> None:
        """Log a voice-clone operation for the owner's audit trail."""
        from ..core.logging_setup import get_logger
        _log = get_logger(__name__)
        from datetime import datetime, timezone
        _log.info(
            "voice clone initiated: name=%s backend=%s time=%s",
            self.name, backend,
            datetime.now(timezone.utc).isoformat(),
        )

    @property
    def reference_audios(self) -> list[str]:
        """All reference clips: the primary plus any extra samples."""
        auds = ([self.reference_audio_path]
                if self.reference_audio_path else [])
        auds.extend(a for a in self.extra_samples if a)
        return auds

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "reference_audio_path": self.reference_audio_path,
            "preset_id": self.preset_id,
            "language": self.language,
            "description": self.description,
            "prompt_text": self.prompt_text,
            "backend": self.backend,
            "extra_samples": list(self.extra_samples),
            "voice_print": dict(self.voice_print or {}),
            "ingest": dict(self.ingest or {}),
        }


class VoiceLibrary:
    """Upload/register/manage voice profiles, persisted to disk."""

    def __init__(self, storage_dir: str) -> None:
        self.storage_dir = str(storage_dir)
        os.makedirs(self.storage_dir, exist_ok=True)
        self.profiles: dict[str, VoiceProfile] = {}
        self._load_index()

    def _index_path(self) -> str:
        return os.path.join(self.storage_dir, "index.json")

    def _load_index(self) -> None:
        path = self._index_path()
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    raw = json.load(fh)
                self.profiles = {
                    k: VoiceProfile(**{
                        key: value for key, value in v.items()
                        if key in VoiceProfile.__dataclass_fields__
                    })
                    for k, v in (raw or {}).items()
                }
            except (OSError, ValueError, TypeError):
                self.profiles = {}

    def _save_index(self) -> None:
        try:
            with open(self._index_path(), "w", encoding="utf-8") as fh:
                json.dump(
                    {k: v.to_dict() for k, v in self.profiles.items()},
                    fh, indent=2)
        except OSError as e:
            _log.warning("could not persist voice profile index: %s", e)

    def upload_voice(self, name: str, audio_file_path: str,
                     language: str = "en",
                     preset_id: Optional[str] = None,
                     description: str = "",
                     backend: str = "") -> VoiceProfile:
        """Register a reference clip.  Copies it into managed storage.

        ``backend`` records which backend family this voice was cloned
        for (e.g. "xtts", "chatterbox") — the engine enforces audience
        licensing from it.

        The clip is validated BEFORE the copy (:mod:`.model_files`):
        a malformed file — video bytes, a truncated WAV, an empty or
        oversized file — is refused with a coded
        :class:`~.model_files.ModelFileError` and never enters
        managed storage. The validation record lands on the profile
        as ``ingest``.
        """
        info = validate_reference_audio(audio_file_path)
        # Only the on-disk name is sanitised (a voice named "a:b" or
        # "my/voice" must not raise OSError on Windows); the profile's
        # display name stays exactly as given.
        dest = os.path.join(self.storage_dir,
                            f"{safe_filename(name, fallback='voice')}.wav")
        try:
            shutil.copy(audio_file_path, dest)
        except OSError as exc:
            raise ValueError(f"cannot copy voice sample: {exc}") from exc
        profile = VoiceProfile(
            name=name,
            reference_audio_path=dest,
            preset_id=preset_id,
            language=language,
            description=description,
            backend=(backend or "").lower(),
            ingest=info.to_dict(),
        )
        # acoustic voice-print at upload: quality verdict + matching basis
        try:
            vp = voice_print(dest)
            if vp.get("ok"):
                profile.voice_print = vp
        except Exception:  # noqa: BLE001 - the print is a bonus
            _log.debug("voice_print failed at upload", exc_info=True)
        self.profiles[name] = profile
        self._save_index()
        return profile

    def register_preset(self, name: str, preset_id: str,
                        language: str = "en",
                        description: str = "",
                        backend: str = "") -> VoiceProfile:
        """Register a built-in preset voice (no reference audio).

        ``backend`` records which backend family the preset belongs to
        (e.g. "kokoro", "piper") for audience-license enforcement.
        """
        profile = VoiceProfile(
            name=name, preset_id=preset_id, language=language,
            description=description, backend=(backend or "").lower())
        self.profiles[name] = profile
        self._save_index()
        return profile

    def add_sample(self, name: str, audio_file_path: str) -> VoiceProfile:
        """Attach an extra reference clip to a voice.

        Cloning backends that accept several samples (XTTS) blend them
        for a more stable clone; single-sample backends ignore extras.
        The consent gate still applies to every clip.
        """
        profile = self.profiles.get(name)
        if profile is None:
            raise KeyError(f"unknown voice profile {name!r}")
        # same ingest gate as upload_voice: validated before copy
        validate_reference_audio(audio_file_path)
        n = len(profile.extra_samples) + 1
        dest = os.path.join(
            self.storage_dir,
            f"{safe_filename(name, fallback='voice')}_sample{n}.wav")
        try:
            shutil.copy(audio_file_path, dest)
        except OSError as exc:
            raise ValueError(f"cannot copy voice sample: {exc}") from exc
        profile.extra_samples.append(dest)
        self._save_index()
        return profile

    def set_transcript(self, name: str, transcript: str) -> VoiceProfile:
        """Set/replace the prompt transcript of a voice's reference clip.

        Zero-shot backends (CosyVoice, Dia voice-clone) need the exact
        words spoken in the reference audio to clone well.
        """
        profile = self.profiles.get(name)
        if profile is None:
            raise KeyError(f"unknown voice profile {name!r}")
        profile.prompt_text = (transcript or "").strip()
        self._save_index()
        return profile

    def remove(self, name: str) -> bool:
        profile = self.profiles.pop(name, None)
        if profile is None:
            return False
        try:
            if profile.reference_audio_path and \
                    os.path.exists(profile.reference_audio_path):
                os.remove(profile.reference_audio_path)
        except OSError as e: # reference file already gone; index save below is the source of truth
            record_failure('tts.VoiceLibrary.remove:313', e)
        self._save_index()
        return True

    def get(self, name: str) -> Optional[VoiceProfile]:
        return self.profiles.get(name)

    def match_voice(self, clip_path: str) -> dict[str, Any]:
        """Which registered voice sounds most like ``clip_path``?

        Prints the clip acoustically and returns the nearest voice by
        voice-print distance. ``{"ok": True, "name", "distance",
        "verdict"}`` or ``{"ok": False, "reason"}``. Never raises.
        """
        try:
            vp = voice_print(clip_path)
            if not vp.get("ok"):
                return {"ok": False,
                        "reason": "; ".join(vp.get("warnings", []))
                        or "could not print that clip"}
            best: Optional[VoiceProfile] = None
            best_d = float("inf")
            for p in self.profiles.values():
                if not (p.voice_print or {}).get("ok"):
                    continue
                d = voice_print_distance(vp, p.voice_print)
                if d < best_d:
                    best_d, best = d, p
            if best is None:
                return {"ok": False,
                        "reason": "no cloned voices with a voice-print yet — "
                                  "clone one first"}
            feats = (vp.get("features") or {})
            return {"ok": True, "name": best.name,
                    "distance": round(best_d, 3),
                    "verdict": str(vp.get("verdict", "")),
                    "mean_f0_hz": feats.get("mean_f0_hz"),
                    "backend": best.backend or "?"}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "reason": f"voice match failed: {exc}"}

    def list(self) -> list[dict[str, Any]]:
        out = []
        for p in self.profiles.values():
            out.append({
                "name": p.name,
                "preset_id": p.preset_id,
                "cloning": bool(p.reference_audio_path),
                "language": p.language,
                "description": p.description,
                "backend": p.backend,
            })
        return out


# ----------------------------------------------------
# TAG SYSTEM: emotion, pauses, non-speech sounds
# ----------------------------------------------------


@dataclass
class Segment:
    text: str
    tags: List[str] = field(default_factory=list)
    pause_after_ms: int = 0


# Tags usable directly in generated text:
#   [happy] [sad] [angry] [jealous] [tired] [excited] [whisper]
#   [annoyed] [serious] [horny] [terrified] [ecstatic] …
#   [laughs] [sighs] [gasps] [clears_throat] [chuckles] + every
#   canonical director burst ([sneeze] [bellylaugh] [whistle] …)
#   [pause:300]  -> 300ms silence after the preceding chunk
TAG_PATTERN = re.compile(r"\[([a-z_]+)(?::(\d+))?\]")

#: Legacy Bark-style sound tags, kept for backward compatibility, plus
#: every canonical director burst name (mapped to Bark-native in
#: ``to_bark_format``).
_LEGACY_SOUND_TAGS = {"laughs", "sighs", "gasps", "clears_throat",
                      "chuckles"}


def voice_print(path: str) -> dict[str, Any]:
    """Acoustic voice-print of a reference clip — Devon's own measurement.

    Extracts speaker-discriminative features natively (no model, no API):
    mean/std fundamental frequency (autocorrelation), spectral centroid,
    zero-crossing rate, RMS energy, clipping and silence ratios — plus a
    clone-quality verdict with honest warnings.

    Returns ``{"ok", "features", "verdict", "warnings", ...}``. Never
    raises — ``ok`` is False with the reason when the clip can't be read.
    """
    out: dict[str, Any] = {"path": path, "ok": False, "features": {},
                           "verdict": "unreadable", "warnings": []}
    # true file sample rate for honest warnings (analysis downsamples)
    true_sr = 0
    try:
        import wave as _wave

        with _wave.open(path, "rb") as _wf:
            true_sr = int(_wf.getframerate() or 0)
    except Exception as _voice_exc:
        record_failure('tts.voice_print:416', _voice_exc)
    try:
        from ..audio.fingerprint import read_mono
        samples, sr = read_mono(path, target_sr=11025, max_seconds=60.0)
    except Exception as exc:  # noqa: BLE001
        out["warnings"].append(f"unreadable: {exc}")
        return out
    try:
        n = len(samples)
        seconds = n / sr if sr else 0.0
        if n < sr:  # need ~1s minimum for a print
            out["warnings"].append("clip under 1s — print is unreliable")
        # --- F0 via autocorrelation, 50–500 Hz -------------------------
        f0s: list[float] = []
        frame = int(0.03 * sr)
        hop = frame // 2
        lo_lag, hi_lag = max(2, int(sr / 500)), int(sr / 50)
        for start in range(0, max(0, n - frame), hop):
            seg = samples[start:start + frame]
            e = sum(s * s for s in seg) / frame
            if e < 1e-6:
                continue
            best_lag, best_v = 0, 0.0
            for lag in range(lo_lag, min(hi_lag, frame // 2)):
                v = sum(seg[i] * seg[i + lag]
                        for i in range(0, frame - lag, 4))
                if v > best_v:
                    best_v, best_lag = v, lag
            norm = best_v / (e * (frame - best_lag) / 4 + 1e-9)
            if norm > 0.35 and best_lag:
                f0s.append(sr / best_lag)
        mean_f0 = sum(f0s) / len(f0s) if f0s else 0.0
        if f0s:
            var = sum((f - mean_f0) ** 2 for f in f0s) / len(f0s)
            std_f0 = math.sqrt(var) if var > 0 else 0.0
        else:
            std_f0 = 0.0
        # --- spectrum / energy -----------------------------------------
        peak = 0.0
        ssum = 0.0
        clip = 0
        quiet = 0
        zc = 0
        prev = samples[0] if n else 0.0
        for s in samples:
            a = abs(s)
            peak = max(peak, a)
            ssum += s * s
            if a >= 0.99:
                clip += 1
            if a < 0.02:
                quiet += 1
            if (s >= 0) != (prev >= 0):
                zc += 1
            prev = s
        rms_db = 20.0 * math.log10(max(1e-9, math.sqrt(ssum / max(1, n))))
        # spectral centroid on a few frames (cheap, numpy-optional)
        from ..audio.fingerprint import _frames, _bin_freqs, _WIN, _HOP
        frames = _frames(samples, sr)
        cnum = cden = 0.0
        for mags in frames[::4]:
            freqs = _bin_freqs(len(mags), sr, _WIN)
            for i, m in enumerate(mags):
                cnum += freqs[i] * m
                cden += m
        centroid = cnum / cden if cden > 0 else 0.0
        feats = {
            "seconds": round(seconds, 2),
            "sample_rate": true_sr or sr,
            "mean_f0_hz": round(mean_f0, 1),
            "f0_std_hz": round(std_f0, 1),
            "voiced_frames": len(f0s),
            "centroid_hz": round(centroid, 1),
            "zcr": round(zc / max(1, n - 1), 4),
            "rms_db": round(rms_db, 1),
            "peak": round(peak, 3),
            "clipped_ratio": round(clip / max(1, n), 4),
            "silence_ratio": round(quiet / max(1, n), 3),
        }
        out["features"] = feats
        warns = out["warnings"]
        if seconds < 3:
            warns.append("very short (<3s) — cloning will be unstable; "
                         "6–30s of clean speech is ideal")
        elif seconds > 30:
            warns.append("longer than 30s — most zero-shot backends only "
                         "need ~10s; trim it to save memory")
        if true_sr and true_sr < 16000:
            warns.append(f"low sample rate ({true_sr}Hz) — telephone-grade "
                         "audio clones poorly")
        if feats["clipped_ratio"] > 0.001:
            warns.append("clipping detected — distorted peaks clone badly")
        if feats["silence_ratio"] > 0.5:
            warns.append("mostly silence — the voice has little to learn from")
        if not f0s:
            warns.append("no voiced pitch found — music or noise, not speech")
        out["verdict"] = ("good reference" if not warns else
                          "usable with caveats" if len(warns) <= 2 else
                          "poor reference")
        out["ok"] = True
        return out
    except Exception as exc:  # noqa: BLE001
        out["warnings"].append(f"print failed: {exc}")
        return out


def voice_print_distance(a: dict[str, Any],
                         b: dict[str, Any]) -> float:
    """Distance between two voice-prints (lower = more alike).

    Normalized Euclidean over the speaker-discriminative features.
    Never raises — missing features count as maximally distant.
    """
    try:
        fa = (a or {}).get("features", a or {})
        fb = (b or {}).get("features", b or {})
        if not fa or not fb:
            return float("inf")
        va = [math.log(max(20.0, float(fa.get("mean_f0_hz", 0) or 20.0))),
              float(fa.get("centroid_hz", 0) or 0) / 4000.0,
              float(fa.get("zcr", 0) or 0) * 10.0,
              float(fa.get("rms_db", -60) or -60) / 60.0]
        vb = [math.log(max(20.0, float(fb.get("mean_f0_hz", 0) or 20.0))),
              float(fb.get("centroid_hz", 0) or 0) / 4000.0,
              float(fb.get("zcr", 0) or 0) * 10.0,
              float(fb.get("rms_db", -60) or -60) / 60.0]
        return math.sqrt(sum((x - y) ** 2 for x, y in zip(va, vb)))
    except Exception as e:
        record_failure('tts.voice_print_distance:544', e)
        return float("inf")


def probe_reference_audio(path: str) -> dict[str, Any]:
    """Inspect a reference clip before cloning (stdlib WAV probe).

    Returns ``{"ok", "seconds", "sample_rate", "channels", "warnings"}``.
    Warnings flag the usual clone-killers: clips under 3s, over 30s,
    telephone-grade sample rates, stereo files, or unreadable data.
    Never raises on bad input — ``ok`` is False and ``warnings``
    explains why.
    """
    info: dict[str, Any] = {
        "path": path, "ok": False, "seconds": 0.0,
        "sample_rate": 0, "channels": 0, "warnings": [],
    }
    try:
        with wave.open(path, "rb") as wav:
            n_frames = wav.getnframes()
            rate = wav.getframerate()
            channels = wav.getnchannels()
    except (wave.Error, OSError, EOFError) as exc:
        info["warnings"].append(f"unreadable as WAV: {exc}")
        return info
    seconds = (n_frames / rate) if rate else 0.0
    info.update(ok=True, seconds=round(seconds, 2),
                sample_rate=rate, channels=channels)
    warns = info["warnings"]
    if seconds < 3:
        warns.append("very short (<3s) — cloning will be unstable; "
                     "6–30s of clean speech is ideal")
    elif seconds > 30:
        warns.append("longer than 30s — most zero-shot backends only "
                     "need ~10s; trim it to save memory")
    if rate and rate < 16000:
        warns.append(f"low sample rate ({rate}Hz) — telephone-grade "
                     "audio clones poorly")
    if channels > 1:
        warns.append("stereo — will be mixed down to mono")
    # acoustic voice-print: Devon's own measurement of the clip
    try:
        vp = voice_print(path)
        info["voice_print"] = vp
        for w in vp.get("warnings", []):
            if w not in warns:
                warns.append(w)
        info["verdict"] = vp.get("verdict", "")
    except Exception:  # noqa: BLE001 - the print is a bonus
        _log.debug("voice_print failed inside probe", exc_info=True)
    return info


class TagProcessor:
    """Parses inline tags out of generated text into structured segments."""

    EMOTION_TAGS = {"happy", "sad", "angry", "jealous", "tired",
                    "excited", "whisper", "serious", "horny", "annoyed",
                    "nervous", "scared", "proud", "sarcastic", "curious",
                    "surprised", "thoughtful", "confident", "empathetic",
                    "reassuring", "tender", "playful", "nostalgic",
                    "terrified", "ecstatic", "deadpan", "smug", "wistful",
                    "hopeful", "triumphant", "desperate", "panicked",
                    "disgusted", "amused", "relieved", "eager", "hesitant",
                    "skeptical", "whispering", "shouting", "singing",
                    "muttering", "soft", "loud", "crying", "screaming",
                    "panting", "chanting", "aside"}
    #: Legacy Bark-style tags plus every canonical director burst name.
    SOUND_TAGS = _LEGACY_SOUND_TAGS | set(CANONICAL_BURSTS)

    #: Free-form NL direction tags: [said angrily in British accent]
    NL_TAG_PATTERN = re.compile(r"\[([^\[\]]*[A-Za-z][^\[\]]*)\]")

    def parse(self, raw_text: str) -> List[Segment]:
        segments: list[Segment] = []
        active_tags: list[str] = []
        pos = 0
        # Collect both strict tags and NL tags, sorted by position
        all_matches: list[tuple[int, int, str, bool]] = []
        for m in TAG_PATTERN.finditer(raw_text or ""):
            all_matches.append((m.start(), m.end(), m.group(0), False))
        for m in self.NL_TAG_PATTERN.finditer(raw_text or ""):
            inner = m.group(1)
            # Skip if it's a strict tag (already captured)
            if re.fullmatch(r"[a-z_]+(?::\d+)?", inner):
                continue
            all_matches.append((m.start(), m.end(), m.group(0), True))
        all_matches.sort()

        for start, end, full_tag, is_nl in all_matches:
            chunk = raw_text[pos:start].strip()
            if chunk:
                segments.append(Segment(text=chunk, tags=list(active_tags)))
            if is_nl:
                # NL direction: parse into structured tags
                try:
                    from .nl_director import parse_direction
                    d = parse_direction(full_tag)
                    nl_tags: list[str] = []
                    if d.emotion:
                        nl_tags.append(d.emotion)
                    if d.delivery:
                        nl_tags.append(d.delivery)
                    if d.accent:
                        nl_tags.append(f"accent:{d.accent}")
                    if d.ambient:
                        segments.append(Segment(
                            text=f"[{d.ambient}]", tags=["_ambient_"]))
                    if d.pace:
                        nl_tags.append(f"pace:{d.pace}")
                    if nl_tags:
                        active_tags = nl_tags
                except Exception as e:
                    record_failure('tts.TagProcessor.parse:656', e)
            else:
                tag_name = full_tag.strip("[]").split(":")[0]
                pause_ms = None
                pm = re.search(r":(\d+)", full_tag)
                if pm:
                    pause_ms = pm.group(1)
                if tag_name == "pause" and pause_ms:
                    if segments:
                        segments[-1].pause_after_ms = int(pause_ms)
                elif tag_name in self.SOUND_TAGS:
                    segments.append(
                        Segment(text=f"[{tag_name}]", tags=["_sound_"]))
                elif tag_name in self.EMOTION_TAGS:
                    active_tags = [tag_name]
            pos = end
        tail = raw_text[pos:].strip()
        if tail:
            segments.append(Segment(text=tail, tags=list(active_tags)))
        return segments

    def to_bark_format(self, segments: List[Segment]) -> str:
        """Bark understands bracket tags natively — reassemble directly.

        Canonical director bursts (``[sneeze]``) are mapped to their
        Bark-native form (``[sneezes]``); legacy tags (``[laughs]``)
        pass through untouched.
        """
        from .director import _BARK_BURSTS

        out: list[str] = []
        for seg in segments:
            if seg.tags == ["_sound_"]:
                tag = seg.text.strip("[]").lower()
                out.append(_BARK_BURSTS.get(tag, seg.text))
                continue
            piece = (f"[whispers] {seg.text}" if "whisper" in seg.tags
                     else seg.text)
            out.append(piece)
            if seg.pause_after_ms:
                out.append("..." if seg.pause_after_ms < 500 else "... ...")
        return " ".join(out)

    def to_plain_with_pauses(self, segments: List[Segment]) -> tuple:
        """For backends with no native tag support (XTTS, Kokoro): strip
        tags to clean text, return pause points so the engine can splice
        real silence in during post-processing."""
        clean_parts: list[str] = []
        pause_points: list[tuple[int, int]] = []
        running_text = ""
        for seg in segments:
            if seg.tags == ["_sound_"]:
                continue
            clean_parts.append(seg.text)
            running_text += seg.text + " "
            if seg.pause_after_ms:
                pause_points.append((len(running_text), seg.pause_after_ms))
        return running_text.strip(), pause_points


def mood_to_tagged_text(text: str, mood: str, mood_level: int) -> str:
    """Bridges the existing mood system straight into TTS tags — call this
    on the bot's reply text before passing it to the engine."""
    mood_map = {
        "happy": "happy", "excited": "excited", "annoyed": "annoyed",
        "angry": "angry", "sad": "sad", "jealous": "jealous",
        "tired": "tired", "stressed": "annoyed", "horny": "horny",
        "neutral": None,
    }
    tag = mood_map.get((mood or "").lower())
    if not tag:
        return text
    prefix = f"[{tag}] " if mood_level >= 4 else ""
    return prefix + text


# ----------------------------------------------------
# BACKENDS
# ----------------------------------------------------


def _spec(name: str) -> bool:
    # an already-imported module is definitionally installed
    if name in sys.modules:
        return True
    if not name:  # e.g. "system": no pip package, probed separately
        return False
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def available_backends() -> list[str]:
    """Which backends are actually usable (in preference order).

    Quality-first among the fully-free licenses: Chatterbox (MIT,
    blind-test winner vs ElevenLabs) → F5-TTS → Spark-TTS (fastest free
    zero-shot) → OmniVoice → Qwen3-TTS → Orpheus → Dia → Zonos (8-D
    emotion vector) → XTTS → CosyVoice → Kokoro → Piper → KittenTTS
    (tiny CPU) → Bark → hf-endpoint (cloud, needs no local weights) →
    system (the OS's own speech service: pure stdlib, zero pip
    packages, dead last).
    CPU-only boxes land on Kokoro, Piper, or Kitten; GPU boxes land on
    Chatterbox; a bare box with espeak-ng/say still talks via system.
    """
    order = [("chatterbox", "chatterbox"), ("f5tts", "f5_tts"),
             ("spark", "spark"), ("omnivoice", "omnivoice"),
             ("qwen3tts", "qwen_tts"),
             ("orpheus", "orpheus_tts"), ("dia", "dia"), ("zonos", "zonos"),
             ("xtts", "TTS"),
             ("cosyvoice", "cosyvoice"), ("kokoro", "kokoro"),
             ("piper", "piper"), ("kitten", "kittentts"), ("vits", "vits"),
             ("bark", "bark"), ("hf-endpoint", "huggingface_hub")]

    def _probed(name: str, spec: str) -> bool:
        # spark has no pip package — probed by checkout presence
        if name == "spark":
            return _spark_available()
        # vits is in-repo — probed by torch + an exported model
        if name == "vits":
            from .vits.backend import _vits_available
            return _vits_available()
        return _spec(spec)

    found = [name for name, spec in order if _probed(name, spec)]
    if SystemTTSBackend.available():  # stdlib-only fallback, dead last
        found.append("system")
    return found


# ----------------------------------------------------
# BACKEND CAPABILITIES + SMART SELECTION
# ----------------------------------------------------

#: Systematic capability scores per backend — the data behind
#: ``select_backends()``. Scores are 1–5: ``quality`` 5 = best sounding,
#: ``latency`` 1 = fastest time-to-first-audio. ``streams`` marks a real
#: chunked-audio API (not whole-utterance). ``needs`` is the cheapest
#: hardware that runs it well. Sources: Resemble AI (Turbo: 75ms
#: latency, 6x realtime, 350M params), the chatterbox ``generate_stream``
#: API (chunk_size/context_window, latency_to_first_chunk metrics),
#: orpheus-speech ``generate_speech`` (yields PCM chunks, ~200ms),
#: Piper RTF ~0.28 on plain CPU, Kokoro-82M quality/speed tradeoffs
#: measured on Android (VoxSherpa-TTS), OmniVoice RTF 0.025 on GPU.
BACKEND_CAPABILITIES: dict[str, dict[str, Any]] = {
    "chatterbox": {"quality": 5, "latency": 2, "streams": True,
                   "needs": "gpu", "license": "MIT", "clones": True},
    "f5tts": {"quality": 5, "latency": 4, "streams": False,
              "needs": "gpu", "license": "CC-BY-NC (pretrained)",
              "clones": True},
    "spark": {"quality": 4, "latency": 2, "streams": False,
              "needs": "gpu", "license": "Apache-2.0", "clones": True},
    "omnivoice": {"quality": 5, "latency": 3, "streams": False,
                  "needs": "gpu", "license": "Apache-2.0", "clones": True},
    "qwen3tts": {"quality": 4, "latency": 3, "streams": False,
                 "needs": "gpu", "license": "Apache-2.0", "clones": True},
    "orpheus": {"quality": 5, "latency": 2, "streams": True,
                "needs": "gpu", "license": "Apache-2.0", "clones": True},
    "dia": {"quality": 5, "latency": 5, "streams": False,
            "needs": "gpu", "license": "Apache-2.0", "clones": True},
    "zonos": {"quality": 5, "latency": 4, "streams": False,
              "needs": "gpu", "license": "Apache-2.0", "clones": True,
              "emotion_vector": True},
    "xtts": {"quality": 5, "latency": 3, "streams": False,
             "needs": "gpu", "license": "CPML (non-commercial)",
             "clones": True},
    "cosyvoice": {"quality": 4, "latency": 3, "streams": False,
                  "needs": "gpu", "license": "MIT", "clones": True},
    "kokoro": {"quality": 3, "latency": 1, "streams": False,
               "needs": "cpu", "license": "Apache-2.0", "clones": False},
    "piper": {"quality": 3, "latency": 1, "streams": False,
              "needs": "cpu", "license": "MIT", "clones": False},
    "kitten": {"quality": 2, "latency": 1, "streams": False,
               "needs": "cpu", "license": "Apache-2.0", "clones": False},
    "bark": {"quality": 3, "latency": 5, "streams": False,
             "needs": "cpu", "license": "Suno (custom)", "clones": False},
    "hf-endpoint": {"quality": 4, "latency": 4, "streams": False,
                    "needs": "network", "license": "varies by model",
                    "clones": True},
    "system": {"quality": 1, "latency": 1, "streams": False,
               "needs": "os", "license": "system", "clones": False},
    "diffsinger": {"quality": 4, "latency": 5, "streams": False,
                   "needs": "cpu", "license": "varies by voicebank",
                   "clones": False, "sings": True},
    "vits": {"quality": 4, "latency": 5, "streams": False,
             "needs": "cpu", "license": "MIT", "clones": True,
             "finetuned": True},
}


#: Backends that may never serve the public audience (non-commercial
#: licenses). XTTS v2 is CPML — personal use only. Structural, not advisory.
_NONCOMMERCIAL_BACKENDS = frozenset({"xtts"})


def select_backends(purpose: str = "file",
                    audience: str = "private") -> list[str]:
    """Order the *installed* backends for a job — computed, not hardcoded.

    - ``purpose="file"``: quality-first (file rendering tolerates
      latency — briefings, songs, voice notes).
    - ``purpose="live"``: streaming-capable first, then lowest latency
      (live calls, the voice loop — time-to-first-audio wins).
    - ``audience="public"``: structurally excludes non-commercial
      backends (XTTS), same as everywhere else.

    Scores come from :data:`BACKEND_CAPABILITIES`; ties keep
    :func:`available_backends` install order (stable sort).
    """
    if purpose not in ("file", "live"):
        raise ValueError(f"purpose must be 'file' or 'live', got {purpose!r}")
    if audience not in ("private", "public"):
        raise ValueError(
            f"audience must be 'private' or 'public', got {audience!r}")
    avail = available_backends()
    if audience == "public":
        avail = [b for b in avail if b not in _NONCOMMERCIAL_BACKENDS]

    def _key(name: str) -> tuple:
        cap = BACKEND_CAPABILITIES.get(name) or {}
        quality = cap.get("quality", 1)
        latency = cap.get("latency", 5)
        streams = cap.get("streams", False)
        if purpose == "live":
            return (0 if streams else 1, latency, -quality, name)
        return (-quality, latency, name)

    return sorted(avail, key=_key)


#: Sentence splitter for sentence-chunked streaming (backends
#: without a native chunked API) — the live-voice production
#: pattern (sentence TTS + ordered playback), not a model call.
#: The engine lives in media/sentence.py; this function keeps the
#: never-raises contract and the hard-line-break split.
def _split_sentences(text: str) -> list[str]:
    """Split text into speakable sentences. Never raises."""
    try:
        from ..media.sentence import segment_text

        # Hard line breaks still split (the old behaviour): segment
        # each line-break chunk, then flatten.
        parts: list[str] = []
        for chunk in re.split(r"\n+", text or ""):
            parts.extend(segment_text(chunk))
        if parts:
            return parts
        stripped = (text or "").strip()
        return [stripped] if stripped else []
    except Exception as e: # regex on hostile input
        record_failure('tts._split_sentences:897', e)
        stripped = (text or "").strip()
        return [stripped] if stripped else []


class BarkBackend:
    """Bark: best tag/non-speech support (laughs, sighs, pauses)."""

    name = "bark"
    supports_native_tags = True
    supports_cloning = False   # preset-based, not true cloning
    supports_streaming = False  # whole-utterance only
    sample_rate = 24000

    def __init__(self) -> None:
        from bark import generate_audio, preload_models

        preload_models()
        self._generate_audio = generate_audio

    def synthesize(self, text: str,
                   voice: Optional[VoiceProfile],
                   *, instruct: str = "") -> Any:
        history_prompt = voice.preset_id if voice else None
        return self._generate_audio(text, history_prompt=history_prompt)


class XTTSBackend:
    """XTTS v2: best raw cloning quality from ~6s reference audio.

    NON-COMMERCIAL license (CPML) — personal use only.
    """

    name = "xtts"
    supports_native_tags = False
    supports_cloning = True
    supports_streaming = False  # whole-utterance only
    sample_rate = 24000

    def __init__(self) -> None:
        from TTS.api import TTS

        self.model = TTS("tts_models/multilingual/multi-dataset/xtts_v2")

    def synthesize(self, text: str, voice: Optional[VoiceProfile],
                   *, instruct: str = "") -> Any:
        if voice:
            voice.audit_clone(self.name)
        # XTTS averages the speaker embedding over several reference
        # clips when given a list — multi-sample voices blend here.
        wavs = voice.reference_audios if voice else []
        result = self.model.tts(
            text=text,
            speaker_wav=wavs[0] if len(wavs) == 1 else (wavs or None),
            language=voice.language if voice else "en",
        )
        if isinstance(result, tuple) and len(result) >= 1:
            chunks = result[0]
            if isinstance(chunks, (list, tuple)):
                import numpy as np

                return np.concatenate(list(chunks))
            return chunks
        return result


class KokoroBackend:
    """Kokoro: lightest/fastest, runs on CPU, Apache-2.0 (commercial OK).

    No cloning — good fallback on current hardware, or once the bot is
    being sold as a product.
    """

    name = "kokoro"
    supports_native_tags = False
    supports_cloning = False
    supports_streaming = False  # whole-utterance only
    sample_rate = 24000
    #: the pipeline's results carry per-token timestamps — the one
    #: rung whose synthesis side can time its own words (§1.4).
    word_alignment = "token_timestamps"

    def __init__(self) -> None:
        from kokoro import KPipeline

        self.pipeline = KPipeline(lang_code="a")

    def _voice_id(self, voice: Optional[VoiceProfile]) -> str:
        return (voice.preset_id if voice and voice.preset_id
                else "af_heart")

    @staticmethod
    def _join(chunks: list) -> Any:
        try:
            import numpy as np

            return np.concatenate(chunks)
        except ImportError:
            # flatten the float chunks by hand
            flat: list[float] = []
            for chunk in chunks:
                flat.extend(chunk.tolist() if hasattr(chunk, "tolist")
                            else list(chunk))
            return flat

    def synthesize(self, text: str, voice: Optional[VoiceProfile],
                   *, instruct: str = "") -> Any:
        generator = self.pipeline(text, voice=self._voice_id(voice))
        chunks = [audio for _idx, _len, audio in generator]
        if not chunks:
            raise ValueError("kokoro produced no audio")
        return self._join(chunks)

    def synthesize_aligned(self, text: str,
                           voice: Optional[VoiceProfile],
                           *, instruct: str = "") -> tuple[Any, list]:
        """Synthesize + the pipeline's own per-token timestamps.

        Returns ``(audio, words)`` with words in the caption
        shape ``{"text", "start", "end"}`` (seconds). The tokens
        are read off each pipeline result; a kokoro build that
        exposes no token timestamps yields ``words == []`` and
        the caller (UniversalTTS.speak_aligned) reports the
        alignment unavailable — the timestamps are never
        reconstructed from the audio after the fact.
        """
        chunks: list = []
        words: list[dict[str, Any]] = []
        offset = 0.0
        for result in self.pipeline(text, voice=self._voice_id(voice)):
            audio = getattr(result, "audio", None)
            if audio is None:
                audio = result[2]
            chunks.append(audio)
            for tok in getattr(result, "tokens", None) or []:
                start = getattr(tok, "start_ts", None)
                end = getattr(tok, "end_ts", None)
                tok_text = str(getattr(tok, "text", "") or "").strip()
                if start is None or end is None or not tok_text:
                    continue
                words.append({
                    "text": tok_text,
                    "start": round(offset + float(start), 4),
                    "end": round(offset + float(end), 4)})
            offset += len(audio) / float(self.sample_rate)
        if not chunks:
            raise ValueError("kokoro produced no audio")
        return self._join(chunks), words


class CosyVoiceBackend:
    """CosyVoice: multilingual + instruction-driven paralinguistics.

    Weights fetched from HuggingFace (``nm voice fetch --backend
    cosyvoice``), MIT license. Two modes:

    - **instruct** (default): ``inference_instruct`` with a preset speaker
      id and a natural-language instruction — this is where the
      director's cues land: ``[laughter]`` / ``[breath]`` bursts,
      ``<laughter>`` / ``<strong>`` spans, emotion and rate.
    - **zero-shot**: ``inference_zero_shot`` clones a voice profile's
      reference clip (3–10s). Needs ``voice.prompt_text`` — the
      transcript of the reference clip — plus the consent gate.

    API follows the documented ``cosyvoice.cli.cosyvoice.CosyVoice``
    interface (300M-Instruct / CosyVoice-3). Not live-tested here —
    needs a GPU box to verify; the director renderers and the fetch
    plumbing are covered by tests with a stubbed ``cosyvoice`` module.
    """

    name = "cosyvoice"
    supports_native_tags = True    # instruct tokens, see director.py
    supports_cloning = True        # zero-shot from reference clip
    supports_streaming = False  # stream=True exists in the CosyVoice API
                                # but this backend calls stream=False;
                                # enable only after a live GPU test
    sample_rate = 22050

    #: Where ``nm voice fetch`` puts the weights; override with
    #: ``COSYVOICE_MODEL_DIR``.
    @staticmethod
    def _default_model_dir() -> str:
        from .fetch import default_cache_dir

        return default_cache_dir("cosyvoice")

    def __init__(self, model_dir: str = "") -> None:
        from cosyvoice.cli.cosyvoice import CosyVoice

        self.model_dir = (
            model_dir
            or os.environ.get("COSYVOICE_MODEL_DIR", "")
            or self._default_model_dir()
        )
        if not os.path.isdir(self.model_dir):
            raise RuntimeError(
                f"CosyVoice weights not found at {self.model_dir} — "
                "run: nm voice fetch --backend cosyvoice")
        self.cosyvoice = CosyVoice(self.model_dir)

    def _collect(self, gen: Any) -> Any:
        chunks = []
        for out in gen:
            chunks.append(out["tts_speech"])
        if not chunks:
            raise ValueError("cosyvoice produced no audio")
        try:
            import torch

            return torch.cat([c.reshape(-1) for c in chunks],
                             dim=0).cpu().numpy()
        except ImportError:
            import numpy as np

            return np.concatenate(
                [np.asarray(c).reshape(-1) for c in chunks])

    def synthesize(self, text: str, voice: Optional[VoiceProfile],
                   *, instruct: str = "") -> Any:
        cv = self.cosyvoice
        ref = voice.reference_audio_path if voice else None
        if ref:
            if voice is not None:
                voice.audit_clone(self.name)
            prompt_text = (voice.prompt_text if voice else "").strip()
            if not prompt_text:
                raise ValueError(
                    f"voice '{voice.name}' needs prompt_text (the transcript "
                    "of its reference clip) for CosyVoice zero-shot cloning")
            gen = cv.inference_zero_shot(text, prompt_text, ref, stream=False)
        else:
            spk_id = (voice.preset_id if voice and voice.preset_id
                      else "英文女")
            gen = cv.inference_instruct(
                text, spk_id, instruct or "Speak naturally.", stream=False)
        return self._collect(gen)


class DiaBackend:
    """Dia (nari-labs): dialogue-grade paralinguistics, Apache-2.0.

    Native parenthesized non-verbals — ``(laughs)`` ``(coughs)``
    ``(sighs)`` ``(sneezes)`` ``(whistles)`` ``(groans)`` … — inside a
    ``[S1]`` / ``[S2]`` dialogue script (the renderer adds the speaker
    prefix). Voice cloning via an audio prompt, per the official
    ``example/voice_clone.py``.

    GPU-ONLY: ~10GB VRAM in fp16. Not for CPU boxes or phones — but
    when a GPU is around it is the most human dialogue renderer here.
    """

    name = "dia"
    supports_native_tags = True    # paren tags, see director.render_dia
    supports_cloning = True        # via audio prompt
    supports_streaming = False  # whole-utterance only
    sample_rate = 44100

    def __init__(self, model_id: str = "") -> None:
        try:
            from dia.model import Dia
        except ImportError as exc:
            raise RuntimeError(
                "dia backend needs the dia package (GPU-only, ~10GB "
                "VRAM): pip install git+https://github.com/nari-labs/"
                "dia.git") from exc
        self.model_id = (model_id or os.environ.get("DIA_MODEL_ID", "")
                         or "nari-labs/Dia-1.6B-0626")
        self.model = Dia.from_pretrained(self.model_id)

    def synthesize(self, text: str, voice: Optional[VoiceProfile],
                   *, instruct: str = "") -> Any:
        ref = voice.reference_audio_path if voice else None
        if ref:
            if voice is not None:
                voice.audit_clone(self.name)
            try:
                out = self.model.generate(text, audio_prompt=ref)
            except TypeError:
                # older dia releases without audio-prompt cloning
                out = self.model.generate(text)
        else:
            out = self.model.generate(text)
        try:
            import numpy as np

            return np.asarray(out, dtype=np.float32).reshape(-1)
        except ImportError:
            return [float(v) for v in out]


class OrpheusBackend:
    """Orpheus (Canopy Labs): LLM-class expressive TTS, Apache-2.0.

    A Llama-3B fine-tune that emits SNAC audio codes, with native
    angle-bracket emotion tags — ``<laugh>`` ``<chuckle>`` ``<sigh>``
    ``<cough>`` ``<sniffle>`` ``<groan>`` ``<yawn>`` ``<gasp>`` —
    zero-shot voice cloning, 8 preset voices (``tara``, ``josh``,
    ``emma``, …), and ~200ms streaming latency.

    Install: ``pip install orpheus-speech`` (vLLM under the hood —
    needs a GPU). CPU path: run a GGUF quant (2–3.5 GB) under
    llama.cpp / Orpheus-FastAPI and point this backend at it later.
    Not live-tested here — needs a GPU box; the renderer and the
    plumbing are covered by tests with a stubbed ``orpheus_tts``.
    """

    name = "orpheus"
    supports_native_tags = True    # angle tags, see director.render_orpheus
    supports_cloning = True        # zero-shot
    #: generate_speech() yields 16-bit mono PCM chunks at 24kHz — true
    #: streaming, ~200ms first-chunk latency.
    supports_streaming = True
    sample_rate = 24000

    def __init__(self, model_id: str = "") -> None:
        try:
            from orpheus_tts import OrpheusModel
        except ImportError as exc:
            raise RuntimeError(
                "orpheus backend needs: pip install orpheus-speech "
                "(GPU via vLLM) — or serve a GGUF quant over HTTP for "
                "the CPU path") from exc
        self.model_id = (model_id or os.environ.get("ORPHEUS_MODEL_ID", "")
                         or "canopylabs/orpheus-tts-0.1-finetune-prod")
        self.model = OrpheusModel(model_name=self.model_id)

    def synthesize(self, text: str, voice: Optional[VoiceProfile],
                   *, instruct: str = "") -> Any:
        if voice is not None:
            voice.audit_clone(self.name)
        voice_id = (voice.preset_id if voice and voice.preset_id
                    else "tara")
        # generate_speech yields 16-bit mono PCM chunks at 24kHz
        pcm = b"".join(
            self.model.generate_speech(prompt=text, voice=voice_id))
        if not pcm:
            raise ValueError("orpheus produced no audio")
        return self._pcm_to_floats(pcm)

    @staticmethod
    def _pcm_to_floats(pcm: bytes) -> list[float]:
        vals = struct.unpack("<%dh" % (len(pcm) // 2), pcm)
        return [v / 32768.0 for v in vals]

    def synthesize_stream(self, text: str,
                          voice: Optional[VoiceProfile] = None,
                          *, instruct: str = "") -> Any:
        """Yield float-sample chunks straight off generate_speech().

        The clone audit gate runs once up front, same as
        :meth:`synthesize`.
        """
        if voice is not None:
            voice.audit_clone(self.name)
        voice_id = (voice.preset_id if voice and voice.preset_id
                    else "tara")
        for pcm in self.model.generate_speech(prompt=text, voice=voice_id):
            if pcm:
                yield self._pcm_to_floats(pcm)


class HFEndpointBackend:
    """Hugging Face Inference Endpoints / serverless Inference API.

    Reach a TTS model *without* local weights — the no-GPU path:

    1. **Serverless** (default): ``huggingface_hub.InferenceClient`` with a
       model id, e.g. ``fishaudio/s2-pro`` — HF routes to shared GPUs.
       Needs ``pip install huggingface_hub``; ``HF_TOKEN`` env only for
       gated/private models.
    2. **Dedicated endpoint**: set ``HF_TTS_ENDPOINT_URL`` to an
       Inference Endpoint you deployed (CosyVoice / Fish / whatever
       container you run). The backend POSTs ``{"inputs": text,
       "parameters": {...}}`` and expects audio bytes back.

    The director's script is rendered fish-native (``render_fish``) when
    the model id mentions fish — S2 speaks canonical tags natively —
    otherwise plain speakable text (``render_plain``), since endpoint
    APIs speak plain text. Auth is env-only; never paste tokens in chat.
    """

    name = "hf-endpoint"
    supports_streaming = False  # one HTTP round-trip per utterance
    sample_rate = 24000

    @property
    def supports_native_tags(self) -> bool:
        # Fish models speak the director's free-form [tags] natively
        # (render_fish keeps them inline); anything else gets plain text.
        return self._is_fish()

    supports_cloning = True        # via endpoint voice/reference params

    def __init__(self, model: str = "", endpoint_url: str = "") -> None:
        try:
            from huggingface_hub import InferenceClient  # noqa: F401
        except ImportError as exc:
            raise RuntimeError(
                "hf-endpoint backend needs huggingface_hub: "
                "pip install huggingface_hub") from exc
        self.model = (model or os.environ.get("HF_TTS_MODEL", "")
                      or "fishaudio/s2-pro")
        self.endpoint_url = (endpoint_url
                             or os.environ.get("HF_TTS_ENDPOINT_URL", ""))

    def _is_fish(self) -> bool:
        return "fish" in self.model.lower()

    def _client(self) -> Any:
        from huggingface_hub import InferenceClient

        token = os.environ.get("HF_TOKEN", "") or None
        if self.endpoint_url:
            return InferenceClient(base_url=self.endpoint_url, token=token)
        return InferenceClient(model=self.model, token=token)

    @staticmethod
    def _decode_wav(blob: bytes) -> tuple[list, int]:
        """WAV bytes → (float samples, sample_rate). Stdlib only.

        Handles 8/16/32-bit PCM, mono or multi-channel (mixed to mono).
        """
        import io
        import struct as _struct

        if not blob:
            # Never let wave.open raise a bare EOFError here — its
            # message is empty, and callers format it as "TTS vocal
            # failed ()", hiding the real cause (TTS produced no
            # output at all).
            raise ValueError(
                "empty audio bytes — TTS produced no output")
        with wave.open(io.BytesIO(blob), "rb") as wav:
            n = wav.getnframes()
            raw = wav.readframes(n)
            width = wav.getsampwidth()
            rate = wav.getframerate()
            channels = wav.getnchannels()
        if width == 1:
            # 8-bit WAV PCM is unsigned — offset to signed
            vals = [b - 128 for b in raw]
            scale = 128.0
        elif width == 2:
            vals = list(_struct.unpack("<%dh" % (len(raw) // 2), raw))
            scale = 32768.0
        elif width == 4:
            vals = list(_struct.unpack("<%di" % (len(raw) // 4), raw))
            scale = float(1 << 31)
        else:
            raise ValueError(f"unsupported WAV sample width: {width}")
        mono = [sum(vals[i:i + channels]) / (channels * scale)
                for i in range(0, len(vals), channels)]
        return mono, rate

    def synthesize(self, text: str, voice: Optional[VoiceProfile],
                   *, instruct: str = "") -> Any:
        client = self._client()
        params: dict = {}
        if instruct:
            params["instruct"] = instruct
        if voice is not None:
            voice.audit_clone(self.name)
            if voice.preset_id:
                params["speaker"] = voice.preset_id
            if voice.language:
                params["language"] = voice.language
        if self.endpoint_url:
            blob = client.post(json={"inputs": text, "parameters": params})
        else:
            blob = client.text_to_speech(text)
        if not isinstance(blob, (bytes, bytearray)) or not blob:
            raise ValueError("hf-endpoint returned no audio bytes")
        try:
            samples, rate = self._decode_wav(bytes(blob))
        except Exception as exc:
            head = bytes(blob)[:100]
            raise ValueError(
                "hf-endpoint did not return WAV audio "
                f"(first bytes: {head!r})") from exc
        self.sample_rate = rate
        return samples


class ChatterboxBackend:
    """Chatterbox (Resemble AI): the best FREE cloning TTS today, MIT.

    Zero-shot cloning from ~5–10s of reference audio, 23 languages,
    emotion ``exaggeration`` control — preferred over ElevenLabs in
    blind Podonos evaluations (Turbo vs ElevenLabs Turbo v2.5).

    Three variants, via the ``variant`` arg or ``CHATTERBOX_VARIANT``:

    - ``multilingual`` (default): Chatterbox Multilingual V3 (500M),
      per-voice ``language_id`` (en/fr/de/es/zh/…).
    - ``turbo``: English only, distilled one-step decoder (~sub-200ms
      latency), native paralinguistic tags ``[laugh]`` ``[chuckle]``
      ``[cough]`` — the director's ``render_chatterbox`` speaks them.
    - ``nano``: same as turbo at 110M — **3× realtime on 8 CPU cores**,
      the on-device path when no GPU exists.

    ``pip install chatterbox-tts`` (Python 3.11+). Weights auto-download
    from HuggingFace on first use. ``CHATTERBOX_DEVICE`` overrides the
    cuda/cpu auto-detect.
    """

    name = "chatterbox"
    supports_cloning = True
    #: True chunked audio: generate_stream() yields (audio_chunk, metrics)
    #: on both ChatterboxTurboTTS and ChatterboxMultilingualTTS
    #: (chunk_size in tokens; metrics carry latency_to_first_chunk/RTF).
    supports_streaming = True
    sample_rate = 24000
    #: per-call opts the engine may pass through to synthesize()
    _supports_opts = ("exaggeration", "language")

    _VARIANTS = ("multilingual", "turbo", "nano")

    @property
    def supports_native_tags(self) -> bool:
        # turbo/nano speak [laugh]/[chuckle]/[cough] natively; the
        # multilingual V3 model does not — the engine renders plain
        # text for it instead
        return self.variant in ("turbo", "nano")

    def __init__(self, variant: str = "") -> None:
        self.variant = (variant
                        or os.environ.get("CHATTERBOX_VARIANT", "")
                        or "multilingual").lower()
        if self.variant not in self._VARIANTS:
            raise ValueError(
                f"unknown chatterbox variant {self.variant!r}; "
                f"use one of {', '.join(self._VARIANTS)}")
        self.device = os.environ.get("CHATTERBOX_DEVICE", "")
        if not self.device:
            try:
                import torch

                self.device = ("cuda" if torch.cuda.is_available()
                               else "cpu")
            except ImportError:
                self.device = "cpu"
        try:
            if self.variant == "multilingual":
                from chatterbox.mtl_tts import ChatterboxMultilingualTTS

                self.model = ChatterboxMultilingualTTS.from_pretrained(
                    device=self.device, t3_model="v3")
            else:
                from chatterbox.tts_turbo import ChatterboxTurboTTS

                self.model = ChatterboxTurboTTS.from_pretrained(
                    device=self.device, nano=(self.variant == "nano"))
        except ImportError as exc:
            raise RuntimeError(
                "chatterbox backend needs: pip install chatterbox-tts "
                "(Python 3.11+)") from exc
        self.sample_rate = int(getattr(self.model, "sr", 24000) or 24000)

    @staticmethod
    def _language_id(voice: Optional[VoiceProfile]) -> str:
        code = (voice.language if voice else "") or "en"
        return code.replace("_", "-").split("-")[0].lower() or "en"

    def synthesize(self, text: str, voice: Optional[VoiceProfile],
                   *, instruct: str = "",
                   exaggeration: float | None = None,
                   language: str = "") -> Any:
        if voice is not None:
            voice.validate_for_cloning()
        ref = voice.reference_audio_path if voice else None
        kwargs: dict[str, Any] = {
            "exaggeration": 0.5 if exaggeration is None else max(
                0.0, min(1.0, exaggeration)),
            "cfg_weight": 0.5,
        }
        out = self._generate(text, voice, ref, kwargs,
                             language_id=language or None)
        return self._as_floats(out)

    def _generate(self, text: str, voice: Optional[VoiceProfile],
                  ref: Optional[str], kwargs: dict[str, Any],
                  language_id: str | None = None) -> Any:
        if self.variant == "multilingual":
            return self.model.generate(
                text, language_id=language_id or self._language_id(voice),
                audio_prompt_path=ref, **kwargs)
        return self.model.generate(text, audio_prompt_path=ref, **kwargs)

    @staticmethod
    def _as_floats(out: Any) -> Any:
        """torch.Tensor / numpy / list → flat float samples."""
        try:
            import torch

            if isinstance(out, torch.Tensor):
                out = out.detach().cpu().float().numpy()
        except ImportError as e: # torch optional; skip tensor conversion
            record_failure('tts.ChatterboxBackend._as_floats:1448', e)
        try:
            import numpy as np

            return np.asarray(out, dtype=np.float32).reshape(-1)
        except ImportError:
            return [float(v) for v in out]

    def synthesize_stream(self, text: str,
                          voice: Optional[VoiceProfile] = None,
                          *, instruct: str = "") -> Any:
        """Yield float-sample audio chunks as they are generated.

        Uses the model's native ``generate_stream()`` (chunk_size=25
        tokens) when present; older chatterbox releases without it fall
        back to one whole-utterance chunk. The clone audit gate runs
        once up front, same as :meth:`synthesize`.
        """
        if voice is not None:
            voice.validate_for_cloning()
        ref = voice.reference_audio_path if voice else None
        kwargs: dict[str, Any] = {"exaggeration": 0.5, "cfg_weight": 0.5}
        stream_fn = getattr(self.model, "generate_stream", None)
        if stream_fn is None:
            yield self._as_floats(self._generate(text, voice, ref, kwargs))
            return
        if self.variant == "multilingual":
            gen = stream_fn(text,
                            language_id=self._language_id(voice),
                            audio_prompt_path=ref, chunk_size=25, **kwargs)
        else:
            gen = stream_fn(text, audio_prompt_path=ref, chunk_size=25,
                            **kwargs)
        for item in gen:
            # generate_stream yields (audio_chunk, metrics)
            chunk = item[0] if isinstance(item, (tuple, list)) else item
            floats = self._as_floats(chunk)
            if len(floats):
                yield floats


class PiperBackend:
    """Piper: the best FREE on-device TTS (phone/embedded CPU), MIT.

    ONNX-runtime VITS voices — ~60MB per voice, RTF ≈ 0.28 on plain CPU
    (3.6× realtime, no GPU, no network at inference), 22.05kHz output.
    The no-GPU fallback that still sounds human on a phone.

    Voice resolution: ``PIPER_VOICE`` (absolute ``.onnx`` path) wins;
    else ``PIPER_VOICES_DIR`` plus ``VoiceProfile.preset_id`` as the
    voice filename stem (``en_US-lessac-medium`` → the ``.onnx`` beside
    it); else a ``en_US-lessac-medium.onnx`` / ``*.onnx`` found in
    ``PIPER_VOICES_DIR`` or the fetch cache. Download voices with::

        pip install piper-tts
        python -m piper.download_voices en_US-lessac-medium

    (espeak-ng phonemizer ships embedded with piper-tts.)
    """

    name = "piper"
    supports_native_tags = False
    supports_cloning = False
    supports_streaming = False  # RTF ~0.28 already — one-shot is fast
                                # enough; the engine sentence-chunks it

    #: Lifecycle policy for loaded voice sessions: unlimited by
    #: default (0); NM_VOICE_PIPER_MAX_LOADED > 0 bounds resident
    #: voices (~60MB each) with LRU eviction. Policy is data.
    LIFECYCLE_POLICY = LifecyclePolicy(max_loaded=0)

    @classmethod
    def lifecycle_policy(cls) -> LifecyclePolicy:
        try:
            cap = max(0, int(os.environ.get(
                "NM_VOICE_PIPER_MAX_LOADED", "") or 0))
        except ValueError:
            cap = 0
        return LifecyclePolicy(max_loaded=cap)

    def __init__(self, voice_path: str = "") -> None:
        try:
            from piper import PiperVoice
        except ImportError as exc:
            raise RuntimeError(
                "piper backend needs: pip install piper-tts") from exc
        self._PiperVoice = PiperVoice
        # Loaded sessions are governed by the lifecycle manager —
        # load/LRU-evict/failure state, visible via
        # lifecycle_status() — not an ad-hoc unbounded dict.
        self._lifecycle = ModelLifecycleManager(self.lifecycle_policy())
        self.sample_rate = 22050
        self.voice_path = voice_path or self._find_default_voice()
        if self.voice_path:
            self._load_named("default", self.voice_path)
        # without a voice file the backend loads lazily per profile —
        # synthesis raises a helpful error only if no voice resolves

    @staticmethod
    def _search_dirs() -> list[str]:
        from .fetch import default_cache_dir

        dirs = [os.environ.get("PIPER_VOICES_DIR", ""),
                default_cache_dir("piper")]
        return [d for d in dirs if d]

    @classmethod
    def _find_default_voice(cls) -> str:
        explicit = os.environ.get("PIPER_VOICE", "").strip()
        if explicit and os.path.isfile(explicit):
            return explicit
        for directory in cls._search_dirs():
            candidate = os.path.join(directory, "en_US-lessac-medium.onnx")
            if os.path.isfile(candidate):
                return candidate
            try:
                for entry in sorted(os.listdir(directory)):
                    if entry.endswith(".onnx") and not entry.endswith(
                            ".onnx.json"):
                        return os.path.join(directory, entry)
            except OSError:
                continue
        return ""

    def _load_named(self, key: str, path: str) -> Any:
        def _load() -> Any:
            # Validated before load (Wave 3b): a malformed model
            # file is refused with a coded ModelFileError — never an
            # opaque ONNX-runtime crash or a silent bad load.
            validate_model_file(path)
            return self._PiperVoice.load(path)

        try:
            size = os.path.getsize(path)
        except OSError:
            size = 0
        voice = self._lifecycle.acquire(key, _load, size_bytes=size)
        rate = getattr(getattr(voice, "config", None), "sample_rate", 0)
        if rate:
            self.sample_rate = int(rate)
        return voice

    def lifecycle_status(self) -> dict[str, Any]:
        """Loaded/evicted voice sessions as data (Wave 3a)."""
        return self._lifecycle.status()

    def _resolve(self, voice: Optional[VoiceProfile]) -> Any:
        if voice and voice.preset_id:
            for directory in self._search_dirs():
                candidate = os.path.join(
                    directory, f"{voice.preset_id}.onnx")
                if os.path.isfile(candidate):
                    return self._lifecycle.peek(voice.preset_id) or \
                        self._load_named(voice.preset_id, candidate)
            # a named voice that does not resolve is a config error —
            # never silently speak in a different voice
            raise RuntimeError(
                f"piper: no voice file for preset "
                f"{voice.preset_id!r} — download one with "
                f"'python -m piper.download_voices {voice.preset_id}' "
                f"into PIPER_VOICES_DIR")
        default = self._lifecycle.peek("default")
        if default is not None:
            return default
        raise RuntimeError(
            "piper: no voice file found — download one with "
            "'python -m piper.download_voices en_US-lessac-medium' "
            "and set PIPER_VOICE or PIPER_VOICES_DIR")

    #: piper's synthesis can carry phoneme alignments
    #: (``include_alignments=True``) — where a voice/build
    #: populates them they time the words exactly (§1.4); the
    #: standard voices populate none, and synthesize_aligned
    #: then returns no words rather than reconstructed ones.
    word_alignment = "phoneme_alignments"

    def _chunks(self, pv: Any, text: str, *,
                include_alignments: bool = False) -> list | None:
        """AudioChunks from the current piper-tts API, or None.

        piper-tts ≥1.3 (piper1-gpl) replaced the old
        ``synthesize_stream_raw`` / caller-configured-wav API
        with ``synthesize()`` yielding AudioChunks; the old
        calls raise or produce empty files there, so they are
        only ever fallbacks for a legacy install.
        """
        synth = getattr(pv, "synthesize", None)
        if synth is None:
            return None
        try:
            chunks = list(synth(text, include_alignments=
                                include_alignments))
        except TypeError:
            chunks = list(synth(text))
        if chunks and hasattr(chunks[0], "audio_int16_bytes"):
            return chunks
        return None

    def synthesize(self, text: str, voice: Optional[VoiceProfile],
                   *, instruct: str = "") -> Any:
        pv = self._resolve(voice)
        chunks = self._chunks(pv, text)
        if chunks is not None:
            raw = b"".join(c.audio_int16_bytes for c in chunks)
            rate = getattr(chunks[0], "sample_rate", 0)
            if rate:
                self.sample_rate = int(rate)
        elif hasattr(pv, "synthesize_stream_raw"):
            # legacy piper-tts: raw int16 PCM chunks, no temp files
            raw = b"".join(pv.synthesize_stream_raw(text))
        elif hasattr(pv, "synthesize_wav"):
            import io

            buf = io.BytesIO()
            with wave.open(buf, "wb") as wav_file:
                pv.synthesize_wav(text, wav_file)
            buf.seek(0)
            with wave.open(buf, "rb") as wav_file:
                raw = wav_file.readframes(wav_file.getnframes())
        else:
            raise RuntimeError(
                "piper voice object exposes no synthesis API this "
                "backend can drive (looked for synthesize / "
                "synthesize_stream_raw / synthesize_wav)")
        if not raw:
            raise ValueError("piper produced no audio")
        vals = struct.unpack("<%dh" % (len(raw) // 2), raw)
        return [v / 32768.0 for v in vals]

    def synthesize_aligned(self, text: str,
                           voice: Optional[VoiceProfile],
                           *, instruct: str = "") -> tuple[Any, list]:
        """Synthesize + word timings grouped from phoneme alignments.

        Returns ``(audio, words)``. Two population routes, both
        read off the synthesis itself: per-phoneme timestamp
        entries on the chunks, or per-phoneme sample counts
        (cumulative counts ÷ sample rate). Phonemes are grouped
        into words on the phonemizer's own ``" "`` boundaries.
        A voice/build that populates neither yields ``words ==
        []`` — UniversalTTS.speak_aligned reports the alignment
        unavailable; timings are never reconstructed.
        """
        pv = self._resolve(voice)
        chunks = self._chunks(pv, text, include_alignments=True)
        if chunks is None:
            return self.synthesize(text, voice, instruct=instruct), []
        raw = b"".join(c.audio_int16_bytes for c in chunks)
        if not raw:
            raise ValueError("piper produced no audio")
        vals = struct.unpack("<%dh" % (len(raw) // 2), raw)
        audio: Any = [v / 32768.0 for v in vals]
        # phoneme sequence (with " " word boundaries), flattened
        # across the voice's per-sentence phonemization
        try:
            phonemes = [p for sentence in pv.phonemize(text)
                        for p in sentence]
        except Exception as exc:  # noqa: BLE001 - audio stands alone
            # Alignment is garnish on real audio: a phonemizer failure
            # returns the audio unaligned, but the failure is recorded
            # — an always-empty alignment track must be diagnosable.
            record_failure("tts.synthesize_aligned.phonemize", exc)
            return audio, []
        # per-phoneme (start, end) spans across all chunks; any
        # chunk that populates neither route voids the whole
        # alignment (a partial timing track is worse than none)
        spans: list[tuple[float, float]] = []
        offset = 0.0
        for chunk in chunks:
            rate = float(getattr(chunk, "sample_rate", 0)
                         or self.sample_rate)
            got = _piper_chunk_spans(chunk, offset, rate)
            if got is None:
                return audio, []
            spans.extend(got)
            offset += len(chunk.audio_int16_array) / rate
        if len(spans) != len(phonemes):
            return audio, []
        words: list[dict[str, Any]] = []
        tokens = text.split()
        groups: list[list[int]] = [[]]
        for i, ph in enumerate(phonemes):
            if ph == " ":
                groups.append([])
            else:
                groups[-1].append(i)
        groups = [g for g in groups if g]
        if len(groups) != len(tokens):
            return audio, []
        for tok, group in zip(tokens, groups):
            words.append({"text": tok,
                          "start": round(spans[group[0]][0], 4),
                          "end": round(spans[group[-1]][1], 4)})
        return audio, words


class F5TTSBackend:
    """F5-TTS: highest-fidelity single-shot cloning, flow matching.

    MIT code — but the **pretrained checkpoints are CC-BY-NC**
    (Emilia-trained): research/personal use, NOT commercial products.
    Needs a 5–15s reference clip (``VoiceProfile.reference_audio_path``)
    — F5-TTS has no preset voices, so a voice without reference audio
    raises a helpful error. ``voice.prompt_text`` is used as the
    reference transcript when set; otherwise F5's own ASR transcribes
    the clip (extra GPU memory/time).

    ``pip install f5-tts``. ~3GB VRAM for the base model.
    """

    name = "f5tts"
    supports_native_tags = False
    supports_cloning = True
    supports_streaming = False  # flow-matching needs the full target up
                                # front — streaming-hostile by design
    sample_rate = 24000

    def __init__(self, model: str = "") -> None:
        try:
            from f5_tts.api import F5TTS
        except ImportError as exc:
            raise RuntimeError(
                "f5tts backend needs: pip install f5-tts") from exc
        self.model_id = (model or os.environ.get("F5TTS_MODEL", "")
                         or "F5TTS_v1_Base")
        self.model = F5TTS(model=self.model_id)

    def synthesize(self, text: str, voice: Optional[VoiceProfile],
                   *, instruct: str = "") -> Any:
        if voice is not None:
            voice.validate_for_cloning()
        ref = voice.reference_audio_path if voice else None
        if not ref:
            raise RuntimeError(
                "f5tts needs a voice with reference audio — register one "
                "with upload_voice()/clone() first; F5-TTS has no preset "
                "voices")
        ref_text = (voice.prompt_text or "").strip() if voice else ""
        if not ref_text:
            _log.info("f5tts: no prompt_text — F5 will ASR the "
                      "reference clip itself (needs extra GPU memory)")
        wav, sr, _spec = self.model.infer(
            ref_file=ref, ref_text=ref_text, gen_text=text)
        self.sample_rate = int(sr or 24000)
        try:
            import numpy as np

            return np.asarray(wav, dtype=np.float32).reshape(-1)
        except ImportError:
            return [float(v) for v in wav]


class OmniVoiceBackend:
    """OmniVoice (k2-fsa): 600+ languages, Apache-2.0, RTF ~0.025.

    Diffusion-LM zero-shot TTS: cloning from 3–15s reference audio,
    natural-language voice design ("female, low pitch, british accent"
    via the ``instruct`` arg or the voice profile's ``description``),
    native non-verbal symbols (``[laughter]`` ``[sigh]`` ``[sniff]`` —
    see the director's ``render_omnivoice``), and multi-speaker
    ``[Speaker_N]:`` scripts.

    ``pip install omnivoice`` (+ torch). GPU recommended; CPU offload
    is automatic. Model: ``k2-fsa/OmniVoice`` on HuggingFace
    (override with ``OMNIVOICE_MODEL_ID``).
    """

    name = "omnivoice"
    supports_native_tags = True
    supports_cloning = True
    supports_streaming = False  # whole-utterance only
    sample_rate = 24000

    def __init__(self, model_id: str = "") -> None:
        try:
            from omnivoice import OmniVoice
        except ImportError as exc:
            raise RuntimeError(
                "omnivoice backend needs: pip install omnivoice") from exc
        self.model_id = (model_id or os.environ.get("OMNIVOICE_MODEL_ID",
                                                    "")
                         or "k2-fsa/OmniVoice")
        device_map = os.environ.get("OMNIVOICE_DEVICE_MAP", "") or "auto"
        self.model = OmniVoice.from_pretrained(
            self.model_id, device_map=device_map, dtype="auto")

    def synthesize(self, text: str, voice: Optional[VoiceProfile],
                   *, instruct: str = "") -> Any:
        if voice is not None:
            voice.validate_for_cloning()
        ref = voice.reference_audio_path if voice else None
        kwargs: dict[str, Any] = {}
        if ref:
            kwargs["ref_audio"] = ref
            ref_text = (voice.prompt_text or "").strip() if voice else ""
            if ref_text:
                kwargs["ref_text"] = ref_text
        design = instruct or (voice.description if voice else "")
        if design:
            kwargs["instruct"] = design
        out = self.model.generate(text=text, **kwargs)
        try:
            import numpy as np

            return np.asarray(out, dtype=np.float32).reshape(-1)
        except ImportError:
            return [float(v) for v in out]


class Qwen3TTSBackend:
    """Qwen3-TTS (Alibaba): expressive Apache-2.0 TTS, 0.6B / 1.7B.

    Native paralinguistic tags (``[laugh]`` ``[sigh]`` ``[yawn]``
    ``[wow]`` ``[giggle]`` ``[scoff]``) and per-line ``[emotion]``
    switching — canonical markup is already its vocabulary — plus
    instruction-driven style ("speak with great enthusiasm") through
    the ``instruct`` arg, 10 languages, streaming-capable.

    Two model flavors, picked automatically:

    - voice **with** reference audio → the ``Base`` model
      (default ``Qwen/Qwen3-TTS-12Hz-0.6B-Base``), 3s rapid cloning;
    - voice **without** reference → the ``CustomVoice`` model, premium
      preset speakers (``VoiceProfile.preset_id``, default "Vivian").

    ``pip install qwen-tts`` (+ torch; flash-attn recommended on GPU).
    The 0.6B is the most CPU-friendly expressive open model here.
    """

    name = "qwen3tts"
    supports_native_tags = True    # inline [laugh]/[sigh]/… + [emotion]
    supports_streaming = False  # whole-utterance in this backend
    supports_cloning = True        # via the Base model
    sample_rate = 24000

    _LANG_NAMES = {
        "en": "English", "zh": "Chinese", "ja": "Japanese",
        "ko": "Korean", "es": "Spanish", "fr": "French",
        "de": "German", "it": "Italian", "pt": "Portuguese",
        "ru": "Russian", "ar": "Arabic", "hi": "Hindi",
    }

    def __init__(self, model: str = "", base_model: str = "",
                 custom_model: str = "") -> None:
        try:
            from qwen_tts import Qwen3TTSModel
        except ImportError as exc:
            raise RuntimeError(
                "qwen3tts backend needs: pip install qwen-tts") from exc
        self._Qwen3TTSModel = Qwen3TTSModel
        self.base_model_id = (base_model
                              or os.environ.get("QWEN3_TTS_BASE_MODEL", "")
                              or "Qwen/Qwen3-TTS-12Hz-0.6B-Base")
        self.custom_model_id = (custom_model or model
                                or os.environ.get("QWEN3_TTS_MODEL", "")
                                or "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice")
        self.device_map = os.environ.get("QWEN3_TTS_DEVICE_MAP", "") or "auto"
        self._models: dict[str, Any] = {}

    def _load(self, kind: str) -> Any:
        if kind not in self._models:
            model_id = (self.base_model_id if kind == "base"
                        else self.custom_model_id)
            self._models[kind] = self._Qwen3TTSModel.from_pretrained(
                model_id, device_map=self.device_map, dtype="auto")
        return self._models[kind]

    @classmethod
    def _language(cls, voice: Optional[VoiceProfile]) -> str:
        code = (voice.language if voice else "") or "en"
        code = code.replace("_", "-").split("-")[0].lower()
        return cls._LANG_NAMES.get(code, "Auto")

    def synthesize(self, text: str, voice: Optional[VoiceProfile],
                   *, instruct: str = "") -> Any:
        if voice is not None:
            voice.validate_for_cloning()
        language = self._language(voice)
        ref = voice.reference_audio_path if voice else None
        if ref:
            model = self._load("base")
            ref_text = (voice.prompt_text or "").strip() if voice else ""
            wavs, sr = model.generate_voice_clone(
                text=text, language=language, ref_audio=ref,
                ref_text=ref_text or " ")
        else:
            model = self._load("custom")
            speaker = (voice.preset_id if voice and voice.preset_id
                       else "Vivian")
            kwargs: dict[str, Any] = {"instruct": instruct} if instruct \
                else {}
            wavs, sr = model.generate_custom_voice(
                text=text, language=language, speaker=speaker, **kwargs)
        self.sample_rate = int(sr or 24000)
        first = wavs[0] if isinstance(wavs, (list, tuple)) else wavs
        try:
            import numpy as np

            return np.asarray(first, dtype=np.float32).reshape(-1)
        except ImportError:
            return [float(v) for v in first]


def _resample_linear(samples: list, src_rate: int, dst_rate: int) -> list:
    """Pure-Python linear resampler (stdlib only).

    Normalizes whatever the OS speech service emits to the backend's
    canonical rate.
    """
    if src_rate == dst_rate or not samples:
        return list(samples)
    ratio = src_rate / dst_rate
    out_len = int(len(samples) / ratio)
    out: list = []
    for i in range(out_len):
        pos = i * ratio
        j = int(pos)
        frac = pos - j
        a = samples[j]
        b = samples[j + 1] if j + 1 < len(samples) else a
        out.append(a + (b - a) * frac)
    return out


def _extended80_to_float(data: bytes) -> float:
    """IEEE 754 80-bit extended → float (AIFF sample rates)."""
    import struct as _struct

    if len(data) != 10:
        raise ValueError("bad 80-bit extended float")
    expon = _struct.unpack(">H", data[0:2])[0]
    mant = int.from_bytes(data[2:10], "big")
    if expon & 0x7FFF == 0 and mant == 0:
        return 0.0
    sign = -1.0 if expon & 0x8000 else 1.0
    return sign * (mant / float(1 << 63)) * (2.0 ** ((expon & 0x7FFF)
                                                   - 16383))


def _aiff_to_wav_bytes(blob: bytes) -> bytes:
    """AIFF/AIFF-C bytes → WAV bytes. Pure stdlib, no aifc.

    macOS `say` writes AIFF-C with 'sowt' (little-endian) or plain AIFF
    (big-endian); both are handled. Only uncompressed PCM is supported —
    anything else fails fast with a clear error instead of garbage
    audio.
    """
    import io
    import struct as _struct

    if len(blob) < 12 or blob[0:4] != b"FORM":
        raise ValueError("not an AIFF file")
    form_type = blob[8:12]
    if form_type not in (b"AIFF", b"AIFC"):
        raise ValueError(f"unsupported AIFF form type: {form_type!r}")

    channels = width = rate = None
    frames = b""
    little = False
    pos = 12
    while pos + 8 <= len(blob):
        ck_id = blob[pos:pos + 4]
        ck_size = _struct.unpack(">I", blob[pos + 4:pos + 8])[0]
        data = blob[pos + 8:pos + 8 + ck_size]
        if ck_id == b"COMM":
            channels = _struct.unpack(">h", data[0:2])[0]
            width = _struct.unpack(">h", data[6:8])[0] // 8
            rate = int(_extended80_to_float(data[8:18]))
            if form_type == b"AIFC":
                comp = data[18:22]
                if comp == b"sowt":
                    little = True
                elif comp != b"NONE":
                    raise ValueError(
                        f"unsupported AIFF-C compression: {comp!r}")
        elif ck_id == b"SSND":
            offset = _struct.unpack(">I", data[0:4])[0]
            frames = data[8 + offset:]
        pos += 8 + ck_size + (ck_size & 1)  # chunks are even-padded
    if channels is None or width is None or rate is None:
        raise ValueError("AIFF missing COMM chunk")
    if not frames:
        raise ValueError("AIFF missing SSND chunk")
    if width != 2:
        raise ValueError(f"unsupported AIFF sample width: {width * 8}-bit")
    if not little:
        # big-endian → little-endian 16-bit swap
        frames = b"".join(frames[i:i + 2][::-1]
                          for i in range(0, len(frames) - 1, 2))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(frames)
    return buf.getvalue()


class SystemTTSBackend:
    """The OS's own speech service — pure stdlib, zero pip packages.

    macOS: `say` · Linux: `espeak-ng`/`espeak --stdout` · Windows:
    PowerShell System.Speech. Dead last in auto mode: worst quality of
    the lot, but it makes the module *work with nothing installed* —
    the standing fallback behind every neural backend. Not cloning (no
    consent gate); voice profiles' preset_id maps to the OS voice name
    on macOS (`say -v`) and Windows (SelectVoice).
    """

    name = "system"
    supports_native_tags = False
    supports_cloning = False
    supports_streaming = False  # one subprocess call per utterance
    sample_rate = 22050

    _MISSING = ("system TTS: no OS speech service found — macOS ships "
                "`say`; on Linux install espeak-ng (`apt install "
                "espeak-ng`, Termux: `pkg install espeak`); Windows "
                "needs PowerShell")

    def __init__(self, *, lang: Optional[str] = None) -> None:
        self.lang = lang or os.environ.get("SYSTEM_TTS_LANG", "")
        self._kind, self._exe = self.detect()

    @staticmethod
    def detect() -> tuple[Optional[str], Optional[str]]:
        """(kind, executable) of the OS speech service, or (None, None).

        Delegates to the ONE canonical system-TTS order
        (``tools/audio.py::detect_tts_engines`` / ``TTS_ENGINE_ORDER``)
        and takes the first engine this backend can actually drive
        (espeak-ng → ``espeak``, ``say`` → ``say``). pico2wave /
        edge_tts are in the canonical order but are driven by other
        backends, so SystemTTS skips them. PowerShell is the win32
        last resort ONLY when the canonical list is empty: ``/tts``
        cannot drive PowerShell (``tools/audio.py::_tts_local``
        rejects unknown engines), so it is a SystemTTS-only fallback,
        not a second order — and it must never win while espeak-ng
        is present (the G7 divergence: vocal picked PowerShell
        System.Speech, which has no voices on Server editions).
        """
        from ..tools.audio import detect_tts_engines

        for engine in detect_tts_engines():
            if engine == "espeak_ng":
                exe = shutil.which("espeak-ng") or shutil.which("espeak")
                if exe:
                    return ("espeak", exe)
            elif engine == "say" and sys.platform == "darwin":
                # `say` is the macOS OS service; SystemTTS drives it with
                # macOS flags, so it only counts on darwin.
                exe = shutil.which("say")
                if exe:
                    return ("say", exe)
        if sys.platform == "win32":
            exe = shutil.which("powershell") or shutil.which("pwsh")
            return ("powershell", exe) if exe else (None, None)
        return (None, None)

    @classmethod
    def available(cls) -> bool:
        kind, _exe = cls.detect()
        return kind is not None

    # -- synthesis -----------------------------------------------------
    def synthesize(self, text: str, voice: Optional[VoiceProfile],
                   *, instruct: str = "") -> Any:
        if not self._exe:
            raise RuntimeError(self._MISSING)
        text = " ".join(str(text or "").split())
        if not text:
            return []
        import tempfile

        with tempfile.TemporaryDirectory(prefix="devon-system-tts-") as tmp:
            if self._kind == "say":
                blob = self._via_say(text, voice, tmp)
            elif self._kind == "espeak":
                blob = self._via_espeak(text)
            elif self._kind == "powershell":
                blob = self._via_powershell(text, voice, tmp)
            else:  # pragma: no cover — detect() already failed above
                raise RuntimeError(self._MISSING)
        samples, rate = HFEndpointBackend._decode_wav(blob)
        if rate != self.sample_rate:
            samples = _resample_linear(samples, rate, self.sample_rate)
        return samples

    def _run(self, cmd: list) -> Any:
        import subprocess

        try:
            return subprocess.run(cmd, check=True, capture_output=True,
                                  timeout=180)
        except FileNotFoundError:
            raise RuntimeError(self._MISSING)
        except subprocess.CalledProcessError as exc:
            err = (exc.stderr or b"").decode("utf-8", "replace")[:300]
            raise RuntimeError(f"system TTS ({self._kind}) failed: "
                               f"{err or exc}")

    def _via_say(self, text: str, voice: Optional[VoiceProfile],
                 tmp: str) -> bytes:
        out = os.path.join(tmp, "out.aiff")
        cmd = [self._exe, "-o", out]
        vname = voice.preset_id if voice and voice.preset_id else ""
        if vname:
            cmd += ["-v", vname]
        cmd.append(text)
        self._run(cmd)
        with open(out, "rb") as fh:
            return _aiff_to_wav_bytes(fh.read())

    def _via_espeak(self, text: str) -> bytes:
        cmd = [self._exe, "--stdout", "-s", "175"]
        if self.lang:
            cmd += ["-v", self.lang]
        cmd.append(text)
        blob = self._run(cmd).stdout
        if blob:
            return blob
        # --stdout yielded nothing (seen on Windows: 0 bytes, which
        # used to reach _decode_wav as a bare EOFError and surface as
        # "TTS vocal failed ()"). Retry via -w to a temp file — the
        # exact invocation the /tts path (tools/audio.py) uses and
        # the one proven working on the owner's box.
        import tempfile

        out = os.path.join(tempfile.gettempdir(),
                           f"devon-system-tts-{os.getpid()}.wav")
        cmd2 = [self._exe, "-s", "175"]
        if self.lang:
            cmd2 += ["-v", self.lang]
        cmd2 += ["-w", out, text]
        try:
            self._run(cmd2)
            with open(out, "rb") as fh:
                blob = fh.read()
        except FileNotFoundError:
            blob = b""
        finally:
            try:
                os.remove(out)
            except OSError as e:
                record_failure('tts.SystemTTSBackend._via_espeak:2054', e)
        if not blob:
            raise RuntimeError(
                "system TTS (espeak) produced no audio — "
                "espeak-ng wrote nothing to stdout or file")
        return blob

    def _via_powershell(self, text: str, voice: Optional[VoiceProfile],
                        tmp: str) -> bytes:
        out = os.path.join(tmp, "out.wav")
        vname = (voice.preset_id if voice and voice.preset_id
                 else "").replace("'", "''")
        select = f"$s.SelectVoice('{vname}');" if vname else ""
        script = ("Add-Type -AssemblyName System.Speech;"
                  "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
                  f"{select}$s.SetOutputToWaveFile('{out}');"
                  "$s.Speak(@\"\n" + text.replace('"', '""') + "\n\"@);"
                  "$s.Dispose()")
        self._run([self._exe, "-NoProfile", "-NonInteractive",
                   "-Command", script])
        with open(out, "rb") as fh:
            return fh.read()


class KittenTTSBackend:
    """KittenTTS (KittenML): the tiny-CPU tier, Apache-2.0.

    15–80M params (25MB smallest), ONNX, CPU-only, 24kHz, 8 built-in
    voices (bella, jasper, luna, bruno, rosie, hugo, kiki, leo),
    adjustable ``speed``. This is the backend the module was missing:
    genuinely usable on a bare box — phone, Termux, Raspberry Pi —
    with zero GPU and a ~100ms startup.

    ``pip install kittentts`` — weights auto-download from HuggingFace
    (``KittenML/kitten-tts-nano-0.1``). ``KITTEN_MODEL`` overrides the
    checkpoint, ``KITTEN_VOICE`` the default voice, ``KITTEN_SPEED``
    the default rate.
    """

    name = "kitten"
    supports_native_tags = False
    supports_cloning = False  # fixed voice set, no zero-shot cloning
    supports_streaming = False  # whole-utterance, but RTF << 1 on CPU
    sample_rate = 24000
    _supports_opts = ("speed",)

    VOICES = ("bella", "jasper", "luna", "bruno", "rosie", "hugo",
              "kiki", "leo")

    def __init__(self, model: str = "", voice: str = "") -> None:
        try:
            from kittentts import KittenTTS
        except ImportError as exc:
            raise RuntimeError(
                "kitten backend needs: pip install kittentts") from exc
        self.model_id = (model or os.environ.get("KITTEN_MODEL", "")
                         or "KittenML/kitten-tts-nano-0.1")
        self.default_voice = (voice or os.environ.get("KITTEN_VOICE", "")
                              or "bella").lower()
        if self.default_voice not in self.VOICES:
            raise ValueError(
                f"unknown kitten voice {self.default_voice!r}; use one of "
                f"{', '.join(self.VOICES)}")
        try:
            self.model = KittenTTS(self.model_id)
        except Exception as exc:
            raise RuntimeError(
                f"kitten failed to load {self.model_id!r}: {exc}") from exc
        try:
            self.default_speed = float(
                os.environ.get("KITTEN_SPEED", "1.0") or 1.0)
        except ValueError:
            self.default_speed = 1.0

    def _voice_for(self, voice: Optional[VoiceProfile]) -> str:
        v = ((voice.preset_id if voice and voice.preset_id else "")
             or self.default_voice).lower()
        return v if v in self.VOICES else self.default_voice

    def synthesize(self, text: str, voice: Optional[VoiceProfile],
                   *, instruct: str = "", speed: float = 0.0) -> Any:
        rate = speed or self.default_speed
        try:
            import numpy as np
        except ImportError:
            np = None  # type: ignore[assignment]
        out = self.model.generate(text, voice=self._voice_for(voice),
                                  speed=rate)
        if np is not None:
            return np.asarray(out, dtype=np.float32).reshape(-1)
        return [float(v) for v in out]


def _spark_repo_dir() -> str:
    """Locate a Spark-TTS checkout (no pip package exists upstream)."""
    explicit = os.environ.get("SPARK_TTS_DIR", "").strip()
    candidates = [explicit,
                  os.path.expanduser("~/.nomorals/models/Spark-TTS")]
    for c in candidates:
        if c and os.path.isfile(os.path.join(c, "cli", "inference.py")):
            return c
    return ""


def _spark_available() -> bool:
    return bool(_spark_repo_dir())


class SparkTTSBackend:
    """Spark-TTS (SparkAudio): fastest free zero-shot, Apache-2.0.

    0.5B LLM, ~50x realtime, zero-shot cloning from prompt
    text + prompt audio, plus *controllable* voice creation
    (``--gender``/``--pitch``/``--speed``: very_low…very_high).

    No pip package upstream — clone once::

        git clone https://github.com/SparkAudio/Spark-TTS.git \\
            ~/.nomorals/models/Spark-TTS
        # then inside it: pip install -r requirements.txt
        # weights: SparkAudio/Spark-TTS-0.5B from HuggingFace

    or point ``SPARK_TTS_DIR`` at the checkout and ``SPARK_MODEL_DIR``
    at the weights. ``SPARK_DEVICE`` selects cuda index (default "0").
    This backend shells to the repo's own ``cli.inference`` — the
    supported interface — and surfaces its stderr honestly on failure.
    """

    name = "spark"
    supports_native_tags = False
    supports_cloning = True
    supports_streaming = False
    sample_rate = 16000
    _supports_opts = ("speed",)

    _SPEED_WORDS = {0.7: "very_low", 0.85: "low", 1.0: "medium",
                    1.2: "high", 1.4: "very_high"}

    def __init__(self, model_dir: str = "") -> None:
        self.repo = _spark_repo_dir()
        if not self.repo:
            raise RuntimeError(
                "spark backend needs the Spark-TTS checkout: "
                "git clone https://github.com/SparkAudio/Spark-TTS.git "
                "~/.nomorals/models/Spark-TTS (or set SPARK_TTS_DIR)")
        self.model_dir = (model_dir
                          or os.environ.get("SPARK_MODEL_DIR", "")
                          or os.path.join(self.repo, "pretrained_models",
                                          "Spark-TTS-0.5B"))
        if not os.path.isdir(self.model_dir):
            raise RuntimeError(
                f"spark weights not found at {self.model_dir!r} — "
                "snapshot_download(\"SparkAudio/Spark-TTS-0.5B\") there")
        self.device = os.environ.get("SPARK_DEVICE", "0")

    @staticmethod
    def _speed_word(speed: float) -> str:
        if speed <= 0:
            return "medium"
        best, best_d = "medium", 99.0
        for k, w in SparkTTSBackend._SPEED_WORDS.items():
            d = abs(k - speed)
            if d < best_d:
                best, best_d = w, d
        return best

    def synthesize(self, text: str, voice: Optional[VoiceProfile],
                   *, instruct: str = "", speed: float = 0.0,
                   gender: str = "", pitch: str = "") -> Any:
        import tempfile
        if voice is not None:
            voice.validate_for_cloning()
        ref = voice.reference_audio_path if voice else None
        prompt_text = (voice.transcript if voice and voice.transcript
                       else "")
        tmp = tempfile.mkdtemp(prefix="spark_")
        cmd = [sys.executable, "-m", "cli.inference",
               "--text", text,
               "--device", self.device,
               "--save_dir", tmp,
               "--model_dir", self.model_dir]
        if ref:
            cmd += ["--prompt_speech_path", ref]
            if prompt_text:
                cmd += ["--prompt_text", prompt_text]
        else:
            # voice creation mode: controllable virtual speaker
            cmd += ["--gender", gender or os.environ.get(
                "SPARK_GENDER", "female"),
                    "--pitch", pitch or os.environ.get(
                        "SPARK_PITCH", "medium"),
                    "--speed", self._speed_word(speed)]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=600, cwd=self.repo)
        wavs = sorted(Path(tmp).glob("*.wav"))
        if proc.returncode != 0 or not wavs:
            raise RuntimeError(
                "spark inference failed: "
                f"{(proc.stderr or proc.stdout or '')[:400]}")
        import wave as _wave
        with _wave.open(str(wavs[0]), "rb") as w:
            sr = w.getframerate()
            raw = w.readframes(w.getnframes())
        self.sample_rate = sr
        # float samples in [-1, 1] — the backend contract
        return [v / 32768.0 for v in array("h", raw)]


class ZonosBackend:
    """Zonos v0.1 (Zyphra): the most *controllable* open TTS, Apache-2.0.

    1.6B, 200k hours, 44.1kHz, zero-shot cloning from 10–30s — and an
    **8-D emotion vector** (happiness, sadness, disgust, fear, surprise,
    anger, other, neutral) plus speaking-rate / pitch / frequency
    conditioning. The director's ``render_zonos`` maps canonical
    emotions straight onto that vector — no other open backend takes
    emotion this literally.

    Install from source (no pip package upstream)::

        git clone https://github.com/Zyphra/Zonos.git
        # inside: uv sync  (or pip install -e .)

    then ``import zonos`` must work. ``ZONOS_MODEL`` picks the
    checkpoint (default ``Zyphra/Zonos-v0.1-hybrid``; the
    ``-transformer`` variant is higher fidelity, hungrier).
    """

    name = "zonos"
    supports_native_tags = True  # via [zonos-emo:{...}] control tags
    supports_cloning = True
    supports_streaming = False
    sample_rate = 24000
    _supports_opts = ("speed",)

    #: canonical emotion → 8-D Zonos vector
    #: (happiness, sadness, disgust, fear, surprise, anger, other, neutral)
    EMOTION_VECTORS: dict[str, tuple] = {
        "happy": (0.9, 0.05, 0.0, 0.0, 0.1, 0.0, 0.0, 0.1),
        "excited": (0.7, 0.0, 0.0, 0.0, 0.5, 0.0, 0.0, 0.1),
        "sad": (0.05, 0.9, 0.0, 0.0, 0.0, 0.0, 0.0, 0.1),
        "angry": (0.0, 0.0, 0.1, 0.1, 0.0, 0.9, 0.0, 0.0),
        "fearful": (0.0, 0.1, 0.0, 0.9, 0.1, 0.0, 0.0, 0.0),
        "scared": (0.0, 0.1, 0.0, 0.9, 0.1, 0.0, 0.0, 0.0),
        "disgusted": (0.0, 0.1, 0.9, 0.0, 0.0, 0.1, 0.0, 0.0),
        "surprised": (0.2, 0.0, 0.0, 0.1, 0.9, 0.0, 0.0, 0.0),
        "calm": (0.2, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.7),
        "tender": (0.4, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.4),
        "sarcastic": (0.1, 0.0, 0.1, 0.0, 0.0, 0.0, 0.6, 0.2),
        "nervous": (0.0, 0.0, 0.0, 0.5, 0.0, 0.0, 0.3, 0.1),
        "confident": (0.5, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.3),
        "tired": (0.0, 0.5, 0.0, 0.0, 0.0, 0.0, 0.0, 0.4),
        "neutral": (0.1, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.8),
    }

    _EMO_TAG_RE = re.compile(r"\[zonos-emo:(\{.*?\})\]")

    def __init__(self, model_id: str = "") -> None:
        try:
            from zonos.model import Zonos
        except ImportError as exc:
            raise RuntimeError(
                "zonos backend needs the Zonos checkout on the path: "
                "git clone https://github.com/Zyphra/Zonos.git "
                "then pip install -e . (or uv sync)") from exc
        self.model_id = (model_id or os.environ.get("ZONOS_MODEL", "")
                         or "Zyphra/Zonos-v0.1-hybrid")
        try:
            import torch
            device = ("cuda" if torch.cuda.is_available() else "cpu")
        except ImportError:
            device = "cpu"
        try:
            self.model = Zonos.from_pretrained(self.model_id, device=device)
            if device == "cuda":
                self.model.bfloat16()
        except Exception as exc:
            raise RuntimeError(
                f"zonos failed to load {self.model_id!r}: {exc}") from exc
        self.device = device

    def _speaker_embedding(self, voice: Optional[VoiceProfile]) -> Any:
        if voice is None:
            return None
        voice.validate_for_cloning()
        ref = voice.reference_audio_path
        if not ref:
            return None
        import torch
        import torchaudio
        wav, sr = torchaudio.load(ref)
        embed = getattr(self.model, "make_speaker_embedding",
                        None) or getattr(self.model, "embed_spk_audio", None)
        if embed is None:
            raise RuntimeError("zonos model has no speaker-embedding method")
        with torch.no_grad():
            return embed(wav, sr)

    @classmethod
    def _extract_emotion(cls, text: str) -> tuple[str, list[float]]:
        """Pull [zonos-emo:{...}] control tags out of the text.

        Returns (clean_text, 8-D vector). Multiple tags merge (last
        wins per key); absent tags → neutral.
        """
        vec = dict(zip(
            ("happiness", "sadness", "disgust", "fear", "surprise",
             "anger", "other", "neutral"),
            cls.EMOTION_VECTORS["neutral"]))

        def _merge(m: re.Match) -> str:
            try:
                import json as _json
                data = _json.loads(m.group(1))
                for k, v in data.items():
                    if k in vec:
                        vec[k] = max(0.0, min(1.0, float(v)))
            except (ValueError, TypeError) as e:
                record_failure('tts.ZonosBackend._extract_emotion._merge:2372', e)
            return " "

        clean = cls._EMO_TAG_RE.sub(_merge, text)
        clean = re.sub(r"\s{2,}", " ", clean).strip()
        return clean, [vec[k] for k in (
            "happiness", "sadness", "disgust", "fear", "surprise",
            "anger", "other", "neutral")]

    def synthesize(self, text: str, voice: Optional[VoiceProfile],
                   *, instruct: str = "", speed: float = 0.0) -> Any:
        import torch
        from zonos.conditioning import make_cond_dict
        clean, emo_vec = self._extract_emotion(text)
        if not clean.strip():
            raise ValueError("nothing to synthesize")
        speaker = self._speaker_embedding(voice)
        cond_args: dict[str, Any] = {
            "text": clean,
            "language": "en-us",
        }
        if speaker is not None:
            cond_args["speaker"] = speaker
        # 8-D emotion vector — the Zonos-native control surface.
        try:
            cond_args["emotion"] = torch.tensor(
                [emo_vec], dtype=torch.float32, device=self.device)
            cond_dict = make_cond_dict(**cond_args)
        except TypeError:
            # older Zonos builds without emotion conditioning
            cond_args.pop("emotion", None)
            cond_dict = make_cond_dict(**cond_args)
        if speed and abs(speed - 1.0) > 0.02:
            try:
                cond_dict = make_cond_dict(
                    speaking_rate=15.0 * speed, **{
                        k: v for k, v in cond_args.items()
                        if k != "speaking_rate"})
            except TypeError as e:
                record_failure('tts.ZonosBackend.synthesize:2411', e)
        conditioning = self.model.prepare_conditioning(cond_dict)
        codes = self.model.generate(conditioning)
        wavs = self.model.autoencoder.decode(codes).cpu()
        native_sr = int(getattr(self.model.autoencoder, "sampling_rate",
                                44100) or 44100)
        floats = wavs[0].flatten().tolist()
        if native_sr != self.sample_rate:
            floats = _resample_linear(floats, native_sr, self.sample_rate)
        return floats


_BACKENDS = {"bark": BarkBackend, "xtts": XTTSBackend,
             "kokoro": KokoroBackend, "cosyvoice": CosyVoiceBackend,
             "dia": DiaBackend, "orpheus": OrpheusBackend,
             "hf-endpoint": HFEndpointBackend,
             "chatterbox": ChatterboxBackend, "piper": PiperBackend,
             "f5tts": F5TTSBackend, "omnivoice": OmniVoiceBackend,
             "qwen3tts": Qwen3TTSBackend, "system": SystemTTSBackend,
             "kitten": KittenTTSBackend, "spark": SparkTTSBackend,
             "zonos": ZonosBackend}


def _make_diffsinger():
    from .singing import DiffSingerBackend
    return DiffSingerBackend()


# DiffSinger is registered lazily (its __init__ probes for voicebanks).
_BACKENDS["diffsinger"] = _make_diffsinger  # type: ignore[assignment]


def _make_vits():
    from .vits.backend import VITSBackend
    return VITSBackend()


# VITS is registered lazily (its __init__ probes for exported models).
_BACKENDS["vits"] = _make_vits  # type: ignore[assignment]

#: backend name → importable module proving it is installed. (This also
#: fixes a latent KeyError: "hf-endpoint" was in _BACKENDS but missing
#: from the old inline spec map.)
#: "system" maps to None — it needs no pip package, only an OS speech
#: service (see SystemTTSBackend.available()).
_BACKEND_SPECS = {"bark": "bark", "xtts": "TTS", "kokoro": "kokoro",
                  "cosyvoice": "cosyvoice", "dia": "dia",
                  "orpheus": "orpheus_tts",
                  "hf-endpoint": "huggingface_hub",
                  "chatterbox": "chatterbox", "piper": "piper",
                  "f5tts": "f5_tts", "omnivoice": "omnivoice",
                  "qwen3tts": "qwen_tts", "system": None,
                  "kitten": "kittentts", "spark": None, "zonos": "zonos",
                  "diffsinger": None, "vits": None}  # in-repo: probed via construction


class _DialogueRenderError(Exception):
    """A dialogue render failed after its own per-turn cascade.

    Raised (wrapping the original) when the multi-speaker branch of
    :meth:`UniversalTTS._speak_impl` fails: each turn already went
    through ``speak()`` — i.e. through the auto fall-through — so the
    outer auto loop must NOT re-render the whole dialogue with the
    next backend. Distinct from a plain synthesize failure, which the
    outer loop retries with the next candidate.
    """


#: How long a backend that failed at synthesize time stays demoted in
#: auto selection. A fresh ``UniversalTTS`` is built per narration
#: segment, so without this every segment would re-pay a dead cloud
#: round-trip before falling through to the working backend.
_SYNTH_FAILURE_TTL_S = 600.0

#: backend name → ``time.monotonic()`` of its last synthesize (or
#: construction) failure. Read by ``_ordered_backends``; never removes
#: a backend, only demotes it to the end of the order until the TTL
#: expires — a transiently dead backend still gets tried last.
_FAILED_BACKENDS: dict[str, float] = {}


def _note_backend_failed(name: str) -> None:
    """Record that ``name`` could not serve — demote it for a while."""
    _FAILED_BACKENDS[name] = time.monotonic()


def _demote_failed_backends(order: list[str]) -> list[str]:
    """``order`` with recently-failed backends moved to the end.

    Relative order is preserved within each group; stale memo entries
    (older than the TTL) are dropped and the backend returns to its
    scored position.
    """
    now = time.monotonic()
    failed = {n for n, t in _FAILED_BACKENDS.items()
              if now - t <= _SYNTH_FAILURE_TTL_S}
    for name in list(_FAILED_BACKENDS):
        if now - _FAILED_BACKENDS[name] > _SYNTH_FAILURE_TTL_S:
            del _FAILED_BACKENDS[name]
    live = [n for n in order if n not in failed]
    dead = [n for n in order if n in failed]
    return live + dead


# ----------------------------------------------------
# WAV WRITING (stdlib only — no scipy)
# ----------------------------------------------------


def _piper_chunk_spans(chunk: Any, offset: float,
                       rate: float) -> list[tuple[float, float]] | None:
    """One piper AudioChunk → per-phoneme (start, end) spans.

    Two population routes: explicit per-phoneme timestamp
    entries, or per-phoneme sample counts (cumulative ÷ rate).
    ``None`` when the chunk populates neither — the caller voids
    the alignment rather than guessing the missing spans.
    """
    entries = getattr(chunk, "phoneme_alignments", None)
    if entries:
        spans: list[tuple[float, float]] = []
        for e in entries:
            start = next((getattr(e, k) for k in
                          ("start_time", "start_seconds", "start")
                          if isinstance(getattr(e, k, None),
                                        (int, float))), None)
            end = next((getattr(e, k) for k in
                        ("end_time", "end_seconds", "end")
                        if isinstance(getattr(e, k, None),
                                      (int, float))), None)
            if start is None or end is None:
                return None
            spans.append((offset + float(start), offset + float(end)))
        return spans
    counts = getattr(chunk, "phoneme_id_samples", None)
    if counts:
        spans = []
        cursor = offset
        for n in counts:
            step = float(n) / rate
            spans.append((cursor, cursor + step))
            cursor += step
        return spans
    return None


def _checked_alignment_words(words: Any) -> list[dict[str, Any]] | None:
    """Validate synthesis-side word timings before anyone trusts them.

    A backend claiming alignment must produce a non-empty list of
    ``{"text", "start", "end"}`` dicts with numeric, positive-length,
    non-decreasing spans. Anything else returns ``None`` and the
    caller reports the alignment unavailable — malformed timings
    are never passed downstream dressed as a measurement (§1.4).
    """
    if not isinstance(words, (list, tuple)) or not words:
        return None
    out: list[dict[str, Any]] = []
    prev_start = 0.0
    for w in words:
        if not isinstance(w, dict):
            return None
        text = str(w.get("text") or w.get("word") or "").strip()
        try:
            start = float(w["start"])
            end = float(w["end"])
        except (KeyError, TypeError, ValueError):
            return None
        if not text or end <= start or start < prev_start - 1e-9:
            return None
        prev_start = start
        out.append({"text": text, "start": round(start, 4),
                    "end": round(end, 4)})
    return out


def _to_int16(samples: Any, sample_rate: int) -> bytes:
    """Normalize samples (float list or numpy array, range ~[-1, 1]) to
    16-bit little-endian PCM bytes.

    Integer-typed sample containers (a numpy int array, a stdlib
    ``array('h')`` — the SegmentCache's shape) are already PCM:
    they scale by 1/32768 like the numpy int branch. Treating
    their values as float amplitudes clips every nonzero sample
    to ±32767 — a square wave — which is what cache-hit speak()
    calls used to write.
    """
    has_astype = hasattr(samples, "astype")
    if has_astype:
        arr = samples.astype("float64") if samples.dtype.kind == "f" \
            else (samples / 32768.0).astype("float64")
        clipped = [max(-1.0, min(1.0, float(v))) for v in arr.tolist()]
    elif getattr(samples, "typecode", "f") not in ("f", "d"):
        # stdlib array of ints (array('h') from the segment cache)
        clipped = [max(-1.0, min(1.0, v / 32768.0)) for v in samples]
    else:
        clipped = [max(-1.0, min(1.0, float(v))) for v in samples]
    return b"".join(struct.pack("<h", int(v * 32767)) for v in clipped)


def write_wav(path: str, samples: Any, sample_rate: int = 24000) -> int:
    """Write 16-bit mono PCM WAV.  Returns bytes written."""
    pcm = _to_int16(samples, sample_rate)
    with wave.open(path, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm)
    return len(pcm) + 44


# ----------------------------------------------------
# UNIFIED ENGINE
# ----------------------------------------------------


class UniversalTTS:
    """The unified voice engine.

    engine = UniversalTTS(backend="auto", voices_dir=".../voices")
    engine.voices.upload_voice("me", "my_sample.wav")
    out = engine.speak("[happy] omg baby I missed you [laughs]")
    # out -> {"path": ".../say.wav", "bytes": 240000,
    #         "sample_rate": 24000, "backend": "bark"}

    Live voice: ``speak_stream()`` yields audio chunks as they are
    generated (native streaming where the backend has a chunked API —
    Chatterbox Turbo, Orpheus — sentence-chunked for everything else)
    and never raises; the live loop plays chunk 1 while chunk 2 renders.
    """

    #: License map: which backends are safe for which audience.
    #: XTTS v2 is non-commercial — private (owner's own) use only.
    #: Everything else in the preference order is MIT/Apache-2.0 or system.
    _NONCOMMERCIAL_BACKENDS = _NONCOMMERCIAL_BACKENDS

    #: Env vars naming the default voice profile per audience. The
    #: owner's private voice (XTTS clone) vs the public assistant voice
    #: (Chatterbox) — resolved by :meth:`voice_for`, enforced by
    #: :meth:`_resolve_voice`.
    _VOICE_ENV = {"private": "NM_VOICE_PRIVATE", "public": "NM_VOICE_PUBLIC"}

    def __init__(self, backend: str = "auto", voices_dir: str = "voices",
                 default_sample_rate: int = 24000,
                 audience: str = "private",
                 purpose: str = "file") -> None:
        """``audience``: "private" (owner's own Devon — XTTS allowed for its
        best-in-class cloning) or "public" (community/shared surfaces —
        XTTS is structurally excluded, MIT-safe backends only).

        ``purpose``: "file" (quality-first backend selection — briefings,
        songs, voice notes) or "live" (latency-first + streaming-capable
        first — the live voice loop).
        """
        if audience not in ("private", "public"):
            raise ValueError(
                f"audience must be 'private' or 'public', got {audience!r}")
        if purpose not in ("file", "live"):
            raise ValueError(
                f"purpose must be 'file' or 'live', got {purpose!r}")
        self.tag_processor = TagProcessor()
        self.voices = VoiceLibrary(voices_dir)
        self.default_sample_rate = default_sample_rate
        self._backend_name = (backend or "auto").lower()
        self.audience = audience
        self.purpose = purpose
        self._loaded = False
        self._impl: Any = None

    def _audience_backends(self, audience: str) -> list[str]:
        """Installed backends filtered for the audience, in install order.

        Kept for compatibility (tests, external callers). New code should
        use :meth:`_ordered_backends`, which scores by purpose.
        """
        order = available_backends()
        if audience == "public":
            return [b for b in order
                    if b not in self._NONCOMMERCIAL_BACKENDS]
        # private: XTTS to the front when it's installed
        if "xtts" in order:
            order = ["xtts"] + [b for b in order if b != "xtts"]
        return order

    def _ordered_backends(self, audience: str, purpose: str) -> list[str]:
        """Candidate backends for (audience, purpose), best first.

        Systematic: :func:`select_backends` scores installed backends by
        quality-vs-latency for the purpose; the private audience keeps the
        owner's standing preference for XTTS first (their own cloned
        voice) when it's installed.
        """
        order = select_backends(purpose=purpose, audience=audience)
        if audience == "private" and "xtts" in order:
            order = ["xtts"] + [b for b in order if b != "xtts"]
        # A backend that failed at synthesize time stays usable but
        # demoted until the memo expires — a fresh engine per narration
        # segment must not re-pay a dead cloud round-trip every time.
        return _demote_failed_backends(order)

    # -- voice profiles ------------------------------------------------------
    def voice_for(self, audience: str | None = None) -> str:
        """Default voice profile name for an audience.

        ``NM_VOICE_PRIVATE`` (owner's own voice — XTTS clone) and
        ``NM_VOICE_PUBLIC`` (public assistant voice — Chatterbox) name
        the profiles; "" when unconfigured, meaning "engine default".
        """
        aud = (audience or self.audience).lower()
        if aud not in ("private", "public"):
            raise ValueError(
                f"audience must be 'private' or 'public', got {audience!r}")
        return os.environ.get(self._VOICE_ENV[aud], "").strip()

    def _resolve_voice(self, voice_name: Optional[str],
                       audience: str) -> Optional[VoiceProfile]:
        """Resolve the voice for a speak call, enforcing audience licensing.

        The explicit ``voice_name`` wins; otherwise the audience default
        from :meth:`voice_for`. A voice cloned for a non-commercial
        backend (XTTS) may NEVER serve the public audience — structural,
        not advisory: raises with a clear message instead of silently
        speaking in it.
        """
        name = (voice_name or "").strip() or self.voice_for(audience)
        voice = self.voices.get(name) if name else None
        if (voice is not None and audience == "public"
                and (voice.backend or "").lower()
                in self._NONCOMMERCIAL_BACKENDS):
            raise RuntimeError(
                f"voice '{voice.name}' is cloned for the non-commercial "
                f"{voice.backend!r} backend — it may only serve the private "
                f"audience. Pick a public voice (NM_VOICE_PUBLIC) or serve "
                f"this as private.")
        return voice

    # -- backend lifecycle ---------------------------------------------------
    def _load_backend(self, audience: str | None = None,
                      purpose: str | None = None) -> Any:
        if self._loaded:
            return self._impl
        aud = audience or self.audience
        purp = purpose or self.purpose
        wanted = self._backend_name
        if wanted != "auto":
            return self._load_explicit(wanted, aud)
        # auto: TRUE CASCADE — try candidates best-first, fall through on
        # failure, and only raise when every installed backend failed,
        # with each failure named. A broken chatterbox install must not
        # silence the engine when piper/system still work.
        ordered = self._ordered_backends(aud, purp)
        failures: list[str] = []
        for name in ordered:
            try:
                self._impl = _BACKENDS[name]()
            except Exception as exc:
                _note_backend_failed(name)
                failures.append(f"{name}: {exc}")
                continue
            self._loaded = True
            _log.info("TTS backend %s selected (purpose=%s audience=%s)",
                      name, purp, aud)
            return self._impl
        tried = "; ".join(failures) if failures else "none installed"
        raise RuntimeError(
            f"no TTS backend usable (tried: {tried}) — pip install one of: "
            "chatterbox-tts (best free cloning, MIT) | piper-tts "
            "(phone/CPU, MIT) | kittentts (tiny CPU streaming, Apache-2.0) | "
            "kokoro (lightest, Apache-2.0) | "
            "qwen-tts (0.6B expressive, Apache-2.0) | f5-tts | "
            "omnivoice (600+ langs, Apache-2.0) | TTS (XTTS v2, "
            "non-commercial) | cosyvoice (multilingual+paralinguistics, "
            "MIT) | orpheus-speech (Orpheus, Apache-2.0, GPU) | "
            "git+https://github.com/suno-ai/bark.git | "
            "git+https://github.com/nari-labs/dia.git (GPU-only) | "
            "Spark-TTS checkout (fastest zero-shot, Apache-2.0) | "
            "Zonos checkout (8-D emotion vector, Apache-2.0) — "
            "or install an OS speech service (espeak-ng) for the "
            "zero-dependency 'system' backend")

    def _load_explicit(self, wanted: str, audience: str) -> Any:
        """Load one named backend — single shot, helpful errors."""
        if (audience == "public"
                and wanted in self._NONCOMMERCIAL_BACKENDS):
            raise RuntimeError(
                f"TTS backend {wanted!r} is non-commercial and cannot serve "
                f"the public audience — use a MIT/Apache-2.0 backend")
        if wanted not in _BACKENDS:
            raise RuntimeError(
                f"unknown TTS backend {wanted!r}; use one of "
                f"{', '.join(_BACKENDS)} or 'auto'")
        if wanted == "system":
            if not SystemTTSBackend.available():
                raise RuntimeError(SystemTTSBackend._MISSING)
        elif wanted == "spark":
            if not _spark_available():
                raise RuntimeError(
                    "TTS backend 'spark' is not installed on this machine "
                    "— git clone https://github.com/SparkAudio/Spark-TTS.git "
                    "~/.nomorals/models/Spark-TTS (or set SPARK_TTS_DIR)")
        elif wanted == "diffsinger":
            # in-repo backend: probe by construction — the constructor
            # raises the honest recipe (voicebank / onnxruntime)
            try:
                from .singing import DiffSingerBackend
                DiffSingerBackend()
            except RuntimeError as exc:
                raise RuntimeError(
                    f"TTS backend 'diffsinger' is not usable: {exc}") from exc
        elif not _spec(_BACKEND_SPECS.get(wanted)):
            raise RuntimeError(
                f"TTS backend {wanted!r} is not installed on this machine")
        self._impl = _BACKENDS[wanted]()
        self._loaded = True
        return self._impl

    @property
    def backend_name(self) -> str:
        if self._impl is not None:
            return self._impl.name
        if self._backend_name != "auto":
            return self._backend_name
        return available_backends()[0] if available_backends() else ""

    # -- synthesis ------------------------------------------------------------

    #: legacy sound tags (TagProcessor.SOUND_TAGS) → canonical burst names,
    #: so the director renderers can consume parsed segments losslessly.
    _SOUND_TO_CANONICAL = {
        "laughs": "laugh", "sighs": "sigh", "gasps": "gasp",
        "chuckles": "chuckle", "giggles": "giggle",
        "clears_throat": "clearthroat",
    }

    def _segments_to_canonical(self, segments: List[Segment]) -> str:
        """Parsed segments → canonical director markup.

        Re-inserts the tags TagProcessor parsed out (emotion opens, sound
        tags, pauses) so the per-backend director renderers can translate
        them into each backend's native vocabulary. Legacy sound tags
        (``[laughs]``) are normalized to canonical burst names
        (``[laugh]``) first.
        """
        parts: list[str] = []
        for seg in segments:
            if seg.tags == ["_sound_"]:
                burst = seg.text.strip("[]").lower()
                parts.append(f"[{self._SOUND_TO_CANONICAL.get(burst, burst)}]")
            else:
                opens = " ".join(f"[{t}]" for t in seg.tags)
                parts.append(f"{opens} {seg.text}".strip())
            if seg.pause_after_ms:
                parts.append(f"[pause:{seg.pause_after_ms}]")
        return " ".join(parts)

    def _render_native(self, backend: Any,
                       segments: List[Segment]) -> tuple[str, str]:
        """Render parsed segments in the backend's native vocabulary.

        Returns ``(text, instruct)`` — ``instruct`` is only non-empty for
        CosyVoice's instruct mode. Backends with no dedicated renderer
        keep the legacy Bark-format path.
        """
        from .director import (render_bark, render_chatterbox, render_cosyvoice,
                               render_dia, render_fish, render_for,
                               render_omnivoice, render_orpheus,
                               render_plain, render_zonos)

        name = getattr(backend, "name", "")
        if name == "bark":
            return self.tag_processor.to_bark_format(segments), ""
        canonical = self._segments_to_canonical(segments)
        if name == "zonos":
            return render_zonos(canonical), ""
        if name == "cosyvoice":
            return render_cosyvoice(canonical)
        if name == "dia":
            return render_dia(canonical), ""
        if name == "orpheus":
            return render_orpheus(canonical), ""
        if name == "chatterbox":
            if getattr(backend, "supports_native_tags", False):
                return render_chatterbox(canonical), ""
            # multilingual V3 has no native paralinguistics: speakable
            # words + onomatopoeia instead of Bark-format tags
            text, _pauses = render_plain(canonical, speak_bursts=True)
            return text, ""
        if name == "omnivoice":
            return render_omnivoice(canonical), ""
        if name == "qwen3tts":
            # native [laugh]/[sigh]/[yawn]/[wow]/[giggle]/[scoff] +
            # [emotion] tags — canonical markup is already its
            # vocabulary (render_for handles pause normalization)
            text, _extra = render_for("qwen3tts", canonical)
            return text, ""
        if name == "hf-endpoint" and getattr(
                backend, "_is_fish", lambda: False)():
            return render_fish(canonical), ""
        # a native-tag backend with no dedicated renderer: Bark format
        return self.tag_processor.to_bark_format(segments), ""

    def _render_for_backend(self, backend: Any,
                            segments: List[Segment]) -> tuple[str, str, list]:
        """Parsed segments → ``(final_text, instruct, pause_points)``.

        Shared by :meth:`speak` and :meth:`speak_stream`: native-tag
        backends get their own vocabulary via ``_render_native``;
        everything else gets clean text plus pause splice points.
        """
        instruct = ""
        pause_points: list = []
        if getattr(backend, "supports_native_tags", False):
            final_text, instruct = self._render_native(backend, segments)
        else:
            final_text, pause_points = \
                self.tag_processor.to_plain_with_pauses(segments)
        return final_text, instruct, pause_points

    @staticmethod
    def _split_synth_opts(backend: Any, speed: float = 1.0,
                          exaggeration: float | None = None,
                          **extra: Any) -> tuple[dict[str, Any], float]:
        """Split per-call opts into (native_opts, residual_speed).

        Backends declare supported per-call opts in ``_supports_opts``
        (kitten/spark/zonos take ``speed``; chatterbox takes
        ``exaggeration`` and ``language``). Anything they can't do
        natively comes back as ``residual_speed`` for the honest DSP
        fallback (time_stretch) — the control always works, the tier is
        just reported. Unsupported non-speed opts are dropped (never a
        TypeError into a backend's synthesize).
        """
        supported = set(getattr(backend, "_supports_opts", ()))
        opts: dict[str, Any] = {}
        residual = 1.0
        if speed and abs(speed - 1.0) > 0.02:
            if "speed" in supported:
                opts["speed"] = speed
            else:
                residual = speed
        if exaggeration is not None and "exaggeration" in supported:
            opts["exaggeration"] = exaggeration
        for k, v in extra.items():
            if v and k in supported:
                opts[k] = v
        return opts, residual

    @staticmethod
    def _apply_residual_speed(audio: Any, sample_rate: int,
                              residual: float) -> Any:
        if abs(residual - 1.0) < 0.02:
            return audio
        from .emotion_dsp import time_stretch
        import array as _arr
        arr = (audio if isinstance(audio, _arr.array)
               else _arr.array(
                   "h", [int(max(-32768, min(32767, v * 32767)))
                         for v in audio]))
        return time_stretch(arr, residual)

    def backend_info(self, name: str = "") -> dict[str, Any]:
        """One dict describing a backend: capabilities, license, install.

        Merges :data:`BACKEND_CAPABILITIES` with live install probing
        and audience eligibility — the single place UIs ask "what can
        this backend do".
        """
        name = (name or self.backend_name).lower()
        cap = dict(BACKEND_CAPABILITIES.get(name, {}))
        installed = name in available_backends()
        info: dict[str, Any] = {
            "name": name,
            "installed": installed,
            "quality": cap.get("quality", 1),
            "latency": cap.get("latency", 5),
            "streams": cap.get("streams", False),
            "needs": cap.get("needs", "?"),
            "license": cap.get("license", "unknown"),
            "clones": cap.get("clones", False),
            "emotion_vector": cap.get("emotion_vector", False),
            "public_ok": name not in self._NONCOMMERCIAL_BACKENDS,
            "native_opts": list(getattr(
                _BACKENDS.get(name), "_supports_opts", ()))
            if name in _BACKENDS else [],
            #: synthesis-side word timing (§1.4): "token_timestamps"
            #: when the backend's own synthesis exposes per-word
            #: times, else "none" — comparable data, not prose.
            "word_alignment": str(getattr(
                _BACKENDS.get(name), "word_alignment", "none"))
            if name in _BACKENDS else "none",
        }
        # Model lifecycle (Wave 3a): when the described backend is
        # the one loaded in this engine and it governs its models
        # through the lifecycle manager, its loaded/evicted state
        # rides along — lifecycle is visible in capability reports,
        # not hidden in the backend.
        if (self._impl is not None
                and getattr(self._impl, "name", "") == name
                and hasattr(self._impl, "lifecycle_status")):
            info["lifecycle"] = self._impl.lifecycle_status()
        return info

    def list_backend_info(self) -> list[dict[str, Any]]:
        """backend_info() for every registered backend, install order."""
        return [self.backend_info(n) for n in _BACKENDS]

    def lifecycle_status(self) -> dict[str, Any]:
        """The loaded backend's model lifecycle, as data (Wave 3a).

        ``{"backend": None, "loaded": False}`` when no backend has
        been loaded into this engine yet; otherwise the backend name
        plus its lifecycle manager's full status (entries, states,
        evictions, failure reasons) for backends that govern models
        through :class:`ModelLifecycleManager`, or
        ``{"governed": False}`` for single-model backends whose one
        impl *is* the model.
        """
        if self._impl is None:
            return {"backend": None, "loaded": False}
        name = getattr(self._impl, "name", "")
        status = getattr(self._impl, "lifecycle_status", None)
        if callable(status):
            return {"backend": name, "loaded": True, **status()}
        return {"backend": name, "loaded": True, "governed": False}

    def pronounce(self, text: str) -> list[dict[str, Any]]:
        """English pronunciations for ``text`` via the G2P rung.

        The TTS front-end surface for :mod:`nomorals.media.g2p_en`
        (Wave 3c): one dict per word — ``{word, phonemes, source,
        rung}`` — arpabet with lexical stress, where ``source``
        separates dictionary pronunciations (``lexicon``) from
        letter-to-sound approximations (``rules``).
        """
        from ..media.g2p_en import phonemize

        return [gw.to_dict() for gw in phonemize(text)]

    def speak_batch(self, texts: list[str],
                    voice_name: Optional[str] = None, *,
                    mood: str = "", mood_level: int = 5,
                    speed: float = 1.0,
                    exaggeration: float | None = None,
                    language: str = "",
                    max_workers: int = 4,
                    audience: str | None = None) -> list[dict]:
        """Synthesize many texts in parallel — chapters, dialogue turns.

        One ``speak()`` dict per input, in order. Backends are loaded
        once (first call wins the race); neural backends are usually
        not thread-safe, so failures degrade per-item (``{"ok": False,
        "reason": ...}``) instead of killing the batch.
        """
        from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

        def _one(text: str) -> dict:
            try:
                return self.speak(text, voice_name, mood=mood,
                                  mood_level=mood_level, speed=speed,
                                  exaggeration=exaggeration,
                                  language=language, audience=audience)
            except Exception as exc:  # noqa: BLE001 - per-item degrade
                return {"ok": False, "reason": str(exc), "text": text[:60]}

        with ThreadPoolExecutor(max_workers=max(1, max_workers), work_kind="unknown") as ex:
            return list(ex.map(_one, texts))

    def _apply_auto_tags(self, text: str, backend: Any) -> str:
        """Auto-apply engine-appropriate tags (VoiceTagger) — best-effort.

        Never breaks synthesis: any failure returns the raw text.
        ``native_tags`` comes from the backend's own capability flag
        (Chatterbox turbo/nano = True; multilingual/XTTS/... = False),
        so the tagger never assumes a backend speaks tags natively.
        """
        try:
            from ..tools.audio import VoiceTagger

            native = bool(getattr(backend, "supports_native_tags", False))
            tagged, _applied = VoiceTagger(
                getattr(backend, "name", "") or "auto", "natural",
                native_tags=native).tag(text)
            return tagged
        except Exception as e: # auto-tagging never breaks synthesis
            record_failure('tts.UniversalTTS._apply_auto_tags:2908', e)
            return text

    def speak(self, tagged_text: str, voice_name: Optional[str] = None,
              out_path: str = "", mood: str = "", mood_level: int = 5,
              audience: str | None = None, *,
              speed: float = 1.0,
              exaggeration: float | None = None,
              language: str = "",
              auto_tags: bool = False,
              voice_map: dict[str, str] | None = None) -> dict:
        """Synthesize `tagged_text` (emotion/pause tags allowed) to a WAV.

        ``audience`` overrides the engine's audience for this call:
        "private" (XTTS allowed) or "public" (MIT-safe backends only).
        The voice resolves via :meth:`_resolve_voice` — the explicit
        ``voice_name`` wins, else the audience default (``NM_VOICE_PRIVATE``
        / ``NM_VOICE_PUBLIC``); a non-commercial-cloned voice on the
        public audience is refused, structurally.

        ``speed``: 0.5–2.0 playback rate — native on kitten/spark/zonos,
        honest DSP time-stretch everywhere else. ``exaggeration``: 0–1
        emotion exaggeration, native on Chatterbox only. ``language``:
        BCP-47 hint (``en-NG``, ``yo``) — native on Chatterbox
        multilingual (per-call ``language_id``), ignored elsewhere.

        ``auto_tags`` (default OFF): auto-apply engine-appropriate tags
        from plain-text cues via ``tools.audio.VoiceTagger`` (laughter /
        sentence / comma / hesitation pauses where the backend renders
        them natively, hesitation pauses + cleanup elsewhere). Explicit
        tags are preserved, never duplicated. Off by default so existing
        tagged callers (mood, director) keep exact behavior; opt in for
        plain-text input. Auto-tag failures fall back to the raw text.

        ``voice_map`` (dialogue only): speaker id or name → voice name
        (``{"1": "zara", "Zara": "zara"}``). Text with two or more
        ``[S1]``/``[S2]`` turns renders turn-by-turn via
        ``voice.dialogue.render_dialogue`` — each speaker on their own
        voice, unknown speakers on the engine default with a pitch
        offset so they stay distinguishable — unless the backend
        speaks ``[S1]`` natively (Dia), in which case the script
        passes through whole. ``voice_name`` and ``mood`` are ignored
        for dialogue (per-turn voices win). A lone ``[S1]`` marker is
        not a dialogue and keeps the old path.
        """
        started = time.monotonic()
        try:
            result = self._speak_impl(tagged_text, voice_name=voice_name,
                                      out_path=out_path, mood=mood,
                                      mood_level=mood_level,
                                      audience=audience,
                                      speed=speed,
                                      exaggeration=exaggeration,
                                      language=language,
                                      auto_tags=auto_tags,
                                      voice_map=voice_map)
        except Exception as exc:
            record_outcome(
                "speak", False, status="errored",
                detail=f"backend={self._backend_name} "
                       f"{type(exc).__name__}: {exc}",
                latency_ms=(time.monotonic() - started) * 1000.0)
            try:
                from ..core.error_system import heartbeat
                heartbeat("voice", False)
            except Exception as e: # telemetry never breaks synthesis
                record_failure('tts.UniversalTTS.speak:2951', e)
            raise
        record_outcome(
            "speak", True,
            detail=f"backend={result.get('backend', '') if isinstance(result, dict) else ''} "
                   f"bytes={result.get('bytes', 0) if isinstance(result, dict) else 0}",
            latency_ms=(time.monotonic() - started) * 1000.0)
        return result

    def _speak_impl(self, tagged_text: str, voice_name: Optional[str] = None,
                    out_path: str = "", mood: str = "", mood_level: int = 5,
                    audience: str | None = None, *,
                    speed: float = 1.0,
                    exaggeration: float | None = None,
                    language: str = "",
                    auto_tags: bool = False,
                    voice_map: dict[str, str] | None = None) -> dict:
        """Speak via one backend — falling through on synthesize failure.

        An explicitly requested backend is single-shot (it fails loudly,
        as before). ``backend="auto"`` tries candidates best-first and
        falls through when a backend constructs fine but cannot
        synthesize — the hf-endpoint poisoning: ``huggingface_hub``
        importable makes it "available" and auto scores it above piper,
        yet its synthesize raises ``StopIteration`` (no provider can
        serve the model), which used to silence the whole call even
        though piper was installed and working. The first backend that
        speaks wins; the result names every dead backend in
        ``fallbacks``. All candidates failing raises ``RuntimeError``
        naming each failure — never a bare ``StopIteration``.
        """
        aud = audience or self.audience
        if self._backend_name != "auto":
            backend = self._load_backend(audience=aud)
            return self._speak_with_backend(
                backend, tagged_text, voice_name=voice_name,
                out_path=out_path, mood=mood, mood_level=mood_level,
                audience=aud, speed=speed, exaggeration=exaggeration,
                language=language, auto_tags=auto_tags,
                voice_map=voice_map)
        ordered = self._ordered_backends(aud, self.purpose)
        if self._loaded and self._impl is not None:
            # A backend proven working by an earlier call on this engine
            # goes first — its construction already paid off.
            proven = getattr(self._impl, "name", "")
            if proven in ordered:
                ordered = [proven] + [n for n in ordered if n != proven]
        failures: list[str] = []
        for name in ordered:
            try:
                backend = _BACKENDS[name]()
            except Exception as exc:
                _note_backend_failed(name)
                failures.append(f"{name}: {exc}")
                continue
            try:
                result = self._speak_with_backend(
                    backend, tagged_text, voice_name=voice_name,
                    out_path=out_path, mood=mood, mood_level=mood_level,
                    audience=aud, speed=speed, exaggeration=exaggeration,
                    language=language, auto_tags=auto_tags,
                    voice_map=voice_map)
            except _DialogueRenderError:
                # Each dialogue turn already went through speak() — the
                # per-turn cascade is exhausted; re-rendering the whole
                # dialogue with the next backend cannot help.
                raise
            except Exception as exc:
                _note_backend_failed(name)
                record_failure("tts.UniversalTTS._speak_impl", exc)
                failures.append(
                    f"{name}: {type(exc).__name__}: {exc}")
                continue
            self._impl = backend
            self._loaded = True
            if failures:
                result["fallbacks"] = list(failures)
            return result
        tried = "; ".join(failures) if failures else "none installed"
        raise RuntimeError(
            f"no TTS backend could synthesize (tried: {tried})")

    def _speak_with_backend(self, backend: Any, tagged_text: str,
                            voice_name: str | None = None,
                            out_path: str = "", mood: str = "",
                            mood_level: int = 5,
                            audience: str | None = None, *,
                            speed: float = 1.0,
                            exaggeration: float | None = None,
                            language: str = "",
                            auto_tags: bool = False,
                            voice_map: dict[str, str] | None = None
                            ) -> dict:
        """One render + synthesize attempt on an already-built backend.

        Raises on synthesize failure (the caller decides whether to
        fall through); a dialogue result is returned as-is.
        """
        aud = audience or self.audience
        # Dialogue branch: a multi-speaker [S1]/[S2] script renders
        # turn-by-turn through render_dialogue — unless the backend
        # speaks [S1] natively (Dia), in which case the script passes
        # through whole. One marker alone is not a dialogue. The branch
        # sits before voice resolution: voice_name is ignored for
        # dialogue (per-turn voices from voice_map win), so resolving it
        # first could refuse a call the branch would have served.
        # Turn texts are marker-free by construction, so the inner
        # speak() calls can never re-trigger this branch.
        from .dialogue import dialogue_needs_backend_split, parse_dialogue
        turns = parse_dialogue(tagged_text)
        if len(turns) >= 2 and dialogue_needs_backend_split(
                getattr(backend, "name", "")):
            try:
                return self._speak_dialogue(
                    tagged_text, backend, out_path=out_path, audience=aud,
                    voice_map=voice_map)
            except _DialogueRenderError:
                raise
            except Exception as exc:
                raise _DialogueRenderError(
                    f"dialogue render failed on {backend.name}: {exc}"
                    ) from exc
        text = mood_to_tagged_text(tagged_text, mood, mood_level) if mood \
            else tagged_text
        voice = self._resolve_voice(voice_name, aud)
        if auto_tags:
            text = self._apply_auto_tags(text, backend)
        segments = self.tag_processor.parse(text)
        sample_rate = getattr(backend, "sample_rate", self.default_sample_rate)

        # Segment cache: never regenerate the same phrase+voice twice
        cache_key = ""
        try:
            from .efficiency import SegmentCache
            if not hasattr(self, "_seg_cache"):
                self._seg_cache = SegmentCache()
            emotion_key = "|".join(
                t for s in segments for t in s.tags)
            # speed/exaggeration/language change the audio — they change
            # the key
            if abs(speed - 1.0) > 0.02:
                emotion_key += f"|speed={speed}"
            if exaggeration is not None:
                emotion_key += f"|ex={exaggeration}"
            if language:
                emotion_key += f"|lang={language}"
            cache_key = SegmentCache.key(
                final_text if False else text,
                getattr(voice, "name", "") or "",
                getattr(backend, "name", ""), emotion_key)
            cached = self._seg_cache.get(cache_key)
            if cached is not None:
                samples, sr = cached
                path = out_path or os.path.join(
                    self.voices.storage_dir, "..",
                    f"tts-{int(__import__('time').time() * 1000)}.wav")
                os.makedirs(os.path.dirname(os.path.abspath(path)),
                            exist_ok=True)
                written = write_wav(path, samples, sr)
                try:
                    from ..core.error_system import heartbeat
                    heartbeat("voice", True)
                except Exception as e:
                    record_failure('tts.UniversalTTS._speak_impl:3004', e)
                # the cached path reports the same honesty fields as
                # the fresh path — before this, a cache hit silently
                # dropped native_opts (and speed_dsp), so a repeated
                # line could not say whether its hint was honored
                _co, _rs = self._split_synth_opts(
                    backend, speed=speed, exaggeration=exaggeration,
                    language=language)
                return {
                    "path": path, "bytes": written,
                    "sample_rate": sr, "backend": backend.name,
                    "segments": len(segments), "cached": True,
                    "native_opts": sorted(_co),
                    "speed_dsp": abs(_rs - 1.0) > 0.02,
                }
        except Exception as e:
            record_failure('tts.UniversalTTS._speak_impl:3011', e)

        final_text, instruct, pause_points = self._render_for_backend(
            backend, segments)
        synth_opts, residual_speed = self._split_synth_opts(
            backend, speed=speed, exaggeration=exaggeration,
            language=language)
        audio = backend.synthesize(final_text, voice, instruct=instruct,
                                   **synth_opts)
        audio = self._insert_pauses(audio, pause_points, final_text,
                                    sample_rate)
        audio = self._apply_residual_speed(audio, sample_rate,
                                           residual_speed)

        # Emotion DSP: for backends WITHOUT native tags, shape the
        # emotion in as post-processing (Step-Audio-EditX pattern).
        # Tags WORK instead of being stripped.
        if not getattr(backend, "supports_native_tags", False):
            try:
                from .emotion_dsp import shape_emotion
                from .nl_director import direction_to_dsp_params
                # Collect dominant emotion from segments
                all_tags = [t for s in segments for t in s.tags]
                emotion = next(
                    (t for t in all_tags if t in (
                        "angry", "excited", "happy", "sad", "fearful",
                        "scared", "calm", "tired", "nervous", "confident",
                        "tender", "sarcastic", "whisper", "whispers",
                        "shout", "shouts")),
                    "")
                if emotion:
                    from .nl_director import Direction
                    d = Direction(
                        emotion=emotion if emotion not in (
                            "whisper", "whispers", "shout", "shouts")
                        else "",
                        delivery=emotion if emotion in (
                            "whisper", "whispers", "shout", "shouts")
                        else "")
                    params = direction_to_dsp_params(d)
                    import array as _arr
                    if not isinstance(audio, _arr.array):
                        audio = _arr.array(
                            "h", [int(max(-32768, min(32767, v * 32767)))
                                  for v in audio])
                    breath = 0.12 if d.delivery in (
                        "whisper", "whispers") else 0.0
                    audio = shape_emotion(
                        audio, sample_rate,
                        pitch_shift_st=params["pitch_shift"],
                        rate_mult=params["rate_mult"],
                        energy=params["energy"],
                        breathiness=breath)
            except Exception as e:
                record_failure('tts.UniversalTTS._speak_impl:3065', e)

        # Store in cache
        try:
            if cache_key and hasattr(self, "_seg_cache"):
                import array as _arr2
                to_cache = (audio if isinstance(audio, _arr2.array)
                            else _arr2.array(
                                "h", [int(max(-32768, min(32767, v * 32767)))
                                      for v in audio]))
                self._seg_cache.put(cache_key, to_cache, sample_rate)
        except Exception as e:
            record_failure('tts.UniversalTTS._speak_impl:3077', e)

        path = out_path or os.path.join(
            self.voices.storage_dir, "..",
            f"tts-{int(__import__('time').time() * 1000)}.wav")
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        written = write_wav(path, audio, sample_rate)
        try:
            from ..core.error_system import heartbeat
            heartbeat("voice", True)
        except Exception as e: # telemetry never breaks synthesis
            record_failure('tts.UniversalTTS._speak_impl:3088', e)
        return {
            "path": path,
            "bytes": written,
            "sample_rate": sample_rate,
            "backend": backend.name,
            "segments": len(segments),
            "native_opts": sorted(synth_opts),
            "speed_dsp": abs(residual_speed - 1.0) > 0.02,
        }

    def _speak_dialogue(self, script: str, backend: Any, *,
                        out_path: str = "",
                        audience: str | None = None,
                        voice_map: dict[str, str] | None = None) -> dict:
        """Multi-speaker script → per-turn render (see speak()).

        Returns render_dialogue's dict plus ``backend`` and
        ``dialogue: True`` (and ``bytes`` when a file exists).
        ``out_path`` is honored by copying the render to it. A failed
        render returns its honest ``{"ok": False, "reason"}`` — never a
        silent fallback to speaking the raw script with its markers.
        """
        from .dialogue import render_dialogue
        result = render_dialogue(script, self, voice_map=voice_map or {},
                                 audience=audience)
        out: dict[str, Any] = dict(result)
        out["backend"] = getattr(backend, "name", "")
        out["dialogue"] = True
        if out_path and result.get("path"):
            shutil.copy(result["path"], out_path)
            out["path"] = out_path
        if out.get("path"):
            import contextlib
            with contextlib.suppress(OSError):
                out["bytes"] = os.path.getsize(out["path"])
        try:
            from ..core.error_system import heartbeat
            heartbeat("voice", bool(result.get("ok")))
        except Exception as e: # telemetry never breaks synthesis
            record_failure('tts.UniversalTTS._speak_dialogue', e)
        return out

    def speak_aligned(self, tagged_text: str,
                      voice_name: Optional[str] = None,
                      out_path: str = "", mood: str = "",
                      mood_level: int = 5,
                      audience: str | None = None, *,
                      speed: float = 1.0,
                      language: str = "") -> dict:
        """Synthesize + synthesis-side word timings (§1.4 TTS feed).

        Like :meth:`speak`, but the result also carries the words
        the synthesis itself timed::

            {**speak-result, "words": [{"text", "start", "end"}],
             "timing_source": "measured" | "unavailable",
             "alignment": "token_timestamps" | "none",
             "alignment_reason": str  # only when unavailable}

        "measured" means the backend's own synthesis produced the
        timestamps (today: kokoro's per-token times). A backend
        that cannot align *says so* — its name and the missing
        rung are in ``alignment_reason`` and ``words`` is empty;
        callers fall back to estimation and label it estimated
        themselves. Estimated timings are never manufactured here.

        The aligned path is deliberately the plain render: no
        segment cache and no emotion-DSP shaping (rate-shifting
        post-processing would make synthesis-side timestamps
        describe audio other than the file written). Two shapes
        therefore report unavailable while still speaking via
        :meth:`speak`: ``speed != 1.0`` (the DSP stretch re-times
        the audio after synthesis) and pause tags (spliced silence
        the backend never timed).
        """
        unavailable: str | None = None
        if abs(speed - 1.0) > 0.02:
            unavailable = ("speed adjustment re-times the audio "
                           "after synthesis; synthesis-side timings "
                           "would not describe the written file")
        aud = audience or self.audience
        text = mood_to_tagged_text(tagged_text, mood, mood_level) \
            if mood else tagged_text
        voice = self._resolve_voice(voice_name, aud)
        backend = self._load_backend(audience=aud)
        segments = self.tag_processor.parse(text)
        final_text, instruct, pause_points = \
            self._render_for_backend(backend, segments)
        if pause_points and unavailable is None:
            unavailable = ("pause tags splice silence at points "
                           "the backend never timed; aligned "
                           "synthesis covers untagged speech")
        alignment = str(getattr(backend, "word_alignment", "none"))
        aligned_fn = getattr(backend, "synthesize_aligned", None)
        if unavailable is None and (alignment == "none"
                                    or aligned_fn is None):
            unavailable = (f"backend {backend.name!r} exposes no "
                           "synthesis-side word alignment "
                           "(word_alignment='none')")
        if unavailable is not None:
            res = self.speak(tagged_text, voice_name,
                             out_path=out_path, mood=mood,
                             mood_level=mood_level, audience=audience,
                             speed=speed, language=language)
            return {**res, "words": [], "timing_source": "unavailable",
                    "alignment": "none",
                    "alignment_reason": unavailable}
        synth_opts, _residual = self._split_synth_opts(
            backend, speed=1.0, language=language)
        try:
            audio, words = aligned_fn(final_text, voice,
                                      instruct=instruct, **synth_opts)
        except Exception as exc:
            # A backend that claims alignment but throws at synthesis
            # time speaks normally instead — same invariant as speak():
            # a dead backend never silences the call.
            return self._aligned_unusable(
                tagged_text, voice_name, out_path, mood, mood_level,
                audience, speed, language, backend,
                reason=(f"backend {backend.name!r} alignment failed at "
                        f"synthesis: {type(exc).__name__}: {exc}"))
        sample_rate = getattr(backend, "sample_rate",
                              self.default_sample_rate)
        words = _checked_alignment_words(words)
        if words is None:
            return self._aligned_unusable(
                tagged_text, voice_name, out_path, mood, mood_level,
                audience, speed, language, backend)
        path = out_path or os.path.join(
            self.voices.storage_dir, "..",
            f"tts-{int(__import__('time').time() * 1000)}.wav")
        os.makedirs(os.path.dirname(os.path.abspath(path)),
                    exist_ok=True)
        written = write_wav(path, audio, sample_rate)
        return {"path": path, "bytes": written,
                "sample_rate": sample_rate, "backend": backend.name,
                "segments": len(segments),
                "words": words, "timing_source": "measured",
                "alignment": alignment}

    def _aligned_unusable(self, tagged_text: str,
                          voice_name: Optional[str], out_path: str,
                          mood: str, mood_level: int,
                          audience: str | None, speed: float,
                          language: str, backend: Any,
                          reason: str | None = None) -> dict:
        """A backend claimed alignment but produced unusable times.

        Speak normally and report the claim's failure — never pass
        malformed timings downstream dressed as a measurement.
        """
        res = self.speak(tagged_text, voice_name, out_path=out_path,
                         mood=mood, mood_level=mood_level,
                         audience=audience, speed=speed,
                         language=language)
        return {**res, "words": [], "timing_source": "unavailable",
                "alignment": "none",
                "alignment_reason": reason or (
                    f"backend {backend.name!r} declared "
                    f"word_alignment={getattr(backend, 'word_alignment', 'none')!r} "
                    "but produced no usable word timestamps")}

    def _sentence_stream(self, backend: Any, text: str,
                         voice: Optional[VoiceProfile],
                         instruct: str,
                         synth_opts: dict | None = None) -> Any:
        """One synthesize() per sentence — the universal streaming fallback.

        The production live-voice pattern: sentence TTS + ordered
        playback. First chunk lands after one sentence renders, not after
        the whole utterance.
        """
        opts = synth_opts or {}
        for sentence in _split_sentences(text):
            yield backend.synthesize(sentence, voice, instruct=instruct,
                                     **opts)

    def speak_stream(self, tagged_text: str,
                     voice_name: Optional[str] = None, *,
                     mood: str = "", mood_level: int = 5,
                     audience: str | None = None,
                     speed: float = 1.0,
                     exaggeration: float | None = None,
                     language: str = "") -> Any:
        """Yield audio as it is generated — the live-voice path.

        Yields ``{"ok": True, "samples": [...], "sample_rate": int,
        "backend": str, "chunk": int}`` dicts. Backends with a native
        chunked API (Chatterbox Turbo, Orpheus) stream token-by-token;
        everything else is sentence-chunked (one ``synthesize()`` per
        sentence, yielded in order — first audio lands after the first
        sentence, not the whole reply). Pause splicing is skipped in
        streaming; sentence boundaries are the pauses.

        ``speed``/``exaggeration`` apply natively where the backend
        supports them (kitten/spark/zonos, chatterbox); residual speed
        is NOT applied in streaming (chunks must stay aligned).

        NEVER RAISES: any failure yields exactly one ``{"ok": False,
        "reason": str, "backend": str}`` and stops, so the live loop can
        speak the error or fall back to text instead of crashing the call.
        """
        aud = audience or self.audience
        backend_name = ""
        chunk_no = 0
        try:
            text = mood_to_tagged_text(tagged_text, mood, mood_level) \
                if mood else tagged_text
            if not (text or "").strip():
                yield {"ok": False, "reason": "nothing to say — empty text",
                       "backend": ""}
                return
            voice = self._resolve_voice(voice_name, aud)
            # live purpose: streaming-capable first, then lowest latency
            backend = self._load_backend(audience=aud, purpose="live")
            backend_name = getattr(backend, "name", "")
            sample_rate = getattr(backend, "sample_rate",
                                  self.default_sample_rate)
            segments = self.tag_processor.parse(text)
            final_text, instruct, _pauses = self._render_for_backend(
                backend, segments)
            if (getattr(backend, "supports_streaming", False)
                    and hasattr(backend, "synthesize_stream")):
                stream = backend.synthesize_stream(final_text, voice,
                                                   instruct=instruct)
            else:
                synth_opts, _residual = self._split_synth_opts(
                    backend, speed=speed, exaggeration=exaggeration,
                    language=language)
                stream = self._sentence_stream(backend, final_text, voice,
                                               instruct, synth_opts)
            for samples in stream:
                chunk_no += 1
                if hasattr(samples, "tolist"):
                    samples = samples.tolist()
                yield {"ok": True, "samples": list(samples),
                       "sample_rate": sample_rate, "backend": backend_name,
                       "chunk": chunk_no}
        except Exception as exc:  # noqa: BLE001 - the never-raises contract
            _log.warning("speak_stream failed: %s", exc)
            yield {"ok": False,
                   "reason": str(exc) or repr(exc),
                   "backend": backend_name}

    def perform(self, text: str, voice_name: Optional[str] = None,
                out_path: str = "", *, mood: str = "neutral",
                intensity: int = 3, seed: Optional[int] = None,
                effect: Optional[str] = None,
                speed: float = 1.0,
                exaggeration: float | None = None,
                language: str = "") -> dict:
        """Text in, human-sounding wav out.

        Runs the director (``nomorals/voice/director.py``) over ``text``
        — the PerformanceTuner normalizes it, detects each sentence's
        intent, and routes a natural effect chain (laughs, sighs,
        coughs, breaths, stutters, fillers, pauses, emphasis) — then
        renders the performance script in whatever the active backend
        natively understands:

        - fish: near pass-through (S2 speaks free-form [tags] natively)
        - dia: parenthesized non-verbals (laughs) (coughs) (sneezes)
        - orpheus: angle-bracket emotion tags <laugh> <sigh> <cough>
        - cosyvoice: instruct tokens + emotion/rate instruction
        - bark: native paralinguistic tags
        - chatterbox: native paralinguistic tags (Turbo) or speakable
          words + onomatopoeia (multilingual V3)
        - omnivoice: native [laughter]/[sigh]/[sniff] markup
        - qwen3tts: native [laugh]/[sigh]/[emotion] markup
        - xtts/kokoro/piper/hf-endpoint/system: speakable words +
          onomatopoeia bursts + spliced silence

        ``effect`` picks a named director house style (see
        ``director.EFFECT_PRESETS``). Returns the usual speak() dict plus
        ``script`` (the marked-up performance text) and ``cues``.
        """
        from .director import (direct, render_bark, render_chatterbox,
                               render_cosyvoice, render_dia, render_fish,
                               render_for, render_omnivoice, render_orpheus,
                               render_plain, render_zonos)

        script = direct(text, mood=mood, intensity=intensity, seed=seed,
                        effect=effect)
        voice = self._resolve_voice(voice_name, self.audience)
        backend = self._load_backend()
        sample_rate = getattr(backend, "sample_rate", self.default_sample_rate)

        instruct = ""
        pause_points: list = []
        if backend.name == "cosyvoice":
            final_text, instruct = render_cosyvoice(script)
        elif backend.name == "zonos":
            final_text = render_zonos(script)
        elif backend.name == "bark":
            final_text = render_bark(script)
        elif backend.name == "dia":
            final_text = render_dia(script)
        elif backend.name == "orpheus":
            final_text = render_orpheus(script)
        elif backend.name == "chatterbox":
            if getattr(backend, "supports_native_tags", False):
                final_text = render_chatterbox(script)
            else:
                # multilingual V3: speakable words + onomatopoeia
                final_text, pause_points = render_plain(script,
                                                        speak_bursts=True)
        elif backend.name == "omnivoice":
            final_text = render_omnivoice(script)
        elif backend.name == "qwen3tts":
            final_text = render_for("qwen3tts", script)[0]
        elif backend.name == "fish" or (
                backend.name == "hf-endpoint"
                and getattr(backend, "_is_fish", lambda: False)()):
            final_text = render_fish(script)
        else:
            # plain backends: bursts become speakable onomatopoeia
            # (achoo, ha-ha, ahem) instead of vanishing
            final_text, pause_points = render_plain(script,
                                                    speak_bursts=True)

        synth_opts, residual_speed = self._split_synth_opts(
            backend, speed=speed, exaggeration=exaggeration,
            language=language)
        audio = backend.synthesize(final_text, voice, instruct=instruct,
                                   **synth_opts)
        audio = self._insert_pauses(audio, pause_points, final_text,
                                    sample_rate)
        audio = self._apply_residual_speed(audio, sample_rate,
                                           residual_speed)

        path = out_path or os.path.join(
            self.voices.storage_dir, "..",
            f"tts-{int(__import__('time').time() * 1000)}.wav")
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        written = write_wav(path, audio, sample_rate)
        return {
            "path": path,
            "bytes": written,
            "sample_rate": sample_rate,
            "backend": backend.name,
            "script": script.text,
            "cues": script.cues,
            # which per-call opts the backend took natively — mirrors
            # speak(), so callers can say whether a language hint was
            # honored or dropped instead of guessing from the audio
            "native_opts": sorted(synth_opts),
        }

    def _post_process(self, result: dict, *,
                      ambient: str = "", room: str = "",
                      master_audio: bool = True) -> dict:
        """Ambience + room + mastering post-chain on a speak() result.

        ``result`` is the usual {"path", "sample_rate", ...} dict; the
        wav at result["path"] is rewritten in place and the dict gains
        a "post" key naming what ran. Pure stdlib.
        """
        import wave
        from array import array
        post: list[str] = []
        with wave.open(result["path"], "rb") as w:
            sr = w.getframerate()
            samples = array("h", w.readframes(w.getnframes()))
        if ambient:
            from .ambience import with_ambience
            samples = with_ambience(samples, sr, ambient, room or "")
            post.append(f"ambient:{ambient}" + (f"+{room}" if room else ""))
        elif room:
            from .ambience import apply_room
            samples = apply_room(samples, sr, room)
            post.append(f"room:{room}")
        if master_audio:
            from .mastering import master
            samples, stages = master(samples, sr)
            post.append("master:" + "+".join(stages))
        with wave.open(result["path"], "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(samples.tobytes())
        result["post"] = post
        return result

    def speak_rich(self, text: str, voice_name: Optional[str] = None,
                   out_path: str = "", *,
                   direction: str = "", accent: str = "",
                   ambient: str = "", room: str = "",
                   master_audio: bool = True,
                   audience: str | None = None) -> dict:
        """God-tier one-call: text in, produced wav out.

        - ``direction``: "[said angrily]" → neural emotion when RVC is
          available (tier reported), else native tags, else honest DSP.
          A direction tag may carry its own accent ("[said angrily in
          British accent]") — the emotion render realizes it.
        - ``accent``: "british" → folds into the direction when one is
          given (emotion + accent in one render), else accent-first
          render + RVC identity.
        - ``ambient``: "light rain" → procedural ambience mixed under.
        - ``room``: "hall" → parametric reverb.
        - mastering always runs unless disabled.

        Every stage reports its honest tier in the result dict.
        """
        result: dict[str, Any] = {}
        if direction:
            from .accent import normalize_accent
            from .neural_emotion import render_emotional
            from .nl_director import parse_direction
            if accent:
                # Direction + accent combine now: the explicit accent
                # folds into the direction, so the emotion render
                # carries it too — the structured argument wins over
                # whatever the free-form tag said. Before this, passing
                # both meant the accent was silently dropped.
                parsed = parse_direction(direction)
                accent_key = normalize_accent(accent)
                if accent_key:
                    parsed.accent = accent_key
                result = render_emotional(text, self, voice_name or "",
                                          direction=parsed)
            else:
                result = render_emotional(text, self, voice_name or "",
                                          direction=direction)
        elif accent:
            from .accent import convert_accent
            result = convert_accent(text, self, accent,
                                    voice_name or "")
        else:
            result = self.perform(text, voice_name=voice_name,
                                  out_path=out_path)
            result["tier"] = "perform"
        if out_path and result.get("path") != out_path:
            import shutil
            shutil.copy(result["path"], out_path)
            result["path"] = out_path
        if ambient or room or master_audio:
            result = self._post_process(result, ambient=ambient, room=room,
                                        master_audio=master_audio)
        return result

    def sing(self, melody: str, voice_name: str = "",
             rvc_model: str = "", out_path: str = "") -> dict:
        """Sing a melody: "C4:0.5:hello D4:0.5:world" → sung wav.

        Uses the DiffSinger backend (needs a voicebank in ~/.nomorals/svs/
        and onnxruntime). ``rvc_model`` swaps in the user's timbre.
        """
        from .singing import DiffSingerBackend
        backend = DiffSingerBackend()
        result = backend.sing(melody, rvc_model=rvc_model or voice_name)
        if out_path and result.get("path") != out_path:
            import shutil
            shutil.copy(result["path"], out_path)
            result["path"] = out_path
        return result

    def speak_long(self, text: str, voice_name: Optional[str] = None,
                   out_path: str = "", *,
                   mood: str = "neutral") -> dict:
        """Long-form synthesis: chapters without voice drift.

        Sentence-boundary chunking, rolling prosody context, crossfade
        stitching, degenerate-chunk detection + one guarded regeneration.
        """
        from .longform import LongFormSynthesizer, chunk_chars
        # speak_long's contract is chunked rendering: opt into
        # the 600/1200 pair (env NM_VOICE_LONGFORM_* still wins,
        # explicit 0 included) instead of inheriting the bare
        # unlimited-one-chunk default.
        target_chars, max_chars = chunk_chars(600, 1200)
        synth = LongFormSynthesizer(
            self, voice_name or "", mood,
            target_chars=target_chars, max_chars=max_chars)
        return synth.synthesize(text, out_path)

    def _insert_pauses(self, audio: Any, pause_points: List[tuple],
                       text: str, sample_rate: int) -> Any:
        if not pause_points:
            return audio
        try:
            import numpy as np
        except ImportError:
            return audio  # pausing needs numpy; the backend needs it anyway
        if len(text) == 0 or len(audio) == 0:
            return audio
        chars_per_sample = len(text) / float(len(audio))
        result: list = []
        last_cut = 0
        for char_idx, ms in pause_points:
            sample_idx = min(int(char_idx / chars_per_sample)
                             if chars_per_sample else 0, len(audio))
            result.append(audio[last_cut:sample_idx])
            result.append(np.zeros(int(sample_rate * ms / 1000)))
            last_cut = sample_idx
        result.append(audio[last_cut:])
        return np.concatenate(result)
