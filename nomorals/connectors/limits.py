"""Connector limits: every cap in this package, one env-driven place.

Rule (no-caps): a limit that exists must be user-configurable, with
unlimited as the default wherever the limit is ours to lift. Provider
ceilings (a service's own hard maximum) cannot be lifted by us — those
are documented as provider limits and the setting only lowers them.

Environment variables (all read at call time, so a changed env var
takes effect without a restart):

* ``NM_CONNECTOR_MAX_PAGES`` — paginated list cap, 0 = unlimited
  (default 0). ``paginate()`` stops on a short page / missing next
  link anyway; this only bounds a misbehaving API.
* ``NM_CONNECTORS_MAX_ACCOUNTS_PER_SERVICE`` — connected accounts per
  connector, 0 = unlimited (default 0: multiple accounts connect side
  by side). A positive value is the owner's own cap; 1 restores
  one-account-per-service as the owner's choice.
* ``NM_AUDD_MAX_FILE_BYTES`` — AudD recognition file cap,
  0 = unlimited (default 10 MiB).
* ``NM_LEONARDO_MAX_DIMENSION`` — Leonardo image dimension ceiling
  (default 2048 — the provider's own maximum; raising it past the
  provider ceiling fails honestly at the API, it is not our cap to
  lift, so the setting only ever lowers it).
* ``NM_YOUTUBE_MULTIPART_MAX_MB`` — direct-upload threshold
  (default 256); larger files take the resumable path.
* ``NM_YOUTUBE_UPLOAD_CHUNK_MB`` — resumable-upload chunk size
  (default 8; YouTube requires multiples of 256 KiB, rounded up).
* ``NM_AWS_MULTIPART_THRESHOLD_MB`` — S3 switches to multipart
  above this (default 100); ``NM_AWS_MULTIPART_PART_MB`` — part
  size (default 8, S3 floor is 5).
* ``NM_DROPBOX_SESSION_THRESHOLD_MB`` — Dropbox switches to an
  upload session above this (default 150);
  ``NM_DROPBOX_SESSION_CHUNK_MB`` — session chunk size (default 8).
* ``NM_MQTT_BACKOFF_CAP_S`` — MQTT reconnect backoff ceiling
  (default 300).
"""

from __future__ import annotations

import os

__all__ = [
    "audd_max_file_bytes",
    "audd_min_file_bytes",
    "aws_multipart_part_bytes",
    "aws_multipart_threshold_bytes",
    "dropbox_session_chunk_bytes",
    "dropbox_session_threshold_bytes",
    "env_int",
    "leonardo_max_dimension",
    "leonardo_min_dimension",
    "limits_table",
    "max_connected_accounts",
    "max_pages",
    "mqtt_backoff_cap_s",
    "slack_max_message_chars",
    "twilio_max_sms_chars",
    "webhooks_replay_window_s",
    "x_max_tweet_chars",
    "youtube_multipart_max_bytes",
    "youtube_upload_chunk_bytes",
]

_MIB = 1024 * 1024


def env_int(name: str, default: int) -> int:
    """An integer env var, falling back to ``default`` on junk.

    Negative values are rejected (a negative cap is meaningless) and
    also fall back to the default.
    """
    raw = os.environ.get(name, "")
    if raw == "":
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return value if value >= 0 else default


def max_pages() -> int:
    """Paginated-list cap; 0 = unlimited (default 0)."""
    return env_int("NM_CONNECTOR_MAX_PAGES", 0)


def max_connected_accounts() -> int | None:
    """Owner cap on connected accounts per connector; None = unlimited.

    Default unlimited — a second/third account connects beside the
    existing ones. ``NM_CONNECTORS_MAX_ACCOUNTS_PER_SERVICE=1``
    restores one-per-service as the owner's own choice; unset/0/
    ``none``/``unlimited``/junk all mean no cap."""
    value = env_int("NM_CONNECTORS_MAX_ACCOUNTS_PER_SERVICE", 0)
    return value if value > 0 else None


def audd_max_file_bytes() -> int:
    """AudD recognition file cap; 0 = unlimited (default 10 MiB)."""
    return env_int("NM_AUDD_MAX_FILE_BYTES", 10 * _MIB)


def leonardo_max_dimension() -> int:
    """Leonardo image dimension ceiling (default 2048, provider max)."""
    return env_int("NM_LEONARDO_MAX_DIMENSION", 2048)


def youtube_multipart_max_bytes() -> int:
    """Direct-upload threshold (default 256 MiB)."""
    return env_int("NM_YOUTUBE_MULTIPART_MAX_MB", 256) * _MIB


