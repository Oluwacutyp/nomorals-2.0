"""Retry with classification for chat sends (G1 + G6).

Adapters report ordinary failures as :class:`SendResult` (they never
raise), so classification works on the result's ``error`` string as well
as on raised exceptions. Classes:

* **transient** — ``429`` / ``5xx`` / timeout / connection reset:
  exponential backoff + jitter, retry (default 5 attempts).
* **terminal** — ``400`` / chat-not-found / blocked / invalid token:
  fail loudly, **never retry** (exactly 1 attempt).
* **unknown** — anything else: retry twice (3 attempts), then treat as
  terminal.
* **non-retryable outcomes** (wave 81) — a result flagged
  ``delivery_unknown`` (dispatched, ack lost: may already be live)
  or ``queued`` (accepted into a durable outbox: will land exactly
  once) stops at exactly 1 attempt whatever its error text says;
  the matching error strings classify terminal too, so string-only
  callers (durable outbox, gateway lanes) cannot re-enter either.

The loop is built on :mod:`nomorals.core.retry` primitives
(:class:`BackoffPolicy` for the schedule, :class:`RetryBudget` per
platform so one dead platform cannot consume the queue) rather than
reimplementing backoff. It does not use :func:`retry_call` directly
because the send function returns a result instead of raising — the
classification step is what turns a result into a retry decision.
"""

from __future__ import annotations

import re
import time
from typing import Any, Callable

from ...core.errors import (
    AuthError,
    CapabilityDenied,
    NoMoralsError,
    NotFound,
    ParseError,
    ProviderError,
    RateLimited,
    TimeoutError_,
    ValidationError,
    classify,
)
from ...core.retry import (BackoffPolicy, RetryBudget,
                           reset_shared_retry_budgets,
                           shared_retry_budget)
from .base import SendResult, SendVerdict, normalize_send_result
from .failures import record_failure

__all__ = [
    "classify_send_error",
    "classify_error",
    "classify_send_outcome",
    "is_delivery_unknown_error",
    "is_queued_error",
    "send_with_retry",
    "get_retry_budget",
    "reset_retry_budgets",
    "DEFAULT_TRANSIENT_ATTEMPTS",
    "DEFAULT_UNKNOWN_ATTEMPTS",
    "DELIVERY_UNKNOWN_ESCALATE_AFTER_SECONDS",
]

DEFAULT_TRANSIENT_ATTEMPTS = 5
DEFAULT_UNKNOWN_ATTEMPTS = 3  # 1 attempt + 2 retries

#: How long a ``delivery_unknown`` / ``queued`` outcome may sit
#: unnamed before it escalates to the owner (wave 81 breaker
#: slice C). Bounded by the shortest downstream fuse: the
#: WhatsApp bridge-down outbox drops queued rows past its 300s
#: TTL and the unconfirmed-send guard window is 600s — escalate
#: at 300s, while the row/guard still exist to reconcile
#: against, never after they have silently aged out. Expiry
#: escalates; it never frees a blind resend and never drops
#: the record.
DELIVERY_UNKNOWN_ESCALATE_AFTER_SECONDS = 300.0

#: Named exactly-once outcomes, string form. A caller that lost
#: the result flags (string-only lane, stored error) must still
#: recognise these as unknown/queued — filing them as a clean
#: terminal failure invites the duplicate resend they exist to
#: prevent. ``classify_send_error`` keeps returning "terminal"
#: for them (retry-stop semantics); ``classify_send_outcome``
#: is the honest named state.
_DELIVERY_UNKNOWN_PATTERNS: tuple[str, ...] = (
    "bridge ack unconfirmed",
    "delivery_unknown",
    "delivery unknown",
)
_QUEUED_PATTERNS: tuple[str, ...] = (
    "queued for delivery on reconnect",
    "queued for retry",
    "queued_escalated",
)
#: deduped:<reason> string form (gateway suppression, flags
#: stripped): the reason is a first-class outcome, never a
#: retryable failed_unknown.
_DEDUPED_RE = re.compile(
    r"deduped:([a-z_]+)")
_VERDICT_OUTCOMES = frozenset(v.value for v in SendVerdict)


def is_delivery_unknown_error(error: Any) -> bool:
    """True when ``error`` names a dispatched-but-unconfirmed send."""
    text = str(getattr(error, "error", error) or "").lower()
    return any(p in text for p in _DELIVERY_UNKNOWN_PATTERNS)


