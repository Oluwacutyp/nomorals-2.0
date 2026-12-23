"""Injected transport protocol.  The department never does real
traffic itself: a Baileys/WhatsApp/Telegram route is injected by the
integrator and faked in tests.

Exactly-once contract: every send carries a stable ``idempotency_key``
per sequence step.  A route that honors it (dedupe on key) makes the
engine's resumable ledger exactly-once in effect; a route that cannot
dedupe gets at-least-once on the single ambiguous step after a crash
between send and ledger commit -- documented, never hidden.
"""
from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from .identity import Target


@runtime_checkable
class StickerTransport(Protocol):
    def send_sticker_reaction(self, target: Target, payload: dict[str, Any],
                              data: bytes, *, idempotency_key: str) -> dict[str, Any]:
        """Send one sticker-reaction envelope; return a receipt dict."""
        ...

    def send_emoji_reaction(self, target: Target, payload: dict[str, Any],
                            *, idempotency_key: str) -> dict[str, Any]:
        """Send one emoji reaction; return a receipt dict."""
        ...
