"""Human-character video chain — the model path, one entry.

character + script -> voice in the character's own voice -> talking
head -> optional diffusion clip -> timeline assembly -> MP4.

Rungs (best available, never faked):
- voice: the character's catalogue voice via ``speak_as``; an RVC
  swap when the character names an ``rvc_model`` and the bridge is
  up; otherwise the default UniversalTTS voice, named honestly in
  the result. No TTS backend at all is a wall, never silence.
- talking head: the :func:`lipsync.lip_sync` router (auto:
  latentsync -> wav2lip -> warp). On a CPU box Wav2Lip is the rung
  that renders. A photo becomes a still video first; a video face
  is used directly.
- realism (gapfix193): before the CPU talking head, the chain tries
  the full-frame diffusion render on free GPU Spaces (Wan 2.2
  motion clip -> LatentSync lip-sync, :mod:`realism`). When no free
  GPU answers it refuses honestly and the CPU path delivers,
  saying it is the fallback.
- diffusion clip: Wan first (quality), then LTX (reach); when
  neither is available the refusal is recorded in the result and
  the talking head alone is the final video — the chain still
  delivers.
- assembly: ffmpeg re-encodes the segments to one common format
  (1280x720 @ 24fps, h264 + aac) and concatenates them, diffusion
  clip first as the establishing shot, then the talking head.

The result carries the :class:`VideoResult` shape (``path``,
``engine``, ``meta`` with a ``narration`` record) so the shared
chat-delivery seam (``_send_video_result``) can send it without
any change to that seam.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ...core.logging_setup import get_logger
from .lipsync import ModelUnavailable, lip_sync

_log = get_logger(__name__)

__all__ = ["CharacterVideoResult", "character_video", "resolve_character"]

#: image extensions a face photo may carry (a video face is used as-is).
_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}

#: the common assembly format for concatenated segments.
_ASSEMBLY_W = 1280
_ASSEMBLY_H = 720
_ASSEMBLY_FPS = 24


@dataclass
class CharacterVideoResult:
    """One finished character video, with the honest provenance."""

    path: str
    engine: str = "character"
    routed: str = "neural"
    note: str = ""
    prompt: str = ""
    meta: dict[str, Any] = field(default_factory=dict)
    # chain detail — what actually rendered, in plain words.
    voice: str = ""
    voice_backend: str = ""
    rvc_applied: bool = False
    lipsync_backend: str = ""
    diffusion_backend: str = ""
    diffusion_path: str = ""
    diffusion_refused: str = ""
    duration_s: float = 0.0
    # realism rung (gapfix193): full-frame diffusion on a free GPU.
    realistic: bool = False
    realism_backend: str = ""
    realism_refused: str = ""

    def message(self) -> str:
        return (f"🎞️ {self.path}\n"
                f"   engine: {self.engine} ({self.routed})\n"
                f"   {self.note}")


def _ffmpeg() -> str | None:
    from shutil import which

    return which("ffmpeg")


def resolve_character(character: Any) -> dict[str, Any]:
    """A character spec, from whatever the caller holds.

    Accepts a ``characters.character.Character`` (voice_name /
    rvc_model / face_ref), an ``audio.characters.Character``
    (``voice`` is the catalogue voice name), a dict of the same
    keys, or a name string resolved from the character store.
    Returns ``{"name", "voice_name", "rvc_model", "face_ref",
    "persona"}``. Raises ``ValueError`` for an unknown name.
    """
    if character is None:
        raise ValueError("character_video needs a character — a name, "
                         "a Character, or a dict with a name")
    if isinstance(character, dict):
        return {
            "name": str(character.get("name") or ""),
            "voice_name": str(character.get("voice_name")
                              or character.get("voice") or ""),
            "rvc_model": str(character.get("rvc_model") or ""),
            "face_ref": str(character.get("face_ref")
                            or character.get("face") or ""),
            "persona": str(character.get("persona")
                           or character.get("backstory") or ""),
        }
    if isinstance(character, str):
        name = character.strip()
        if not name:
            raise ValueError("character_video needs a character name")
        try:
            from ...audio.characters import CharacterStore
            store = CharacterStore()
            try:
                found = store.get(name)
            finally:
                store.close()
        except Exception as exc:  # noqa: BLE001 - a store failure is
            # not a found character; the ValueError below names it.
            _log.info("character_video: character store lookup failed "
                      "for %r: %s", name, exc)
            found = None
        if found is None:
            raise ValueError(
                f"no character named {name!r} in the character store — "
                "pass a Character, a dict, or the character's face "
                "with face=...")
        return {
            "name": str(getattr(found, "name", "") or name),
            "voice_name": str(getattr(found, "voice", "") or ""),
            "rvc_model": "",
            "face_ref": "",
            "persona": str(getattr(found, "backstory", "") or ""),
        }
    # a Character object of either class — read what it carries.
    return {
        "name": str(getattr(character, "name", "") or ""),
        "voice_name": str(getattr(character, "voice_name", "")
                          or getattr(character, "voice", "") or ""),
        "rvc_model": str(getattr(character, "rvc_model", "") or ""),
        "face_ref": str(getattr(character, "face_ref", "") or ""),
        "persona": str(getattr(character, "backstory", "") or ""),
    }


def _speak_text(text: str, voice_name: str, rvc_model: str, *,
                workdir: str, tts_fn: Any = None) -> dict[str, Any]:
    """Speak ``text`` in the character's own voice.

    Returns ``{"ok", "path", "voice", "backend", "rvc_applied",
    "note"}``. The catalogue voice wins when it exists; an unknown
    catalogue name falls back to the default UniversalTTS voice and
    says so; an RVC swap runs only when the character names a model
    and the bridge is up — otherwise the catalogue/default voice
    speaks and the note says the swap did not run.
    """
    out_path = str(Path(workdir) / "voice.wav")
    voice_used = ""
    backend = ""
    if tts_fn is not None:
        res = tts_fn(text, out_path)
        if not isinstance(res, dict) or res.get("ok") is False:
            reason = (res.get("reason") if isinstance(res, dict)
                      else "TTS produced no audio")
            return {"ok": False, "reason": str(reason or
                                               "TTS produced no audio")}
        path = str(res.get("path") or out_path)
        backend = str(res.get("backend") or "")
        voice_used = voice_name or "default"
    elif voice_name:
        try:
            from ...voice.catalogue import default_catalogue
            cat = default_catalogue()
            if voice_name in cat.voices:
                res = cat.speak_as(text, voice_name, out_path=out_path)
                path = str(res.get("path") or out_path)
                backend = str(res.get("backend") or "")
                voice_used = voice_name
            else:
                raise KeyError(voice_name)
        except KeyError:
            _log.info("character_video: catalogue voice %r not "
                      "installed — default voice speaks instead",
                      voice_name)
            from ...voice.tts import UniversalTTS
            engine = UniversalTTS(backend="auto", audience="private")
            res = engine.speak(text, out_path=out_path)
            if isinstance(res, dict) and res.get("ok") is False:
                return {"ok": False,
                        "reason": str(res.get("reason") or res)}
            path = str(res.get("path") or out_path) \
                if isinstance(res, dict) else out_path
            backend = (str(res.get("backend")) if isinstance(res, dict)
                       else "")
            voice_used = f"default (catalogue voice {voice_name!r} " \
                         "not installed)"
    else:
        from ...voice.tts import UniversalTTS
        engine = UniversalTTS(backend="auto", audience="private")
        res = engine.speak(text, out_path=out_path)
        if isinstance(res, dict) and res.get("ok") is False:
            return {"ok": False,
                    "reason": str(res.get("reason") or res)}
        path = str(res.get("path") or out_path) \
            if isinstance(res, dict) else out_path
        backend = (str(res.get("backend")) if isinstance(res, dict)
                   else "")
        voice_used = "default"
    if not os.path.isfile(path):
        return {"ok": False, "reason": "TTS produced no audio file"}
    note = f"spoken in {voice_used}" + (
        f" via {backend}" if backend else "")
    rvc_applied = False
    if rvc_model:
        try:
            from ...voice import rvc_bridge
            swapped = rvc_bridge.convert(
                path, rvc_model,
                out_path=str(Path(workdir) / "voice_rvc.wav"))
            if isinstance(swapped, dict) and swapped.get("ok"):
                path = str(swapped["path"])
                rvc_applied = True
                note += f" + RVC swap to {rvc_model!r}"
            else:
                note += (f" (RVC swap to {rvc_model!r} did not run — "
                         "the catalogue voice speaks)")
        except Exception as exc:  # noqa: BLE001 - RVC is optional
            _log.info("character_video: RVC swap unavailable: %s", exc)
            note += (f" (RVC swap to {rvc_model!r} unavailable: {exc} — "
                     "the catalogue voice speaks)")
    return {"ok": True, "path": path, "voice": voice_used,
            "backend": backend, "rvc_applied": rvc_applied, "note": note}


def _wav_duration(path: str) -> float:
    import wave

    with wave.open(path, "rb") as w:
        return w.getnframes() / float(w.getframerate())


def _still_video(photo: str, duration_s: float, out_path: str) -> str:
    """A photo held still for ``duration_s`` seconds, as video."""
    ffmpeg = _ffmpeg()
    if ffmpeg is None:
        raise RuntimeError("ffmpeg is not on this box — a still video "
                           "cannot be built from the photo")
    proc = subprocess.run(
        [ffmpeg, "-y", "-v", "error", "-loop", "1", "-i", photo,
         "-t", f"{max(1.0, duration_s):.2f}",
         "-vf", "fps=25,format=yuv420p", "-c:v", "libx264",
         "-pix_fmt", "yuv420p", out_path],
        capture_output=True, text=True, timeout=600)
    if proc.returncode != 0 or not os.path.exists(out_path):
        raise RuntimeError("still video from the photo failed: "
                           + (proc.stderr or "")[-1000:])
    return out_path


def _probe_duration(path: str) -> float:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "format=duration", "-of", "csv=p=0", path],
        capture_output=True, text=True, timeout=120)
    try:
        return float((proc.stdout or "").strip())
    except ValueError:
        return 0.0


def _standardize(path: str, out_path: str) -> str:
    """Re-encode one segment to the common assembly format."""
    ffmpeg = _ffmpeg()
    if ffmpeg is None:
        raise RuntimeError("ffmpeg is not on this box — segments "
                           "cannot be assembled")
    has_audio = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a",
         "-show_entries", "stream=index", "-of", "csv=p=0", path],
        capture_output=True, text=True, timeout=120)
    audio_args: list[str] = []
    if (has_audio.stdout or "").strip():
        audio_args = ["-c:a", "aac", "-ar", "44100", "-ac", "2"]
    else:
        audio_args = ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                      "-c:a", "aac", "-shortest"]
    proc = subprocess.run(
        [ffmpeg, "-y", "-v", "error", "-i", path, *audio_args,
         "-vf", f"scale={_ASSEMBLY_W}:{_ASSEMBLY_H}:force_original_aspect_ratio=decrease,"
                f"pad={_ASSEMBLY_W}:{_ASSEMBLY_H}:(ow-iw)/2:(oh-ih)/2,"
                f"fps={_ASSEMBLY_FPS},format=yuv420p",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r",
         str(_ASSEMBLY_FPS), out_path],
        capture_output=True, text=True, timeout=1800)
    if proc.returncode != 0 or not os.path.exists(out_path):
        raise RuntimeError("segment standardize failed: "
                           + (proc.stderr or "")[-1000:])
    return out_path


def _assemble(segments: list[str], out_path: str) -> str:
    """Concatenate already-standardized segments, in order."""
    ffmpeg = _ffmpeg()
    if ffmpeg is None:
        raise RuntimeError("ffmpeg is not on this box — segments "
                           "cannot be assembled")
    if len(segments) == 1:
        import shutil

        shutil.copyfile(segments[0], out_path)
        return out_path
    lst = out_path + ".concat.txt"
    with open(lst, "w") as f:
        for seg in segments:
            f.write(f"file '{seg}'\n")
    proc = subprocess.run(
        [ffmpeg, "-y", "-v", "error", "-f", "concat", "-safe", "0",
         "-i", lst, "-c", "copy", out_path],
        capture_output=True, text=True, timeout=1800)
    if proc.returncode != 0 or not os.path.exists(out_path):
        raise RuntimeError("timeline assembly failed: "
                           + (proc.stderr or "")[-1000:])
    return out_path


def _diffusion_clip(face_image: str, prompt: str, *, backend: str,
                    duration_s: float, out_path: str) -> dict[str, Any]:
    """One diffusion clip, or an honest refusal. Never fakes it."""
    try:
        if backend == "wan":
            from ..videogen.wan_backend import WanBackend
            be = WanBackend()
        elif backend == "ltx":
            from ..videogen.ltx_backend import LTXBackend
            be = LTXBackend()
        else:
            return {"ok": False,
                    "reason": f"unknown diffusion backend {backend!r}"}
        info = be.check()
        if not info["available"]:
            return {"ok": False, "reason": str(info.get("reason") or
                                               "backend unavailable")}
        path = be.generate(prompt, mode="i2v", image=face_image,
                           duration_s=duration_s, out=out_path)
        return {"ok": True, "path": str(path), "backend": backend}
    except Exception as exc:  # noqa: BLE001 - a refused clip is a fact
        return {"ok": False, "reason": str(exc)}


def character_video(character: Any, script: str, *, face: str = "",
                    voice: str = "", diffusion: str = "auto",
                    diffusion_prompt: str = "",
                    duration_s: float = 5.0,
                    realism: str = "auto",
                    workdir: str | None = None,
                    out_path: str | None = None,
                    face_box: tuple[float, float, float, float] | None = None,
                    tts_fn: Any = None) -> CharacterVideoResult:
    """Character + script -> a talking-head video. One flow.

    ``character``: a name, a Character, or a dict (see
    :func:`resolve_character`). ``script``: the words the character
    speaks. ``face``: photo or video of the character (defaults to
    the character's ``face_ref``). ``voice``: catalogue voice name
    (defaults to the character's ``voice_name``). ``diffusion``:
    "auto" (Wan, then LTX) | "wan" | "ltx" | "none" — a diffusion
    clip is rendered when a backend is available and refused
    honestly otherwise; the talking head still delivers.
    ``realism``: "auto" | "space" | "none" — the realistic rung
    (photo -> Wan 2.2 motion clip on a free GPU Space -> LatentSync
    full-frame lip-sync on a free GPU Space). When it renders, the
    talking head IS the realistic clip; when no free GPU answers it
    refuses honestly and the CPU path below delivers instead, saying
    so in the result.

    Raises ``ValueError`` for a missing character/face/script and
    ``ModelUnavailable`` when no lip-sync backend can render.
    """
    spec = resolve_character(character)
    text = (script or "").strip()
    if not text:
        raise ValueError("character_video needs a script — the words "
                         "the character speaks")
    face_path = (face or "").strip() or spec["face_ref"]
    if not face_path or not os.path.isfile(face_path):
        raise ValueError(
            f"character_video needs a face — a photo or video path "
            f"(got {face_path!r}); the character {spec['name']!r} "
            "carries no face_ref")
    voice_name = (voice or "").strip() or spec["voice_name"]
    wd = Path(workdir) if workdir else Path(
        tempfile.mkdtemp(prefix="charvid_"))
    wd.mkdir(parents=True, exist_ok=True)

    # 1 — voice, in the character's own voice.
    spoken = _speak_text(text, voice_name, spec["rvc_model"],
                         workdir=str(wd), tts_fn=tts_fn)
    if not spoken["ok"]:
        raise RuntimeError(f"voice failed: {spoken['reason']}")
    audio_path = spoken["path"]
    audio_len = _wav_duration(audio_path)

    # 2 — talking head. The realism rung first (photo only): a
    # full-frame diffusion render on a free GPU Space. When it
    # refuses, the CPU path below delivers and says it is the
    # fallback — never a fake, never silence.
    ext = Path(face_path).suffix.lower()
    realistic = False
    realism_backend = ""
    realism_refused = ""
    head_path = ""
    head_backend = ""
    realism_mode = (realism or "auto").strip().lower()
    if ext in _IMAGE_EXTS and realism_mode != "none":
        from .realism import realistic_video

        motion_prompt = (f"{spec['name'] or 'A person'} speaking to "
                         f"camera, natural subtle head movement and "
                         f"blinking, same face, same lighting. {text[:120]}")
        real = realistic_video(face_path, audio_path, motion_prompt,
                               audio_len_s=audio_len, workdir=str(wd))
        if real["ok"]:
            realistic = True
            head_path = real["path"]
            head_backend = (real["i2v_backend"] + "+" +
                            real["lipsync_backend"])
            realism_backend = head_backend
        else:
            realism_refused = str(real["reason"])
            _log.info("character_video: realistic render refused (%s) — "
                      "CPU fallback", realism_refused)
    if not head_path:
        if ext in _IMAGE_EXTS:
            still = _still_video(face_path, audio_len + 0.5,
                                 str(wd / "still.mp4"))
            face_video = still
        else:
            face_video = face_path
        try:
            synced = lip_sync(face_video, audio_path, face_box=face_box,
                              prefer="auto", workdir=str(wd))
        except ModelUnavailable:
            raise
        head_path = synced.path
        head_backend = synced.backend

    # 3 — optional diffusion clip (establishing shot). Skipped when
    # the realistic rung rendered: the motion clip is already inside
    # the talking head, and a second diffusion clip would only repeat
    # it. The local clip still runs for the CPU fallback path.
    diff_backend = ""
    diff_path = ""
    diff_refused = ""
    diff_mode = (diffusion or "auto").strip().lower()
    if realistic:
        # the motion clip is already inside the talking head — no
        # second clip is prepended (diff_path stays empty so the
        # assembly does not repeat it silently).
        diff_backend = "wan-space"
    elif diff_mode != "none":
        prompt = (diffusion_prompt or "").strip() or (
            f"{spec['name'] or 'A person'} speaking to camera. "
            f"{text[:120]}")
        # the clip animates the face photo, not the talking head.
        clip_image = face_path if ext in _IMAGE_EXTS else face_video
        tried: list[str] = []
        order = (["wan", "ltx"] if diff_mode == "auto"
                 else [diff_mode])
        for be_name in order:
            clip = _diffusion_clip(
                clip_image, prompt, backend=be_name,
                duration_s=max(1.0, float(duration_s or 5.0)),
                out_path=str(wd / f"diffusion_{be_name}.mp4"))
            if clip["ok"]:
                diff_backend = be_name
                diff_path = clip["path"]
                break
            tried.append(f"{be_name}: {clip['reason']}")
        if not diff_path:
            diff_refused = ("diffusion clip refused — " +
                            "; ".join(tried))

    # 4 — timeline assembly: clip first, then the talking head.
    out = out_path or str(wd / "character_video.mp4")
    segments: list[str] = []
    if diff_path:
        segments.append(_standardize(
            diff_path, str(wd / "seg0.mp4")))
    segments.append(_standardize(head_path, str(wd / "seg1.mp4")))
    final = _assemble(segments, out)
    total = _probe_duration(final)

    note_parts = [f"{spec['name'] or 'character'} speaks: "
                  f"{spoken['note']}; talking head via "
                  f"{head_backend}"]
    if realistic:
        note_parts.append("realistic full-frame render "
                          f"({realism_backend})")
    elif realism_refused:
        note_parts.append("realistic render refused — "
                          f"{realism_refused}; CPU fallback")
    if diff_path:
        note_parts.append(f"diffusion establishing clip via "
                          f"{diff_backend}")
    elif diff_refused:
        note_parts.append(diff_refused)
    note = "; ".join(note_parts)
    meta = {"narration": {"status": "spoken",
                          "backend": spoken["backend"] or "TTS",
                          "segments": 1},
            "character": spec["name"],
            "voice": spoken["voice"],
            "lipsync_backend": head_backend,
            "diffusion_backend": diff_backend,
            "diffusion_refused": diff_refused,
            "realistic": realistic,
            "realism_backend": realism_backend,
            "realism_refused": realism_refused}
    return CharacterVideoResult(
        path=final, note=note, prompt=text, meta=meta,
        voice=spoken["voice"], voice_backend=spoken["backend"],
        rvc_applied=spoken["rvc_applied"],
        lipsync_backend=head_backend,
        diffusion_backend=diff_backend,
        diffusion_path=diff_path,
        diffusion_refused=diff_refused,
        duration_s=total,
        realistic=realistic,
        realism_backend=realism_backend,
        realism_refused=realism_refused)