def is_queued_error(error: Any) -> bool:
    """True when ``error`` names a send queued for one delivery."""
    text = str(getattr(error, "error", error) or "").lower()
    return any(p in text for p in _QUEUED_PATTERNS)


def classify_send_outcome(result: Any) -> str:
    """Named outcome for a send result / error / exception / dict.

    Closed shape, verdict/suppression/flags BEFORE ok (minting
    gate): ``delivered`` only when ok=True with empty error and
    no suppressed_reason / escalated / delivery_unknown /
    queued / deduped marker.  Any contradiction fails closed to the most
    specific non-delivered verdict (unknown suppression,
    verdict/suppressed mismatch and unknown verdict strings
    are delivery_unknown; escalated alone is
    delivery_unknown_escalated).  String-only shapes
    (deduped:<reason>, queued for retry, *_escalated) are
    honoured when flags were stripped.

    Legacy-only: a bare ``True`` and an ok with no verdict and
    no message_id classify ``delivered`` for retry/ledger
    callers that predate structured verdicts; neither is
    minting evidence (``SendResult.mintable`` and the probe
    classifier both fail closed on them).
    """
    if isinstance(result, bool):
        return "delivered" if result else "failed_unknown"

    def _field(name: str) -> Any:
        if isinstance(result, dict):
            return result.get(name)
        return getattr(result, name, None)

    verdict = str(getattr(
        _field("verdict"), "value", _field("verdict")) or ""
    ).strip().lower()
    suppressed = str(_field("suppressed_reason") or "").strip().lower()
    escalated = bool(_field("escalated"))
    error = _field("error")
    if error is None and not isinstance(result, dict) and \
            not hasattr(result, "ok"):
        error = result
    text = str(error or "").lower()
    message_id = str(_field("message_id") or "")
    match = _DEDUPED_RE.search(text)
    deduped = match.group(1) if match else ""
    if not deduped and message_id.strip().lower().startswith(
            "deduped:"):
        match = _DEDUPED_RE.match(message_id.strip().lower())
        deduped = match.group(1) if match else "unknown_reason"
    if verdict.endswith("_escalated") or \
            "delivery_unknown_escalated" in text or \
            "queued_escalated" in text:
        escalated = True
    if _field("delivery_unknown") or is_delivery_unknown_error(error) \
            or verdict in ("delivery_unknown",
                           "delivery_unknown_escalated"):
        return ("delivery_unknown_escalated" if escalated
                else "delivery_unknown")
    if _field("queued") or is_queued_error(error) or verdict in (
            "queued", "queued_escalated"):
        return "queued_escalated" if escalated else "queued"
    if suppressed:
        if suppressed not in _VERDICT_OUTCOMES or \
                suppressed == "delivered":
            return "delivery_unknown"
        if deduped and deduped != suppressed:
            return "delivery_unknown"
        if verdict and verdict not in (suppressed, "delivered") \
                and not (
                    verdict.endswith("_escalated")
                    and verdict[:-len("_escalated")] == suppressed):
            return "delivery_unknown"
        if escalated and suppressed not in (
                "delivery_unknown", "delivery_unknown_escalated",
                "queued", "queued_escalated"):
            return "delivery_unknown_escalated"
        return suppressed
    if deduped:
        if deduped not in _VERDICT_OUTCOMES or \
                deduped == "delivered":
            return "delivery_unknown"
        if verdict and verdict not in (deduped, "delivered"):
            return "delivery_unknown"
        if escalated and deduped not in (
                "delivery_unknown", "delivery_unknown_escalated",
                "queued", "queued_escalated"):
            return "delivery_unknown_escalated"
        return deduped
    if escalated:
        return "delivery_unknown_escalated"
    if verdict and verdict not in _VERDICT_OUTCOMES:
        return "delivery_unknown"
    if verdict == "delivered":
        # Empty message_id here is the legacy stamp (normalize
        # demotes an explicit structured delivered with no id
        # before it reaches classify as a SendResult); it is
        # a delivery for retry/ledger, never mint evidence.
        if not _field("ok") or str(error or "").strip():
            return "delivery_unknown"
        return "delivered"
    if verdict:
        return verdict
    if _field("ok"):
        return ("delivery_unknown" if str(error or "").strip()
                else "delivered")
    kind = classify_send_error(
        error if isinstance(error, (str, BaseException)) else None)
    return f"failed_{kind}"


