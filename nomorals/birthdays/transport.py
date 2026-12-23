"""Delivery seam: a transport protocol plus an in-memory fake.

Real routes (WhatsApp/Telegram/...) plug in by implementing
:class:`BirthdayTransport`; the birthday department itself never imports a
platform SDK, so every surface gets identical consent/privacy behaviour
(surface parity by construction). Tests and offline runs use
:class:`FakeTransport` -- no network, full record of what *would* be sent.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class OutboundMessage:
    tenant_id: str
    channel: str                 # dm | group:<id> | route-specific
    recipient_id: str            # contact_id (dm) or group id
    text: str
    intent: dict[str, Any] = field(default_factory=dict)  # cake/sticker hook
    idempotency_key: str = ""


class BirthdayTransport(Protocol):
    def send(self, message: OutboundMessage) -> str:
        """Deliver ``message``; return a platform message id.

        Raise on failure *only* when the message was not delivered --
        the wish dispatcher relies on that to retry safely.
        """
        ...


class FakeTransport:
    """Records sends in memory; can be armed to fail the next N sends."""

    def __init__(self, *, fail_next: int = 0) -> None:
        self.sent: list[OutboundMessage] = []
        self.fail_next = fail_next
        self._seq = 0

    def send(self, message: OutboundMessage) -> str:
        if self.fail_next > 0:
            self.fail_next -= 1
            raise ConnectionError("fake transport: simulated delivery failure")
        self._seq += 1
        self.sent.append(message)
        return f"fake-{self._seq}"

    def texts(self) -> list[str]:
        return [m.text for m in self.sent]
