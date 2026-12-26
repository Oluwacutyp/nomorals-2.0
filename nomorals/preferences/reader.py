"""Preference reader — learned taste, read back by real consumers.

This is the missing downstream half of the preferences organ: until
now weights were learned (chat ``/prefs``) but no subsystem ever read
them, so taste changed nothing.  A consumer ranking candidates calls
one of:

* :func:`rank_candidates` — reorder ``candidates`` by
  ``base_score + reader_weight * learned_score`` (stable for ties, so
  a fresh store preserves the consumer's own order exactly);
* :func:`score_adjustment` — the adjustment for one item, for
  consumers that sort with their own key;
* :func:`preference_score` — the raw learned score (sum of weights).

Contract with consumers (the hook must never hurt the host):

* **Failure-isolated.** Any error — missing store, corrupt file,
  unknown domain, a ``key_fn`` that raises — returns the candidates
  in their original order / a ``0.0`` adjustment.  Taste is a nudge,
  never a new failure mode for music or search.
* **No side effects on read.** If the store file does not exist yet
  (nobody has taught Devon anything), the reader is a no-op and does
  not create files or directories.
* **Mode is the owner's.** ``NM_PREFS_READER_MODE`` = ``boost``
  (default) | ``filter`` | ``off``; ``filter`` additionally drops
  candidates at/below ``NM_PREFS_FILTER_THRESHOLD`` but never empties
  a non-empty list.  Weight/clamp/threshold are ``NM_PREFS_*`` env
  (see :mod:`nomorals.preferences.config`); no caps by default.
* **Fresh learning is picked up.** The default store is cached by
  path + mtime, so a ``/prefs like`` in chat moves the next ranking
  without a restart.

Wired consumers: music title-only version choice
(``nomorals/music/ambiguous.py``) and federated search ranking
(``nomorals/search/federated.py``).  Any other ranking surface can
adopt the same one-call hook.
"""

from __future__ import annotations

import logging
import math
import os
import threading
from typing import Any, Callable

from . import config
from .domain_adapters import ensure_domain_adapters
from .feedback import score_item
from .store import DEFAULT_PERSON_ID, DOMAIN_DESCRIPTORS, PreferenceStore

_log = logging.getLogger(__name__)

__all__ = [
    "rank_candidates", "score_adjustment", "preference_score",
    "default_store", "reset_reader_cache",
]

_cache_lock = threading.Lock()
_cache: dict[str, Any] = {"path": None, "mtime": None, "store": None}


def reset_reader_cache() -> None:
    """Drop the cached default store (tests / store moved)."""
    with _cache_lock:
        store = _cache.get("store")
        _cache.update(path=None, mtime=None, store=None)
    if store is not None:
        try:
            store.close()
        except Exception:  # noqa: BLE001
            pass


def default_store() -> PreferenceStore | None:
    """The shared durable store, or ``None`` when nothing learned yet.

    Never creates the file: no store on disk means no signals were
    ever recorded, so every adjustment would be 0 anyway.
    """
    path = config.store_path()
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return None
    with _cache_lock:
        if _cache["path"] == str(path) and _cache["mtime"] == mtime \
                and _cache["store"] is not None:
            return _cache["store"]
        store = PreferenceStore(str(path))
        old = _cache.get("store")
        _cache.update(path=str(path), mtime=mtime, store=store)
    if old is not None and old is not store:
        try:
            old.close()
        except Exception:  # noqa: BLE001
            pass
    return store


def _resolve_store(store: PreferenceStore | None) -> PreferenceStore | None:
    if store is not None:
        return store
    return default_store()


def preference_score(domain: str, item: Any, *,
                     store: PreferenceStore | None = None,
                     person_id: str = DEFAULT_PERSON_ID) -> float:
    """Raw learned score for one item.  0.0 when unknown/unlearned."""
    try:
        if domain not in DOMAIN_DESCRIPTORS:
            return 0.0
        resolved = _resolve_store(store)
        if resolved is None:
            return 0.0
        ensure_domain_adapters()
        return float(score_item(resolved, domain, item, person_id))
    except Exception:  # noqa: BLE001 - taste never breaks a consumer
        _log.debug("preferences reader score failed", exc_info=True)
        return 0.0


