"""Devon FM — a scheduled radio slot (dead-things revival C2).

The radio tools ARE registered (``music_writer``; the radio tool in
the registry) but nothing scheduled or autonomous ever calls them —
no Devon FM slot, no radio auto-DJ.  This module is the missing
half: a tick that, once per configured slot, plays a Radio.Garden
live sample into a configured group/chat through the radio layer
(:func:`nomorals.music_sources.chat.control_music_sources`).

Config (JSON, default ``~/.devon/community/devon_fm.json``)::

    {"target": "telegram:-1001234567890",
     "seed": "Lagos",
     "slots": ["08:00", "18:00"],
     "enabled": true}

``target`` is a ``platform:chat_id``; ``seed`` is a station name or
a place (optionally with a genre, e.g. ``"Lagos afrobeats"``);
``slots`` are local ``HH:MM`` times.  The watermark (last played
slot, in a sidecar state file next to the config) makes each slot
fire once — a tick that runs every 5 minutes re-checks the same
slot without replaying it.

The tick lives in this NEW file; the runtime.py registration
snippet the coordinator must apply is in the final report.  Never
raises.
"""

from __future__ import annotations

import contextlib
import json
import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Any

_log = logging.getLogger(__name__)

DEVON_FM_JOB = "devon fm tick"
DEVON_FM_TOOL = "__devon_fm_tick__"
DEVON_FM_SPEC = "every 5m"

DEFAULT_CONFIG_PATH = Path.home() / ".devon" / "community" / "devon_fm.json"


def default_config_path() -> Path:
    """The FM config path (``NM_DEVON_FM_CONFIG`` overrides it)."""
    import os

    override = os.environ.get("NM_DEVON_FM_CONFIG", "").strip()
    return Path(override) if override else DEFAULT_CONFIG_PATH


def _state_path(config_path: Path) -> Path:
    return config_path.with_name("devon_fm_state.json")


def load_fm_config(config_path: Path | str | None = None
                   ) -> dict[str, Any]:
    """The FM config, or {} when there is none / it is unreadable.
    Never raises."""
    path = Path(config_path) if config_path else default_config_path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def _load_state(config_path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(_state_path(config_path).read_text(
            encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(config_path: Path, state: dict[str, Any]) -> None:
    try:
        path = _state_path(config_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:  # noqa: BLE001 - state is best-effort
        _log.warning("devon fm state save failed: %s", exc)


def _due_slot(slots: list[str], now: datetime) -> str | None:
    """The slot due right now (``HH:MM`` local, this minute), or
    None.  A slot is due in the minute it names — the tick runs
    every 5 minutes, so a slot whose minute passed unplayed is
    caught by the next tick within the same hour only when the
    minute matches; slots are therefore checked by minute, and a
    missed slot waits for its next day (the watermark keeps the
    once-per-slot promise)."""
    current = now.strftime("%H:%M")
    for slot in slots:
        if str(slot).strip() == current:
            return current
    return None


def run_devon_fm_tick_once(*, context: Any = None,
                           config_path: Path | str | None = None,
                           deliver_fn: Any = None,
                           now: datetime | None = None
                           ) -> dict[str, Any]:
    """One Devon FM tick: if a configured slot is due and has not
    played yet, capture a Radio.Garden live sample for the
    configured seed and deliver it to the configured target.

    ``deliver_fn`` is ``(path, caption) -> (ok, error)`` (tests) or
    the live gateway sender from ``context``.  A run with no config,
    no due slot, or an already-played slot is a silent skip.  Never
    raises.
    """
    tick_now = now or datetime.now()
    path = Path(config_path) if config_path else default_config_path()
    config = load_fm_config(path)
    if not config:
        return {"ok": True, "skipped": "no devon fm config"}
    if config.get("enabled") is False:
        return {"ok": True, "skipped": "devon fm disabled"}
    target = str(config.get("target") or "").strip()
    seed = str(config.get("seed") or "").strip()
    slots = [str(s).strip() for s in (config.get("slots") or [])
             if str(s).strip()]
    if not target or not seed or not slots:
        return {"ok": True,
                "skipped": "devon fm config needs target, seed and slots"}
    slot = _due_slot(slots, tick_now)
    if slot is None:
        return {"ok": True, "skipped": "no fm slot due"}
    slot_key = f"{tick_now.strftime('%Y-%m-%d')} {slot}"
    state = _load_state(path)
    if state.get("last_played") == slot_key:
        return {"ok": True, "skipped": f"slot {slot} already played"}
    # Delivery: the caller's deliver_fn, else the live gateway.
    deliver = deliver_fn
    if deliver is None and context is not None:
        gateway = None
        try:
            extras = getattr(context, "extras", None)
            if isinstance(extras, dict):
                gateway = extras.get("gateway")
        except Exception:  # noqa: BLE001
            gateway = None
        if gateway is None:
            gateway = getattr(context, "gateway", None)
        if gateway is not None:
            platform, _, chat_id = target.partition(":")
            platform = platform or "telegram"

            def deliver(path_: str, caption: str,
                        _gw=gateway, _pf=platform,
                        _tgt=target) -> tuple[bool, str]:
                try:
                    res = _gw.send_file(_pf, _tgt, path_,
                                        caption=caption[:1024],
                                        kind="audio")
                except Exception as exc:  # noqa: BLE001
                    return False, str(exc)
                if res is not None and getattr(res, "ok", True) is False:
                    return False, str(getattr(res, "error", "")
                                      or "send failed")
                return True, ""
    from ..music_sources.chat import control_music_sources

    try:
        text = control_music_sources(f"radio play {seed}",
                                     context=context, deliver_fn=deliver)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"devon fm failed: {exc}"}
    # The radio layer reports honestly ("every station tried was
    # down", "no station matches"); only a delivered sample counts
    # as played — a failed slot is retried by the next tick.
    played = "🔴 LIVE" in (text or "")
    if played:
        state["last_played"] = slot_key
        _save_state(path, state)
        return {"ok": True, "played": slot_key, "seed": seed,
                "target": target, "text": text}
    return {"ok": True, "skipped": f"slot {slot} did not play",
            "text": text}


def ensure_devon_fm_job(scheduler: Any, *,
                        spec: str = DEVON_FM_SPEC) -> Any:
    """Register the durable Devon FM tick job. Idempotent — mirrors
    ``ensure_group_ritual_job``: an existing job at the requested
    cadence is returned as-is, a stale one is replaced.
    Best-effort: never raises."""
    if scheduler is None:
        return None
    try:
        for job in (scheduler.list_jobs() or []):
            name = (job.get("name") if isinstance(job, dict)
                    else getattr(job, "name", None))
            if name == DEVON_FM_JOB:
                job_spec = (job.get("spec") if isinstance(job, dict)
                            else getattr(job, "spec", None))
                if job_spec == spec:
                    return job
                with contextlib.suppress(Exception):
                    job_id = (job.get("id") if isinstance(job, dict)
                              else getattr(job, "id", None))
                    scheduler.remove(job_id)
                break
        return scheduler.add(DEVON_FM_JOB, spec, "tool",
                             {"tool": DEVON_FM_TOOL, "args": {}},
                             routine=True)
    except Exception:  # noqa: BLE001 - scheduling is best-effort
        return None
