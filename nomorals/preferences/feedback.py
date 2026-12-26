"""Preference feedback — signals in, ranking out.

Weighting mirrors :mod:`nomorals.cognition.representation`: owner
approval is ``+1``, owner disapproval is ``-1`` weighted harder
(``DISAPPROVE_WEIGHT = 1.5``) — disapproval hits harder than approval
helps.

* :func:`record_signal` — one approve / disapprove on one item.
* :func:`suggest` — rank *supplied* candidates by learned weights.
  Never invents candidates: the output is a re-ordering (with scores)
  of exactly the input list.  Unknown domain → ``[]`` (honest empty,
  not a guessed ranking).
* :func:`learn_from_representation` — consume RepresentationLedger-
  style entries (dicts / objects with ``action`` / ``domain`` /
  ``owner_feedback``) and record them as signals.  Duck-typed: this
  module never imports the representation ledger.

Standard library only at import time; department learning is a
lazy, fail-open call into ``core.department_learning`` (L1) so every
real signal/ranking outcome — success and failure, true label —
teaches the one system without coupling this organ's import graph.
"""

from __future__ import annotations

from typing import Any

from . import config as _config
from .adapters import get_adapter
from .store import (DEFAULT_PERSON_ID, DOMAIN_DESCRIPTORS,
                    PreferenceStore, extract_axis_values)

__all__ = [
    "APPROVE_WEIGHT",
    "DISAPPROVE_WEIGHT",
    "record_signal",
    "suggest",
    "suggest_ranked",
    "learn_from_representation",
    "score_item",
    "score_with_weights",
    "extract_values",
]

#: Approve moves a weight by +1; disapprove by -1.5 (harder).
APPROVE_WEIGHT = 1.0
DISAPPROVE_WEIGHT = 1.5


