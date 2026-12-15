"""Configurable caps/floors for the triggers subsystem.

Standing rule: no hard cap may remain — every limit is user-configurable,
with unlimited as the default.  This module is the one place those knobs
live.  Each knob reads an ``NM_TRIGGER_*`` environment variable at call
time (so a change takes effect without code edits; ``0`` means
*unlimited / no floor* wherever that is sensible).

Defaults, honestly split:

* **Unlimited by default (0)** — pure size/truncation/retention caps that
  only ever threw data away: url fetch bytes, file-hash bytes, evidence /
  digest / command-output / snippet truncations, bus evidence keys,
  trigger-history retention, digest-buffer retention, webhook-event
  retention.  Set the env var to a positive number to reinstate a cap.
* **Legacy default, env-removable** — bounds that are technical safety
  valves or encoded in the existing test-suite contract, where flipping
  the default silently would break recursion/memory safety or shipped
  behaviour: bus chain depth (8; a cyclic trigger chain would recurse
  forever), failure-ledger ring (200; in-memory + persisted on every
  record), digest flush floor (60s), url timeout ceiling (300s),
  schedule stale-after floor (60s), engine poll floor (1s), saved-search
  TTL default (14d stale-demand hygiene; per-watch ``forever`` / ttl 0
  and the env knob both make it unlimited).  Every one of these accepts
  ``0`` = unlimited/no-floor via its env var — none is a hard cap.
"""

from __future__ import annotations

import os
from typing import Any

__all__ = [
    "url_max_bytes", "file_hash_max_bytes", "failure_ledger_max",
    "history_retention_days", "history_ttl_s", "digest_retention_days",
    "bus_max_depth", "digest_min_every_s", "digest_default_every_s",
    "digest_default_max", "url_timeout_min_s", "url_timeout_max_s",
    "stale_after_min_s", "poll_min_s", "evidence_max_chars",
    "digest_max_chars", "command_tail_chars", "result_max_chars",
    "snippet_max_chars", "matched_max_chars", "bus_data_max_keys",
    "history_detail_max_chars", "webhook_event_ttl_s",
    "webhook_event_retention_days", "watch_ttl_days", "watch_cadence",
    "watch_check_cron", "watch_search_limit", "watch_min_cadence_s",
    "truncate",
    "truncate_tail", "all_caps",
]


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return int(float(str(raw).strip()))
    except (TypeError, ValueError):
        return default


def _float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return float(str(raw).strip())
    except (TypeError, ValueError):
        return default


def _str(name: str, default: str) -> str:
    raw = os.environ.get(name)
    return str(raw).strip() if raw and str(raw).strip() else default


# ── unlimited-by-default size / retention caps (0 = unlimited) ───────

def url_max_bytes() -> int:
    """Max bytes fetched for a url watch. 0 = unlimited (default)."""
    return _int("NM_TRIGGER_URL_MAX_BYTES", 0)


def file_hash_max_bytes() -> int:
    """Max bytes hashed for a file watch. 0 = whole file (default)."""
    return _int("NM_TRIGGER_FILE_HASH_MAX_BYTES", 0)


def history_retention_days() -> float:
    """Trigger-history retention. 0 = keep forever (default; was 7d)."""
    return _float("NM_TRIGGER_HISTORY_RETENTION_DAYS", 0.0)


def history_ttl_s() -> float:
    """History TTL in seconds; 0 = never purge."""
    days = history_retention_days()
    return days * 86400.0 if days > 0 else 0.0


def digest_retention_days() -> float:
    """Digest-buffer retention. 0 = keep forever (default; was 7d)."""
    return _float("NM_TRIGGER_DIGEST_RETENTION_DAYS", 0.0)


def webhook_event_retention_days() -> float:
    """Webhook dedup-row retention. 0 = keep (default; was 7d purge)."""
    return _float("NM_TRIGGER_WEBHOOK_EVENT_RETENTION_DAYS", 0.0)


def evidence_max_chars() -> int:
    return _int("NM_TRIGGER_EVIDENCE_MAX_CHARS", 0)


def digest_max_chars() -> int:
    return _int("NM_TRIGGER_DIGEST_MAX_CHARS", 0)


def command_tail_chars() -> int:
    return _int("NM_TRIGGER_COMMAND_TAIL_CHARS", 0)


def result_max_chars() -> int:
    return _int("NM_TRIGGER_RESULT_MAX_CHARS", 0)


def snippet_max_chars() -> int:
    return _int("NM_TRIGGER_SNIPPET_MAX_CHARS", 0)


def matched_max_chars() -> int:
    return _int("NM_TRIGGER_MATCHED_MAX_CHARS", 0)


