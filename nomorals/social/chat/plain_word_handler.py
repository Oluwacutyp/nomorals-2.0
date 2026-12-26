"""Telegram/WhatsApp handler wiring for the plain-word compiler.

One shared handler behind ``/plain <words>`` in the control
dispatch both chat adapters feed: the surface is read from the
chat key (``telegram:...`` / ``whatsapp:...`` / ``wa:...``),
the same words compile independently for Telegram and WhatsApp,
and the reply carries the rendered plan plus the parity verdict
over the two canonical plan hashes. Plans only — nothing here
executes a tool; execution stays with the brain/mission layer.
Unknown surfaces are named, never defaulted to a chat format.
"""

from __future__ import annotations

import re
from typing import Any

__all__ = ["handle_plain_command", "surface_for_chat_key"]

_SURFACE_BY_PLATFORM = {
    "telegram": "telegram",
    "telegram-personal": "telegram",
    "whatsapp": "whatsapp",
    "wa": "whatsapp",
}


def surface_for_chat_key(chat_key: str) -> str | None:
    """Chat surface for a gateway chat key, or None when unknown."""
    platform = (chat_key or "").partition(":")[0].strip().lower()
    return _SURFACE_BY_PLATFORM.get(platform)


def handle_plain_command(tail: str, chat_key: str,
                         specs: Any = None) -> str:
    """Compile ``tail`` for this chat's surface; return the reply.

    The reply is the surface render of the plan receipt, a parity
    line proving the Telegram and WhatsApp compilations of the
    same words hash identically, and the not-executed bound.
    """
    from ...tools.plain_word import (compile_intent,
                                   execution_handoff)

    surface = surface_for_chat_key(chat_key)
    if surface is None:
        # Named, not defaulted — and bounded/sanitised: the
        # platform prefix is adapter input, never echoed raw.
        platform = re.sub(
            r"[^a-z0-9_-]", "",
            (chat_key or "").partition(":")[0].strip().lower()
        )[:32]
        return (f"plain-word plans are wired for telegram/whatsapp; "
                f"surface {platform or 'unknown'!r} is not wired — "
                f"named, not defaulted.")
    words = (tail or "").strip()
    if not words:
        return "usage: /plain <words> — e.g. /plain search memory for tide charts"
    spec_list = list(specs) if specs is not None else None
    if spec_list is None:
        from ...tools.plain_word import _default_specs
        spec_list = _default_specs()
    plans = {}
    for name in ("telegram", "whatsapp"):
        plan = compile_intent(words, spec_list, surface=name)
        if not plan.get("ok"):
            return f"plain-word compile refused: {plan.get('error')}"
        plans[name] = plan
    mine = plans[surface]
    identical = (plans["telegram"]["plan_hash"]
                 == plans["whatsapp"]["plan_hash"])
    parity = ("parity: telegram/whatsapp plan hashes identical "
              f"({mine['plan_hash'][:12]})" if identical else
              "parity: BROKEN — telegram/whatsapp plan hashes differ "
              f"({plans['telegram']['plan_hash'][:12]} vs "
              f"{plans['whatsapp']['plan_hash'][:12]})")
    packet = execution_handoff(mine)
    handoff = (f"handoff: {packet['status']} "
               f"({len(packet['blockers'])} blocker(s), "
               f"id {packet['handoff_id'][:12]}); brain layer "
               "validates + dry-runs before any execution")
    return mine["rendered"] + "\n" + parity + "\n" + handoff
