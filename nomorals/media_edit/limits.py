"""Configurable limits for media_edit — no hard caps.

Owner rule: every limit is user-configurable and ``0`` (or unset)
means *unlimited*, which is the default everywhere.  Nothing in this
package may refuse work for size/time/count unless the owner opted
into a cap through one of these env vars (read fresh on every call,
so a change takes effect without a restart):

===============================  =====================================
env var                          meaning (0/unset = unlimited)
===============================  =====================================
NM_MEDIA_EDIT_MAX_VIDEO_BYTES    refuse video inputs larger than this
NM_MEDIA_EDIT_MAX_IMAGE_BYTES    refuse image inputs larger than this
NM_MEDIA_EDIT_MAX_AUDIO_BYTES    refuse audio inputs larger than this
NM_MEDIA_EDIT_FFMPEG_TIMEOUT_S    kill one ffmpeg run after this long
NM_MEDIA_EDIT_JOB_WAIT_TIMEOUT_S  MediaJobQueue.wait() ceiling
NM_MEDIA_EDIT_AVATAR_TIMEOUT_S   talking-head backend subprocess ceiling
NM_MEDIA_EDIT_CAPTION_MAX_WORDS  words per caption event (style knob)
NM_MEDIA_EDIT_CAPTION_MAX_EVENT_S seconds per caption event (style knob)
NM_MEDIA_EDIT_SMART_CROP_MODE    edge|saliency|center (default saliency)
===============================  =====================================

Caption grouping keeps its readable defaults (4 words / 2 s) because
that is a *style* choice, not a capability cap — set either to 0 to
disable that grouping rule entirely.  Invalid values raise
``ValueError`` naming the var instead of silently capping.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

__all__ = [
    "env_limit", "env_float_limit", "max_video_bytes", "max_image_bytes",
    "max_audio_bytes", "ffmpeg_timeout_s", "job_wait_timeout_s",
    "avatar_timeout_s", "caption_max_words", "caption_max_event_s",
    "smart_crop_mode", "check_file_size", "limits_status",
    "SMART_CROP_MODES", "MEDIA_EDIT_CAPS",
]

SMART_CROP_MODES = ("edge", "saliency", "center")


def _raw(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def env_limit(name: str, default: int = 0) -> int:
    """Int limit from env; unset -> ``default``; <=0 means unlimited (0)."""
    raw = _raw(name)
    if not raw:
        return int(default)
    try:
        value = int(float(raw)) if any(c in raw for c in ".eE") else int(raw)
    except ValueError:
        raise ValueError(
            f"{name}={raw!r} is not a number; set a byte/count limit "
            f"or 0 for unlimited") from None
    return max(0, value)


def env_float_limit(name: str, default: float = 0.0) -> float:
    """Float limit from env; unset -> ``default``; <=0 means unlimited (0.0)."""
    raw = _raw(name)
    if not raw:
        return float(default)
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(
            f"{name}={raw!r} is not a number; set seconds or 0 for "
            f"unlimited") from None
    return max(0.0, value)


def max_video_bytes() -> int:
    return env_limit("NM_MEDIA_EDIT_MAX_VIDEO_BYTES")


def max_image_bytes() -> int:
    return env_limit("NM_MEDIA_EDIT_MAX_IMAGE_BYTES")


def max_audio_bytes() -> int:
    return env_limit("NM_MEDIA_EDIT_MAX_AUDIO_BYTES")


def ffmpeg_timeout_s() -> float:
    """0.0 = no timeout (default)."""
    return env_float_limit("NM_MEDIA_EDIT_FFMPEG_TIMEOUT_S")


def job_wait_timeout_s() -> float:
    return env_float_limit("NM_MEDIA_EDIT_JOB_WAIT_TIMEOUT_S")


def avatar_timeout_s() -> float:
    return env_float_limit("NM_MEDIA_EDIT_AVATAR_TIMEOUT_S")


def caption_max_words() -> int:
    """Style default 4; explicit 0 disables the word-count rule."""
    raw = _raw("NM_MEDIA_EDIT_CAPTION_MAX_WORDS")
    if not raw:
        return 4
    return env_limit("NM_MEDIA_EDIT_CAPTION_MAX_WORDS")


def caption_max_event_s() -> float:
    """Style default 2.0s; explicit 0 disables the duration rule."""
    raw = _raw("NM_MEDIA_EDIT_CAPTION_MAX_EVENT_S")
    if not raw:
        return 2.0
    return env_float_limit("NM_MEDIA_EDIT_CAPTION_MAX_EVENT_S")


def smart_crop_mode(requested: str | None = None) -> str:
    """Resolve edge|saliency|center: explicit arg > env > saliency."""
    mode = (requested or _raw("NM_MEDIA_EDIT_SMART_CROP_MODE")
            or "saliency").strip().lower()
    if mode not in SMART_CROP_MODES:
        raise ValueError(
            f"unknown smart-crop mode {mode!r}; use "
            f"{'|'.join(SMART_CROP_MODES)} (or set "
            f"NM_MEDIA_EDIT_SMART_CROP_MODE)")
    return mode


def check_file_size(path: str | os.PathLike[str], cap: int,
                    *, kind: str = "file",
                    env_name: str = "") -> int:
    """Raise MediaEditError only when an owner-set cap is exceeded.

    ``cap <= 0`` is unlimited and never raises.  Returns the size.
    """
    p = Path(path)
    size = p.stat().st_size
    if cap and cap > 0 and size > cap:
        from .images import MediaEditError
        hint = f" (raise it or set {env_name}=0 for unlimited)" \
            if env_name else ""
        raise MediaEditError(
            f"{p.name} is {size / 1e6:.1f}MB, over the owner-set "
            f"{cap / 1e6:.1f}MB {kind} cap{hint}")
    return size


def limits_status() -> dict[str, Any]:
    """Every limit, its env var, current value, and unlimited flag."""
    def entry(name: str, value: float) -> dict[str, Any]:
        return {"env": name, "value": value, "unlimited": not value,
                "set": bool(_raw(name))}
    return {
        "max_video_bytes": entry("NM_MEDIA_EDIT_MAX_VIDEO_BYTES",
                                 max_video_bytes()),
        "max_image_bytes": entry("NM_MEDIA_EDIT_MAX_IMAGE_BYTES",
                                 max_image_bytes()),
        "max_audio_bytes": entry("NM_MEDIA_EDIT_MAX_AUDIO_BYTES",
                                 max_audio_bytes()),
        "ffmpeg_timeout_s": entry("NM_MEDIA_EDIT_FFMPEG_TIMEOUT_S",
                                  ffmpeg_timeout_s()),
        "job_wait_timeout_s": entry("NM_MEDIA_EDIT_JOB_WAIT_TIMEOUT_S",
                                    job_wait_timeout_s()),
        "avatar_timeout_s": entry("NM_MEDIA_EDIT_AVATAR_TIMEOUT_S",
                                  avatar_timeout_s()),
        "caption_max_words": entry("NM_MEDIA_EDIT_CAPTION_MAX_WORDS",
                                   caption_max_words()),
        "caption_max_event_s": entry("NM_MEDIA_EDIT_CAPTION_MAX_EVENT_S",
                                     caption_max_event_s()),
        "smart_crop_mode": {"env": "NM_MEDIA_EDIT_SMART_CROP_MODE",
                            "value": smart_crop_mode(),
                            "set": bool(_raw("NM_MEDIA_EDIT_SMART_CROP_MODE")),
                            "modes": list(SMART_CROP_MODES)},
    }


# ── cap registry (caps sweep slice 19) ─────────────────────────────────
# The eight numeric knobs above, registered so ``/core caps`` /
# ``nm core caps`` lists them. Registration only — the resolvers keep
# their own (stricter: invalid input raises) env reads, so behaviour
# is unchanged. ``NM_MEDIA_EDIT_SMART_CROP_MODE`` is deliberately not
# registered: it is a mode string, not a numeric cap.
MEDIA_EDIT_CAPS: tuple[tuple[str, int | float, str], ...] = (
    ("NM_MEDIA_EDIT_MAX_VIDEO_BYTES", 0,
     "most bytes accepted for a video input"),
    ("NM_MEDIA_EDIT_MAX_IMAGE_BYTES", 0,
     "most bytes accepted for an image input"),
    ("NM_MEDIA_EDIT_MAX_AUDIO_BYTES", 0,
     "most bytes accepted for an audio input"),
    ("NM_MEDIA_EDIT_FFMPEG_TIMEOUT_S", 0.0,
     "seconds before one ffmpeg run is killed"),
    ("NM_MEDIA_EDIT_JOB_WAIT_TIMEOUT_S", 0.0,
     "seconds MediaJobQueue.wait() may block"),
    ("NM_MEDIA_EDIT_AVATAR_TIMEOUT_S", 0.0,
     "seconds before a talking-head backend run is killed"),
    ("NM_MEDIA_EDIT_CAPTION_MAX_WORDS", 4,
     "words per caption event (style rule; 0 disables it)"),
    ("NM_MEDIA_EDIT_CAPTION_MAX_EVENT_S", 2.0,
     "seconds per caption event (style rule; 0 disables it)"),
)

from ..core.limits import register_cap as _register_cap

for _env, _default, _desc in MEDIA_EDIT_CAPS:
    _register_cap(_env, _default, area="media", what=_desc)
del _env, _default, _desc, _register_cap
