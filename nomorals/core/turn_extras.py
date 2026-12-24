"""Per-turn extras: the current chat turn's view of shared context.

The runtime stashes per-message state on the shared
``AgentContext.extras`` dict — the current message's image
attachments, the open document/link for this chat (and their errors).
That was fine while one turn ran at a time per chat. Turns now run
concurrently (per-sender lanes), so two turns on different threads
would clobber each other through the shared slot and answer about the
wrong image or document.

This module is the fix: a thread-local slot holding THIS thread's turn
extras. The runtime installs an empty slot at the start of a turn
(:func:`begin_turn`), snapshots the turn's extras into it right before
the brain turn runs (:func:`snapshot_turn_extras`), and clears it when
the turn ends (:func:`end_turn`). Readers use :func:`turn_extra`,
which consults the slot first and falls back to the shared extras —
so callers that never went through the runtime seam, and threads with
no active turn, behave exactly as before.

Stdlib only, no nomorals imports, so the runtime, the brain and the
tools can all use it without an import cycle. A snapshot records
ABSENCE as well as presence: a key the turn explicitly popped (no open
document) must not fall through to another turn's value in the shared
slot.
"""
from __future__ import annotations

import threading
from typing import Any

#: Keys the runtime snapshots per turn. Anything else on the shared
#: extras is not turn-scoped and keeps its old shared behaviour.
TURN_EXTRA_KEYS: tuple[str, ...] = (
    "attachments",
    "open_document",
    "document_error",
    "open_link",
    "link_error",
)

#: Sentinel for "this turn has no value for the key" — distinct from
#: a stored None, so a popped key does not fall through to the shared
#: slot and pick up another turn's value.
_ABSENT = object()

_LOCAL = threading.local()


def begin_turn() -> None:
    """Install an empty turn-extras slot on this thread."""
    _LOCAL.extras = {}


def snapshot_turn_extras(context: Any,
                         keys: tuple[str, ...] = TURN_EXTRA_KEYS) -> None:
    """Copy the turn's current extras into this thread's slot.

    Reads the shared ``context.extras`` as it stands right now — call
    this after the turn's attachment glue / document / link openers
    have run and right before the brain turn, so the slot holds THIS
    turn's values. Absent keys are recorded as absent.

    Only an ACTIVE turn (one that called :func:`begin_turn`) gets a
    snapshot. A caller that reaches the brain seam without the
    runtime's turn wrapper (a direct ``_process_inner`` drive) has no
    turn to isolate: creating a slot here would leave its ABSENT
    markers on the thread forever, shadowing every later reader's
    shared extras (the gapfix_fileopen chunk-order failure — an
    earlier file's direct drive made the open document invisible).
    With no active turn the snapshot is a no-op and readers fall
    back to the shared extras, which is exactly what the snapshot
    would have copied.
    """
    slot: dict[str, Any] | None = getattr(_LOCAL, "extras", None)
    if slot is None:
        return
    shared = getattr(context, "extras", None) or {}
    for key in keys:
        slot[key] = shared[key] if key in shared else _ABSENT


def end_turn() -> None:
    """Clear this thread's turn-extras slot (turn finished).

    The slot goes back to None — "no active turn" — not an empty
    dict, so a later snapshot without ``begin_turn`` stays a no-op
    instead of resurrecting a stale slot."""
    _LOCAL.extras = None


def turn_extra(context: Any, key: str, default: Any = None) -> Any:
    """This turn's value for ``key``: the thread-local slot first,
    the shared ``context.extras`` when no turn is active on this
    thread (or the key was never snapshotted)."""
    slot = getattr(_LOCAL, "extras", None)
    if slot is not None and key in slot:
        value = slot[key]
        return default if value is _ABSENT else value
    shared = getattr(context, "extras", None) or {}
    return shared.get(key, default)
