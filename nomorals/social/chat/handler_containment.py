"""Handler side-send containment: audience decides WHERE, not WHETHER.

Wave-14 fixed the main reply: a personal command run by the owner
in a group still runs, and its answer is stamped for private
(ephemeral/DM) delivery.  The hole left open is the SIDE send — a
handler that, mid-command, sends its own extra message straight
to the group chat through the gateway (a notice, a file, a
follow-up card).  That send never saw the ephemeral stamp, so
personal output could land in the room even though the reply
itself was privatised.  The opposite failure is just as bad:
blanket-refusing commands in groups (the screenshot bug) kills
public commands and the owner's own controls.

This specialist closes the hole at the one chokepoint every side
send crosses — the gateway — with an explicit audience frame:

- The dispatcher wraps a handler call in :func:`handler_audience`
  (command kind/tail, scope from ``control.command_scope``, actor,
  origin chat, owner/admin standing).  The frame is a contextvar:
  per-conversation, thread/task-local, no global queue, parallel
  groups never see each other's frames (fast, no starvation).
- :func:`route_side_send` is the pure decision matrix:
  public / continuation / group-decision / group-admin output
  belongs to the room and passes untouched; personal output
  addressed to a group is rerouted private (ephemeral to the
  actor, else DM, else a bare pointer — content never posted
  publicly as a fallback); a side send addressed to a DIFFERENT
  group than the command's room is contained to the actor's
  private channel (a handler bug must not spray one room's
  output into another); DM-addressed sends always pass.
- The gateway consults the frame on ``send``/``send_file``.
  No frame (proactive/autonomy sends, scheduled pulses) means
  no containment — those producers own their audience already.
  A frame can only reroute, never refuse the command: the
  handler ran, its output still reaches its audience.

Owner sovereignty: the owner in a group is still the owner —
personal controls run; only the delivery audience is private.
Group admins keep their group commands in the room.  Strangers'
personal commands are denied by the grant layer before a handler
exists; containment never widens or narrows that grant.
"""

from __future__ import annotations

import contextvars
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterator

__all__ = [
    "AudienceFrame",
    "ROUTE_ROOM",
    "ROUTE_PRIVATE",
    "ROUTE_CONTAINED",
    "ROUTE_PASS",
    "handler_audience",
    "current_audience",
    "route_side_send",
    "containment_metrics",
    "record_containment",
]

#: Deliver to the addressed chat as-is (room output / DM output).
ROUTE_ROOM = "room"
#: Personal output addressed to a group: ephemeral/DM to actor.
ROUTE_PRIVATE = "private"
#: Addressed outside the command's audience: actor-private only.
ROUTE_CONTAINED = "contained"
#: No frame / not a handler side send: gateway behaves as before.
ROUTE_PASS = "pass"

#: Scopes whose output belongs to the room it was asked in.
_ROOM_SCOPES = frozenset({
    "public", "continuation", "group_decision", "group_admin",
})


@dataclass(frozen=True)
class AudienceFrame:
    """Who a handler is answering, and where that may land."""

    kind: str = ""
    tail: str = ""
    scope: str = "public"
    actor_id: str = ""
    origin_chat_key: str = ""
    origin_kind: str = "dm"          # dm | group | channel
    platform: str = ""
    is_owner: bool = False
    is_group_admin: bool = False
    private_reply: bool = False      # control.private_reply_required

    @property
    def in_group(self) -> bool:
        return self.origin_kind in ("group", "channel")

    @property
    def personal(self) -> bool:
        return self.scope == "personal" or self.private_reply


_frame: contextvars.ContextVar[AudienceFrame | None] = \
    contextvars.ContextVar("nm_handler_audience", default=None)
_bypass: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "nm_handler_containment_bypass", default=False)

_lock = threading.Lock()
_metrics: dict[str, int] = {}


def record_containment(route: str, *, kind: str = "") -> None:
    """Count one containment decision; failures teach, never hide."""
    with _lock:
        _metrics[route] = _metrics.get(route, 0) + 1
    try:
        from ...core.department_learning import record_outcome

        record_outcome(
            "chat", f"side_send:{route}", True,
            detail=f"handler side-send routed {route} "
                   f"for /{kind or '?'}")
    except Exception:  # noqa: BLE001 — learning fail-open
        pass


def containment_metrics() -> dict[str, Any]:
    with _lock:
        return {"routes": dict(_metrics),
                "total": sum(_metrics.values())}


@contextmanager
def handler_audience(frame: AudienceFrame) -> Iterator[AudienceFrame]:
    """Arm containment for one handler invocation (nestable)."""
    token = _frame.set(frame)
    try:
        yield frame
    finally:
        _frame.reset(token)


@contextmanager
def containment_bypass() -> Iterator[None]:
    """The reroute's own delivery must not re-enter containment."""
    token = _bypass.set(True)
    try:
        yield
    finally:
        _bypass.reset(token)


def current_audience() -> AudienceFrame | None:
    if _bypass.get():
        return None
    return _frame.get()


def route_side_send(frame: AudienceFrame | None, *,
                    target_chat_key: str,
                    target_kind: str) -> str:
    """The decision matrix for one handler side send.

    ``target_kind`` is the addressed chat's kind (dm/group/
    channel).  Pure: same inputs, same route, no I/O.
    """
    if frame is None:
        return ROUTE_PASS
    target_kind = str(target_kind or "dm").lower()
    if target_kind == "dm":
        # Private by construction — including the actor's own DM
        # and any DM a handler deliberately addresses.
        return ROUTE_ROOM
    same_room = bool(frame.origin_chat_key) and \
        str(target_chat_key or "") == frame.origin_chat_key
    if not same_room:
        # A group/channel that is not the room the command came
        # from: whatever the scope, this handler has no audience
        # there.  Contain to the actor privately; the command
        # itself is never refused.
        return ROUTE_CONTAINED
    if frame.personal:
        # Owner personal control (or sensitive public kind) asked
        # in the room: it ran, the answer is the actor's alone.
        return ROUTE_PRIVATE
    if frame.scope in _ROOM_SCOPES:
        return ROUTE_ROOM
    # Unknown scope in its own room: fail toward privacy, not
    # toward refusal and never toward public personal data.
    return ROUTE_PRIVATE


def frame_for_command(kind: str, tail: str = "", *,
                      actor_id: str = "",
                      origin_chat_key: str = "",
                      origin_kind: str = "dm",
                      platform: str = "",
                      is_owner: bool = False,
                      is_group_admin: bool = False,
                      ) -> AudienceFrame:
    """Build a frame from the control registry's scope truth."""
    from .control import command_scope, private_reply_required

    return AudienceFrame(
        kind=str(kind or "").lower(), tail=str(tail or ""),
        scope=command_scope(kind, tail),
        actor_id=str(actor_id or ""),
        origin_chat_key=str(origin_chat_key or ""),
        origin_kind=str(origin_kind or "dm").lower(),
        platform=str(platform or ""), is_owner=bool(is_owner),
        is_group_admin=bool(is_group_admin),
        private_reply=private_reply_required(kind, tail))