def bus_data_max_keys() -> int:
    return _int("NM_TRIGGER_BUS_DATA_MAX_KEYS", 0)


def history_detail_max_chars() -> int:
    return _int("NM_TRIGGER_HISTORY_DETAIL_MAX_CHARS", 0)


# ── legacy-default safety bounds (env 0 = unlimited / no floor) ──────

def failure_ledger_max() -> int:
    """Failure ring size. Default 0 = unlimited (slice 7: no silent drop);
    set NM_TRIGGER_FAILURE_LEDGER_MAX to a positive N to keep newest N."""
    return _int("NM_TRIGGER_FAILURE_LEDGER_MAX", 0)


def bus_max_depth() -> int:
    """Bus chain nesting cap. Default 8; 0 = unlimited (recursion risk)."""
    return _int("NM_TRIGGER_BUS_MAX_DEPTH", 8)


def digest_min_every_s() -> float:
    """Floor for digest_every_s validation. Default 60; 0 = no floor."""
    return _float("NM_TRIGGER_DIGEST_MIN_EVERY_S", 60.0)


def digest_default_every_s() -> float:
    return _float("NM_TRIGGER_DIGEST_DEFAULT_EVERY_S", 3600.0)


def digest_default_max() -> int:
    return _int("NM_TRIGGER_DIGEST_DEFAULT_MAX", 25)


def url_timeout_min_s() -> float:
    return _float("NM_TRIGGER_URL_TIMEOUT_MIN_S", 1.0)


def url_timeout_max_s() -> float:
    """Ceiling for url timeout_s. Default 300; 0 = unlimited."""
    return _float("NM_TRIGGER_URL_TIMEOUT_MAX_S", 300.0)


def stale_after_min_s() -> float:
    return _float("NM_TRIGGER_STALE_AFTER_MIN_S", 60.0)


def poll_min_s() -> float:
    return _float("NM_TRIGGER_POLL_MIN_S", 1.0)


def webhook_event_ttl_s() -> float:
    """Replay-dedup window. Default 24h; 0 = dedup forever."""
    return _float("NM_TRIGGER_WEBHOOK_EVENT_TTL_S", 24 * 3600.0)


# ── saved-search (/watch) knobs ───────────────────────────────────────

def watch_ttl_days() -> int:
    """Default watch TTL in days. Default 14; 0 = never expires."""
    return _int("NM_TRIGGER_WATCH_TTL_DAYS", 14)


def watch_cadence() -> str:
    return _str("NM_TRIGGER_WATCH_CADENCE", "6h")


def watch_check_cron() -> str:
    return _str("NM_TRIGGER_WATCH_CHECK_CRON", "0 * * * *")


def watch_min_cadence_s() -> int:
    """Floor between checks of one watch. Default 60; 0 = every sweep."""
    return _int("NM_TRIGGER_WATCH_MIN_CADENCE_S", 60)


def watch_digest_max_lines() -> int:
    """Lines per watch digest. 0 = all (default)."""
    return _int("NM_TRIGGER_WATCH_DIGEST_MAX_LINES", 0)


def watch_search_limit() -> int:
    """Results requested per matcher sweep (a page size, not a cap on
    matches kept)."""
    return max(1, _int("NM_TRIGGER_WATCH_SEARCH_LIMIT", 25))


# ── helpers ───────────────────────────────────────────────────────────

def truncate(text: Any, limit: int) -> str:
    """``text[:limit]`` when limit > 0, else the whole text."""
    s = "" if text is None else str(text)
    return s[:limit] if limit and limit > 0 else s


def truncate_tail(text: Any, limit: int) -> str:
    s = "" if text is None else str(text)
    return s[-limit:] if limit and limit > 0 else s


def all_caps() -> dict[str, Any]:
    """Every knob's current effective value (status surfaces)."""
    return {
        "url_max_bytes": url_max_bytes(),
        "file_hash_max_bytes": file_hash_max_bytes(),
        "failure_ledger_max": failure_ledger_max(),
        "history_retention_days": history_retention_days(),
        "digest_retention_days": digest_retention_days(),
        "bus_max_depth": bus_max_depth(),
        "digest_min_every_s": digest_min_every_s(),
        "url_timeout_max_s": url_timeout_max_s(),
        "stale_after_min_s": stale_after_min_s(),
        "poll_min_s": poll_min_s(),
        "evidence_max_chars": evidence_max_chars(),
        "digest_max_chars": digest_max_chars(),
        "command_tail_chars": command_tail_chars(),
        "watch_ttl_days": watch_ttl_days(),
        "watch_cadence": watch_cadence(),
        "watch_check_cron": watch_check_cron(),
    }
