"""Shared seam for the wave-26 platform-gap departments.

Every department talks to its platform through one narrow transport
callable: ``request(method, payload) -> dict`` where ``method`` is a
platform-shaped verb (``wa.live_location.start``, ``sendChecklist``,
``PUT /channels/{id}/pins/{id}`` ...).  Real routes plug in by
implementing that shape over the Baileys/whatsmeow bridges, the
Telegram Bot API, or Discord's REST API; nothing here imports a
platform SDK, opens a socket, or holds a credential value (secret
*references* only, and recorded calls redact secret-shaped keys).

Honesty contract (wave 25 parity catalog, wave-35 audit rule):
code in this package is code-side evidence only and NOT
live-proofed.  A row lands on ``partial`` while any native leg is
missing, recognition-only, or a labelled Devon equivalent.  It may
land on ``implemented`` -- the catalog's "code path exists" -- only
when the native feature is code-complete on both legs that exist
for it, in the platform's own wire shape, wired over the
transport-seams pool; live proof stays named in the remedy.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Protocol


class GapError(ValueError):
    """Shape/validation refusal, raised before any transport traffic."""


class GapTransport(Protocol):
    def request(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Deliver one platform-shaped request; return the response dict.

        Raise on failure only when the request was not delivered, so
        callers can retry without double-sending.
        """
        ...


_SECRET_KEY = re.compile(r"token|secret|password|authorization", re.I)


def redact(payload: Any) -> Any:
    """Deep-copy ``payload`` with secret-shaped values masked."""
    if isinstance(payload, dict):
        return {k: ("<redacted>" if _SECRET_KEY.search(str(k)) and v
                    else redact(v)) for k, v in payload.items()}
    if isinstance(payload, (list, tuple)):
        return [redact(v) for v in payload]
    return copy.deepcopy(payload)


@dataclass(frozen=True)
class Call:
    method: str
    payload: dict[str, Any]          # already redacted


class FakeTransport:
    """In-memory transport: records (redacted) calls, replays queued
    responses, can be armed to fail.  No network, ever."""

    def __init__(self, *, fail_next: int = 0) -> None:
        self.calls: list[Call] = []
        self.fail_next = fail_next
        self._queued: list[dict[str, Any]] = []
        self._seq = 0

    def queue_response(self, response: dict[str, Any]) -> None:
        self._queued.append(response)

    def request(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        if self.fail_next > 0:
            self.fail_next -= 1
            raise ConnectionError("fake transport: simulated failure")
        self._seq += 1
        self.calls.append(Call(method, redact(payload)))
        if self._queued:
            return self._queued.pop(0)
        return {"ok": True, "id": f"fake-{self._seq}",
                "result": {"id": f"fake-{self._seq}",
                           "message_id": self._seq}}

    def methods(self) -> list[str]:
        return [c.method for c in self.calls]

    def last(self) -> Call:
        return self.calls[-1]


# ------------------------------------------------------------- validation

def require_text(value: Any, name: str, *, max_len: int = 4096) -> str:
    if not isinstance(value, str) or not value.strip():
        raise GapError(f"{name} must be non-empty text")
    value = value.strip()
    if len(value) > max_len:
        raise GapError(f"{name} exceeds {max_len} chars")
    return value


def require_id(value: Any, name: str) -> str:
    if isinstance(value, int):
        return str(value)
    return require_text(value, name, max_len=128)


def require_coords(latitude: float, longitude: float) -> tuple[float, float]:
    try:
        lat, lng = float(latitude), float(longitude)
    except (TypeError, ValueError):
        raise GapError("coordinates must be numbers") from None
    if not -90.0 <= lat <= 90.0:
        raise GapError(f"latitude {lat} out of [-90, 90]")
    if not -180.0 <= lng <= 180.0:
        raise GapError(f"longitude {lng} out of [-180, 180]")
    return lat, lng


def response_id(response: dict[str, Any]) -> Optional[str]:
    """Best-effort platform id from a transport response, else None.

    A send the platform cannot prove with an id is unproven; callers
    surface ``None`` rather than inventing success.
    """
    if not isinstance(response, dict):
        return None
    for key in ("id", "message_id"):
        if response.get(key) is not None:
            return str(response[key])
    result = response.get("result")
    if isinstance(result, dict):
        for key in ("id", "message_id"):
            if result.get(key) is not None:
                return str(result[key])
    return None


Handler = Callable[..., Any]
