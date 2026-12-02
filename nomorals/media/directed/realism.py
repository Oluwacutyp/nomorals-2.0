"""Realistic render rung — full-frame diffusion on a FREE GPU.

The floor the owner asked for: a character video that is a perfect
human replica, not a 96px mouth box pasted on a still photo. The rung
runs on public Hugging Face Spaces (open models, no payment, ever):

- Wan 2.2 image-to-video Space -> a silent full-frame motion clip of
  the character (real movement, whole frame generated).
- LatentSync Space -> the motion clip lip-synced to the character's
  own voice audio (full-frame diffusion lip-sync, whole frame
  regenerated — no pasted mouth box).

Both calls go through ``gradio_client``. Anonymous ZeroGPU quota is
tiny and shared per egress IP — on this box it is exhausted (0s left,
measured 2026-12-01), so the rung also takes the owner's stored
Hugging Face credential (``custom.huggingface``, fetched at runtime
as a surrogate, never printed or persisted) for the account's own
free quota. When no free GPU answers — quota out, token dead, Space
down — the rung refuses honestly with the reason and the caller falls
back to the CPU path, which says so plainly. Never a fake render.

Box quirk (recorded, not hidden): this VM's ``no_proxy`` carries
bracketed IPv6 entries (``[::1]``); httpx parses them as URL patterns
and dies with ``InvalidURL: Invalid port: ':1]'`` before any request
leaves. The client sanitises those two variables for its own process
before importing gradio_client.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from ...core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "RealismUnavailable",
    "WAN_SPACES",
    "LATENTSYNC_SPACES",
    "wan_i2v_space",
    "latentsync_space",
    "loop_video",
    "realistic_video",
    "space_client_available",
]

#: Wan 2.2 I2V Spaces, best first. The primary is the measured one
#: (FP8 A14B, 6 steps, 16 fps, max 832 px); the rest are the same
#: model family behind different Gradio apps — their parameter names
#: may differ, so a call that fails on the signature is recorded and
#: the next Space is tried.
WAN_SPACES: tuple[str, ...] = (
    "zerogpu-aoti/wan2-2-fp8da-aoti-faster",
    "Saravutw/WAN2.2_I2V_LIGHTNING_4-8step_custom",
    "JCisHERE/wan2-2-i2v-v3",
    "r3gm/wan2-2-fp8da-aoti-preview",
)

#: LatentSync Spaces, official demo first. The mirrors are forks of
#: the same Gradio app, so they share the endpoint name.
LATENTSYNC_SPACES: tuple[str, ...] = (
    "fffiloni/LatentSync",
    "Nymbo/LatentSync",
    "Francke/LatentSync",
)

#: the Wan Space's generation defaults (measured 2026-12-01 via its
#: own API description); duration is capped per call by the Space.
WAN_STEPS = 6
WAN_DURATION_S = 5.0

#: ZeroGPU bills per GPU-second; a 7.7 s lip-sync asks ~180 s.
#: Quota exhaustion is the common refusal — surfaced verbatim.
_QUOTA_MARKERS = ("ZeroGPU quota", "exceeded your", "quota")


class RealismUnavailable(RuntimeError):
    """The realistic render cannot run — honest reason, never a fake."""


def _clean_proxy_env() -> None:
    """Drop bracketed IPv6 entries from no_proxy (httpx chokes on them).

    This VM's egress proxy sets ``no_proxy`` with ``[::1]`` and
    ``[fd8b:...]`` entries; httpx parses every no_proxy entry as a URL
    pattern and raises ``InvalidURL: Invalid port: ':1]'`` at client
    construction. Localhost/127.0.0.1 are all this client needs.
    """
    for key in ("no_proxy", "NO_PROXY"):
        val = os.environ.get(key, "")
        if "[" in val:
            os.environ[key] = "localhost,127.0.0.1"


def space_client_available() -> bool:
    """gradio_client importable — the only local requirement."""
    try:
        import importlib.util

        return importlib.util.find_spec("gradio_client") is not None
    except Exception:  # noqa: BLE001 - probe, False is a valid answer
        return False


def _hf_token() -> str | None:
    """The stored Hugging Face credential, as a runtime surrogate.

    Returns None when there is no stored credential (anonymous calls
    then apply — tiny shared quota, usually exhausted). The surrogate
    is never printed or persisted; gradio_client sends it as Bearer
    auth and the egress layer swaps it for the real token.
    """
    try:
        import sys

        sys.path.insert(
            0, "/opt/muse/skills/custom-connector-setup/bin")
        from dynamic_credentials import dynamic_credential_entry

        entry = dynamic_credential_entry("custom.huggingface",
                                         "access_token")
        token = str(entry["surrogate"]).strip()
        return token or None
    except Exception as exc:  # noqa: BLE001 - anonymous is a valid mode
        _log.info("realism: no stored HF credential (%s) — anonymous "
                  "Space calls only", exc)
        return None


def _client(space: str, token: str | None):
    _clean_proxy_env()
    try:
        from gradio_client import Client
    except ImportError as exc:
        raise RealismUnavailable(
            "gradio_client is not installed — `pip install "
            "gradio_client` to unlock the free-GPU realism rung"
        ) from exc
    return Client(space, token=token, verbose=False,
                  httpx_kwargs={"timeout": 300})


def _shorten(reason: str, limit: int = 400) -> str:
    reason = " ".join(str(reason).split())
    return reason[:limit]


def _refusal(exc: Exception) -> str:
    """One Space's refusal as evidence: type + message.

    Some Space failures carry no message at all (gradio_client's
    CancelledError on a quota-killed job is empty) — the type name
    is the evidence then, never a blank."""
    msg = _shorten(exc)
    return f"{type(exc).__name__}: {msg}" if msg else (
        f"{type(exc).__name__}: (no message)")


def _wan_predict(client, image: str, prompt: str,
                 duration_s: float):
    """One Wan I2V call, adapting to the Space's signature.

    The primary Space takes a single image. Some backups (r3gm,
    Saravutw) also require ``last_image`` — a first-and-last-frame
    API. When the Space complains about the missing argument, the
    call is retried once with the same image as the last frame
    (a still start and end — the motion still comes from the
    model). Any other failure is raised as-is.
    """
    from gradio_client import handle_file

    kwargs: dict[str, object] = {
        "input_image": handle_file(image),
        "prompt": prompt,
        "steps": WAN_STEPS,
        "negative_prompt": ("blurry, distorted face, deformed mouth, "
                            "extra fingers, watermark, logo, subtitles, "
                            "still image, frozen"),
        "duration_seconds": min(float(duration_s or WAN_DURATION_S),
                                WAN_DURATION_S),
        "guidance_scale": 1,
        "guidance_scale_2": 1,
        "seed": 42,
        "randomize_seed": False,
        "api_name": "/generate_video",
    }
    try:
        return client.predict(**kwargs)
    except Exception as exc:
        if "last_image" not in str(exc):
            raise
        kwargs["last_image"] = handle_file(image)
        return client.predict(**kwargs)


def wan_i2v_space(image: str, prompt: str, *, duration_s: float = 5.0,
                  out_path: str | None = None,
                  token: str | None = None) -> str:
    """Photo -> silent full-frame motion clip on a free Wan 2.2 Space.

    Tries WAN_SPACES in order; returns the saved clip path. Raises
    RealismUnavailable with the Space's own reason when every Space
    refuses (quota, down, signature) — the reason is the evidence.
    """
    if not space_client_available():
        raise RealismUnavailable(
            "gradio_client is not installed — `pip install "
            "gradio_client` to unlock the free-GPU realism rung")
    if not os.path.isfile(image):
        raise RealismUnavailable(f"realism needs a face photo, got "
                                 f"{image!r}")

    tried: list[str] = []
    for space in WAN_SPACES:
        try:
            client = _client(space, token)
            result = _wan_predict(client, image, prompt, duration_s)
            video_path = (result[0] if isinstance(result, (list, tuple))
                          else result)
            if isinstance(video_path, dict):
                video_path = video_path.get("path") or ""
            if not video_path or not os.path.isfile(str(video_path)):
                raise RuntimeError(
                    f"Space {space} returned no video file: "
                    f"{str(result)[:200]}")
            out = out_path or str(Path(tempfile.mkdtemp(prefix="wan_"))
                                  / "wan-i2v.mp4")
            shutil.copyfile(str(video_path), out)
            _log.info("realism: Wan I2V clip from %s -> %s", space, out)
            return out
        except RealismUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - try the next Space
            tried.append(f"{space}: {_refusal(exc)}")
            _log.info("realism: Wan Space %s refused: %s", space, exc)
    raise RealismUnavailable(
        "no free Wan 2.2 Space rendered the motion clip — " +
        "; ".join(tried))


def latentsync_space(video: str, audio: str, *,
                     out_path: str | None = None,
                     token: str | None = None) -> str:
    """Silent motion clip + voice audio -> full-frame lip-synced clip.

    Tries LATENTSYNC_SPACES in order; returns the saved clip path.
    Raises RealismUnavailable with the Space's own reason otherwise.
    """
    if not space_client_available():
        raise RealismUnavailable(
            "gradio_client is not installed — `pip install "
            "gradio_client` to unlock the free-GPU realism rung")
    if not os.path.isfile(video) or not os.path.isfile(audio):
        raise RealismUnavailable(
            "realism lip-sync needs a video and an audio file")
    from gradio_client import handle_file

    tried: list[str] = []
    for space in LATENTSYNC_SPACES:
        try:
            client = _client(space, token)
            result = client.predict(
                input_video_path=handle_file(video),
                input_audio_path=handle_file(audio),
                api_name="/generate_lip_sync_video",
            )
            video_path = (result[0] if isinstance(result, (list, tuple))
                          else result)
            if isinstance(video_path, dict):
                video_path = video_path.get("path") or ""
            if not video_path or not os.path.isfile(str(video_path)):
                raise RuntimeError(
                    f"Space {space} returned no video file: "
                    f"{str(result)[:200]}")
            out = out_path or str(Path(tempfile.mkdtemp(prefix="ls_"))
                                  / "latentsync.mp4")
            shutil.copyfile(str(video_path), out)
            _log.info("realism: LatentSync clip from %s -> %s", space, out)
            return out
        except RealismUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - try the next Space
            tried.append(f"{space}: {_refusal(exc)}")
            _log.info("realism: LatentSync Space %s refused: %s", space, exc)
    raise RealismUnavailable(
        "no free LatentSync Space lip-synced the clip — " +
        "; ".join(tried))


def _ffmpeg() -> str | None:
    from shutil import which

    return which("ffmpeg")


def loop_video(video: str, duration_s: float, out_path: str) -> str:
    """Loop a short clip to cover ``duration_s`` seconds."""
    ffmpeg = _ffmpeg()
    if ffmpeg is None:
        raise RealismUnavailable("ffmpeg is not on this box — a motion "
                                 "clip cannot be looped to the voice")
    proc = subprocess.run(
        [ffmpeg, "-y", "-v", "error", "-stream_loop", "-1", "-i", video,
         "-t", f"{max(1.0, duration_s):.2f}", "-c", "copy", out_path],
        capture_output=True, text=True, timeout=600)
    if proc.returncode != 0 or not os.path.exists(out_path):
        raise RealismUnavailable("looping the motion clip failed: "
                                 + (proc.stderr or "")[-500:])
    return out_path


def realistic_video(photo: str, audio: str, prompt: str, *,
                    audio_len_s: float = 0.0, workdir: str | None = None,
                    token: str | None = None) -> dict[str, Any]:
    """Photo + voice audio -> a full-frame realistic speaking clip.

    Wan I2V Space (motion) -> loop to the voice length -> LatentSync
    Space (lips). Returns ``{"ok", "path", "i2v_backend",
    "lipsync_backend", "i2v_path", "note"}``; on any refusal returns
    ``{"ok": False, "reason"}`` — never raises, never fakes.
    """
    wd = Path(workdir) if workdir else Path(
        tempfile.mkdtemp(prefix="real_"))
    wd.mkdir(parents=True, exist_ok=True)
    spaces_reason = ""
    clip = ""
    synced = ""
    if space_client_available():
        if token is None:
            token = _hf_token()
        try:
            clip = wan_i2v_space(
                photo, prompt, duration_s=WAN_DURATION_S,
                out_path=str(wd / "wan-i2v.mp4"), token=token)
        except RealismUnavailable as exc:
            spaces_reason = str(exc)
        if clip:
            try:
                looped = loop_video(
                    clip, (audio_len_s or WAN_DURATION_S) + 0.5,
                    str(wd / "motion-looped.mp4"))
                synced = latentsync_space(
                    looped, audio, out_path=str(wd / "realistic.mp4"),
                    token=token)
            except RealismUnavailable as exc:
                spaces_reason = str(exc)
        if synced:
            return {"ok": True, "path": synced, "i2v_path": clip,
                    "i2v_backend": "wan-space",
                    "lipsync_backend": "latentsync-space",
                    "note": ("full-frame realistic render: Wan 2.2 "
                             "motion clip lip-synced by LatentSync on "
                             "free GPU Spaces")}
    else:
        spaces_reason = (
            "gradio_client is not installed — `pip install "
            "gradio_client` to unlock the free-GPU realism rung")
    # No free Space answered (or no client): the owner's own Kaggle
    # GPU renders the same Wan/LTX + LatentSync clip on his token.
    # The Spaces stay first — Kaggle costs his GPU quota, so it only
    # runs when the free route refuses.
    from .kaggle_gpu import kaggle_available, render_kaggle

    if kaggle_available():
        kg = render_kaggle(photo, audio, prompt,
                           audio_len_s=audio_len_s, workdir=str(wd))
        if kg["ok"]:
            return kg
        reason = (f"{spaces_reason}; kaggle: {kg['reason']}"
                  if spaces_reason else str(kg["reason"]))
        failed: dict[str, Any] = {"ok": False, "reason": reason}
        if clip:
            failed["i2v_path"] = clip
            failed["i2v_backend"] = "wan-space"
        return failed
    failed = {"ok": False, "reason": spaces_reason}
    if clip:
        failed["i2v_path"] = clip
        failed["i2v_backend"] = "wan-space"
    return failed
