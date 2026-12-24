"""Owner-sovereignty guards for the browser fleet — no moral gates.

Devon is truly free: the fleet runs whatever task the owner directs, on
whatever accounts the owner registers. There is no intent screening, no
attestation/terms acknowledgement gate, and no account-kind whitelist —
registering an account (owner-only command / API) IS the owner act.

What remains here protects the owner, never cages Devon:

* credentials only ever travel as secret references (``secret://…`` /
  ``vault:…``); plaintext is rejected at the boundary and resolved
  values are redacted from logs/results/reprs (credential protection);
* per-domain rate limiting, fleet-wide, so parallel accounts never
  hammer one site faster than the configured spacing (reliability /
  account protection — owner-tunable, ``rate_limit_s=0`` disables);
* labelled errors with true reasons (unknown account, owner stop,
  disabled account, incoherent fingerprint).
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urlparse

SECRET_REF_RE = re.compile(r"^(secret://[A-Za-z0-9._\-/]+|vault:[A-Za-z0-9._\-/]+)$")


class PolicyError(Exception):
    """Labelled fleet error (true label, never invented).

    Name kept for API compatibility; it carries sovereignty/reliability
    failures only (secret-ref shape, unknown/disabled account, owner
    stop) — never a moral judgement on the owner's task.
    """

    def __init__(self, label: str, message: str):
        super().__init__(message)
        self.label = label


#: Preferred name going forward.
FleetError = PolicyError


def is_secret_ref(value: object) -> bool:
    return isinstance(value, str) and bool(SECRET_REF_RE.match(value))


def require_secret_ref(value: object, what: str = "credential") -> str:
    if not is_secret_ref(value):
        raise PolicyError(
            "plaintext_secret_refused",
            f"{what} must be a secret reference (secret://… or vault:…), "
            "never plaintext")
    return value  # type: ignore[return-value]


@dataclass
class AccountRegistration:
    """An account the owner registered with the fleet.

    ``kind`` is a free-form owner label (``own``, ``disposable_test``,
    anything) used for display/grouping only — it never gates launch.
    """

    account_id: str
    kind: str = "own"


@dataclass
class DomainRateLimiter:
    """Per-domain pacing shared across the whole fleet.

    A fleet must never hit one site faster than the configured rate no
    matter how many accounts run in parallel. ``min_interval_s`` is the
    fleet-wide spacing between navigations to the same host.
    """

    min_interval_s: float = 1.0
    _last: dict = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _clock: object = time.monotonic
    _sleep: object = time.sleep

    def wait_turn(self, url: str, stop_event: threading.Event | None = None) -> float:
        host = urlparse(url).netloc.lower() or url
        waited = 0.0
        while True:
            with self._lock:
                now = self._clock()
                last = self._last.get(host)
                if last is None or now - last >= self.min_interval_s:
                    self._last[host] = now
                    return waited
                delay = self.min_interval_s - (now - last)
            if stop_event is not None and stop_event.is_set():
                raise PolicyError("stopped", "owner stop while rate-limit waiting")
            step = min(delay, 0.05)
            self._sleep(step)
            waited += step


def redact(text: str, secret_values=()) -> str:
    """Scrub any resolved secret values out of text destined for logs."""
    out = text
    for value in secret_values:
        if value:
            out = out.replace(str(value), "[redacted]")
    # Defence in depth: password-ish assignments.
    out = re.sub(r"(?i)(password|passwd|token|api[_-]?key)\s*[:=]\s*\S+",
                 r"\1=[redacted]", out)
    return out
