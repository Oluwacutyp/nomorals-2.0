"""Traffic-policy department: per-route rules the owner sets.

A deployment edge needs more than dispatch: rate limits (token
bucket per client key), IP allow/deny lists (CIDR), optional
basic/bearer auth, CORS decisions, header rewrite rules and
redirect rules.  Every rule here is owner-configured policy for
the owner's own deployments — reliability and sovereignty, never
moral filtering: the default policy allows everything, every
limit is owner-overridable (``0``/``None`` means unlimited), and
a denied request is reported with its reason and recorded under
the ``denied`` access-path label (permission is never success,
and a denial is not incompetence).

Pure decision functions where possible (:meth:`TrafficPolicy.
evaluate` takes a request description and returns a verdict), so
policy is auditable and testable without a socket.  The token
bucket is the only stateful piece; it is thread-safe, bounded by
owner-set key capacity with oldest-key eviction, and refills by
monotonic clock.
"""

from __future__ import annotations

import base64
import hmac
import ipaddress
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional, Sequence

__all__ = [
    "PolicyVerdict",
    "RateLimiter",
    "RedirectRule",
    "TrafficPolicy",
    "apply_header_rules",
    "check_auth",
    "cors_headers",
    "ip_allowed",
]


def _record(action: str, success: bool, *, detail: str = "",
            status: Optional[str] = None) -> None:
    """Department-learning hook, fail-open."""
    try:
        from ..department import record_outcome

        record_outcome(action, success, detail=detail, status=status)
    except Exception:  # noqa: BLE001 — fail-open by contract
        pass


