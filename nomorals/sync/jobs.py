"""Sync scheduling: the interval job and the live AutoSync loop.

Two cadence modes, chosen by ``NM_SYNC_MODE`` (see sync.config):

* ``interval`` (default) — a durable scheduler job named
  ``device sync`` runs the ``__sync_tick__`` tool every
  ``NM_SYNC_JOB_SPEC`` (default ``every 15m``). Distinct from the
  offline-queue tick (``__offline_sync_tick__`` in tools.autonomy),
  which drains queued offline actions — this job replicates state
  with the hub/peer.
* ``live`` — :class:`~nomorals.sync.engine.AutoSync` keeps the
  peer continuously synced (debounced on local writes + interval
  polling + backoff). No scheduler job; the coordinator boot-wires
  :func:`start_autosync` when a hub is configured.
* ``off`` — neither; sync only when asked (chat/tool/CLI).

``ensure_sync_job`` mirrors the relay job's ensure shape:
idempotent by name, a stale cadence is replaced, overlap policy
forced to ``skip``, best-effort (never raises). In ``off``/``live``
mode it removes any stale interval job so the mode switch is real.
"""
from __future__ import annotations

import contextlib
from typing import Any

from ..core.logging_setup import get_logger
from .config import SyncConfig

_log = get_logger(__name__)

__all__ = [
    "SYNC_JOB",
    "SYNC_TOOL",
    "autosync_stats",
    "ensure_sync_job",
    "start_autosync",
    "stop_autosync",
]

SYNC_JOB = "device sync"
SYNC_TOOL = "__sync_tick__"

_AUTOSYNC_ATTR = "_sync_autosync"


def _job_field(job: Any, name: str) -> Any:
    return job.get(name) if isinstance(job, dict) else getattr(job, name, None)


def _remove_existing(scheduler: Any) -> None:
    for job in (scheduler.list_jobs() or []):
        if _job_field(job, "name") == SYNC_JOB:
            with contextlib.suppress(Exception):
                scheduler.remove(_job_field(job, "id"))


def ensure_sync_job(scheduler: Any, spec: str | None = None, *,
                    cfg: SyncConfig | None = None) -> Any:
    """Register the durable device-sync tick job (interval mode).

    ``spec`` overrides the configured cadence. Returns the job, or
    None when scheduling is off/live/unavailable. Never raises.
    """
    if scheduler is None:
        return None
    cfg = cfg or SyncConfig.from_env()
    if cfg.mode != "interval":
        try:
            _remove_existing(scheduler)
        except Exception:  # noqa: BLE001 - best-effort
            pass
        return None
    spec = spec or cfg.job_spec
    try:
        for job in (scheduler.list_jobs() or []):
            if _job_field(job, "name") == SYNC_JOB:
                if _job_field(job, "spec") == spec:
                    _reconcile_overlap_skip(scheduler, job)
                    return job
                with contextlib.suppress(Exception):
                    scheduler.remove(_job_field(job, "id"))
                break
        job = scheduler.add(SYNC_JOB, spec, "tool",
                            {"tool": SYNC_TOOL, "args": {}},
                            overlap_policy="skip")
        _reconcile_overlap_skip(scheduler, job)
        return job
    except Exception:  # noqa: BLE001 - scheduling is best-effort
        _log.debug("ensure_sync_job failed", exc_info=True)
        return None


def _reconcile_overlap_skip(scheduler: Any, job: Any) -> None:
    """Force a persisted job row onto ``overlap_policy=skip`` — a
    sync that wedges past its wall must not stack a second worker."""
    try:
        if not isinstance(job, dict):
            return
        if (job.get("overlap_policy") or "concurrent") != "skip":
            scheduler.set_overlap_policy(job["id"], "skip")
    except Exception:  # noqa: BLE001 - best-effort
        pass


# ── live mode: AutoSync lifecycle ────────────────────────────────────

def _autosync_of(context: Any) -> Any:
    auto = getattr(context, _AUTOSYNC_ATTR, None)
    if auto is None:
        extras = getattr(context, "extras", None)
        if isinstance(extras, dict):
            auto = extras.get("sync_autosync")
    return auto


def _set_autosync(context: Any, auto: Any) -> None:
    try:
        setattr(context, _AUTOSYNC_ATTR, auto)
    except Exception:  # noqa: BLE001 - frozen context: extras fallback
        extras = getattr(context, "extras", None)
        if isinstance(extras, dict):
            extras["sync_autosync"] = auto


def start_autosync(context: Any,
                   cfg: SyncConfig | None = None) -> dict[str, Any]:
    """Start (or report) the live AutoSync loop for this context.

    Idempotent: a running loop is returned as-is. No peer
    configured is an honest ``ok: False`` — live sync with nowhere
    to sync to would be a lie. Each run publishes producers first
    and applies after, via the engine's result callback seam:
    publish happens on the store-change trigger path (the loop
    syncs on namespace writes), apply on every completed run.
    """
    from . import producers
    from .engine import AutoSync
    from .surface import build_session, resolve_peer

    existing = _autosync_of(context)
    if existing is not None and existing.running:
        return {"ok": True, "already": True, "stats": existing.stats()}
    cfg = cfg or SyncConfig.from_env()
    session = build_session(context, cfg)
    peer, peer_id, error = resolve_peer(session)
    if peer is None:
        # Explicit owner request: honest failure, exact remedy —
        # a known configuration state, never an unknown error.
        from .surface import NOT_CONFIGURED_REMEDY

        return {"ok": False, "error": error,
                "status": "not_configured", "config_missing": True,
                "remedy_env_var": "NM_HUB_URL",
                "remedy": NOT_CONFIGURED_REMEDY}

    def _on_result(_result: Any) -> None:
        producers.apply_to_context(context, session.store,
                                   session.device_id)

    auto = AutoSync(
        session.engine, peer, peer_id=peer_id,
        interval_s=cfg.autosync_interval_s,
        debounce_s=cfg.autosync_debounce_s,
        backoff_base_s=max(0.5, cfg.autosync_backoff_base_s),
        backoff_max_s=max(cfg.autosync_backoff_base_s,
                          cfg.autosync_backoff_max_s),
        direction="both",
        chunk_size=cfg.chunk_size,
        on_result=_on_result,
    )
    # Publish once up front so the first live run carries organ state.
    producers.publish_from_context(context, session.store,
                                   session.device_id)
    auto.start()
    _set_autosync(context, auto)
    return {"ok": True, "stats": auto.stats()}


def stop_autosync(context: Any) -> dict[str, Any]:
    """Stop the live loop if one is running. Idempotent."""
    auto = _autosync_of(context)
    if auto is None:
        return {"ok": True, "running": False, "already": True,
                "stats": {"running": False}}
    stats = auto.stats()
    auto.stop()
    _set_autosync(context, None)
    return {"ok": True, "running": False, "stats": {**stats,
                                                    "running": False}}


def autosync_stats(context: Any) -> dict[str, Any]:
    auto = _autosync_of(context)
    if auto is None:
        return {"ok": True, "running": False,
                "stats": {"running": False, "runs": 0,
                          "consecutive_failures": 0,
                          "last_run_ago": "never", "last_error": ""}}
    return {"ok": True, "running": auto.running, "stats": auto.stats()}
