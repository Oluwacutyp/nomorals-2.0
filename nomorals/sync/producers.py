"""Producers: real Devon state that replicates, honestly scoped.

Until now nothing wrote the sync store in production — the engine
replicated an empty keyspace. This module is the producer seam:
organs whose state has a simple key/value shape register a
producer (a predefined namespace + publish/apply pair), and the
sync surfaces (chat ``/sync publish|apply``, the brain tool, the
scheduler tick, AutoSync runs via the tick) move that state
through the typed namespace merge.

Honest scope: only state that genuinely fits a namespace is
registered. Today that is the learned preference weights
(:class:`nomorals.preferences.store.PreferenceStore` — a flat
``(domain, axis, value) -> weight`` map, exactly a map namespace).
Organs with richer state (memory, goals, economy) do NOT get a
fake KV projection here; they register a producer when they have
a real merge story, via :func:`register_producer`.

Publish is change-only: a key is re-stamped only when its value
actually changed, so two devices publishing the same weights do
not manufacture conflicts, and a device that learned one new
weight does not overwrite the other's whole map (the namespace
merge composes different keys; same-key forks resolve by
timestamp with the loser kept as a visible conflict).

Apply writes merged weights back through the store's own
``update_weight`` delta API, so descriptor validation (unknown
domain/axis refused) still applies — refused entries are counted
and reported, never forced in.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any, Callable

from ..core.logging_setup import get_logger
from .namespaces import Namespace
from .ns_store import load_set, ns_key, save_namespace

_log = get_logger(__name__)

__all__ = [
    "PREFERENCES_NAMESPACE",
    "Producer",
    "apply_to_context",
    "ensure_predefined_namespaces",
    "predefined_namespaces",
    "publish_from_context",
    "register_producer",
    "registered_producers",
]

#: The predefined namespace learned preference weights replicate in.
PREFERENCES_NAMESPACE = "devon:preferences"

#: Separator inside a preferences map key: domain␟axis␟value.
_SEP = "\x1f"


@dataclass
class Producer:
    """One organ's replication seam.

    ``publish(context, namespace) -> dict`` writes current organ
    state into the namespace (change-only) and reports counts;
    ``apply(context, namespace) -> dict`` writes merged namespace
    state back into the organ. Both report ``{"ok": bool, ...}``
    and must not raise for a missing organ — an absent organ is a
    skip with a reason, not a failed sync.
    """

    name: str
    namespace: str
    kind: str
    publish: Callable[[Any, Namespace], dict[str, Any]]
    apply: Callable[[Any, Namespace], dict[str, Any]]


_REGISTRY: dict[str, Producer] = {}
_LOCK = threading.Lock()


def register_producer(producer: Producer) -> Producer:
    """Register (or replace) a producer. Returns it."""
    with _LOCK:
        _REGISTRY[producer.name] = producer
    return producer


def registered_producers() -> list[Producer]:
    with _LOCK:
        return list(_REGISTRY.values())


def predefined_namespaces() -> list[dict[str, str]]:
    """The namespaces producers own: ``[{name, kind, producer}]``."""
    return [{"name": p.namespace, "kind": p.kind, "producer": p.name}
            for p in registered_producers()]


def ensure_predefined_namespaces(store: Any, device_id: str) -> list[str]:
    """Create any missing predefined namespaces. Returns created."""
    nset = load_set(store, device_id)
    created: dict[str, dict[str, Any]] = {}
    names: list[str] = []
    for spec in predefined_namespaces():
        if nset.get(spec["name"]) is None:
            ns = nset.get_or_create(spec["name"], spec["kind"])
            created[ns_key(ns.name)] = ns.to_dict()
            names.append(ns.name)
    if created:
        store.put_many(created)
    return names


# ── preferences producer ─────────────────────────────────────────────

def _preferences_store(context: Any) -> Any | None:
    """The context's PreferenceStore, or None when unavailable.

    Resolution order: an injected store (``context._preferences_store``
    or ``context.extras["preferences_store"]`` — the test/coordinator
    seam), else the durable home path the runtime itself uses
    (``<home>/data/preferences.sqlite``).
    """
    injected = getattr(context, "_preferences_store", None)
    if injected is not None:
        return injected() if callable(injected) else injected
    extras = getattr(context, "extras", None)
    if isinstance(extras, dict) and extras.get("preferences_store"):
        store = extras["preferences_store"]
        return store() if callable(store) else store
    settings = getattr(context, "settings", None)
    home = getattr(settings, "home_path", None)
    if home is None:
        return None
    try:
        from pathlib import Path

        from ..preferences.store import PreferenceStore

        data = Path(home) / "data"
        data.mkdir(parents=True, exist_ok=True)
        return PreferenceStore(str(data / "preferences.sqlite"))
    except Exception:  # noqa: BLE001 - absent organ is a skip
        _log.debug("sync producers: preferences store unavailable",
                   exc_info=True)
        return None


def _publish_preferences(context: Any, ns: Namespace) -> dict[str, Any]:
    store = _preferences_store(context)
    if store is None:
        return {"ok": False, "skipped": True,
                "reason": "preferences store unavailable on this context"}
    current = ns.value() if ns.kind == "map" else {}
    changed = 0
    total = 0
    for domain in store.domains():
        for axis, values in (store.get_weights(domain) or {}).items():
            for value, weight in (values or {}).items():
                total += 1
                key = _SEP.join((str(domain), str(axis), str(value)))
                if current.get(key) != weight:
                    ns.put(key, weight)
                    changed += 1
    return {"ok": True, "weights": total, "changed": changed}


def _apply_preferences(context: Any, ns: Namespace) -> dict[str, Any]:
    store = _preferences_store(context)
    if store is None:
        return {"ok": False, "skipped": True,
                "reason": "preferences store unavailable on this context"}
    applied = refused = unchanged = 0
    for key, weight in (ns.value() or {}).items():
        parts = str(key).split(_SEP, 2)
        if len(parts) != 3 or not isinstance(weight, (int, float)):
            refused += 1
            continue
        domain, axis, value = parts
        have = store.get_weight(domain, axis, value)
        if have == weight:
            unchanged += 1
            continue
        store.update_weight(domain, axis, value, float(weight) - have)
        if store.get_weight(domain, axis, value) == weight:
            applied += 1
        else:
            refused += 1  # descriptor refused it (unknown domain/axis)
    return {"ok": True, "applied": applied, "unchanged": unchanged,
            "refused": refused}


register_producer(Producer(
    name="preferences",
    namespace=PREFERENCES_NAMESPACE,
    kind="map",
    publish=_publish_preferences,
    apply=_apply_preferences,
))


# ── publish / apply over every producer ──────────────────────────────

def publish_from_context(context: Any, store: Any,
                         device_id: str) -> dict[str, Any]:
    """Run every producer's publish into its namespace and persist.

    Returns ``{"ok", "producers": {name: report}, "changed"}``.
    A producer that skips (organ absent) does not fail the run.
    """
    # NB: predefined namespaces are NOT persisted empty here — an
    # empty devon:preferences record would ride every push. They
    # materialise on first real change (save_namespace below).
    nset = load_set(store, device_id)
    reports: dict[str, Any] = {}
    changed_total = 0
    for producer in registered_producers():
        ns = nset.get_or_create(producer.namespace, producer.kind)
        try:
            report = producer.publish(context, ns)
        except Exception as exc:  # noqa: BLE001 - one organ ≠ the sync
            _log.warning("sync producer %s publish failed: %s",
                         producer.name, exc)
            report = {"ok": False, "reason": str(exc)}
        reports[producer.name] = report
        if report.get("ok") and report.get("changed"):
            save_namespace(store, ns)
            changed_total += int(report["changed"])
    return {"ok": True, "producers": reports, "changed": changed_total}


def apply_to_context(context: Any, store: Any,
                     device_id: str) -> dict[str, Any]:
    """Run every producer's apply from its (merged) namespace."""
    nset = load_set(store, device_id)
    reports: dict[str, Any] = {}
    applied_total = 0
    for producer in registered_producers():
        ns = nset.get(producer.namespace)
        if ns is None:
            reports[producer.name] = {
                "ok": False, "skipped": True,
                "reason": f"namespace {producer.namespace} not present yet"}
            continue
        try:
            report = producer.apply(context, ns)
        except Exception as exc:  # noqa: BLE001 - one organ ≠ the sync
            _log.warning("sync producer %s apply failed: %s",
                         producer.name, exc)
            report = {"ok": False, "reason": str(exc)}
        reports[producer.name] = report
        applied_total += int(report.get("applied", 0) or 0)
    return {"ok": True, "producers": reports, "applied": applied_total}
