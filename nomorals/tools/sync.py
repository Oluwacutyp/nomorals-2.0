"""Sync tool: ``sync`` — the brain's handle on multi-device
replication, plus the ``__sync_tick__`` scheduler tick.

One tool, action-dispatched, over :mod:`nomorals.sync.surface`;
the organ owns the store/engine/namespaces — this module is only
the surface. Actions: ``status``, ``keys``, ``get``, ``put``,
``delete``, ``push``, ``pull``, ``both``, ``preview``, ``history``,
``gc``, ``digest``, ``peer``, ``publish``, ``apply``, ``ns``
(``sub=`` list|create|get|put|append|incr|merge|conflicts|resolve|
delete), ``auto`` (``sub=`` status|on|off). Push only pushes and
pull only pulls. Without a configured peer (``NM_HUB_URL`` or
``peer_db=``/``hub_url=``) replication actions answer honestly —
never a fabricated sync.
"""
from __future__ import annotations

import json
from typing import Any

from ..core.policy import Capability
from ..sync import jobs as _jobs
from ..sync import producers as _producers
from ..sync import surface as _surface
from ..sync.jobs import SYNC_TOOL

__all__ = ["register"]


def _value(raw: Any) -> Any:
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except ValueError:
            return raw
    return raw


def register(registry: Any) -> None:
    """Attach the ``sync`` tool and the scheduler tick tool.

    Coordinator: add ``"sync"`` to the tool-module list in
    tools/registry.py.
    """
    context = registry.context

    @registry.register(
        "sync",
        description=(
            "Multi-device state replication (HLC last-write-wins "
            "records + typed namespaces) with the device hub. "
            "action=status|keys|get(key=)|put(key=,value= object)|"
            "delete(key=)|push|pull|both|preview|history|gc|digest|"
            "peer|publish|apply|ns(sub=list|create|get|put|append|"
            "incr|merge|conflicts|resolve|delete, name=, key=, "
            "value=, kind=map|list|counter, amount=)|"
            "auto(sub=status|on|off). status reports open conflicts "
            "per namespace (open_conflicts) and push/pull/both report "
            "them after the run — see ns conflicts for the detail. "
            "Push only pushes, pull only pulls. publish/apply move "
            "organ state (preference weights) into/out of namespaces. "
            "Peer: NM_HUB_URL setting, or peer_db=/hub_url= per call; "
            "unconfigured answers honestly."
        ),
        capability=Capability.DB_WRITE,
        result_protocol="dict_ok",
    )
    def sync_tool(
        action: str = "status",
        sub: str = "",
        key: str = "",
        value: Any = None,
        name: str = "",
        kind: str = "map",
        amount: int = 1,
        item_id: str = "",
        peer_db: str = "",
        hub_url: str = "",
        direction: str = "both",
        limit: int | None = None,
        apply: bool = False,
    ) -> dict[str, Any]:
        try:
            session = _surface.build_session(context)
            action = (action or "status").strip().lower()
            peer_opts = {"peer_db": peer_db, "hub_url": hub_url}
            if action == "status":
                return _surface.status_op(session)
            if action == "keys":
                keys = session.store.keys()
                return {"ok": True, "keys": keys, "count": len(keys)}
            if action == "get":
                rec = session.store.get(key)
                if rec is None:
                    return {"ok": False, "error": f"no such key: {key}"}
                return {"ok": True, "key": rec.key, "value": rec.value,
                        "device_id": rec.device_id, "seq": rec.seq}
            if action == "put":
                parsed = _value(value)
                if not isinstance(parsed, dict):
                    parsed = {"value": parsed}
                rec = session.store.put(key, parsed)
                return {"ok": True, "key": rec.key, "seq": rec.seq}
            if action == "delete":
                rec = session.store.delete(key)
                return {"ok": True, "key": key, "seq": rec.seq,
                        "tombstone": True}
            if action in ("push", "pull", "both"):
                return _surface.run_sync(session, action, **peer_opts)
            if action == "preview":
                return _surface.preview_op(session, direction, **peer_opts)
            if action == "history":
                return _surface.history_op(session, limit=limit)
            if action == "gc":
                return _surface.gc_op(session, apply=bool(apply))
            if action == "digest":
                return _surface.digest_op(session, **peer_opts)
            if action == "peer":
                return _surface.peer_info_op(session, **peer_opts)
            if action == "publish":
                return _producers.publish_from_context(
                    context, session.store, session.device_id)
            if action == "apply":
                return _producers.apply_to_context(
                    context, session.store, session.device_id)
            if action == "ns":
                return _surface.ns_op(
                    session, sub or "list", name=name, key=key,
                    value=_value(value), kind=kind, amount=amount,
                    item_id=item_id, **peer_opts)
            if action == "auto":
                sub = (sub or "status").strip().lower()
                if sub == "on":
                    return _jobs.start_autosync(context, session.cfg)
                if sub == "off":
                    return _jobs.stop_autosync(context)
                return _jobs.autosync_stats(context)
            return {"ok": False,
                    "error": f"unknown sync action {action!r}"}
        except Exception as exc:  # noqa: BLE001 - dict_ok, never raise
            return {"ok": False, "error": str(exc)}

    @registry.register(
        SYNC_TOOL,
        description="Run one device-sync tick: publish organ state "
                    "into namespaces, two-way sync with the hub/peer, "
                    "apply merged state back. Scheduler-internal "
                    "(job 'device sync', NM_SYNC_MODE/JOB_SPEC). "
                    "Never raises — an unconfigured peer is a "
                    "labelled not_configured skip (set NM_HUB_URL "
                    "to enable; NM_SYNC_MODE=off disables), never "
                    "a job failure.",
        capability=Capability.NET_OUT,
        result_protocol="dict_ok",
    )
    def _sync_tick_tool() -> dict[str, Any]:
        return _surface.run_sync_tick(context)