#: Substring patterns (lowercased error text). Terminal is checked FIRST:
#: a permanent error must never be retried even if it also mentions a
#: transient-sounding word.
_TERMINAL_PATTERNS: tuple[str, ...] = (
    "chat not found", "chat_not_found", "peer_id_invalid",
    "user not found", "user_not_found",
    "bot was blocked", "blocked by user", "blocked", "forbidden",
    "chat_write_forbidden", "not a member", "kicked", "deactivated",
    "unauthorized", "unauthorised", "invalid token", "invalid api",
    "auth failed", "authentication", "invalid", "bad request",
    "400", "401", "403", "404", "revoked",
    "no adapter", "not configured", "no destination",
    "file not found", "media has no path",
    "message too long", "too long", "not found", "deleted", "disabled",
    "twilio not configured",
    # Deterministic call-shape errors: retrying the identical
    # call can never succeed, and an adapter that raised AFTER
    # dispatching would double-send on every retry (wave67:
    # one /ping answered three times through this path).
    # Wave 81 exactly-once outcomes, string form: an unconfirmed
    # dispatch may already be live and a queued send already sits
    # in the durable outbox — re-entering either duplicates it.
    "bridge ack unconfirmed", "queued for delivery on reconnect",
    "queued for retry", "queued_escalated",
    "delivery_unknown_escalated", "deduped:",
    "unexpected keyword argument",
    "got multiple values for argument",
    "missing a required argument",
    "missing 1 required positional argument",
)

_TRANSIENT_PATTERNS: tuple[str, ...] = (
    "429", "rate limit", "rate_limited", "too many requests", "flood",
    "500", "502", "503", "504", "server error", "bad gateway",
    "service unavailable", "gateway timeout", "timeout", "timed out",
    "connection reset", "connection refused", "connection aborted",
    "connection error", "econnreset", "econnrefused",
    "temporarily", "try again", "network", "unreachable",
    "not connected", "temporarily unavailable", "overloaded",
    "over capacity", "slow down",
)

#: Framework error classes whose meaning is already decided.
_TERMINAL_CLASSES: tuple[type[NoMoralsError], ...] = (
    AuthError, NotFound, ValidationError, CapabilityDenied, ParseError,
)
_TRANSIENT_CLASSES: tuple[type[NoMoralsError], ...] = (
    RateLimited, TimeoutError_, ProviderError,
)


def classify_send_error(error: str | BaseException | None) -> str:
    """``"transient"`` | ``"terminal"`` | ``"unknown"`` for a send failure.

    Accepts a :class:`SendResult` error string, a raised exception, or
    None (unknown). Never raises.
    """
    try:
        if error is None:
            return "unknown"
        if isinstance(error, BaseException):
            classified = classify(error)
            text = str(error) or type(error).__name__
            lowered = text.lower()
            if any(p in lowered for p in _TERMINAL_PATTERNS):
                return "terminal"
            if isinstance(classified, _TERMINAL_CLASSES):
                return "terminal"
            if isinstance(classified, _TRANSIENT_CLASSES):
                return "transient"
            if classified.retryable:
                return "transient"
            if any(p in lowered for p in _TRANSIENT_PATTERNS):
                return "transient"
            return "unknown"
        lowered = str(error).lower()
        if not lowered.strip():
            return "unknown"
        if any(p in lowered for p in _TERMINAL_PATTERNS):
            return "terminal"
        if any(p in lowered for p in _TRANSIENT_PATTERNS):
            return "transient"
        return "unknown"
    except Exception as exc:  # noqa: BLE001 - classification never breaks a send
        record_failure('send_retry.classify_send_error', exc)
        return "unknown"


#: Alias — the name the spec uses.
classify_error = classify_send_error


#: Per-platform retry budgets, drawn from the process-shared
#: per-dependency registry (core.retry, wave 62): every caller of
#: the same platform shares ONE bucket, so a storm is capped
#: across callers — never a fresh budget per call.  Ratio 0.5 (a
#: retry costs 2 tokens, a call deposits 1) bounds retry storms
#: while letting a genuinely flaky platform recover; the 20-token
#: floor lets a fresh platform retry through a short outage
#: before the budget bites.
def get_retry_budget(platform: str) -> RetryBudget:
    """The shared retry budget for one platform."""
    key = str(platform or "default").strip().lower() or "default"
    return shared_retry_budget(f"social.chat.send:{key}",
                               retry_ratio=0.5, min_tokens=20.0)


