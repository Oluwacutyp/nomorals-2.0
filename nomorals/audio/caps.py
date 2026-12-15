"""Configurable limits for the audio package — no hard caps.

Standing rule: nothing in NoMorals is capped by a constant the owner
cannot change. Every limit that used to be a hard-coded ceiling in
``nomorals.audio`` now resolves through here:

* ``NM_AUDIO_<NAME>`` in the environment overrides it;
* ``0`` (or negative, or ``unlimited``/``none``/``inf``) means
  **unlimited** — and unlimited is the default for every quantity
  cap (duration, hashes, windows, peaks, taps, stages, ledger);
* the only finite defaults left are genuinely protective ones — a
  subprocess timeout so a hung ffmpeg cannot wedge the box forever,
  and the soundscape slider dB range that protects ears/speakers —
  and even those are env-configurable, timeout included
  (``NM_AUDIO_SUBPROCESS_TIMEOUT_S=0`` disables it entirely).

Algorithmic validity clamps are NOT caps and stay in the DSP code:
a feedback coefficient above ~0.95 is an oscillator, a bit depth
outside 2–16 is not a bit depth, a normalized depth outside 0–1 is
not a fraction. Those bound *meaning*, not *quantity*.

Read fresh on every call so a changed env var takes effect without
a restart (and tests can monkeypatch the environment).
"""

from __future__ import annotations

import os
from typing import Any

__all__ = [
    "CAPS",
    "cap",
    "cap_int",
    "effective_caps",
    "subprocess_timeout",
]

#: name -> (env var, default, meaning). Default 0 = unlimited.
CAPS: dict[str, tuple[str, float, str]] = {
    "soundscape_max_duration_s": (
        "NM_AUDIO_SOUNDSCAPE_MAX_DURATION_S", 0.0,
        "longest single soundscape render, seconds"),
    "fingerprint_max_hashes": (
        "NM_AUDIO_FINGERPRINT_MAX_HASHES", 0.0,
        "constellation hashes kept per fingerprinted file"),
    "fingerprint_window_s": (
        "NM_AUDIO_FINGERPRINT_WINDOW_S", 0.0,
        "seconds of audio fingerprinted / read by default"),
    "analysis_window_s": (
        "NM_AUDIO_ANALYSIS_WINDOW_S", 0.0,
        "seconds of audio analyzed by fingerprint.analyze"),
    "edit_max_seconds": (
        "NM_AUDIO_EDIT_MAX_SECONDS", 0.0,
        "seconds read by edit/enhance/fx/silence/duck operations"),
    "constellation_max_peaks": (
        "NM_AUDIO_CONSTELLATION_MAX_PEAKS", 0.0,
        "peaks returned by export_constellation"),
    "lineage_max_hashes": (
        "NM_AUDIO_LINEAGE_MAX_HASHES", 0.0,
        "hashes extracted for a lineage/sample scan"),
    "failure_ledger_max": (
        "NM_AUDIO_FAILURE_LEDGER_MAX", 0.0,
        "in-memory audio failure-ledger ring size"),
    "echo_max_taps": (
        "NM_AUDIO_ECHO_MAX_TAPS", 0.0,
        "multi-tap echo repeats honoured"),
    "phaser_max_stages": (
        "NM_AUDIO_PHASER_MAX_STAGES", 0.0,
        "phaser allpass stages honoured"),
    # Protective finite defaults — still configurable, 0 disables.
    "subprocess_timeout_s": (
        "NM_AUDIO_SUBPROCESS_TIMEOUT_S", -1.0,
        "ffmpeg/ffprobe subprocess timeout; unset keeps each call "
        "site's protective default, 0 = no timeout"),
    "soundscape_slider_min_db": (
        "NM_AUDIO_SOUNDSCAPE_SLIDER_MIN_DB", -30.0,
        "soundscape slider floor, dB (hearing/speaker protection)"),
    "soundscape_slider_max_db": (
        "NM_AUDIO_SOUNDSCAPE_SLIDER_MAX_DB", 12.0,
        "soundscape slider ceiling, dB (hearing/speaker protection)"),
}

_UNLIMITED_WORDS = {"", "0", "unlimited", "none", "inf", "infinity", "-1"}


def _env_value(env: str) -> float | None:
    raw = os.environ.get(env)
    if raw is None:
        return None
    text = raw.strip().lower()
    if text in _UNLIMITED_WORDS:
        return 0.0
    try:
        return float(text)
    except ValueError:
        return None  # unparseable env never silently caps anything


def cap(name: str) -> float:
    """Effective value of cap ``name``; 0.0 means unlimited."""
    env, default, _meaning = CAPS[name]
    value = _env_value(env)
    if value is None:
        return default
    return value


def cap_int(name: str) -> int:
    """Integer cap; 0 means unlimited."""
    return int(cap(name))


def subprocess_timeout(site_default: float) -> float | None:
    """Timeout for an ffmpeg/ffprobe call.

    Unset env keeps the call site's protective default; an env value
    overrides it; ``0``/``unlimited`` returns ``None`` (no timeout).
    """
    value = _env_value(CAPS["subprocess_timeout_s"][0])
    if value is None:
        return site_default
    if value <= 0:
        return None
    return value


def effective_caps() -> dict[str, dict[str, Any]]:
    """Every cap with its env var, effective value and meaning."""
    out: dict[str, dict[str, Any]] = {}
    for name, (env, default, meaning) in CAPS.items():
        value = cap(name)
        out[name] = {
            "env": env,
            # -1 is the subprocess-timeout sentinel: each call site's
            # own protective default applies until the env overrides.
            "value": "site_default" if value == -1.0 else value,
            "unlimited": value == 0.0,
            "default": default,
            "meaning": meaning,
            "set_in_env": env in os.environ,
        }
    return out


# ── caps registry (hard-cap sweep, slice 20) ─────────────────────────
# Every cap in CAPS above with a single numeric default, registered
# so ``/core caps`` lists it. Registration only — cap()/cap_int()
# keep their own env reads, so behaviour is unchanged. All ten
# registered defaults are 0.0 = unlimited.
#
# Deliberately NOT here (see docs/CAPS_SWEEP_SLICE20.md):
# - ``NM_AUDIO_SUBPROCESS_TIMEOUT_S`` — sentinel default -1.0: each
#   call site keeps its own protective default (30/120/300/600 s),
#   so there is no single numeric default (slice-13 SEND_BATCH
#   precedent).
# - ``NM_AUDIO_SOUNDSCAPE_SLIDER_MIN_DB`` (-30.0) /
#   ``NM_AUDIO_SOUNDSCAPE_SLIDER_MAX_DB`` (12.0) — dB range bounds
#   that clamp slider values (render.py); 0 would raise the floor /
#   lower the ceiling, not mean unlimited (slice-13 finance
#   precedent).
_AUDIO_CAP_EXCLUDED = (
    "subprocess_timeout_s",
    "soundscape_slider_min_db",
    "soundscape_slider_max_db",
)

from ..core.limits import register_cap as _register_cap

for _name, (_env, _default, _meaning) in CAPS.items():
    if _name in _AUDIO_CAP_EXCLUDED:
        continue
    _register_cap(_env, _default, area="audio", what=_meaning)
del _name, _env, _default, _meaning, _register_cap, _AUDIO_CAP_EXCLUDED
