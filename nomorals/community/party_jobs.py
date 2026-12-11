"""Party tool + scheduled tick (dead-things revival C1).

Parties were reactive-only: the chat handlers exist, but no tool,
no scheduler job, and no autonomy caller ever started a scheduled
party or posted a recap unprompted.  This module is the missing
half:

* :func:`party_tool_call` — the party tool the registry snippet in
  the final report registers (``party``): the actions the chat
  handlers already have (start / request / next / recap), callable
  by the brain with a group id, not a chat message.
* :func:`run_party_tick_once` — one tick: starts parties whose
  ``starts_at`` is due and posts last-night recap cards for
  parties ended in the last 36h that have not had a recap posted
  yet (a small state file in the party store dir keeps the recap
  once-only).
* :func:`ensure_party_job` — registers the durable tick job,
  mirroring ``ensure_group_ritual_job``.

The tick lives in this NEW file (never in ``tools/autonomy.py``);
the registry + runtime snippets the coordinator must apply are in
the final report.  Never raises.
"""

from __future__ import annotations

import contextlib
import json
import logging
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

_log = logging.getLogger(__name__)

PARTY_JOB = "party tick"
PARTY_TOOL = "__party_tick__"
PARTY_SPEC = "every 5m"

#: A recap is posted for a party ended within this window.
RECAP_WINDOW_S = 36 * 3600

_STATE_FILE = "party_tick_state.json"


def _chat_ref(group_id: str) -> Any:
    """The group chat a party is keyed by (``platform:chat_id``)."""
    from ..social.chat.base import ChatRef

    platform, _, chat_id = str(group_id or "").partition(":")
    return ChatRef(platform=platform or "telegram",
                   chat_id=chat_id or str(group_id or ""),
                   kind="group")


def _gateway_sender(context: Any) -> Any:
    """``(platform, target, text) -> bool`` via the live gateway,
    or None when there is no gateway (CLI contexts)."""
    gateway = None
    try:
        extras = getattr(context, "extras", None)
        if isinstance(extras, dict):
            gateway = extras.get("gateway")
    except Exception:  # noqa: BLE001
        gateway = None
    if gateway is None:
        gateway = getattr(context, "gateway", None)
    if gateway is None:
        return None

    def send(platform: str, target: str, text: str) -> bool:
        try:
            res = gateway.send(platform, target, text)
        except Exception:  # noqa: BLE001
            return False
        return not (res is not None and getattr(res, "ok", True) is False)

    return send


def _manager_for(context: Any, chat: Any, store: Any = None) -> Any:
    from .parties import _party_manager

    return _party_manager(context, chat=chat, store=store)


def _flush_outbox(manager: Any, party: Any, sender: Any) -> list[str]:
    """Deliver a party's outbox through ``sender``; returns the
    lines delivered.  Never raises."""
    lines = [str(m) for m in (getattr(party, "outbox", None) or [])]
    if lines:
        try:
            party.outbox = []
        except Exception:  # noqa: BLE001
            pass
    sent: list[str] = []
    if sender is None:
        return sent
    chat = _chat_ref(party.group_id)
    target = f"{chat.platform}:{chat.chat_id}"
    for line in lines:
        try:
            if sender(chat.platform, target, line):
                sent.append(line)
        except Exception:  # noqa: BLE001
            continue
    return sent


def party_tool_call(context: Any, group_id: str, action: str,
                    *args: Any, **kwargs: Any) -> dict[str, Any]:
    """The party tool: ``action`` is one of ``start`` / ``request`` /
    ``next`` / ``recap`` over the real :class:`PartyManager` for
    ``group_id`` (a ``platform:chat_id`` key, the same key the chat
    handlers use — per-group queues stay per-group).

    * ``start`` — start the live-or-due party (``party_id`` kwarg
      or the first due planned/invited party), then play its first
      track.
    * ``request`` — queue a track (``member``, ``title`` kwargs;
      ``priority`` optional).
    * ``next`` — advance to the next track (skip the current one).
    * ``recap`` — the last-night card for the group.

    Returns a ``dict_ok`` result.  Never raises.
    """
    group_id = str(group_id or "").strip()
    action = str(action or "").strip().lower()
    if not group_id:
        return {"ok": False, "error": "party tool needs a group_id."}
    if action not in ("start", "request", "next", "recap"):
        return {"ok": False,
                "error": (f"unknown party action {action!r} — "
                          "start | request | next | recap.")}
    try:
        chat = _chat_ref(group_id)
        manager = _manager_for(context, chat)
        store = manager.store
        sender = _gateway_sender(context)
        if action == "recap":
            card = manager.last_night_card(group_id)
            if sender is not None:
                sender(chat.platform,
                       f"{chat.platform}:{chat.chat_id}", card)
            return {"ok": True, "action": "recap", "card": card}
        party_id = str(kwargs.get("party_id") or "").strip()
        party = None
        if party_id:
            party = store.get(group_id, party_id)
        if party is None:
            live = store.live(group_id)
            if live is not None and action in ("request", "next"):
                party = live
        if party is None and action == "start":
            now = time.time()
            due = [p for p in store.load(group_id)
                   if p.state in ("planned", "invited")
                   and p.starts_at and p.starts_at <= now]
            party = due[0] if due else None
        if party is None:
            return {"ok": False,
                    "error": (f"no party to {action} in {group_id} — "
                              "nothing live and nothing due.")}
        if action == "start":
            if party.state == "live":
                return {"ok": True, "action": "start",
                        "party_id": party.id, "already_live": True}
            if not manager.start_party(party):
                return {"ok": False,
                        "error": (f"party {party.id} can't start "
                                  f"(state {party.state}).")}
            _flush_outbox(manager, party, sender)
            manager.next_track(party)
            lines = _flush_outbox(manager, party, sender)
            return {"ok": True, "action": "start",
                    "party_id": party.id, "said": lines}
        if action == "request":
            title = str(kwargs.get("title") or "").strip()
            member = str(kwargs.get("member") or "Devon").strip()
            if not title:
                return {"ok": False,
                        "error": "party request needs a title."}
            track = manager.request_track(
                party, member, title,
                priority=bool(kwargs.get("priority", False)))
            if track is None:
                return {"ok": False,
                        "error": ("that request didn't land — the "
                                  "party isn't live, or the member's "
                                  "request cap is reached.")}
            _flush_outbox(manager, party, sender)
            return {"ok": True, "action": "request",
                    "party_id": party.id, "track_id": track["id"],
                    "title": track["title"]}
        # next
        manager.next_track(party)
        lines = _flush_outbox(manager, party, sender)
        return {"ok": True, "action": "next",
                "party_id": party.id, "said": lines}
    except Exception as exc:  # noqa: BLE001 - a tool never raises
        return {"ok": False, "error": f"party tool failed: {exc}"}


