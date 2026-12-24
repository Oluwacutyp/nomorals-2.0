"""Legitimate-use policy for the browser fleet.

The fleet exists so the owner can operate *their own* accounts (including
disposable test accounts they created) in parallel headless browsers, the
way a human with many browser windows would. It is not a tool for
manufacturing engagement or deceiving third parties, and that boundary is
enforced in code, not just documented:

* every account must carry an owner attestation that it is the owner's own
  or a disposable test account;
* intents that ask for fake engagement, vote/rating manipulation,
  deceptive impersonation, spam, or credential stuffing are refused before
  any browser starts;
* per-domain rate limits and a site-terms acknowledgement gate keep the
  fleet inside the pace and terms a site allows;
* credentials only ever travel as secret references (``secret://…`` /
  ``vault:…``). Plaintext secrets are rejected at the boundary and never
  appear in logs, state, metrics, or reprs.

These are sovereignty/reliability guards for the owner, in line with the
rest of Devon: they stop hijack and misuse of the owner's fleet, they do
not cage legitimate owner use.
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urlparse

SECRET_REF_RE = re.compile(r"^(secret://[A-Za-z0-9._\-/]+|vault:[A-Za-z0-9._\-/]+)$")

# Intent phrases that describe manufacturing a false signal or deceiving a
# third party. Matched on word boundaries against the normalised intent.
_FORBIDDEN = [
    (r"\bfake (likes?|followers?|views?|comments?|reviews?|engagement|traffic)\b",
     "fake_engagement"),
    (r"\b(inflate|boost|manipulate|rig|buy)\b[^.]{0,40}\b(likes?|followers?|views?|votes?|ratings?|reviews?|rankings?)\b",
     "engagement_manipulation"),
    (r"\bvote (multiple|many|repeatedly|again and again)\b", "vote_manipulation"),
    (r"\b(impersonate|pretend to be|pose as)\b", "deceptive_impersonation"),
    (r"\b(send|post|blast)\b[^.]{0,30}\bspam\b|\bspam (them|everyone|the|all)\b",
     "spam"),
    (r"\bcredential stuffing\b|\btry (these|the) (passwords?|credentials?) (on|against)\b",
     "credential_stuffing"),
    (r"\bbypass\b[^.]{0,30}\b(paywall|captcha|bot (check|detection)|rate limit)\b",
     "circumvention"),
    (r"\bscrape\b[^.]{0,40}\b(all|every|entire)\b[^.]{0,20}\b(users?|profiles?|emails?)\b",
     "bulk_personal_data_harvest"),
]
_FORBIDDEN_RES = [(re.compile(p, re.I), label) for p, label in _FORBIDDEN]


class PolicyError(Exception):
    """Refusal with a machine-readable label (true label, never invented)."""

    def __init__(self, label: str, message: str):
        super().__init__(message)
        self.label = label


def is_secret_ref(value: object) -> bool:
    return isinstance(value, str) and bool(SECRET_REF_RE.match(value))


def require_secret_ref(value: object, what: str = "credential") -> str:
    if not is_secret_ref(value):
        raise PolicyError(
            "plaintext_secret_refused",
            f"{what} must be a secret reference (secret://… or vault:…), "
            "never plaintext")
    return value  # type: ignore[return-value]


def screen_intent(text: str) -> None:
    """Refuse intents whose purpose is deception/manipulation/spam."""
    if not text or not text.strip():
        raise PolicyError("empty_intent", "intent text is empty")
    for rx, label in _FORBIDDEN_RES:
        if rx.search(text):
            raise PolicyError(
                label,
                f"intent refused ({label}): the fleet operates the owner's "
                "own accounts for legitimate use only")


@dataclass
class AccountAttestation:
    """Owner's statement about an account. Required before any launch."""

    account_id: str
    # "own" = owner's real account; "disposable_test" = test account the
    # owner created for testing their own flows.
    kind: str = "own"
    owner_attested: bool = False
    site_terms_acknowledged: bool = False

    def validate(self) -> None:
        if self.kind not in ("own", "disposable_test"):
            raise PolicyError(
                "account_kind_refused",
                f"account kind {self.kind!r} refused: only the owner's own "
                "or disposable test accounts may run in the fleet")
        if not self.owner_attested:
            raise PolicyError(
                "attestation_missing",
                f"account {self.account_id!r} has no owner attestation; "
                "refusing to launch")
        if not self.site_terms_acknowledged:
            raise PolicyError(
                "site_terms_not_acknowledged",
                f"account {self.account_id!r}: site terms / automation "
                "policy must be acknowledged before launch")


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