@dataclass
class PolicyVerdict:
    """One policy decision: allowed, or denied with status+reason."""

    allowed: bool
    status: int = 200
    reason: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    redirect_to: str = ""

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable verdict."""
        return {"allowed": self.allowed, "status": self.status,
                "reason": self.reason, "headers": dict(self.headers),
                "redirect_to": self.redirect_to}


class RateLimiter:
    """Token bucket per key; ``rate_per_s<=0`` means unlimited.

    Burst capacity defaults to one second of rate.  Key state is
    bounded (``max_keys``, owner-set, 0 = unlimited) with
    least-recently-seen eviction so a flood of distinct keys
    cannot grow memory without bound (backpressure by design).
    """

    def __init__(self, rate_per_s: float = 0.0, *,
                 burst: Optional[float] = None,
                 max_keys: int = 10000) -> None:
        self.rate_per_s = float(rate_per_s)
        self.burst = (float(burst) if burst is not None
                      else max(self.rate_per_s, 1.0))
        self.max_keys = int(max_keys)
        self._lock = threading.Lock()
        self._buckets: dict[str, tuple[float, float]] = {}
        self.allowed_count = 0
        self.denied_count = 0

    def allow(self, key: str, *, cost: float = 1.0,
              now: Optional[float] = None) -> bool:
        """Consume ``cost`` tokens for ``key`` if available."""
        if self.rate_per_s <= 0:
            with self._lock:
                self.allowed_count += 1
            return True
        moment = time.monotonic() if now is None else float(now)
        with self._lock:
            tokens, seen = self._buckets.get(
                key, (self.burst, moment))
            tokens = min(self.burst,
                         tokens + (moment - seen) * self.rate_per_s)
            if tokens >= cost:
                self._buckets[key] = (tokens - cost, moment)
                self.allowed_count += 1
                verdict = True
            else:
                self._buckets[key] = (tokens, moment)
                self.denied_count += 1
                verdict = False
            if self.max_keys > 0 \
                    and len(self._buckets) > self.max_keys:
                oldest = min(self._buckets,
                             key=lambda k: self._buckets[k][1])
                del self._buckets[oldest]
            return verdict

    def retry_after_s(self, key: str, *,
                      now: Optional[float] = None) -> float:
        """Seconds until ``key`` has a token again (0 if ready)."""
        if self.rate_per_s <= 0:
            return 0.0
        moment = time.monotonic() if now is None else float(now)
        with self._lock:
            tokens, seen = self._buckets.get(
                key, (self.burst, moment))
            tokens = min(self.burst,
                         tokens + (moment - seen) * self.rate_per_s)
        if tokens >= 1.0:
            return 0.0
        return (1.0 - tokens) / self.rate_per_s

    def stats(self) -> dict[str, Any]:
        """Limiter counters and configuration."""
        with self._lock:
            return {"rate_per_s": self.rate_per_s,
                    "burst": self.burst,
                    "keys": len(self._buckets),
                    "allowed": self.allowed_count,
                    "denied": self.denied_count,
                    "unlimited": self.rate_per_s <= 0}


def ip_allowed(client_ip: str, *, allow: Sequence[str] = (),
               deny: Sequence[str] = ()) -> bool:
    """CIDR allow/deny decision; deny wins, empty allow = all.

    Unparseable client IPs are allowed only when no lists are
    configured (fail-open default posture; with lists configured
    an unparseable address cannot prove membership).
    """
    if not allow and not deny:
        return True
    try:
        address = ipaddress.ip_address(client_ip)
    except ValueError:
        return False
    for entry in deny:
        try:
            if address in ipaddress.ip_network(entry, strict=False):
                return False
        except ValueError:
            continue
    if not allow:
        return True
    for entry in allow:
        try:
            if address in ipaddress.ip_network(entry, strict=False):
                return True
        except ValueError:
            continue
    return False


def check_auth(headers: Mapping[str, str], *,
               basic_users: Optional[Mapping[str, str]] = None,
               bearer_tokens: Sequence[str] = ()) -> bool:
    """Basic/bearer auth check; no credentials configured = open.

    Comparisons are constant-time.  The owner configures this for
    their own deployment; there is no built-in gate.
    """
    if not basic_users and not bearer_tokens:
        return True
    lowered = {k.lower(): v for k, v in headers.items()}
    header = lowered.get("authorization", "")
    if bearer_tokens and header.lower().startswith("bearer "):
        presented = header[7:].strip()
        return any(hmac.compare_digest(presented, token)
                   for token in bearer_tokens)
    if basic_users and header.lower().startswith("basic "):
        try:
            decoded = base64.b64decode(
                header[6:].strip()).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 — malformed = denied
            return False
        user, _, password = decoded.partition(":")
        expected = basic_users.get(user)
        return expected is not None and hmac.compare_digest(
            password, expected)
    return False


def cors_headers(origin: str, *,
                 allowed_origins: Sequence[str] = (),
                 methods: Sequence[str] = ("GET", "POST", "PUT",
                                            "DELETE", "PATCH",
                                            "HEAD", "OPTIONS"),
                 allow_credentials: bool = False,
                 max_age_s: int = 600) -> dict[str, str]:
    """CORS response headers for ``origin`` ({} when not allowed).

    ``"*"`` in ``allowed_origins`` reflects any origin (without
    credentials, per spec honesty: credentialed CORS echoes the
    exact origin only when explicitly listed).
    """
    if not origin or not allowed_origins:
        return {}
    if origin in allowed_origins:
        allow_origin = origin
    elif "*" in allowed_origins and not allow_credentials:
        allow_origin = "*"
    else:
        return {}
    headers = {
        "Access-Control-Allow-Origin": allow_origin,
        "Access-Control-Allow-Methods": ", ".join(methods),
        "Access-Control-Max-Age": str(max(0, int(max_age_s))),
        "Vary": "Origin",
    }
    if allow_credentials:
        headers["Access-Control-Allow-Credentials"] = "true"
    return headers


def apply_header_rules(headers: Mapping[str, str], *,
                       set_headers: Optional[Mapping[str, str]] = None,
                       remove_headers: Sequence[str] = (),
                       ) -> dict[str, str]:
    """Header rewrite: removals (case-insensitive) then sets."""
    removed = {name.lower() for name in remove_headers}
    out = {k: v for k, v in headers.items()
           if k.lower() not in removed}
    for name, value in (set_headers or {}).items():
        for existing in [k for k in out
                         if k.lower() == name.lower()]:
            del out[existing]
        out[name] = value
    return out


@dataclass
class RedirectRule:
    """Prefix redirect: ``/old/*`` -> ``target`` (+ remainder)."""

    from_prefix: str
    target: str
    status: int = 308
    preserve_remainder: bool = True

    def match(self, path: str) -> Optional[str]:
        """Redirect URL for ``path``, or None when no match."""
        prefix = "/" + self.from_prefix.strip("/")
        clean = path.split("?", 1)[0]
        if clean != prefix and not clean.startswith(prefix + "/"):
            return None
        if not self.preserve_remainder:
            return self.target
        remainder = clean[len(prefix):]
        return self.target.rstrip("/") + remainder


@dataclass
class TrafficPolicy:
    """Composable per-route policy; defaults allow everything."""

    rate_limiter: Optional[RateLimiter] = None
    allow_ips: tuple[str, ...] = ()
    deny_ips: tuple[str, ...] = ()
    basic_users: Optional[dict[str, str]] = None
    bearer_tokens: tuple[str, ...] = ()
    cors_origins: tuple[str, ...] = ()
    set_headers: dict[str, str] = field(default_factory=dict)
    remove_headers: tuple[str, ...] = ()
    redirects: tuple[RedirectRule, ...] = ()
    owner_override: bool = False

    def evaluate(self, *, path: str = "/", method: str = "GET",
                 client_ip: str = "",
                 headers: Optional[Mapping[str, str]] = None,
                 rate_key: str = "") -> PolicyVerdict:
        """Full verdict for one request description.

        Order: owner override -> redirect -> IP -> auth -> rate.
        Denials carry the HTTP status a handler should answer and
        record under the ``denied`` label.
        """
        headers = headers or {}
        if self.owner_override:
            return PolicyVerdict(True, reason="owner override")
        for rule in self.redirects:
            target = rule.match(path)
            if target is not None:
                return PolicyVerdict(
                    False, status=rule.status,
                    reason=f"redirect {rule.from_prefix}",
                    redirect_to=target,
                    headers={"Location": target})
        if not ip_allowed(client_ip, allow=self.allow_ips,
                          deny=self.deny_ips):
            return self._deny(403, f"ip {client_ip} not allowed")
        if not check_auth(headers, basic_users=self.basic_users,
                          bearer_tokens=self.bearer_tokens):
            return self._deny(
                401, "authentication required",
                headers={"WWW-Authenticate": "Basic, Bearer"})
        if self.rate_limiter is not None:
            key = rate_key or client_ip or "anonymous"
            if not self.rate_limiter.allow(key):
                retry = self.rate_limiter.retry_after_s(key)
                return self._deny(
                    429, "rate limit exceeded",
                    headers={"Retry-After": str(max(1, int(retry)))})
        lowered = {k.lower(): v for k, v in headers.items()}
        extra = cors_headers(lowered.get("origin", ""),
                             allowed_origins=self.cors_origins)
        return PolicyVerdict(True, reason="allowed", headers=extra)

    def _deny(self, status: int, reason: str,
              headers: Optional[dict[str, str]] = None
              ) -> PolicyVerdict:
        _record("policy_evaluate", False,
                detail=f"{status} {reason}", status="denied")
        return PolicyVerdict(False, status=status, reason=reason,
                             headers=headers or {})

    def describe(self) -> dict[str, Any]:
        """Auditable policy summary (no secrets echoed)."""
        return {
            "owner_override": self.owner_override,
            "rate_limit": (self.rate_limiter.stats()
                           if self.rate_limiter else None),
            "allow_ips": list(self.allow_ips),
            "deny_ips": list(self.deny_ips),
            "basic_auth_users": sorted(self.basic_users or {}),
            "bearer_tokens_configured": len(self.bearer_tokens),
            "cors_origins": list(self.cors_origins),
            "set_headers": sorted(self.set_headers),
            "remove_headers": list(self.remove_headers),
            "redirects": [
                {"from": r.from_prefix, "to": r.target,
                 "status": r.status} for r in self.redirects],
        }
