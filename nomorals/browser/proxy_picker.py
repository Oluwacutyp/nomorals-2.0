"""Proxy picker over the system's ACTIVE proxy pool.

The picker is a live view over a changing pool, not a static saved
list. Its source is the bot's own proxy pool (``connectors/
proxypool.ProxyPoolConnector``, fed by hand-added lines and by the
proxylab scraper's PROVEN working pool — ``tools/proxylab.py``
scrapes public lists and proves each candidate with a real test;
``import_lab_proxies`` bridges only the alive rows in as
``tier="free"``). The contract below was verified against that
code on 2026-12-10 (it is the contract the mining note's picker
section said to confirm before wiring):

- ``list_proxies()`` -> masked public views: ``id`` (``protocol://
  host:port``), ``host``, ``port``, ``protocol``, ``country``,
  ``city``, ``tier`` (``free``/``paid``/``direct``), ``username``,
  ``password`` (``"***"`` when authed, never the real one),
  ``has_auth``, ``tags``, ``health`` (``status`` healthy/unhealthy/
  unknown, ``latency_ms``, ``latency_ewma_ms``, ``last_checked``
  epoch, ``last_error``, ``consecutive_failures``, ``checks``,
  ``successes``, ``score`` 0-100, ``quarantined_until``,
  ``quarantine_reason``), ``url`` (no auth), ``added_at``.
- ``health_check(proxy_id)`` re-probes one proxy now (raises on
  failure); ``get_proxy(id)`` returns the secret details
  (``url_with_auth`` — treat as secret); ``record_failure(id)``
  demotes a dead proxy; ``select()``/``rotate()`` pick by strategy
  with the tier gate enforced.

Picker rules (from the mining note, "Proxy picker over the
system's ACTIVE proxy pool"):

- Freshness first: every row shows ``last_checked`` + age,
  latency, country/city, type, score. Sort/filter by country
  first (the user's goal is "browse from a different location")
  and by freshness second. A scraped proxy is never presented
  without its check age.
- Check on demand, right before attach: re-test the chosen proxy
  immediately before launching/switching and show the exit
  country. A proxy that passed 30 minutes ago may be dead.
- Dead-proxy handling: on failure, auto-offer the next fresh
  proxy (same country first), mark the dead one, never silently
  retry the same dead entry.
- Scraped (``tier="free"``) proxies are for location browsing
  and checks — never for valuable logins (often already flagged
  / shared). The tier gate enforces this at selection time when
  ``carries_credentials=True``; the picker says so in its rows.
- Assignment is per-launch, from a fresh snapshot: a session
  start or switch picks from the pool as it stands at that
  moment. Paid/static lines may be stored; scraped lines are
  references to a pool entry, resolved fresh each time.
- No-auth entries are normal for scraped pools (bare host:port);
  the picker accepts them.
- "Direct / no proxy" is an explicit row, never a silent default.
"""
from __future__ import annotations

import time
from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "PickerError",
    "describe_rows",
    "pick_for_launch",
    "picker_rows",
]

#: A scraped proxy whose last check is older than this is
#: "stale" in the picker (shown, sorted down, never picked
#: first). The pool re-validates live lists on its own
#: cadence; staleness here is about what the USER sees.
#: The live value is env-driven (``NM_BROWSER_PROXY_STALE_AFTER_S``,
#: 0 = never stale).
STALE_AFTER_S = 30 * 60


def _stale_after_s() -> float:
    """Effective proxy staleness (``NM_BROWSER_PROXY_STALE_AFTER_S``)."""
    from .limits import limit

    return limit("proxy_stale_after_s")


class PickerError(RuntimeError):
    """No usable proxy for the request (empty pool, all dead,
    or the tier gate refused every candidate)."""


def _health(row: dict[str, Any]) -> dict[str, Any]:
    health = row.get("health") or {}
    return health if isinstance(health, dict) else {}


def _row(pool_row: dict[str, Any], *, now: float) -> dict[str, Any]:
    """One owner-safe picker row from a pool public view."""
    health = _health(pool_row)
    last_checked = float(health.get("last_checked", 0.0) or 0.0)
    stale_after = _stale_after_s()
    return {
        "id": str(pool_row.get("id") or ""),
        "protocol": str(pool_row.get("protocol") or "http"),
        "host": str(pool_row.get("host") or ""),
        "port": int(pool_row.get("port") or 0),
        "country": str(pool_row.get("country") or "").upper(),
        "city": str(pool_row.get("city") or ""),
        "tier": str(pool_row.get("tier") or "free"),
        "status": str(health.get("status") or "unknown"),
        "latency_ms": health.get("latency_ewma_ms",
                                 health.get("latency_ms")),
        "last_checked": last_checked,
        "age_s": max(0.0, now - last_checked) if last_checked else -1.0,
        "stale": bool(not last_checked
                      or (stale_after
                          and now - last_checked > stale_after)),
        "score": float(health.get("score", 50.0) or 50.0),
        "last_error": str(health.get("last_error") or ""),
        "quarantined": bool(
            float(health.get("quarantined_until", 0.0) or 0.0) > now),
        "masked_url": str(pool_row.get("url") or ""),
        "has_auth": bool(pool_row.get("has_auth")),
        "tags": list(pool_row.get("tags") or []),
    }