def _state_path(store: Any) -> Path:
    return Path(store.data_dir) / _STATE_FILE


def _load_state(store: Any) -> dict[str, Any]:
    try:
        raw = json.loads(_state_path(store).read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(store: Any, state: dict[str, Any]) -> None:
    try:
        path = _state_path(store)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:  # noqa: BLE001 - state is best-effort
        _log.warning("party tick state save failed: %s", exc)


def _group_ids(store: Any) -> list[str]:
    """Every group key with a party file in the store dir."""
    try:
        names = [p.stem for p in Path(store.data_dir).glob("*.json")
                 if p.stem != _STATE_FILE[:-5]
                 and not p.stem.endswith(".dj_tokens")]
    except OSError:
        return []
    return sorted(names)


def run_party_tick_once(*, context: Any = None, store: Any = None,
                        now: float | None = None,
                        sender: Any = None) -> dict[str, Any]:
    """One party tick: start every party whose ``starts_at`` is due
    (planned/invited) and post last-night recap cards for parties
    ended in the last 36h that have not had a recap posted yet.

    ``sender`` is ``(platform, target, text) -> bool`` (tests) or
    the live gateway from ``context``.  A group with nothing due is
    skipped silently; one bad group never kills the pass.  Never
    raises.
    """
    from .parties import PartyStore

    tick_now = now if now is not None else time.time()
    summary: dict[str, Any] = {"ok": True, "groups": 0, "started": [],
                               "recaps": [], "skipped": 0, "failed": []}
    try:
        if store is None:
            from .parties import _party_root

            root = _party_root(context) if context is not None else None
            store = PartyStore(root / "parties") if root else PartyStore()
        state = _load_state(store)
        posted: set[str] = set(state.get("recaps_posted") or [])
        if sender is None and context is not None:
            sender = _gateway_sender(context)
        for group_id in _group_ids(store):
            summary["groups"] += 1
            try:
                chat = _chat_ref(group_id)
                manager = _manager_for(context, chat, store=store)
                parties = store.load(group_id)
                for party in parties:
                    if (party.state in ("planned", "invited")
                            and party.starts_at
                            and party.starts_at <= tick_now):
                        if manager.start_party(party):
                            _flush_outbox(manager, party, sender)
                            manager.next_track(party)
                            _flush_outbox(manager, party, sender)
                            summary["started"].append(party.id)
                ended = [p for p in parties
                         if p.state == "ended" and p.recap
                         and p.ended_at
                         and tick_now - p.ended_at <= RECAP_WINDOW_S
                         and p.id not in posted]
                if ended:
                    latest = max(ended, key=lambda p: p.ended_at or 0.0)
                    card = manager.last_night_card(group_id, now=tick_now)
                    target = f"{chat.platform}:{chat.chat_id}"
                    delivered = False
                    if sender is not None:
                        try:
                            delivered = bool(sender(
                                chat.platform, target, card))
                        except Exception:  # noqa: BLE001
                            delivered = False
                    if delivered:
                        posted.add(latest.id)
                        summary["recaps"].append(latest.id)
            except Exception as exc:  # noqa: BLE001 - one bad group
                summary["failed"].append(f"{group_id}: {exc}")
        if posted != set(state.get("recaps_posted") or []):
            state["recaps_posted"] = sorted(posted)
            _save_state(store, state)
    except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
        return {"ok": False, "error": f"party tick failed: {exc}"}
    return summary


def ensure_party_job(scheduler: Any, *,
                     spec: str = PARTY_SPEC) -> Any:
    """Register the durable party tick job. Idempotent — mirrors
    ``ensure_group_ritual_job``: an existing job at the requested
    cadence is returned as-is, a stale one is replaced.
    Best-effort: never raises."""
    if scheduler is None:
        return None
    try:
        for job in (scheduler.list_jobs() or []):
            name = (job.get("name") if isinstance(job, dict)
                    else getattr(job, "name", None))
            if name == PARTY_JOB:
                job_spec = (job.get("spec") if isinstance(job, dict)
                            else getattr(job, "spec", None))
                if job_spec == spec:
                    return job
                with contextlib.suppress(Exception):
                    job_id = (job.get("id") if isinstance(job, dict)
                              else getattr(job, "id", None))
                    scheduler.remove(job_id)
                break
        return scheduler.add(PARTY_JOB, spec, "tool",
                             {"tool": PARTY_TOOL, "args": {}},
                             routine=True)
    except Exception:  # noqa: BLE001 - scheduling is best-effort
        return None
