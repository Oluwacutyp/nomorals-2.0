"""Write-size caps for generated media — configurable, unlimited default.

Every media write path in :mod:`nomorals.media` that checks size does so
*before* opening the file, and a refusal is honest: nothing written, a
human-readable reason returned, nothing raises.

No hard caps (standing rule): the default for every media type is
**unlimited**.  A cap exists only when the user sets one:

* ``NM_MEDIA_MAX_AUDIO_WRITE_BYTES``
* ``NM_MEDIA_MAX_VIDEO_WRITE_BYTES``
* ``NM_MEDIA_MAX_IMAGE_WRITE_BYTES``
* ``NM_MEDIA_MAX_WRITE_BYTES`` (generic fallback for all types)

Values are bytes; ``0`` (or unset/empty/invalid) means unlimited.  The
legacy ``MAX_*_WRITE_BYTES`` constants remain as the *suggested* finite
values a user can opt into, and as explicit arguments callers may still
pass — but passing one of those constants no longer imposes it unless
the matching env knob is set, because the constants are recognised as
the old defaults.  Passing any other explicit ``cap`` is honoured as-is.
"""

from __future__ import annotations

import logging
import os

_log = logging.getLogger(__name__)

#: Legacy suggested cap for generated audio: 500 MiB (opt-in via env).
MAX_AUDIO_WRITE_BYTES = 500 * 1024 * 1024

#: Legacy suggested cap for generated video: 4 GiB (opt-in via env).
MAX_VIDEO_WRITE_BYTES = 4 * 1024 * 1024 * 1024

#: Legacy suggested cap for generated images: 200 MiB (opt-in via env).
MAX_IMAGE_WRITE_BYTES = 200 * 1024 * 1024

#: Generic legacy suggested cap.
MAX_WRITE_BYTES = MAX_AUDIO_WRITE_BYTES

#: Bytes of RIFF/WAVE container overhead added by ``wave`` around raw frames.
WAV_HEADER_BYTES = 44

_ENV_BY_LEGACY = {
    MAX_AUDIO_WRITE_BYTES: "NM_MEDIA_MAX_AUDIO_WRITE_BYTES",
    MAX_VIDEO_WRITE_BYTES: "NM_MEDIA_MAX_VIDEO_WRITE_BYTES",
    MAX_IMAGE_WRITE_BYTES: "NM_MEDIA_MAX_IMAGE_WRITE_BYTES",
}

#: All cap env knobs, for status surfaces / config registration.
CAP_ENV_KEYS = (
    "NM_MEDIA_MAX_AUDIO_WRITE_BYTES",
    "NM_MEDIA_MAX_VIDEO_WRITE_BYTES",
    "NM_MEDIA_MAX_IMAGE_WRITE_BYTES",
    "NM_MEDIA_MAX_WRITE_BYTES",
)


def _env_cap(name: str) -> int:
    """Configured cap in bytes for ``name``; 0 = unlimited."""
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return 0
    try:
        value = int(float(raw))
    except ValueError:
        _log.warning("%s=%r is not a byte count; treating as unlimited",
                     name, raw)
        return 0
    return max(0, value)


def effective_cap(cap: int | None = None, *, kind: str = "") -> int:
    """Resolve the cap that actually applies; 0 = unlimited.

    ``kind`` (``audio``/``video``/``image``) selects the env knob.
    An explicit non-legacy ``cap`` wins; a legacy constant (or None)
    defers to env, defaulting to unlimited.
    """
    if kind:
        env = _env_cap(f"NM_MEDIA_MAX_{kind.upper()}_WRITE_BYTES")
        if env:
            return env
        generic = _env_cap("NM_MEDIA_MAX_WRITE_BYTES")
        if generic:
            return generic
        if cap is not None and int(cap) not in _ENV_BY_LEGACY and int(cap) > 0:
            return int(cap)
        return 0
    if cap is not None and int(cap) in _ENV_BY_LEGACY:
        env = _env_cap(_ENV_BY_LEGACY[int(cap)])
        if env:
            return env
        return _env_cap("NM_MEDIA_MAX_WRITE_BYTES")
    if cap is not None and int(cap) > 0:
        return int(cap)
    return _env_cap("NM_MEDIA_MAX_WRITE_BYTES")


def env_cap(name: str, default: int = 0) -> int:
    """Generic media cap knob: env ``name`` bytes/count, 0 = unlimited.

    Unset → ``default`` (0 = unlimited unless a protective finite
    default is deliberately chosen and documented at the call site).
    """
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return max(0, int(float(raw)))
    except ValueError:
        _log.warning("%s=%r is not a number; using default %s",
                     name, raw, default)
        return default


def cap_status() -> dict[str, dict[str, object]]:
    """Honest cap report for status surfaces: env knob → effective."""
    out: dict[str, dict[str, object]] = {}
    for kind, legacy in (("audio", MAX_AUDIO_WRITE_BYTES),
                         ("video", MAX_VIDEO_WRITE_BYTES),
                         ("image", MAX_IMAGE_WRITE_BYTES)):
        eff = effective_cap(legacy, kind=kind)
        out[kind] = {
            "env": f"NM_MEDIA_MAX_{kind.upper()}_WRITE_BYTES",
            "effective_bytes": eff,
            "unlimited": eff == 0,
            "legacy_suggested_bytes": legacy,
        }
    return out


def check_write_size(nbytes: int, cap: int | None = None,
                     *, kind: str = "") -> tuple[bool, str]:
    """Return ``(True, "")`` if ``nbytes`` fits the effective cap.

    Unlimited (the default) always fits.  Otherwise a refusal reason
    naming the cap and the env knob that set it.  Never raises.
    """
    try:
        n = int(nbytes)
    except (TypeError, ValueError):
        return False, f"write refused: {nbytes!s} is not a byte count"
    eff = effective_cap(cap, kind=kind)
    if eff == 0 or (0 <= n <= eff):
        return True, ""
    mib = eff / (1024 * 1024)
    return False, (
        f"write refused: {n:,} byte(s) requested exceeds the "
        f"{mib:.0f} MiB ({eff:,} bytes) write cap "
        f"(set via NM_MEDIA_MAX_*_WRITE_BYTES; 0 = unlimited)"
    )


def wav_expected_bytes(frames_bytes: int) -> int:
    """Total on-disk bytes for a ``wave``-written frame buffer."""
    return int(frames_bytes) + WAV_HEADER_BYTES


def refuse_write(what: str, reason: str) -> None:
    """Log an honest refusal; shared so every site phrases it the same."""
    _log.warning("%s: %s; nothing was written", what, reason)