def picker_rows(pool: Any, *, country: str | None = None,
                only_healthy: bool = True,
                include_unchecked: bool = False,
                carries_credentials: bool = False) -> list[dict[str, Any]]:
    """Picker rows from the pool as it stands right now.

    Sorted: country match first, then freshest check, then
    highest score. ``only_healthy`` (default) drops unhealthy /
    quarantined rows; ``include_unchecked`` also admits
    never-checked rows (neutral score 50 — useful for a fresh
    pool). ``carries_credentials=True`` drops every ``free``
    proxy — the tier gate, applied here as well as in the pool's
    own select(): scraped proxies never carry a login.
    Passwords are never in a row (the pool masks them already).
    """
    now = time.time()
    wanted = (country or "").strip().upper()
    rows: list[dict[str, Any]] = []
    try:
        views = list(pool.list_proxies() or [])
    except Exception as exc:  # noqa: BLE001 - pool errors are data
        raise PickerError(f"proxy pool list failed: {exc}") from exc
    for view in views:
        if not isinstance(view, dict):
            continue
        row = _row(view, now=now)
        if row["quarantined"]:
            continue
        if carries_credentials and row["tier"] == "free":
            continue
        status = row["status"]
        if only_healthy and status != "healthy":
            if not (include_unchecked and status == "unknown"):
                continue
        if wanted and row["country"] != wanted:
            continue
        rows.append(row)
    rows.sort(key=lambda r: (
        0 if (wanted and r["country"] == wanted) else 1,
        r["stale"],
        -r["score"],
        r["age_s"] if r["age_s"] >= 0 else float("inf"),
    ))
    return rows


def pick_for_launch(pool: Any, *, country: str | None = None,
                    carries_credentials: bool = False,
                    check: bool = True) -> dict[str, Any]:
    """Pick one proxy and prove it right now, for a launch/switch.

    Returns ``{"row": <picker row>, "details": <pool get_proxy
    details>}`` — ``details`` carries ``url_with_auth`` and is
    SECRET (hand it to the launcher, never to chat or logs).
    The pick is check-on-demand: the chosen proxy is re-probed
    immediately; on failure it is demoted via
    ``record_failure`` and the next fresh proxy is tried (same
    country first). Raises :class:`PickerError` naming what was
    tried when nothing works.
    """
    rows = picker_rows(pool, country=country,
                       carries_credentials=carries_credentials)
    if not rows:
        raise PickerError(
            "no healthy proxies in the pool"
            + (f" for country {country}" if country else "")
            + (" (free proxies are refused for credential-carrying "
               "traffic — use a paid/static line)"
               if carries_credentials else "")
            + " — add one or run a health check first")
    tried: list[str] = []
    for row in rows:
        tried.append(row["id"])
        if check:
            checker = getattr(pool, "health_check", None)
            if callable(checker):
                try:
                    checker(row["id"])
                except Exception as exc:  # noqa: BLE001 - dead proxy
                    _log.info("proxy picker: %s failed check (%s)",
                              row["id"], exc)
                    recorder = getattr(pool, "record_failure", None)
                    if callable(recorder):
                        try:
                            recorder(row["id"], str(exc))
                        except Exception:  # noqa: BLE001 - best effort
                            pass
                    continue
        getter = getattr(pool, "get_proxy", None)
        if not callable(getter):
            raise PickerError(
                "proxy pool has no get_proxy() — cannot fetch "
                "connection details")
        try:
            details = getter(row["id"])
        except Exception as exc:  # noqa: BLE001 - pool errors are data
            raise PickerError(
                f"could not fetch proxy {row['id']}: {exc}") from exc
        return {"row": row, "details": details}
    raise PickerError(
        "every healthy-looking proxy failed its check-on-demand: "
        + ", ".join(tried))


def describe_rows(rows: list[dict[str, Any]], *,
                  limit: int = 20) -> str:
    """Chat-friendly picker list: country, freshness, latency,
    score — never a password, never a full credential."""
    if not rows:
        return ("no proxies in the pool right now — add one with "
                "the proxy pool, or browse direct.")
    lines = [f"proxies ({len(rows)} healthy):"]
    for row in rows[:max(1, limit)]:
        age = ("never checked" if row["age_s"] < 0
               else f"checked {int(row['age_s'])}s ago"
               + (" (stale)" if row["stale"] else ""))
        latency = (f"{row['latency_ms']:.0f}ms"
                   if isinstance(row["latency_ms"], (int, float))
                   else "?ms")
        where = row["country"] or "??"
        if row["city"]:
            where += f" / {row['city']}"
        auth = "🔑" if row["has_auth"] else "🔓"
        lines.append(
            f"  {auth} {row['id']} — {where}, {latency}, "
            f"score {row['score']:.0f}, {age}, tier {row['tier']}")
    lines.append("direct (no proxy) is always an option: "
                 "/browser proxy <session> direct")
    return "\n".join(lines)