def score_adjustment(domain: str, item: Any, *,
                     store: PreferenceStore | None = None,
                     weight: float | None = None,
                     mode: str | None = None,
                     person_id: str = DEFAULT_PERSON_ID) -> float | None:
    """Consumer-score adjustment for one item.

    Returns ``reader_weight * learned_score`` (optionally clamped by
    ``NM_PREFS_READER_MAX_ADJ``; unlimited by default), ``0.0`` in
    ``off`` mode / when nothing is learned, or ``None`` in ``filter``
    mode when the item's learned score is at/below the filter
    threshold — the consumer should drop it (unless that would empty
    its list; :func:`rank_candidates` handles that guard).
    """
    try:
        effective_mode = (mode or config.reader_mode()).strip().lower() \
            if isinstance(mode, str) or mode is None else ""
        if effective_mode not in ("boost", "filter", "off"):
            return 0.0  # garbage mode is no nudge, never boost
        if effective_mode == "off":
            return 0.0
        learned = preference_score(domain, item, store=store,
                                   person_id=person_id)
        if learned == 0.0:
            return 0.0
        if effective_mode == "filter" \
                and learned <= config.filter_threshold():
            return None
        if weight is not None and (isinstance(weight, bool)
                                   or not isinstance(
                                       weight, (int, float))
                                   or not math.isfinite(
                                       float(weight))):
            return 0.0
        scale = config.reader_weight() if weight is None else float(weight)
        adjustment = scale * learned
        clamp = config.reader_max_adj()
        if clamp > 0:
            adjustment = max(-clamp, min(clamp, adjustment))
        return adjustment
    except Exception:  # noqa: BLE001
        _log.debug("preferences reader adjustment failed", exc_info=True)
        return 0.0


def rank_candidates(domain: str, candidates: list[Any], *,
                    key_fn: Callable[[Any], Any] | None = None,
                    base_score_fn: Callable[[Any], float] | None = None,
                    store: PreferenceStore | None = None,
                    weight: float | None = None,
                    mode: str | None = None,
                    person_id: str = DEFAULT_PERSON_ID) -> list[Any]:
    """Reorder ``candidates`` by base score + learned-taste adjustment.

    ``key_fn`` maps a candidate to the item the adapter reads (default:
    the candidate itself — dicts, Tracks and SearchResults are read
    duck-typed by the domain adapters).  ``base_score_fn`` is the
    consumer's own score (default ``0.0``: pure taste order, stable
    for ties).  Filter mode drops strongly-disliked candidates but
    never returns an empty list for non-empty input.  Any failure
    returns the input order unchanged.
    """
    if isinstance(candidates, str) or not isinstance(
            candidates, (list, tuple)):
        return []  # bare string would char-split; garbage is empty
    items = list(candidates)
    if len(items) < 2:
        return items
    try:
        effective_mode = (mode or config.reader_mode()).strip().lower() \
            if isinstance(mode, str) or mode is None else ""
        if effective_mode not in ("boost", "filter", "off") \
                or effective_mode == "off" \
                or domain not in DOMAIN_DESCRIPTORS:
            return items
        resolved = _resolve_store(store)
        if resolved is None:
            return items
        ensure_domain_adapters()
        if not resolved.get_weights(domain, person_id):
            return items  # nothing learned in this domain yet
        # score_item per candidate is now a cache hit in the store
        # (weights fetched from DB once, invalidated on mutation) —
        # the old serial DB-read-per-candidate queue is gone while
        # the scorer seam stays the failure-isolation boundary.
        scored: list[tuple[float, int, Any]] = []
        kept: list[tuple[float, int, Any]] = []
        for index, candidate in enumerate(items):
            item = key_fn(candidate) if key_fn is not None else candidate
            adjustment = score_adjustment(
                domain, item, store=resolved, weight=weight,
                mode=effective_mode, person_id=person_id)
            base = float(base_score_fn(candidate)) \
                if base_score_fn is not None else 0.0
            row = (base + (adjustment or 0.0), index, candidate)
            scored.append(row)
            if adjustment is not None:
                kept.append(row)
        rows = kept if kept else scored
        # Stable: equal totals keep the consumer's original order.
        rows.sort(key=lambda row: (-row[0], row[1]))
        try:
            from .department import record_preferences_outcome

            record_preferences_outcome(
                "rank_candidates", True,
                detail=f"{domain} ranked {len(rows)}/{len(items)}")
        except Exception:  # noqa: BLE001 - learning fail-open
            pass
        return [row[2] for row in rows]
    except Exception as exc:  # noqa: BLE001 - taste never breaks a consumer
        _log.debug("preferences reader rank failed", exc_info=True)
        try:
            from .department import record_preferences_outcome

            record_preferences_outcome(
                "rank_candidates", False,
                detail=f"{type(exc).__name__}: {exc}", status="errored")
        except Exception:  # noqa: BLE001 - learning fail-open
            pass
        return items
