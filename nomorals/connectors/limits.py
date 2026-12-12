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
    "aws_multipart_part_bytes",
    "aws_multipart_threshold_bytes",
    "dropbox_session_chunk_bytes",
    "dropbox_session_threshold_bytes",
    "env_int",
    "leonardo_max_dimension",
    "limits_table",
    "max_pages",
    "mqtt_backoff_cap_s",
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
    ]