def youtube_upload_chunk_bytes() -> int:
    """Resumable-upload chunk size (default 8 MiB, 256 KiB-aligned)."""
    mb = env_int("NM_YOUTUBE_UPLOAD_CHUNK_MB", 8)
    size = max(mb, 1) * _MIB
    align = 256 * 1024
    return ((size + align - 1) // align) * align


def aws_multipart_threshold_bytes() -> int:
    """S3 multipart threshold (default 100 MiB)."""
    return env_int("NM_AWS_MULTIPART_THRESHOLD_MB", 100) * _MIB


def aws_multipart_part_bytes() -> int:
    """S3 multipart part size (default 8 MiB, S3 floor 5 MiB)."""
    return max(env_int("NM_AWS_MULTIPART_PART_MB", 8), 5) * _MIB


def dropbox_session_threshold_bytes() -> int:
    """Dropbox upload-session threshold (default 150 MiB)."""
    return env_int("NM_DROPBOX_SESSION_THRESHOLD_MB", 150) * _MIB


def dropbox_session_chunk_bytes() -> int:
    """Dropbox upload-session chunk size (default 8 MiB)."""
    return max(env_int("NM_DROPBOX_SESSION_CHUNK_MB", 8), 1) * _MIB


def mqtt_backoff_cap_s() -> float:
    """MQTT reconnect backoff ceiling in seconds (default 300)."""
    return float(env_int("NM_MQTT_BACKOFF_CAP_S", 300))


def audd_min_file_bytes() -> int:
    """Smallest audio file worth fingerprinting (default 4 KiB).

    Shorter clips rarely fingerprint; 0 = no minimum (send anything).
    """
    return env_int("NM_AUDD_MIN_FILE_BYTES", 4 * 1024)


def leonardo_min_dimension() -> int:
    """Leonardo image dimension floor (default 32, the provider minimum).

    0 = no client-side floor (the API still rejects below 32);
    a positive value only ever raises the floor.
    """
    return env_int("NM_LEONARDO_MIN_DIMENSION", 32)


def slack_max_message_chars() -> int:
    """Slack message ceiling, chars (default 40000, Slack's own maximum).

    0 = no client-side ceiling (Slack's API still rejects over-long
    messages); a positive value only ever lowers the ceiling.
    """
    return env_int("NM_SLACK_MAX_MESSAGE_CHARS", 40000)


def twilio_max_sms_chars() -> int:
    """SMS length refused above, chars (default 1600, a billing guard).

    1600 chars is ten segments; 0 = unlimited (send regardless of
    how many segments it bills as).
    """
    return env_int("NM_TWILIO_MAX_SMS_CHARS", 1600)


def x_max_tweet_chars() -> int:
    """Tweet ceiling, chars (default 280, X's own maximum).

    0 = no client-side ceiling (X's API still rejects over-long
    posts); a positive value only ever lowers the ceiling.
    """
    return env_int("NM_X_MAX_TWEET_CHARS", 280)


def webhooks_replay_window_s() -> float:
    """Webhook signature replay window, seconds (default 300).

    Signatures older than the window are rejected as possible
    replays; 0 = no age limit (owner opt-in, weakens replay
    protection). Protective: the finite default guards the
    verification path.
    """
    return float(env_int("NM_WEBHOOKS_REPLAY_WINDOW_S", 300))


def limits_table() -> list[dict[str, str]]:
    """Every limit, its env var, and its current effective value."""
    def _fmt(value: int, unit: str = "") -> str:
        if value == 0:
            return "unlimited"
        if unit == "bytes":
            return f"{value / _MIB:.0f} MiB"
        return str(value)

    return [
        {"setting": "NM_CONNECTOR_MAX_PAGES",
         "value": _fmt(max_pages()),
         "scope": "paginate() list cap"},
        {"setting": "NM_CONNECTORS_MAX_ACCOUNTS_PER_SERVICE",
         "value": _fmt(max_connected_accounts() or 0),
         "scope": "connected accounts per connector (owner cap)"},
        {"setting": "NM_AUDD_MAX_FILE_BYTES",
         "value": _fmt(audd_max_file_bytes(), "bytes"),
         "scope": "AudD recognition file cap"},
        {"setting": "NM_LEONARDO_MAX_DIMENSION",
         "value": str(leonardo_max_dimension()),
         "scope": "Leonardo dimension ceiling (provider max 2048)"},
        {"setting": "NM_YOUTUBE_MULTIPART_MAX_MB",
         "value": _fmt(youtube_multipart_max_bytes(), "bytes"),
         "scope": "YouTube direct-upload threshold"},
        {"setting": "NM_YOUTUBE_UPLOAD_CHUNK_MB",
         "value": _fmt(youtube_upload_chunk_bytes(), "bytes"),
         "scope": "YouTube resumable chunk size"},
        {"setting": "NM_AWS_MULTIPART_THRESHOLD_MB",
         "value": _fmt(aws_multipart_threshold_bytes(), "bytes"),
         "scope": "S3 multipart threshold"},
        {"setting": "NM_AWS_MULTIPART_PART_MB",
         "value": _fmt(aws_multipart_part_bytes(), "bytes"),
         "scope": "S3 multipart part size"},
        {"setting": "NM_DROPBOX_SESSION_THRESHOLD_MB",
         "value": _fmt(dropbox_session_threshold_bytes(), "bytes"),
         "scope": "Dropbox session threshold"},
        {"setting": "NM_DROPBOX_SESSION_CHUNK_MB",
         "value": _fmt(dropbox_session_chunk_bytes(), "bytes"),
         "scope": "Dropbox session chunk size"},
        {"setting": "NM_MQTT_BACKOFF_CAP_S",
         "value": str(int(mqtt_backoff_cap_s())),
         "scope": "MQTT reconnect backoff ceiling (s)"},
        {"setting": "NM_AUDD_MIN_FILE_BYTES",
         "value": _fmt(audd_min_file_bytes(), "bytes"),
         "scope": "AudD recognition file floor (0 = no minimum)"},
        {"setting": "NM_LEONARDO_MIN_DIMENSION",
         "value": str(leonardo_min_dimension()),
         "scope": "Leonardo dimension floor (provider min 32)"},
        {"setting": "NM_SLACK_MAX_MESSAGE_CHARS",
         "value": str(slack_max_message_chars()),
         "scope": "Slack message ceiling, chars (provider max 40000)"},
        {"setting": "NM_TWILIO_MAX_SMS_CHARS",
         "value": str(twilio_max_sms_chars()),
         "scope": "SMS length refused above, chars (0 = unlimited)"},
        {"setting": "NM_X_MAX_TWEET_CHARS",
         "value": str(x_max_tweet_chars()),
         "scope": "Tweet ceiling, chars (provider max 280)"},
        {"setting": "NM_WEBHOOKS_REPLAY_WINDOW_S",
         "value": str(int(webhooks_replay_window_s())),
         "scope": "Webhook signature replay window (s)"},
    ]


# ── central cap registry (hard-cap sweep, slice 13) ──────────────────
# The knobs above were already env-driven; registering the specs here
# makes them visible in the caps-status view (/core caps, nm core
# caps). Defaults are in the knob's own unit (MiB for the *_MB knobs,
# bytes for NM_AUDD_MAX_FILE_BYTES, seconds for the backoff ceiling).
# NM_LEONARDO_MAX_DIMENSION is a provider ceiling (2048): the setting
# can only lower it, never lift it — registered as protective so the
# view is honest about that.
_CONNECTOR_CAP_SPECS: tuple[tuple[str, int | float, str, bool], ...] = (
    ("NM_CONNECTOR_MAX_PAGES", 0, "paginated list cap", False),
    ("NM_CONNECTORS_MAX_ACCOUNTS_PER_SERVICE", 0,
     "connected accounts per connector (owner cap)", False),
    ("NM_AUDD_MAX_FILE_BYTES", 10 * 1024 * 1024,
     "AudD recognition file cap, bytes", True),
    ("NM_LEONARDO_MAX_DIMENSION", 2048,
     "Leonardo image dimension ceiling (provider max)", True),
    ("NM_YOUTUBE_MULTIPART_MAX_MB", 256,
     "YouTube direct-upload threshold, MiB", False),
    ("NM_YOUTUBE_UPLOAD_CHUNK_MB", 8,
     "YouTube resumable-upload chunk size, MiB", False),
    ("NM_AWS_MULTIPART_THRESHOLD_MB", 100,
     "S3 multipart threshold, MiB", False),
    ("NM_AWS_MULTIPART_PART_MB", 8,
     "S3 multipart part size, MiB (S3 floor 5)", False),
    ("NM_DROPBOX_SESSION_THRESHOLD_MB", 150,
     "Dropbox upload-session threshold, MiB", False),
    ("NM_DROPBOX_SESSION_CHUNK_MB", 8,
     "Dropbox upload-session chunk size, MiB", False),
    ("NM_MQTT_BACKOFF_CAP_S", 300,
     "MQTT reconnect backoff ceiling, seconds", False),
    ("NM_AUDD_MIN_FILE_BYTES", 4 * 1024,
     "smallest audio file worth fingerprinting, bytes", False),
    ("NM_LEONARDO_MIN_DIMENSION", 32,
     "Leonardo image dimension floor (provider minimum)", True),
    ("NM_SLACK_MAX_MESSAGE_CHARS", 40000,
     "Slack message ceiling, chars (provider maximum)", True),
    ("NM_TWILIO_MAX_SMS_CHARS", 1600,
     "SMS length refused above, chars (billing guard)", False),
    ("NM_X_MAX_TWEET_CHARS", 280,
     "tweet ceiling, chars (provider maximum)", True),
    ("NM_WEBHOOKS_REPLAY_WINDOW_S", 300,
     "webhook signature replay window, seconds", True),
)

for _key, _default, _what, _protective in _CONNECTOR_CAP_SPECS:
    from ..core.limits import register_cap as _register_cap

    _register_cap(_key, _default, area="connectors", what=_what,
                  protective=_protective)
del _key, _default, _what, _protective, _register_cap