def reset_retry_budgets() -> None:
    """Drop all per-platform send budgets (tests)."""
    from ...core.retry import shared_retry_budgets_snapshot
    for name in shared_retry_budgets_snapshot():
        if name.startswith("social.chat.send:"):
            reset_shared_retry_budgets(name)


def send_with_retry(
    send_fn: Callable[[], SendResult],
    *,
    platform: str = "",
    policy: BackoffPolicy | None = None,
    budget: RetryBudget | None = None,
    sleep: Callable[[float], None] = time.sleep,
    max_transient_attempts: int = DEFAULT_TRANSIENT_ATTEMPTS,
    max_unknown_attempts: int = DEFAULT_UNKNOWN_ATTEMPTS,
) -> tuple[SendResult, int]:
    """Call ``send_fn`` with classified retries. Never raises: an
    exception from ``send_fn`` is converted to a failed result and
    classified like any other error.

    Returns ``(result, attempts)``. Terminal errors cost exactly 1
    attempt; transient errors retry up to ``max_transient_attempts``;
    unknown errors retry up to ``max_unknown_attempts``. When the
    per-platform budget is spent, the last result is returned immediately
    instead of retrying — the failure is loud, not looped.
    """
    effective_policy = policy or BackoffPolicy(
        base=0.5, factor=2.0, cap=30.0, max_attempts=DEFAULT_TRANSIENT_ATTEMPTS,
    )
    effective_budget = budget if budget is not None else get_retry_budget(platform)
    effective_budget.before_call()
    attempts = 0
    last = SendResult(ok=False, platform=platform, error="send failed")
    while True:
        attempts += 1
        try:
            result = send_fn()
        except Exception as exc:  # noqa: BLE001 - classified below
            result = SendResult(
                ok=False, platform=platform,
                error=f"{type(exc).__name__}: {exc}",
                delivery_unknown=bool(
                    getattr(exc, "delivery_unknown", False)),
                queued=bool(getattr(exc, "queued", False)),
                verdict=str(getattr(
                    getattr(exc, "verdict", ""), "value",
                    getattr(exc, "verdict", "")) or ""),
                suppressed_reason=str(getattr(
                    exc, "suppressed_reason", "") or ""),
                escalated=bool(getattr(exc, "escalated", False)),
            )
        if not isinstance(result, SendResult):
            # Duck-typed results keep their verdict: stripping an
            # ack-lost/queued flag here turned a maybe-live send
            # into a retryable generic failure — a duplicate.
            result = SendResult(
                ok=bool(getattr(result, "ok", False)),
                platform=platform,
                message_id=str(getattr(result, "message_id", "")
                               or ""),
                # Synthetic error only for a non-ok duck: an
                # ok duck with empty error is a legacy
                # delivery, and inventing an error here would
                # demote it under the closed shape.
                error=str(getattr(result, "error", "") or (
                    "" if getattr(result, "ok", False) else
                    f"send returned {type(result).__name__}")),
                delivery_unknown=bool(getattr(
                    result, "delivery_unknown", False)),
                queued=bool(getattr(result, "queued", False)),
                verdict=str(getattr(
                    getattr(result, "verdict", ""), "value",
                    getattr(result, "verdict", "")) or ""),
                suppressed_reason=str(getattr(
                    result, "suppressed_reason", "") or ""),
                escalated=bool(getattr(
                    result, "escalated", False)),
                age_s=float(getattr(result, "age_s", 0.0) or 0.0),
                escalate_at=float(
                    getattr(result, "escalate_at", 0.0) or 0.0))
        normalize_send_result(result)
        if result.ok:
            return result, attempts
        if result.non_retryable:
            # Exactly one attempt: the message may already be
            # live (unknown) or already queued for its one
            # delivery (queued) — a retry is a duplicate.
            return result, attempts
        last = result
        kind = classify_send_error(result.error)
        if kind == "terminal":
            limit = 1
        elif kind == "transient":
            limit = max(1, int(max_transient_attempts))
        else:
            limit = max(1, int(max_unknown_attempts))
        if attempts >= limit:
            return result, attempts
        if not effective_budget.allow_retry():
            return result, attempts
        delay = effective_policy.delay(attempts)
        if delay > 0:
            sleep(delay)