def _feedback_to_bool(value: Any) -> bool | None:
    """owner_feedback (+1 / -1 / 'up' / 'down' / True / False) → bool / None.

    0 / 0.0 / "0" mean *no* feedback, never disapproval — the old
    ``value in (..., False)`` test matched 0 == False and taught the
    store a disapproval the owner never gave.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        if value > 0:
            return True
        if value < 0:
            return False
        return None
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("1", "+1", "up", "approve", "approved", "true"):
            return True
        if text in ("-1", "down", "disapprove", "disapproved", "false"):
            return False
    return None


def _record_learning(action: str, success: bool, detail: str = "",
                     status: str | None = None) -> None:
    """Fail-open department-learning record for a real operation."""
    try:
        from .department import record_preferences_outcome

        record_preferences_outcome(action, success, detail=detail,
                                   status=status)
    except Exception:  # noqa: BLE001 - learning never breaks taste
        pass


def _item_of(entry: Any) -> Any:
    """Best item dict for a representation-style entry, or {}."""
    if isinstance(entry, dict):
        for key in ("item", "metadata", "attributes"):
            value = entry.get(key)
            if isinstance(value, dict) and value:
                return value
        # A flat dict carrying axis keys itself (e.g. {"energy": "high"}).
        return entry
    for attr in ("item", "metadata"):
        value = getattr(entry, attr, None)
        if isinstance(value, dict) and value:
            return value
    return {}


def _domain_of(entry: Any) -> str | None:
    if isinstance(entry, dict):
        for key in ("domain", "action_type", "action"):
            value = entry.get(key)
            if isinstance(value, str) and value:
                return value
        metadata = entry.get("metadata")
        if isinstance(metadata, dict):
            value = metadata.get("domain")
            if isinstance(value, str) and value:
                return value
        return None
    for attr in ("domain", "action_type", "action"):
        value = getattr(entry, attr, None)
        if isinstance(value, str) and value:
            return value
    metadata = getattr(entry, "metadata", None)
    if isinstance(metadata, dict):
        value = metadata.get("domain")
        if isinstance(value, str) and value:
            return value
    return None


def _feedback_of(entry: Any) -> Any:
    if isinstance(entry, dict):
        for key in ("owner_feedback", "feedback", "approve", "approved"):
            if key in entry:
                return entry[key]
        return None
    for attr in ("owner_feedback", "feedback", "approve"):
        if hasattr(entry, attr):
            return getattr(entry, attr)
    return None


def record_signal(store: PreferenceStore, domain: str, item: Any,
                  approve: bool, source: str = "representation",
                  person_id: str = DEFAULT_PERSON_ID) -> dict[str, Any]:
    """Record one approve (``True``) / disapprove (``False``) signal.

    Updates the learned weight of every (axis, value) the item carries
    on the domain's descriptor: approve ``+1.0``, disapprove ``-1.5``.
    Unknown domain → no weights touched, ``{"recorded": False}``.
    Items carrying no descriptor axes → logged, no weights touched.
    Returns ``{"recorded", "domain", "approve", "delta", "updates"}``.
    """
    if not isinstance(approve, bool):
        # "false" is truthy — a string verdict must never teach
        # the store the opposite of what was said.
        raise ValueError("approve must be a boolean")
    if not isinstance(item, dict):
        return {"recorded": False, "domain": domain,
                "approve": approve, "delta": 0.0, "updates": {},
                "reason": "item must be a dict"}
    if domain not in DOMAIN_DESCRIPTORS:
        _record_learning("record_signal", False,
                         "unknown domain", status="errored")
        return {"recorded": False, "domain": domain, "approve": bool(approve),
                "delta": 0.0, "updates": {}, "reason": "unknown domain"}
    adapter = get_adapter(domain)
    values = (adapter.extract(item) if adapter is not None
              else extract_axis_values(item, domain))
    # Live-configurable (NM_PREFS_APPROVE_WEIGHT /
    # NM_PREFS_DISAPPROVE_WEIGHT); constants above are the defaults.
    delta = (_config.approve_weight() if approve
             else -_config.disapprove_weight())
    # One transaction / one atomic save for weights + log row, not a
    # serial commit per axis value.
    apply_signal = getattr(store, "apply_signal", None)
    if callable(apply_signal):
        updates = apply_signal(domain, values, delta, item,
                               bool(approve), source, person_id)
    else:  # duck-typed store without the batch seam
        updates = {}
        for axis, axis_values in values.items():
            for value in axis_values:
                new = store.update_weight(domain, axis, value, delta,
                                          person_id)
                updates.setdefault(axis, {})[value] = new
        store.log_signal(domain, item, bool(approve), delta, source,
                         person_id)
    _record_learning(
        "record_signal", bool(updates),
        f"{domain} {'approve' if approve else 'disapprove'} "
        f"axes={sorted(updates)}"
        + ("" if updates else " (no descriptor axes — nothing learned)"),
        status=None if updates else "errored")
    return {"recorded": True, "domain": domain, "approve": bool(approve),
            "delta": delta, "updates": updates}


def score_with_weights(weights: dict[str, dict[str, float]],
                       values: dict[str, list[str]]) -> float:
    """Score extracted axis values against pre-fetched weights."""
    total = 0.0
    for axis, axis_values in values.items():
        bucket = weights.get(axis, {})
        for value in axis_values:
            total += float(bucket.get(value, 0.0))
    return total


def extract_values(domain: str, item: Any) -> dict[str, list[str]]:
    """Adapter-aware axis extraction (the one extraction path)."""
    adapter = get_adapter(domain)
    return (adapter.extract(item) if adapter is not None
            else extract_axis_values(item, domain))


def score_item(store: PreferenceStore, domain: str, item: Any,
               person_id: str = DEFAULT_PERSON_ID) -> float:
    """Score one item by summing learned weights of its axis values.

    Unknown domain → 0.0.  Unseen values contribute 0.0 — a fresh
    store scores everything 0 and preserves the caller's order.
    """
    if domain not in DOMAIN_DESCRIPTORS:
        return 0.0
    return score_with_weights(store.get_weights(domain, person_id),
                              extract_values(domain, item))


def suggest(store: PreferenceStore, domain: str,
            candidates: list[Any] | None,
            person_id: str = DEFAULT_PERSON_ID) -> list[dict[str, Any]]:
    """Rank supplied candidates by learned weights.

    Returns ``[{"item": candidate, "candidate": candidate, "score": float}]``
    in ranked order (highest score first, stable for ties so a fresh
    store preserves input order).  Never invents candidates: the
    output contains exactly the input items, re-ordered.  Unknown
    domain or no candidates → ``[]``.
    """
    if isinstance(candidates, str) or (
            candidates is not None and not isinstance(
                candidates, (list, tuple))):
        # A bare string would char-split into fake candidates.
        raise ValueError(
            "candidates must be a list, not a bare string")
    if not candidates or domain not in DOMAIN_DESCRIPTORS:
        if candidates:
            _record_learning("suggest", False,
                             "unknown domain",
                             status="errored")
        return []
    # Weights fetched ONCE for the named person. The old code called
    # score_item per candidate (one DB read each) and dropped
    # person_id, ranking a member by the owner's taste.
    weights = store.get_weights(domain, person_id)
    scored = [
        {"item": candidate, "candidate": candidate,
         "score": score_with_weights(
             weights, extract_values(domain, candidate))}
        for candidate in candidates
    ]
    _record_learning("suggest", True,
                     f"{domain} ranked {len(scored)} candidates")
    # Stable sort: ties keep the caller's order.
    scored.sort(key=lambda row: row["score"], reverse=True)
    return scored


# Alias with a more explicit name.
suggest_ranked = suggest


def learn_from_representation(store: PreferenceStore,
                              ledger_entries: list[Any] | Any | None,
                              person_id: str = DEFAULT_PERSON_ID
                              ) -> dict[str, Any]:
    """Consume RepresentationLedger-style entries as preference signals.

    Each entry needs a domain (``domain`` / ``action_type`` / ``action``,
    or ``metadata.domain``) and an ``owner_feedback`` of +1 (approve)
    or -1 (disapprove).  The item is taken from ``item`` / ``metadata``
    / the entry itself when it carries descriptor axes.  Entries with
    no feedback, an unknown domain, or no usable item are skipped and
    counted — never guessed.

    Accepts a list of dicts / objects, a single entry, or a ledger-like
    object exposing ``recent()`` / ``entries`` / ``actions``.  Returns
    ``{"recorded", "skipped", "details"}``.
    """
    if ledger_entries is None:
        return {"recorded": 0, "skipped": 0, "details": []}
    if isinstance(ledger_entries, (str, bytes)):
        raise ValueError(
            "ledger entries must be a list, not a bare string")
    entries: list[Any] = []
    if isinstance(ledger_entries, list):
        entries = ledger_entries
    elif isinstance(ledger_entries, dict):
        entries = [ledger_entries]
    elif hasattr(ledger_entries, "recent") and callable(ledger_entries.recent):
        try:
            entries = list(ledger_entries.recent(limit=1000))
        except TypeError:
            entries = list(ledger_entries.recent())
    elif hasattr(ledger_entries, "entries"):
        entries = list(getattr(ledger_entries, "entries") or [])
    elif hasattr(ledger_entries, "actions"):
        entries = list(getattr(ledger_entries, "actions") or [])
    else:
        entries = [ledger_entries]

    recorded = 0
    skipped = 0
    details: list[dict[str, Any]] = []
    for entry in entries:
        domain = _domain_of(entry)
        approve = _feedback_to_bool(_feedback_of(entry))
        item = _item_of(entry)
        if domain is None or domain not in DOMAIN_DESCRIPTORS or approve is None:
            skipped += 1
            details.append({"recorded": False, "domain": domain,
                            "reason": "missing domain / feedback / unknown domain"})
            continue
        result = record_signal(store, domain, item, approve,
                               person_id=person_id,
                               source="representation")
        if result.get("recorded") and result.get("updates"):
            recorded += 1
        else:
            # Logged but carried no descriptor axes — counted as
            # skipped for learning (nothing was learned from it).
            skipped += 1
        details.append({"recorded": bool(result.get("recorded") and result.get("updates")),
                        "domain": domain, "approve": approve,
                        "updates": result.get("updates", {})})
    return {"recorded": recorded, "skipped": skipped, "details": details}
