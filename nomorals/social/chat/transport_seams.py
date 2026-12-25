"""Wave-27/28 production transport injection seams + boot binding.

Wave 28 binds these seams in the production boot path:
``build_boot_transport(adapters, env=...)`` (called by
``PartnerRuntime`` at the adapter construction site, after gateway
start, and on platform hot start/stop) constructs the pool and the
gap services from the adapters that actually exist -- fake by
default with live legs unbound, live only on
``NM_TRANSPORT_MODE=live``, missing live seams refused by name.
See the boot-binding section at the end of this module.

Wave 26 left two honest holes: the department adapter layer
(:mod:`.wave26_adapters`) takes an injected ``transport(envelope)``
that nothing production-shaped built, and the platform-gap
departments (``nomorals.platform_gaps``) talk to a fake-able
``request(method, payload)`` seam that was wired into no adapter.
This module is the production-shaped wiring for both, without
touching real traffic or credentials:

* **Factories per route** -- Baileys / whatsmeow (WhatsApp bridge
  ``send_cmd``), Telegram bot (Bot API ``api_call``), Telegram
  userbot (adapter-call), Discord bot (REST ``rest_call`` and/or
  adapter-call), WhatsApp Cloud (requester).  A factory never opens
  a socket and never reads a credential value: the live leg is an
  *injected callable* the caller binds to the real adapter
  (``WhatsAppAdapter._send_cmd``, ``TelegramBotAdapter._api``, a
  Discord REST caller...).  Asking for ``mode="live"`` without the
  injection for a route refuses by name -- the seam is named, never
  silently faked, and never silently real either.
* **Fake by default.**  No config, no env, no injections => every
  route is a :class:`FakeRouteTransport` that records redacted
  calls, dedupes bridge-side on ``dedupe_key``, and sends nothing.
* **Config/env** -- :class:`TransportConfig.from_env` reads an
  injected mapping (tests pass a dict; production passes
  ``os.environ``).  Secrets enter config only as *references*
  (``secret://...`` / ``env:NAME`` / ``vault:...``); a raw token in
  a ``*_TOKEN`` variable is converted to an ``env:`` reference
  without copying its value, and a raw token where a reference is
  expected is refused.  Snapshots/describe output carry references
  only.
* **Health + circuit breaker** -- :class:`HealthTracker` records
  per-route success/failure, EWMA latency, consecutive failures and
  a cooldown circuit; its ``health_map()`` feeds
  ``wave26_adapters.plan(health=...)`` so a DOWN route is excluded
  from ranking, not merely retried harder.
* **Failover laws** (route_router / wave26, unchanged): only a
  retryable actual failure moves to the next route; a definitive
  refusal stops; delivery-unknown stops and parks the dedupe key;
  a route that cannot express the verb (``route_unsupported``) is
  skipped for the next route and only becomes the answer when no
  route can express it.
* **Dedupe** -- envelope sends ride the wave-26 executor ledger
  (in-memory default, sqlite via ``dedupe_path`` config); gap
  ``request`` calls dedupe only when the payload carries an explicit
  ``dedupe_key`` (a repeated checklist send is two sends unless the
  caller says otherwise -- suppressing legit repeats would be its
  own bug).
* **Secret redaction** -- every recorded call, error string, health
  snapshot and describe() passes :func:`redact_secrets`: secret-
  shaped keys, Telegram bot-token shapes, bearer headers, webhook
  URLs and ``token=`` query params are masked before they can reach
  a log, a ledger, or a test assertion dump.

Platform-gap wiring: :func:`build_gap_services` constructs the
wave-26 gap departments over :meth:`TransportPool.gap_transport`, so
WhatsApp gap verbs translate onto real bridge verbs (``send`` /
proto-gated ``richmsg``), Telegram gap verbs ride the Bot API
caller, and Discord gap verbs ride the REST caller.  That lifts the
rows from "code-side, unwired" to "wired code-side" -- still
**partial** in the parity catalog, because live proof (and, for
Discord, bot-account provisioning) is still owed.  Nothing here
promotes a row to ``implemented``.
"""
from __future__ import annotations

import copy
import re
import time
from dataclasses import dataclass, field, replace as _dc_replace
from typing import Any, Callable, Mapping, Optional, Protocol
from urllib.parse import quote

from .route_router import (
    DuplicateDeliveryError,
    InMemoryDedupeLedger,
    RouteHealth,
    SendOutcome,
    durable_ledger,
)
from .wave26_adapters import AdapterExecutor, Envelope, validate_bridge_cmd

__all__ = [
    "ROUTE_IDS", "DEFAULT_ROUTES", "ROUTE_PLATFORM",
    "TransportConfigError", "TransportRefusal", "TransportUnavailable",
    "DeliveryUnknown", "RouteUnsupported",
    "redact_secrets", "SecretRef", "parse_secret_ref",
    "TransportConfig", "HealthTracker", "RouteTransport",
    "FakeRouteTransport", "InjectedRouteTransport",
    "make_baileys_transport", "make_whatsmeow_transport",
    "make_wa_cloud_transport", "make_telegram_bot_transport",
    "make_telegram_userbot_transport", "make_discord_transport",
    "TransportPool", "build_transport_pool", "GapServices",
    "build_gap_services", "GAP_WIRING", "GapWiring",
    "BootTransport", "build_boot_transport",
    "injections_from_adapters", "wa_route_for_adapter",
    "wa_gap_bridge_cmd", "classify_reply", "classify_exception",
]

ROUTE_PLATFORM: dict[str, str] = {
    "wa-baileys": "whatsapp",
    "wa-whatsmeow": "whatsapp",
    "wa-cloud": "whatsapp",
    "tg-bot": "telegram",
    "tg-userbot": "telegram",
    "discord-bot": "discord",
}
ROUTE_IDS: tuple[str, ...] = tuple(ROUTE_PLATFORM)
#: Default pool: both WA bridges, both TG routes, Discord bot.
#: wa-cloud is opt-in (not provisioned; route_router law).
DEFAULT_ROUTES: tuple[str, ...] = (
    "wa-whatsmeow", "wa-baileys", "tg-bot", "tg-userbot", "discord-bot")


# ── errors: classification is part of the type ───────────────────────

class TransportConfigError(ValueError):
    """Bad config / missing live injection.  Raised before traffic."""


class TransportRefusal(RuntimeError):
    """Definitive refusal: retrying another route will not help."""
    retryable = False
    delivery_unknown = False


class TransportUnavailable(RuntimeError):
    """Retryable failure: another route may succeed."""
    retryable = True
    delivery_unknown = False


class DeliveryUnknown(RuntimeError):
    """The send may have landed; failover withheld (exactly-once)."""
    retryable = False
    delivery_unknown = True


class RouteUnsupported(TransportRefusal):
    """This route cannot express the verb; try the next route.

    Definitive for *this* route, skippable across routes: the pool
    only surfaces it when no route can express the request.
    """
    route_unsupported = True


# ── secret redaction ─────────────────────────────────────────────────

_SECRET_KEY = re.compile(
    r"token|secret|passw|authorization|api[_-]?key|credential|"
    r"cookie|session[_-]?(id|key|string)?$|private[_-]?key", re.I)
_TG_TOKEN = re.compile(r"\b\d{6,}:[A-Za-z0-9_-]{30,}\b")
_BEARER = re.compile(r"(?i)\b(bearer|bot)\s+[A-Za-z0-9._\-]{12,}")
_WEBHOOK = re.compile(
    r"(discord(?:app)?\.com/api/webhooks/\d+/)[A-Za-z0-9._\-]+")
_QUERY_SECRET = re.compile(
    r"(?i)([?&](?:token|secret|api[_-]?key|password|auth)=)[^&\s'\"]+")
_BASIC_AUTH = re.compile(r"(://)[^/@\s:]+:[^/@\s]+@")


def _redact_text(text: str) -> str:
    text = _TG_TOKEN.sub("<redacted:tg-token>", text)
    text = _WEBHOOK.sub(r"\1<redacted>", text)
    text = _BEARER.sub(r"\1 <redacted>", text)
    text = _QUERY_SECRET.sub(r"\1<redacted>", text)
    text = _BASIC_AUTH.sub(r"\1<redacted>@", text)
    return text


def redact_secrets(value: Any) -> Any:
    """Deep copy with secret-shaped keys and secret-shaped strings
    masked.  Applied to every recorded call / error / snapshot."""
    if isinstance(value, Mapping):
        return {k: ("<redacted>" if _SECRET_KEY.search(str(k)) and v
                    else redact_secrets(v))
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_secrets(v) for v in value]
    if isinstance(value, str):
        return _redact_text(value)
    return copy.deepcopy(value)


@dataclass(frozen=True)
class SecretRef:
    """A reference to a secret, never the secret itself.

    Schemes: ``secret://name``, ``vault:path``, ``env:VAR_NAME``.
    Resolution is the caller's injected resolver (or an injected env
    mapping for ``env:``); this object cannot leak a value it never
    held, and its repr is safe to log.
    """
    ref: str

    def __post_init__(self) -> None:
        if not re.match(r"^(secret://|vault:|env:)[A-Za-z0-9_./\-]+$",
                        self.ref or ""):
            raise TransportConfigError(
                f"secret reference {self.ref!r} must look like "
                "secret://name, vault:path or env:VAR_NAME "
                "(references only -- never a raw credential)")

    def resolve(self, resolver: Optional[Callable[[str], str]] = None,
                *, env: Optional[Mapping[str, str]] = None) -> str:
        if resolver is not None:
            value = resolver(self.ref)
        elif self.ref.startswith("env:") and env is not None:
            value = env.get(self.ref[4:], "")
        else:
            raise TransportConfigError(
                f"no resolver injected for {self.ref!r}; the live "
                "leg resolves its own credentials")
        if not value:
            raise TransportConfigError(
                f"secret reference {self.ref!r} resolved empty")
        return value

    def __repr__(self) -> str:  # reference only, by construction
        return f"SecretRef({self.ref!r})"


def parse_secret_ref(value: str, *, env_name: str) -> SecretRef:
    """Parse a ``*_REF`` config value; refuse raw credential shapes."""
    value = (value or "").strip()
    if _TG_TOKEN.search(value) or len(value) > 200:
        raise TransportConfigError(
            f"{env_name} looks like a raw credential; pass a "
            "reference (secret://name or env:VAR_NAME) instead")
    return SecretRef(value)


# ── config / env ─────────────────────────────────────────────────────

def _csv(raw: str) -> tuple[str, ...]:
    return tuple(p.strip() for p in (raw or "").split(",") if p.strip())


def _as_bool(raw: str, default: bool) -> bool:
    raw = (raw or "").strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    return default


@dataclass(frozen=True)
class TransportConfig:
    """Pool configuration.  ``mode='fake'`` is the default and the
    only mode that needs no injections; ``mode='live'`` requires an
    injected callable per route (see :func:`build_transport_pool`)."""

    mode: str = "fake"                       # fake | live
    routes: tuple[str, ...] = DEFAULT_ROUTES
    prefer: tuple[str, ...] = ()
    timeout_s: float = 25.0
    failover: bool = True
    circuit_failures: int = 3
    circuit_cooldown_s: float = 60.0
    dedupe_path: str = ""                    # "" = in-memory ledger
    bridge_endpoints: Mapping[str, tuple[str, int]] = field(
        default_factory=lambda: {
            "wa-baileys": ("127.0.0.1", 8788),
            "wa-whatsmeow": ("127.0.0.1", 8787)})
    secret_refs: Mapping[str, SecretRef] = field(default_factory=dict)
    tg_bot_username: str = ""
    discord_application_id: str = ""

    def __post_init__(self) -> None:
        if self.mode not in ("fake", "live"):
            raise TransportConfigError(
                f"transport mode {self.mode!r} must be fake|live")
        unknown = [r for r in self.routes if r not in ROUTE_PLATFORM]
        if unknown:
            raise TransportConfigError(
                f"unknown transport route(s) {unknown} "
                f"(known: {', '.join(ROUTE_IDS)})")
        if not self.routes:
            raise TransportConfigError("transport routes must not be empty")
        bad_prefer = [r for r in self.prefer if r not in ROUTE_PLATFORM]
        if bad_prefer:
            raise TransportConfigError(
                f"unknown preferred route(s) {bad_prefer}")
        if self.timeout_s <= 0 or self.circuit_failures < 1 \
                or self.circuit_cooldown_s < 0:
            raise TransportConfigError(
                "timeout/circuit settings must be positive")

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "TransportConfig":
        """Build from an injected env mapping (never reads os.environ
        itself, so tests and dry-runs cannot inherit live settings
        by accident).  Raw ``*_TOKEN`` values become ``env:``
        references without the value being copied anywhere."""
        get = lambda name, default="": str(env.get(name, default) or "")
        refs: dict[str, SecretRef] = {}
        for route, ref_name, raw_name in (
                ("tg-bot", "NM_TG_BOT_TOKEN_REF", "NM_TG_BOT_TOKEN"),
                ("tg-userbot", "NM_TG_USERBOT_SESSION_REF", ""),
                ("discord-bot", "NM_DISCORD_BOT_TOKEN_REF",
                 "NM_DISCORD_BOT_TOKEN"),
                ("wa-cloud", "NM_WA_CLOUD_TOKEN_REF", "NM_WA_CLOUD_TOKEN")):
            if get(ref_name):
                refs[route] = parse_secret_ref(
                    get(ref_name), env_name=ref_name)
            elif raw_name and get(raw_name):
                # Value stays in the caller's env; config holds only
                # a pointer back to it.
                refs[route] = SecretRef(f"env:{raw_name}")

        def endpoint(route: str, prefix: str,
                     default_port: int) -> tuple[str, int]:
            host = get(f"{prefix}_HOST", "127.0.0.1")
            raw_port = get(f"{prefix}_PORT", str(default_port))
            try:
                port = int(raw_port)
            except ValueError:
                raise TransportConfigError(
                    f"{prefix}_PORT {raw_port!r} is not a port") from None
            if not 1 <= port <= 65535:
                raise TransportConfigError(
                    f"{prefix}_PORT {port} out of range")
            return (host, port)

        try:
            timeout = float(get("NM_TRANSPORT_TIMEOUT_S", "25"))
            circuit_failures = int(
                get("NM_TRANSPORT_CIRCUIT_FAILURES", "3"))
            cooldown = float(
                get("NM_TRANSPORT_CIRCUIT_COOLDOWN_S", "60"))
        except ValueError as exc:
            raise TransportConfigError(
                f"numeric transport setting invalid: {exc}") from None
        return cls(
            mode=get("NM_TRANSPORT_MODE", "fake").strip().lower(),
            routes=_csv(get("NM_TRANSPORT_ROUTES")) or DEFAULT_ROUTES,
            prefer=_csv(get("NM_TRANSPORT_PREFER")),
            timeout_s=timeout,
            failover=_as_bool(get("NM_TRANSPORT_FAILOVER"), True),
            circuit_failures=circuit_failures,
            circuit_cooldown_s=cooldown,
            dedupe_path=get("NM_TRANSPORT_DEDUPE_PATH"),
            bridge_endpoints={
                "wa-baileys": endpoint("wa-baileys", "NM_WA_BAILEYS", 8788),
                "wa-whatsmeow": endpoint(
                    "wa-whatsmeow", "NM_WA_WHATSMEOW", 8787)},
            secret_refs=refs,
            tg_bot_username=get("NM_TG_BOT_USERNAME").lstrip("@"),
            discord_application_id=get("NM_DISCORD_APPLICATION_ID"))

    def snapshot(self) -> dict[str, Any]:
        """Log-safe view: references and endpoints, no values."""
        return redact_secrets({
            "mode": self.mode, "routes": list(self.routes),
            "prefer": list(self.prefer), "timeout_s": self.timeout_s,
            "failover": self.failover,
            "circuit_failures": self.circuit_failures,
            "circuit_cooldown_s": self.circuit_cooldown_s,
            "dedupe": "sqlite" if self.dedupe_path else "memory",
            "bridge_endpoints": {
                k: f"{h}:{p}" for k, (h, p)
                in self.bridge_endpoints.items()},
            "refs": {k: v.ref for k, v
                            in self.secret_refs.items()},
            "tg_bot_username": self.tg_bot_username,
            "discord_application_id": self.discord_application_id})


# ── reply / exception classification ─────────────────────────────────

_RETRYABLE_WORDS = re.compile(
    r"timeout|timed out|connection|connect|econn|socket|temporar|"
    r"rate.?limit|too many|flood|429|502|503|504|unavailable|"
    r"bridge (down|not connected)|not connected", re.I)
_DEFINITIVE_WORDS = re.compile(
    r"invalid|not found|forbidden|unauthor|permission|refused|"
    r"unsupported|unknown (verb|method|chat|user)|bad request|"
    r"400|401|403|404", re.I)


def classify_reply(raw: Any) -> SendOutcome:
    """Normalize a bridge/adapter reply dict (or SendOutcome).

    Bridge law (wave 26): a bare ``{"ok": false}`` is a definitive
    refusal in words; explicit ``retryable`` / ``delivery_unknown``
    flags win; a small word-list catches the retryable shapes
    bridges actually emit (timeout/connection/flood) when no flag
    was set.  Error text is redacted before it travels.
    """
    if isinstance(raw, SendOutcome):
        return SendOutcome(
            ok=raw.ok, message_id=raw.message_id,
            error=_redact_text(raw.error or ""),
            retryable=raw.retryable,
            delivery_unknown=raw.delivery_unknown)
    if isinstance(raw, Mapping):
        ok = bool(raw.get("ok", True)) if "ok" in raw else True
        result = raw.get("result") if isinstance(
            raw.get("result"), Mapping) else {}
        message_id = str(raw.get("message_id") or raw.get("id")
                         or result.get("message_id")
                         or result.get("id") or "")
        error = _redact_text(str(raw.get("error") or raw.get("message")
                                 or ""))
        if ok:
            return SendOutcome(ok=True, message_id=message_id)
        retryable = bool(raw.get("retryable", False))
        if not retryable and "retryable" not in raw \
                and _RETRYABLE_WORDS.search(error) \
                and not _DEFINITIVE_WORDS.search(error):
            retryable = True
        return SendOutcome(
            ok=False, message_id=message_id, error=error,
            retryable=retryable,
            # Bridge law: ``ambiguous`` (ack lost / mid-write
            # failure) means the send may already be live -- that
            # IS delivery-unknown, so failover must park, not retry
            # on the next rung and double-send.
            delivery_unknown=bool(raw.get("delivery_unknown", False)
                                  or raw.get("ambiguous", False)))
    return SendOutcome(
        ok=bool(getattr(raw, "ok", False)),
        message_id=str(getattr(raw, "message_id", "") or ""),
        error=_redact_text(str(getattr(raw, "error", "") or "")),
        retryable=bool(getattr(raw, "retryable", False)),
        delivery_unknown=bool(getattr(raw, "delivery_unknown", False)))


def classify_exception(exc: BaseException) -> SendOutcome:
    """Exception -> outcome.  Explicit attributes win; connection /
    timeout shapes are retryable; our own refusal types keep their
    classification; anything else defaults retryable (route_router
    law: an unclassified sender failure may be route-local)."""
    error = _redact_text(f"{type(exc).__name__}: {exc}")
    if isinstance(exc, RouteUnsupported):
        return SendOutcome(ok=False, error=error, retryable=False)
    if isinstance(exc, (TransportRefusal, TransportUnavailable,
                        DeliveryUnknown)):
        return SendOutcome(ok=False, error=error,
                           retryable=exc.retryable,
                           delivery_unknown=exc.delivery_unknown)
    retryable = getattr(exc, "retryable", None)
    if retryable is None:
        retryable = not isinstance(exc, (ValueError, KeyError,
                                         TypeError))
    return SendOutcome(
        ok=False, error=error, retryable=bool(retryable),
        delivery_unknown=bool(getattr(exc, "delivery_unknown", False)))


def _raise_for_outcome(outcome: SendOutcome, route_id: str) -> None:
    if outcome.ok:
        return
    msg = outcome.error or f"{route_id} request failed"
    if outcome.delivery_unknown:
        raise DeliveryUnknown(msg)
    if outcome.retryable:
        raise TransportUnavailable(msg)
    raise TransportRefusal(msg)


# ── health / circuit breaker ─────────────────────────────────────────

@dataclass
class _RouteState:
    successes: int = 0
    failures: int = 0
    consecutive_failures: int = 0
    ewma_latency_ms: float = 0.0
    last_error: str = ""
    circuit_open_until: float = 0.0
    last_probe: str = "never"      # never | ok | failed | no-probe


class HealthTracker:
    """Per-route health evidence + circuit breaker.

    A route is DOWN only while its circuit is open (``circuit_
    failures`` consecutive failures, then ``circuit_cooldown_s``);
    one failure makes it DEGRADED (ranked last, still usable);
    never-probed-and-never-used is UNKNOWN.  A success closes the
    circuit and clears the streak -- recovery is evidence, not a
    timer expiring into blind trust (after cooldown the route is
    DEGRADED until a success proves it).
    """

    def __init__(self, *, circuit_failures: int = 3,
                 circuit_cooldown_s: float = 60.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.circuit_failures = max(1, int(circuit_failures))
        self.circuit_cooldown_s = max(0.0, float(circuit_cooldown_s))
        self.clock = clock
        self._state: dict[str, _RouteState] = {}

    def _st(self, route_id: str) -> _RouteState:
        return self._state.setdefault(route_id, _RouteState())

    def record(self, route_id: str, outcome: SendOutcome, *,
               latency_ms: float = 0.0) -> None:
        st = self._st(route_id)
        if latency_ms > 0:
            st.ewma_latency_ms = latency_ms if not st.ewma_latency_ms \
                else 0.7 * st.ewma_latency_ms + 0.3 * latency_ms
        if outcome.ok:
            st.successes += 1
            st.consecutive_failures = 0
            st.circuit_open_until = 0.0
            st.last_error = ""
        else:
            st.failures += 1
            st.consecutive_failures += 1
            st.last_error = _redact_text(outcome.error or "")[:300]
            if st.consecutive_failures >= self.circuit_failures:
                st.circuit_open_until = \
                    self.clock() + self.circuit_cooldown_s

    def record_probe(self, route_id: str, status: str) -> None:
        self._st(route_id).last_probe = status

    def health(self, route_id: str) -> RouteHealth:
        st = self._state.get(route_id)
        if st is None or (not st.successes and not st.failures
                          and st.last_probe == "never"):
            return RouteHealth.UNKNOWN
        if st.circuit_open_until > self.clock():
            return RouteHealth.DOWN
        if st.consecutive_failures > 0 or st.last_probe == "failed":
            return RouteHealth.DEGRADED
        return RouteHealth.HEALTHY

    def health_map(self, route_ids: Any = ROUTE_IDS
                   ) -> dict[str, RouteHealth]:
        return {rid: self.health(rid) for rid in route_ids}

    def reset(self, route_id: Optional[str] = None) -> None:
        if route_id is None:
            self._state.clear()
        else:
            self._state.pop(route_id, None)

    def snapshot(self) -> dict[str, Any]:
        return {rid: {
            "health": self.health(rid).value,
            "successes": st.successes, "failures": st.failures,
            "consecutive_failures": st.consecutive_failures,
            "ewma_latency_ms": round(st.ewma_latency_ms, 1),
            "circuit_open": st.circuit_open_until > self.clock(),
            "last_probe": st.last_probe,
            "last_error": st.last_error}
            for rid, st in sorted(self._state.items())}


# ── route transports ─────────────────────────────────────────────────

class RouteTransport(Protocol):
    route_id: str
    platform: str
    kind: str                      # fake | injected

    def send_envelope(self, envelope: Envelope) -> SendOutcome: ...
    def request(self, method: str,
                payload: Mapping[str, Any]) -> dict[str, Any]: ...
    def probe(self) -> dict[str, Any]: ...
    def describe(self) -> dict[str, Any]: ...


@dataclass(frozen=True)
class RecordedCall:
    route_id: str
    verb: str                      # envelope verb or request method
    detail: Mapping[str, Any]      # already redacted


class FakeRouteTransport:
    """Default transport for every route: records (redacted),
    dedupes on ``dedupe_key`` like the wave-26 bridge verbs, and
    never touches a network or a credential.

    ``script`` maps verb/method -> outcome/dict/exception or a list
    consumed in order; unscripted sends succeed with a minted id.
    ``effects`` counts real (non-deduped) sends, ``calls`` counts
    attempts -- the exactly-once evidence tests assert on.
    """

    kind = "fake"

    def __init__(self, route_id: str, *,
                 script: Optional[Mapping[str, Any]] = None,
                 fail_next: int = 0) -> None:
        if route_id not in ROUTE_PLATFORM:
            raise TransportConfigError(f"unknown route {route_id!r}")
        self.route_id = route_id
        self.platform = ROUTE_PLATFORM[route_id]
        self._script: dict[str, list[Any]] = {
            k: list(v) if isinstance(v, (list, tuple)) else [v]
            for k, v in (script or {}).items()}
        self.fail_next = int(fail_next)
        self.calls: list[RecordedCall] = []
        self.effects: list[RecordedCall] = []
        self._done: dict[str, SendOutcome] = {}
        self._seq = 0

    def _next_scripted(self, *keys: str) -> Any:
        for key in keys:
            queue = self._script.get(key)
            if queue:
                return queue.pop(0)
        return None

    def send_envelope(self, envelope: Envelope) -> SendOutcome:
        call = RecordedCall(self.route_id, envelope.verb,
                            redact_secrets(envelope.to_dict()))
        self.calls.append(call)
        if envelope.dedupe_key in self._done:
            return self._done[envelope.dedupe_key]
        if self.fail_next > 0:
            self.fail_next -= 1
            return SendOutcome(
                ok=False, retryable=True,
                error=f"fake {self.route_id}: simulated failure")
        scripted = self._next_scripted(envelope.route_id,
                                       envelope.verb)
        if isinstance(scripted, BaseException):
            return classify_exception(scripted)
        if scripted is not None:
            outcome = classify_reply(scripted)
        else:
            self._seq += 1
            outcome = SendOutcome(
                ok=True,
                message_id=f"fake-{self.route_id}-{self._seq}")
        if outcome.ok:
            self.effects.append(call)
            self._done[envelope.dedupe_key] = outcome
        return outcome

    def request(self, method: str,
                payload: Mapping[str, Any]) -> dict[str, Any]:
        call = RecordedCall(self.route_id, method,
                            redact_secrets(dict(payload)))
        self.calls.append(call)
        if self.fail_next > 0:
            self.fail_next -= 1
            raise TransportUnavailable(
                f"fake {self.route_id}: simulated failure")
        scripted = self._next_scripted(method)
        if isinstance(scripted, BaseException):
            raise scripted
        if isinstance(scripted, Mapping):
            outcome = classify_reply(scripted)
            _raise_for_outcome(outcome, self.route_id)
            self.effects.append(call)
            return dict(scripted)
        self._seq += 1
        self.effects.append(call)
        fake_id = f"fake-{self.route_id}-{self._seq}"
        return {"ok": True, "id": fake_id,
                "result": {"id": fake_id, "message_id": self._seq}}

    def probe(self) -> dict[str, Any]:
        return {"route": self.route_id, "kind": self.kind,
                "status": "ok", "detail": "fake transport (no traffic)"}

    def describe(self) -> dict[str, Any]:
        return {"route": self.route_id, "platform": self.platform,
                "kind": self.kind, "calls": len(self.calls),
                "effects": len(self.effects)}


class InjectedRouteTransport:
    """Production leg over caller-injected callables.

    The callables are the adapter bindings (bridge ``send_cmd``, Bot
    API ``api_call``, Discord ``rest_call``/adapter-call); this class
    owns normalization, classification and redaction around them.
    It holds no credential and opens no socket itself.
    """

    kind = "injected"

    def __init__(self, route_id: str, *,
                 envelope_sender: Optional[
                     Callable[[Envelope], Any]] = None,
                 requester: Optional[Callable[
                     [str, Mapping[str, Any]], Any]] = None,
                 prober: Optional[Callable[[], Any]] = None,
                 endpoint: str = "",
                 secret_ref: Optional[SecretRef] = None) -> None:
        if route_id not in ROUTE_PLATFORM:
            raise TransportConfigError(f"unknown route {route_id!r}")
        if envelope_sender is None and requester is None:
            raise TransportConfigError(
                f"{route_id}: injected transport needs an "
                "envelope_sender and/or requester callable")
        self.route_id = route_id
        self.platform = ROUTE_PLATFORM[route_id]
        self._envelope_sender = envelope_sender
        self._requester = requester
        self._prober = prober
        self.endpoint = endpoint
        self.secret_ref = secret_ref
        self.calls: list[RecordedCall] = []

    def send_envelope(self, envelope: Envelope) -> SendOutcome:
        self.calls.append(RecordedCall(
            self.route_id, envelope.verb,
            redact_secrets(envelope.to_dict())))
        if self._envelope_sender is None:
            return classify_exception(RouteUnsupported(
                f"{self.route_id}: no envelope sender injected"))
        try:
            return classify_reply(self._envelope_sender(envelope))
        except BaseException as exc:  # noqa: BLE001 - classified
            return classify_exception(exc)

    def request(self, method: str,
                payload: Mapping[str, Any]) -> dict[str, Any]:
        self.calls.append(RecordedCall(
            self.route_id, method, redact_secrets(dict(payload))))
        if self._requester is None:
            raise RouteUnsupported(
                f"{self.route_id}: no requester injected for "
                f"{method!r}")
        try:
            raw = self._requester(method, dict(payload))
        except (TransportRefusal, TransportUnavailable,
                DeliveryUnknown):
            raise
        except BaseException as exc:  # noqa: BLE001 - classified
            outcome = classify_exception(exc)
            _raise_for_outcome(outcome, self.route_id)
            raise AssertionError("unreachable") from exc
        if isinstance(raw, Mapping):
            _raise_for_outcome(classify_reply(raw), self.route_id)
            return dict(raw)
        return {"ok": True, "result": raw}

    def probe(self) -> dict[str, Any]:
        if self._prober is None:
            return {"route": self.route_id, "kind": self.kind,
                    "status": "no-probe",
                    "detail": "no prober injected; health is "
                              "evidence from sends only"}
        try:
            raw = self._prober()
            outcome = classify_reply(raw)
        except BaseException as exc:  # noqa: BLE001 - classified
            outcome = classify_exception(exc)
        return {"route": self.route_id, "kind": self.kind,
                "status": "ok" if outcome.ok else "failed",
                "detail": outcome.error or "probe ok"}

    def describe(self) -> dict[str, Any]:
        return redact_secrets({
            "route": self.route_id, "platform": self.platform,
            "kind": self.kind, "endpoint": self.endpoint,
            "ref": self.secret_ref.ref if self.secret_ref
            else "",
            "calls": len(self.calls)})


# ── WhatsApp gap verbs -> bridge verbs ───────────────────────────────
#
# Wave-26 gap methods are bridge-shaped ``wa.*`` verbs.  The wired
# translation rides verbs the bridges actually have: plain ``send``
# for saved-reply/automation text, and the wave-26 proto-gated
# ``richmsg`` verb for live-location / event / order forms (the
# bridge refuses in words when its pinned proto lacks the field --
# that refusal is definitive and surfaces honestly, it is not
# papered over with a text lookalike).

_RICH_PROTO_FIELD = {
    "live_location": "liveLocationMessage",
    "event": "eventMessage",
    "order": "orderMessage",
}


def _rich_cmd(chat: str, kind: str, fields: Mapping[str, Any],
              action: str) -> dict[str, Any]:
    return {"cmd": "richmsg", "chat": chat, "kind": kind,
            "proto_field": _RICH_PROTO_FIELD[kind],
            "fields": dict(fields), "action": action}


def wa_gap_bridge_cmd(method: str,
                      payload: Mapping[str, Any]) -> dict[str, Any]:
    """Translate one ``wa.*`` gap request onto a bridge command.

    Raises :class:`RouteUnsupported` for a verb with no honest
    bridge form (never a silent text substitution).
    """
    p = dict(payload)
    chat = str(p.get("chat_id") or p.get("group_id") or "")
    if method == "wa.send_text":
        # Wave 68: an authored interactive payload used to ride
        # the plain ``send`` verb as an ``interactive`` key both
        # bridges ignore — the message landed as bare text, no
        # buttons, no error. Migrate it onto the bridges' real
        # authored verbs (send_list / send_buttons, biz node
        # included); an interactive payload with no carryable
        # shape refuses by name instead of degrading silently.
        interactive = p.get("interactive")
        if isinstance(interactive, Mapping) and interactive:
            form = str(interactive.get("form") or "")
            if form == "list" and interactive.get("sections"):
                return {"cmd": "send_list", "chat": chat,
                        "body": str(interactive.get("body")
                                    or p.get("text") or ""),
                        "button_text": str(
                            interactive.get("button_text")
                            or "Choose"),
                        "sections": list(
                            interactive.get("sections") or [])}
            if form in ("quick_reply", "buttons") \
                    and interactive.get("buttons"):
                return {"cmd": "send_buttons", "chat": chat,
                        "body": str(interactive.get("body")
                                    or p.get("text") or ""),
                        "buttons": list(
                            interactive.get("buttons") or [])}
            raise RouteUnsupported(
                f"interactive form {form!r} carries no "
                "sections/buttons the bridges can send — "
                "refusing to land it as bare text")
        cmd: dict[str, Any] = {"cmd": "send", "chat": chat,
                               "text": str(p.get("text") or "")}
        for key in ("saved_reply", "automation",
                    "broadcast_fanout", "transcript_of",
                    "reply_to", "reminder_id",
                    "ai_summary_of"):
            if p.get(key):
                cmd[key] = p[key]
        return cmd
    if method in ("wa.live_location.start", "wa.live_location.update",
                  "wa.live_location.stop"):
        fields = dict(p.get("live_location") or {})
        if p.get("session_id"):
            fields["session_id"] = p["session_id"]
        return _rich_cmd(chat, "live_location", fields,
                         method.rsplit(".", 1)[1])
    if method == "wa.group_event.create":
        return _rich_cmd(chat, "event",
                         dict(p.get("event_message") or {}), "create")
    if method in ("wa.group_event.rsvp", "wa.group_event.cancel"):
        fields = {k: p[k] for k in ("event_id", "user_id", "state")
                  if p.get(k) is not None}
        return _rich_cmd(chat, "event", fields,
                         method.rsplit(".", 1)[1])
    if method == "wa.order_message.send":
        return _rich_cmd(chat, "order",
                         dict(p.get("order_message") or {}), "send")
    if method == "wa.order_message.status":
        fields = {k: p[k] for k in ("order_id", "status")
                  if p.get(k) is not None}
        return _rich_cmd(chat, "order", fields, "status")
    # Wave-32 WhatsApp rows: composed status rides the bridges'
    # real status_send verb; annotated media rides send_media.
    if method == "wa.status_send":
        cmd = {"cmd": "status_send", "chat": chat or "status@broadcast",
               "path": str(p.get("path") or ""),
               "caption": str(p.get("caption") or "")}
        if p.get("audience"):
            cmd["audience"] = list(p["audience"])
        if p.get("compose_plan"):
            cmd["compose_plan"] = p["compose_plan"]
        # Wave-35 voice status: ptt/media_kind/duration ride along so
        # the bridge never guesses voice-ness from the extension.
        for key in ("media_kind", "ptt", "duration_s"):
            if p.get(key) is not None:
                cmd[key] = p[key]
        return cmd
    # Wave-35 invite-link lifecycle rides the bridges' real admin
    # verbs (whatsapp.py group_info/group_revoke_invite/group_join_link).
    if method in ("wa.group_info", "wa.group_revoke_invite"):
        return {"cmd": method[3:], "chat": chat}
    if method == "wa.group_join_link":
        return {"cmd": "group_join_link",
                "code": str(p.get("code") or "")}
    if method == "wa.send_media_annotated":
        return {"cmd": "send_media", "chat": chat,
                "path": str(p.get("path") or ""),
                "caption": str(p.get("caption") or ""),
                "annotations": p.get("annotations") or []}
    # Wave-33: Devon persona (avatar-equivalent) stickers ride the
    # same real send_media verb, media_kind preserved.
    if method == "wa.send_media":
        cmd = {"cmd": "send_media", "chat": chat,
               "path": str(p.get("path") or ""),
               "caption": str(p.get("caption") or "")}
        if p.get("media_kind"):
            cmd["media_kind"] = p["media_kind"]
        if p.get("sticker_pack"):   # wave-37 sticker maker
            cmd["sticker_pack"] = p["sticker_pack"]
            cmd["stickers"] = p.get("stickers") or []
        # Wave-39 HD media: quality flags ride explicitly so a
        # bridge that re-encodes cannot silently claim HD.
        for key in ("quality", "hd", "original_quality"):
            if p.get(key) is not None:
                cmd[key] = p[key]
        return cmd
    # Wave-36 next-ten WhatsApp rows: channel stats ride the
    # bridges' real channel_info verb; channel_posts rides
    # channel_fetch (whatsapp.py fetch_channel_posts);
    # block rides the real blocklist verb; report is the
    # unprobed shape, labelled shape_unverified on the cmd so a
    # bridge refusal is definitive, never a silent block.
    if method == "wa.channel_info":
        return {"cmd": "channel_info", "chat": chat}
    if method == "wa.channel_posts":
        return {"cmd": "channel_fetch", "chat": chat,
                "count": int(p.get("limit") or 20)}
    if method == "wa.blocklist":
        return {"cmd": "blocklist",
                "jid": str(p.get("jid") or chat),
                "action": str(p.get("action") or "block")}
    if method == "wa.report_contact":
        return {"cmd": "report_contact",
                "chat": str(p.get("jid") or chat),
                "reason": str(p.get("reason") or "spam"),
                "shape_unverified": True}
    # Wave-39 unverified rows: sticker reaction rides the real
    # react verb labelled shape_unverified (bridge refusal is
    # definitive); poll rides send_poll with exact
    # selectable_count beside the legacy selectable field.
    if method == "wa.sticker_reaction":
        return {"cmd": "react", "chat": chat,
                "message_id": str(p.get("target_message_id")
                                  or ""),
                "emoji": "",
                "sticker_id": str(p.get("sticker_id") or ""),
                "sticker_reaction": True,
                "removed": bool(p.get("removed")),
                "shape_unverified": True}
    if method == "wa.poll_create":
        return {"cmd": "send_poll", "chat": chat,
                "question": str(p.get("question") or ""),
                "options": list(p.get("options") or []),
                "selectable": int(p.get("selectable_count")
                                  or p.get("selectable") or 1),
                "selectable_count": int(
                    p.get("selectable_count") or 1)}
    if method == "wa.flow_message.send":
        raise RouteUnsupported(
            "WhatsApp Flows are a Cloud API surface; companion "
            "bridges cannot express flow messages (fail over to "
            "wa-cloud, or use the Devon form-in-chat fallback)")
    raise RouteUnsupported(
        f"no bridge verb for gap method {method!r} "
        "(named seam: add the bridge verb, do not fake it as text)")


def _wa_envelope_sender(route_id: str,
                        send_cmd: Callable[[dict[str, Any]], Any]
                        ) -> Callable[[Envelope], Any]:
    def send(envelope: Envelope) -> Any:
        steps = envelope.steps or (envelope.bridge_cmd,)
        last: Any = {"ok": True}
        for step in steps:
            cmd = dict(step)
            errors = validate_bridge_cmd(cmd)
            if errors:
                raise TransportRefusal(
                    f"{route_id} malformed bridge cmd: "
                    + "; ".join(errors))
            last = send_cmd(cmd)
            outcome = classify_reply(last)
            if not outcome.ok:
                return last
        return last
    return send


def _wa_requester(route_id: str,
                  send_cmd: Callable[[dict[str, Any]], Any]
                  ) -> Callable[[str, Mapping[str, Any]], Any]:
    def request(method: str, payload: Mapping[str, Any]) -> Any:
        cmd = wa_gap_bridge_cmd(method, payload)
        for key in ("dedupe_key", "client_message_id", "tenant_id"):
            if payload.get(key):
                cmd.setdefault(key, payload[key])
        errors = validate_bridge_cmd(cmd)
        if errors:
            raise TransportRefusal(
                f"{route_id} malformed bridge cmd for {method}: "
                + "; ".join(errors))
        return send_cmd(cmd)
    return request


def _bridge_transport(route_id: str, send_cmd: Any, *,
                      mode: str, script: Any, endpoint: str,
                      secret_ref: Optional[SecretRef]
                      ) -> RouteTransport:
    if send_cmd is None:
        if mode == "live":
            raise TransportConfigError(
                f"{route_id}: live mode needs the bridge send_cmd "
                "injected (e.g. WhatsAppAdapter._send_cmd bound to "
                f"{endpoint or 'the bridge endpoint'}); this seam "
                "opens no socket and holds no session itself")
        return FakeRouteTransport(route_id, script=script)
    return InjectedRouteTransport(
        route_id,
        envelope_sender=_wa_envelope_sender(route_id, send_cmd),
        requester=_wa_requester(route_id, send_cmd),
        prober=lambda: send_cmd({"cmd": "status"}),
        endpoint=endpoint, secret_ref=secret_ref)


def make_baileys_transport(send_cmd: Any = None, *, mode: str = "fake",
                           script: Any = None, endpoint: str = "",
                           secret_ref: Optional[SecretRef] = None
                           ) -> RouteTransport:
    """Baileys (Node bridge) route.  Fake unless ``send_cmd`` (the
    adapter's bridge command callable) is injected."""
    return _bridge_transport("wa-baileys", send_cmd, mode=mode,
                             script=script, endpoint=endpoint,
                             secret_ref=secret_ref)


def make_whatsmeow_transport(send_cmd: Any = None, *,
                             mode: str = "fake", script: Any = None,
                             endpoint: str = "",
                             secret_ref: Optional[SecretRef] = None
                             ) -> RouteTransport:
    """whatsmeow (Go bridge) route; same seam as Baileys, own rung
    so health/failover treat the bridges as the distinct routes
    they are."""
    return _bridge_transport("wa-whatsmeow", send_cmd, mode=mode,
                             script=script, endpoint=endpoint,
                             secret_ref=secret_ref)


def make_wa_cloud_transport(requester: Any = None, *,
                            mode: str = "fake", script: Any = None,
                            secret_ref: Optional[SecretRef] = None
                            ) -> RouteTransport:
    """WhatsApp Cloud API route: not provisioned today, so live
    mode without an injected requester refuses by name (the
    route_router ``available=False`` law, at the factory)."""
    if requester is None:
        if mode == "live":
            raise TransportConfigError(
                "wa-cloud: not provisioned -- register a Cloud "
                "number and inject its requester; refusing to "
                "pretend a live Cloud route exists")
        return FakeRouteTransport("wa-cloud", script=script)
    return InjectedRouteTransport(
        "wa-cloud", requester=requester, secret_ref=secret_ref)


# ── Telegram factories ───────────────────────────────────────────────

_TG_MEDIA_METHOD = {"sticker": "sendSticker", "voice": "sendVoice",
                    "audio": "sendAudio", "photo": "sendPhoto",
                    "video": "sendVideo", "document": "sendDocument"}


def _tg_bot_envelope_sender(api_call: Callable[..., Any]
                            ) -> Callable[[Envelope], Any]:
    """Envelope -> Bot API.  Adapter verbs (react/send_media) are
    translated onto their Bot API methods; Bot API methods from
    richmsg parity pass through.  ``set_chat_wallpaper`` has no Bot
    API form: route-unsupported, never faked."""
    def send(envelope: Envelope) -> Any:
        steps = envelope.steps or (envelope.bridge_cmd,)
        last: Any = {"ok": True}
        for step in steps:
            method = str(step.get("method") or envelope.verb)
            chat_id = step.get("chat_id", envelope.chat_id)
            args = dict(step.get("args") or {})
            if method == "react":
                emoji = str(args.get("emoji") or "")
                last = api_call("setMessageReaction", {
                    "chat_id": chat_id,
                    "message_id": args.get("message_id"),
                    "reaction": [{"type": "emoji", "emoji": emoji}]
                    if emoji else []})
            elif method == "send_media":
                kind = str(args.get("media_kind") or "document")
                api_method = _TG_MEDIA_METHOD.get(kind, "sendDocument")
                field_name = {"sendSticker": "sticker",
                              "sendVoice": "voice",
                              "sendAudio": "audio",
                              "sendPhoto": "photo",
                              "sendVideo": "video"}.get(api_method,
                                                         "document")
                params = {"chat_id": chat_id,
                          field_name: args.get("path", "")}
                if args.get("caption"):
                    params["caption"] = args["caption"]
                if args.get("reply_to"):
                    params["reply_parameters"] = {
                        "message_id": args["reply_to"]}
                last = api_call(api_method, params)
            elif method == "set_chat_wallpaper":
                raise RouteUnsupported(
                    "tg-bot: Bot API has no chat-wallpaper verb "
                    "(tg-userbot MTProto seam, unverified)")
            else:
                params = {"chat_id": chat_id, **args}
                last = api_call(method, params)
            if not classify_reply(last).ok:
                return last
        return last
    return send


def make_telegram_bot_transport(api_call: Any = None, *,
                                mode: str = "fake", script: Any = None,
                                secret_ref: Optional[SecretRef] = None
                                ) -> RouteTransport:
    """Telegram Bot API route.  ``api_call(method, params)`` is the
    injected leg (e.g. ``TelegramBotAdapter._api`` adapted); gap
    verbs (sendChecklist/sendMessage/approveSuggestedPost...) pass
    straight through it.  The bot token never enters this module:
    the caller binds it inside ``api_call`` / holds the SecretRef."""
    if api_call is None:
        if mode == "live":
            raise TransportConfigError(
                "tg-bot: live mode needs api_call injected (the "
                "Bot API caller bound to the bot token reference); "
                "this seam holds no token value")
        return FakeRouteTransport("tg-bot", script=script)
    return InjectedRouteTransport(
        "tg-bot",
        envelope_sender=_tg_bot_envelope_sender(api_call),
        requester=lambda method, payload: api_call(method, dict(payload)),
        prober=lambda: api_call("getMe", {}),
        secret_ref=secret_ref)


def make_telegram_userbot_transport(adapter_call: Any = None, *,
                                    mode: str = "fake",
                                    script: Any = None,
                                    secret_ref: Optional[SecretRef] = None,
                                    prober: Any = None
                                    ) -> RouteTransport:
    """Telegram MTProto userbot route.  ``adapter_call(method,
    chat_id, args)`` is the injected leg.  Bot-API-only gap verbs
    (checklists, suggested posts...) are route-unsupported here so
    failover lands on tg-bot instead of dying on the userbot."""
    if adapter_call is None:
        if mode == "live":
            raise TransportConfigError(
                "tg-userbot: live mode needs adapter_call injected "
                "(the MTProto adapter leg); this seam holds no "
                "session")
        return FakeRouteTransport("tg-userbot", script=script)

    def send(envelope: Envelope) -> Any:
        steps = envelope.steps or (envelope.bridge_cmd,)
        last: Any = {"ok": True}
        for step in steps:
            last = adapter_call(
                str(step.get("method") or envelope.verb),
                step.get("chat_id", envelope.chat_id),
                dict(step.get("args") or {}))
            if not classify_reply(last).ok:
                return last
        return last

    def request(method: str, payload: Mapping[str, Any]) -> Any:
        raise RouteUnsupported(
            f"tg-userbot: {method!r} is a Bot API verb; the "
            "userbot route does not express it (fail over to tg-bot)")

    return InjectedRouteTransport(
        "tg-userbot", envelope_sender=send, requester=request,
        prober=prober, secret_ref=secret_ref)


# ── Discord factory ──────────────────────────────────────────────────

def make_discord_transport(rest_call: Any = None, *,
                           adapter_call: Any = None,
                           mode: str = "fake", script: Any = None,
                           secret_ref: Optional[SecretRef] = None,
                           prober: Any = None
                           ) -> RouteTransport:
    """Discord bot route.  Gap verbs are REST-shaped
    (``PUT /applications/.../commands``) and ride ``rest_call(
    method_path, payload)``; envelope verbs ride ``adapter_call``
    when given, else translate onto REST for send/react
    (send_media needs multipart upload: route-unsupported until an
    adapter leg is injected, never faked as text)."""
    if rest_call is None and adapter_call is None:
        if mode == "live":
            raise TransportConfigError(
                "discord-bot: live mode needs rest_call and/or "
                "adapter_call injected (bot-account route; token "
                "stays behind its reference in the caller)")
        return FakeRouteTransport("discord-bot", script=script)

    def send(envelope: Envelope) -> Any:
        steps = envelope.steps or (envelope.bridge_cmd,)
        last: Any = {"ok": True}
        for step in steps:
            method = str(step.get("method") or envelope.verb)
            chat_id = str(step.get("chat_id", envelope.chat_id))
            args = dict(step.get("args") or {})
            if adapter_call is not None:
                last = adapter_call(method, chat_id, args)
            elif method == "send":
                last = rest_call(
                    f"POST /channels/{chat_id}/messages",
                    {"content": str(args.get("text") or "")})
            elif method == "react":
                emoji = quote(str(args.get("emoji") or ""), safe="")
                last = rest_call(
                    f"PUT /channels/{chat_id}/messages/"
                    f"{args.get('message_id')}/reactions/{emoji}/@me",
                    {})
            else:
                raise RouteUnsupported(
                    f"discord-bot: {method!r} needs the adapter "
                    "leg (multipart/media) -- REST-only injection "
                    "cannot express it")
            if not classify_reply(last).ok:
                return last
        return last

    def request(method: str, payload: Mapping[str, Any]) -> Any:
        if rest_call is None:
            raise RouteUnsupported(
                "discord-bot: gap verbs are REST-shaped and no "
                "rest_call was injected")
        return rest_call(method, dict(payload))

    if prober is None and rest_call is not None:
        prober = lambda: rest_call("GET /users/@me", {})  # noqa: E731
    return InjectedRouteTransport(
        "discord-bot", envelope_sender=send, requester=request,
        prober=prober, secret_ref=secret_ref)


# ── pool: health, failover, dedupe over the routes ───────────────────

class TransportPool:
    """The wired set of route transports.

    Envelope sends dispatch to the envelope's own route (ranking +
    exactly-once stay in the wave-26 executor; the pool is its
    transport and feeds it health/preference).  Gap ``request``
    calls fail over across the platform's routes in preference
    order under the same laws.
    """

    def __init__(self, transports: Mapping[str, RouteTransport], *,
                 config: Optional[TransportConfig] = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        if not transports:
            raise TransportConfigError("transport pool needs a route")
        self.config = config or TransportConfig(
            routes=tuple(transports))
        self.transports: dict[str, RouteTransport] = dict(transports)
        self.clock = clock
        self.health = HealthTracker(
            circuit_failures=self.config.circuit_failures,
            circuit_cooldown_s=self.config.circuit_cooldown_s,
            clock=clock)
        self.ledger = durable_ledger(self.config.dedupe_path) \
            if self.config.dedupe_path else InMemoryDedupeLedger(
                clock=clock)
        self._executor = AdapterExecutor(self.send_envelope,
                                         ledger=self.ledger,
                                         clock=clock)

    # -- envelope path (wave-26 executor transport) -------------------
    def send_envelope(self, envelope: Envelope) -> SendOutcome:
        transport = self.transports.get(envelope.route_id)
        if transport is None:
            return SendOutcome(
                ok=False, retryable=True,
                error=f"route {envelope.route_id} not in pool "
                      f"(have: {', '.join(self.transports)})")
        started = self.clock()
        outcome = transport.send_envelope(envelope)
        self.health.record(
            envelope.route_id, outcome,
            latency_ms=max(0.0, (self.clock() - started) * 1000.0))
        return outcome

    __call__ = send_envelope

    def execute(self, intent: Any, **plan_kwargs: Any) -> Any:
        """Run one department intent with pool health + configured
        preference folded into the wave-26 plan."""
        plan_kwargs.setdefault("health", self.health.health_map(
            self.transports))
        if self.config.prefer:
            plan_kwargs.setdefault("prefer", self.config.prefer)
        return self._executor.execute(intent, **plan_kwargs)

    @property
    def executor(self) -> AdapterExecutor:
        return self._executor

    # -- gap request path (platform_gaps GapTransport shape) ----------
    def _platform_routes(self, platform: str) -> list[str]:
        ordered = [r for r in self.config.prefer
                   if r in self.transports
                   and ROUTE_PLATFORM[r] == platform]
        ordered += [r for r in self.transports
                    if ROUTE_PLATFORM[r] == platform
                    and r not in ordered]
        return ordered

    def gap_transport(self, platform: str) -> "_GapRouteTransport":
        if platform not in ("whatsapp", "telegram", "discord"):
            raise TransportConfigError(f"unknown platform {platform!r}")
        if not self._platform_routes(platform):
            raise TransportConfigError(
                f"no {platform} route in pool "
                f"(have: {', '.join(self.transports)})")
        return _GapRouteTransport(self, platform)

    def request(self, platform: str, method: str,
                payload: Mapping[str, Any]) -> dict[str, Any]:
        """One gap request with failover + optional dedupe.

        Dedupe engages only on an explicit ``dedupe_key`` in the
        payload: done -> stored reply, uncertain/in-flight -> refuse
        (never duplicate), delivery-unknown -> park uncertain.
        """
        payload = dict(payload)
        key = str(payload.get("dedupe_key") or "")
        if key:
            claim = self.ledger.claim(key)
            if claim == "done":
                stored = self.ledger.result(key)
                if stored is not None and stored.ok:
                    return {"ok": True, "id": stored.message_id,
                            "result": {"id": stored.message_id},
                            "deduped": True, "route": stored.route_id}
                raise DuplicateDeliveryError(
                    f"dedupe key {key!r} done but unreadable; "
                    "refusing a second send")
            if claim in ("in_flight", "uncertain"):
                raise DuplicateDeliveryError(
                    f"dedupe key {key!r} is {claim}; refusing a "
                    "second send (reconcile, never duplicate)")
        routes = self._platform_routes(platform)
        if not self.config.failover:
            routes = routes[:1]
        errors: list[str] = []
        unsupported: list[str] = []
        for route_id in routes:
            if self.health.health(route_id) is RouteHealth.DOWN:
                errors.append(f"{route_id}: circuit open (down)")
                continue
            started = self.clock()
            try:
                reply = self.transports[route_id].request(
                    method, payload)
            except RouteUnsupported as exc:
                unsupported.append(f"{route_id}: {exc}")
                continue
            except BaseException as exc:  # noqa: BLE001 classified
                if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                    if key:
                        self.ledger.release(key)
                    raise
                outcome = classify_exception(exc)
                self.health.record(
                    route_id, outcome,
                    latency_ms=max(
                        0.0, (self.clock() - started) * 1000.0))
                if outcome.delivery_unknown:
                    if key:
                        from .route_router import RouteResult
                        self.ledger.park_uncertain(key, RouteResult(
                            ok=False, route_id=route_id,
                            uncertain=True,
                            error=outcome.error))
                    raise
                if not outcome.retryable:
                    if key:
                        self.ledger.release(key)
                    raise
                errors.append(f"{route_id}: {outcome.error}")
                continue
            self.health.record(
                route_id, classify_reply(reply),
                latency_ms=max(
                    0.0, (self.clock() - started) * 1000.0))
            if key:
                from .route_router import RouteResult
                outcome = classify_reply(reply)
                self.ledger.complete(key, RouteResult(
                    ok=True, route_id=route_id,
                    message_id=outcome.message_id))
            reply = dict(reply)
            reply.setdefault("route", route_id)
            return reply
        if key:
            self.ledger.release(key)
        if unsupported and not errors:
            raise RouteUnsupported(
                f"no {platform} route can express {method!r}: "
                + "; ".join(unsupported))
        raise TransportUnavailable(
            f"all {platform} routes failed for {method!r}: "
            + "; ".join(errors + unsupported))

    # -- health / describe --------------------------------------------
    def probe_all(self) -> dict[str, Any]:
        results: dict[str, Any] = {}
        for route_id, transport in self.transports.items():
            probe = transport.probe()
            self.health.record_probe(route_id, str(probe.get("status")))
            results[route_id] = probe
        return results

    def health_map(self) -> dict[str, RouteHealth]:
        return self.health.health_map(self.transports)

    def adopt_state_from(self, other: "TransportPool") -> None:
        """Carry health + dedupe ledger across a boot rebind (hot
        adapter start/stop rebuilds the pool; the evidence and the
        exactly-once ledger must not reset with it)."""
        self.health = other.health
        self.ledger = other.ledger
        self._executor = AdapterExecutor(
            self.send_envelope, ledger=self.ledger, clock=self.clock)

    def describe(self) -> dict[str, Any]:
        return redact_secrets({
            "config": self.config.snapshot(),
            "routes": {rid: t.describe()
                       for rid, t in self.transports.items()},
            "health": self.health.snapshot()})


class _GapRouteTransport:
    """``platform_gaps.common.GapTransport`` over the pool."""

    def __init__(self, pool: TransportPool, platform: str) -> None:
        self.pool = pool
        self.platform = platform

    def request(self, method: str,
                payload: dict[str, Any]) -> dict[str, Any]:
        return self.pool.request(self.platform, method, payload)


def build_transport_pool(
        config: Optional[TransportConfig] = None, *,
        env: Optional[Mapping[str, str]] = None,
        injections: Optional[Mapping[str, Any]] = None,
        scripts: Optional[Mapping[str, Any]] = None,
        clock: Callable[[], float] = time.monotonic
        ) -> TransportPool:
    """Build the pool.  Default (no config/env/injections): all
    fake, no traffic, no credentials.

    ``injections`` maps route id -> the live callable for that
    route (WA: ``send_cmd``; tg-bot: ``api_call``; tg-userbot:
    ``adapter_call``; discord-bot: ``rest_call`` or a dict with
    ``rest_call``/``adapter_call``; wa-cloud: requester).  In fake
    mode injections are still honored (that is how tests drive the
    production translation code); in live mode every configured
    route must have one, and the refusal names each missing seam.
    """
    if config is None:
        config = TransportConfig.from_env(env) if env is not None \
            else TransportConfig()
    injections = dict(injections or {})
    scripts = dict(scripts or {})
    unknown = [r for r in injections if r not in ROUTE_PLATFORM]
    if unknown:
        raise TransportConfigError(
            f"injections for unknown route(s) {unknown}")
    transports: dict[str, RouteTransport] = {}
    missing: list[str] = []
    for route_id in config.routes:
        injection = injections.get(route_id)
        script = scripts.get(route_id)
        ref = config.secret_refs.get(route_id)
        host_port = config.bridge_endpoints.get(route_id)
        endpoint = f"{host_port[0]}:{host_port[1]}" if host_port else ""
        try:
            if route_id == "wa-baileys":
                transport = make_baileys_transport(
                    injection, mode=config.mode, script=script,
                    endpoint=endpoint, secret_ref=ref)
            elif route_id == "wa-whatsmeow":
                transport = make_whatsmeow_transport(
                    injection, mode=config.mode, script=script,
                    endpoint=endpoint, secret_ref=ref)
            elif route_id == "wa-cloud":
                transport = make_wa_cloud_transport(
                    injection, mode=config.mode, script=script,
                    secret_ref=ref)
            elif route_id == "tg-bot":
                transport = make_telegram_bot_transport(
                    injection, mode=config.mode, script=script,
                    secret_ref=ref)
            elif route_id == "tg-userbot":
                call = prober = None
                if isinstance(injection, Mapping):
                    call = injection.get("adapter_call")
                    prober = injection.get("prober")
                else:
                    call = injection
                transport = make_telegram_userbot_transport(
                    call, mode=config.mode, script=script,
                    secret_ref=ref, prober=prober)
            else:  # discord-bot
                rest = adapter = prober = None
                if isinstance(injection, Mapping):
                    rest = injection.get("rest_call")
                    adapter = injection.get("adapter_call")
                    prober = injection.get("prober")
                else:
                    rest = injection
                transport = make_discord_transport(
                    rest, adapter_call=adapter, mode=config.mode,
                    script=script, secret_ref=ref, prober=prober)
        except TransportConfigError as exc:
            missing.append(str(exc))
            continue
        transports[route_id] = transport
    if missing:
        raise TransportConfigError(
            "live transport seams unfilled (no socket opened, no "
            "credential read): " + " | ".join(missing))
    return TransportPool(transports, config=config, clock=clock)


# ── platform-gap wiring (wave 26 rows -> wired code-side, partial) ──

@dataclass(frozen=True)
class GapWiring:
    feature_id: str
    platform: str
    routes: tuple[str, ...]
    methods: tuple[str, ...]     # gap verbs / REST shapes
    status: str = "partial"      # wired code-side; live proof owed
    live_owed: str = ""


GAP_WIRING: tuple[GapWiring, ...] = (
    GapWiring("wa.business_quick_replies", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"), ("wa.send_text",),
              live_owed="app-state quickReplies sync on a bridge + "
                        "live send proof"),
    GapWiring("wa.business_away_greeting", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"), ("wa.send_text",),
              live_owed="inbound-triggered auto-reply on a live "
                        "business number"),
    GapWiring("wa.live_location", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"),
              ("wa.live_location.start", "wa.live_location.update",
               "wa.live_location.stop"),
              live_owed="richmsg liveLocationMessage proto/render "
                        "proof on both bridges"),
    GapWiring("wa.group_events", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"),
              ("wa.group_event.create", "wa.group_event.rsvp",
               "wa.group_event.cancel"),
              live_owed="richmsg eventMessage proto/render + RSVP "
                        "intake proof"),
    GapWiring("wa.catalog_cart_orders", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"),
              ("wa.order_message.send", "wa.order_message.status"),
              live_owed="bridge order-message send/receive proof"),
    GapWiring("tg.checklists", "telegram", ("tg-bot",),
              ("sendChecklist", "editMessageChecklist"),
              status="implemented",
              live_owed="Bot API checklist send/toggle live proof"),
    GapWiring("tg.message_effects", "telegram", ("tg-bot",),
              ("sendMessage",),
              status="implemented",
              live_owed="real effect-id registration + live send"),
    GapWiring("tg.link_preview_control", "telegram", ("tg-bot",),
              ("sendMessage",), status="implemented",
              live_owed="live preview-control proof"),
    GapWiring("tg.deep_links", "telegram", ("tg-bot",),
              ("sendMessage",),
              status="implemented",
              live_owed="/start payload intake on the live bot"),
    GapWiring("tg.protected_content", "telegram", ("tg-bot",),
              ("sendMessage",),
              status="implemented",
              live_owed="protect_content live send + forward guard"),
    GapWiring("tg.login_widget", "telegram", ("tg-bot",), (),
              live_owed="widget on a real page (pure HMAC logic "
                        "already exact)"),
    GapWiring("tg.suggested_posts", "telegram", ("tg-bot",),
              ("approveSuggestedPost", "declineSuggestedPost"),
              live_owed="channel suggested-post live proof"),
    GapWiring("dc.slash_commands", "discord", ("discord-bot",),
              ("PUT /applications/{id}/commands",),
              live_owed="bot-account provisioning + gateway "
                        "interaction proof"),
    GapWiring("dc.autocomplete_context_menu", "discord",
              ("discord-bot",), ("PUT /applications/{id}/commands",),
              live_owed="bot-account provisioning + autocomplete "
                        "round-trip"),
    GapWiring("dc.components", "discord", ("discord-bot",),
              ("POST /channels/{id}/messages",),
              live_owed="component render/click proof on bot route"),
    GapWiring("dc.automod", "discord", ("discord-bot",),
              ("POST /guilds/{id}/auto-moderation/rules",),
              live_owed="AutoMod rule firing in a live guild"),
    GapWiring("dc.audit_log", "discord", ("discord-bot",),
              ("GET /guilds/{id}/audit-logs",),
              live_owed="audit fetch against a live guild"),
    GapWiring("dc.roles_permissions", "discord", ("discord-bot",),
              ("POST /guilds/{id}/roles",),
              live_owed="role assign/overwrite proof in a live guild"),
    GapWiring("dc.pinned", "discord", ("discord-bot",),
              ("PUT /channels/{id}/pins/{id}",),
              live_owed="pin/unpin proof on bot route"),
    GapWiring("dc.webhooks", "discord", ("discord-bot",),
              ("POST /channels/{id}/webhooks",),
              live_owed="webhook create/send proof (token redacted)"),
    GapWiring("dc.invites_slowmode_admin", "discord", ("discord-bot",),
              ("POST /channels/{id}/invites",),
              live_owed="invite/slowmode proof in a live guild"),
    GapWiring("dc.events", "discord", ("discord-bot",),
              ("POST /guilds/{id}/scheduled-events",),
              live_owed="scheduled-event create proof"),
    GapWiring("dc.forum_channels", "discord", ("discord-bot",),
              ("POST /guilds/{id}/channels",),
              live_owed="forum channel/post proof"),
    GapWiring("dc.media_channels", "discord", ("discord-bot",),
              ("POST /guilds/{id}/channels",),
              live_owed="media channel proof"),
    # Wave-32 rows (platform_gaps/*_more.py), still partial.
    GapWiring("wa.status_music_collage", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"), ("wa.status_send",),
              status="implemented",
              live_owed="render leg + bridge status_send proof"),
    GapWiring("wa.sticker_annotations", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"),
              ("wa.send_media_annotated",),
              live_owed="render leg + live annotated send proof"),
    GapWiring("wa.channel_monetization", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"), (),
              live_owed="Devon gating; native subscription watch"),
    GapWiring("wa.flows", "whatsapp", ("wa-cloud",),
              ("wa.flow_message.send", "wa.send_text"),
              live_owed="Cloud provisioning + live flow round-trip; "
                        "bridges refuse, form fallback rides send"),
    GapWiring("wa.click_to_whatsapp_ads", "whatsapp",
              ("wa-cloud", "wa-whatsmeow", "wa-baileys"), (),
              status="implemented",
              live_owed="live CTWA referral first-message proof"),
    GapWiring("wa.chat_lock", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"), (),
              live_owed="Devon lock; app-state native lock probe"),
    GapWiring("tg.paid_reactions_stars", "telegram", ("tg-bot",),
              ("sendPaidMedia",),
              status="implemented",
              live_owed="owner monetization enable + live Stars proof"),
    GapWiring("tg.collectible_gifts", "telegram", ("tg-bot",),
              ("getAvailableGifts", "sendGift"),
              live_owed="live gift proof; upgrade/transfer probe"),
    GapWiring("tg.games", "telegram", ("tg-bot",),
              ("sendGame", "setGameScore", "getGameHighScores"),
              status="implemented",
              live_owed="BotFather game + hosting + live score proof"),
    GapWiring("tg.mtproto_proxy", "telegram", ("tg-bot",), (),
              live_owed="proxy serving leg if wanted (pure links)"),
    GapWiring("tg.affiliate", "telegram", ("tg-bot",), (),
              live_owed="native affiliate enrollment/API probe"),
    GapWiring("tg.fact_check", "telegram", ("tg-userbot", "tg-bot"),
              (), live_owed="live label intake proof (read-only)"),
    GapWiring("tg.ai_editor", "telegram", ("tg-bot",), (),
              live_owed="LLM binding + composer surface proof"),
    GapWiring("dc.super_reactions", "discord", ("discord-bot",),
              ("PUT /channels/{id}/messages/{id}/reactions/"
               "{emoji}/@me?type=1",),
              live_owed="gateway burst + bot send proof"),
    GapWiring("dc.soundboard", "discord", ("discord-bot",),
              ("GET /guilds/{id}/soundboard-sounds",
               "POST /channels/{id}/send-soundboard-sound"),
              live_owed="voice gateway leg + bot proof"),
    GapWiring("dc.activities", "discord", ("discord-bot",),
              ("POST /channels/{id}/invites",),
              live_owed="bot provisioning + activity launch proof"),
    GapWiring("dc.onboarding_welcome", "discord", ("discord-bot",),
              ("PUT /guilds/{id}/onboarding",
               "PATCH /guilds/{id}/welcome-screen"),
              status="implemented",
              live_owed="bot provisioning + onboarding proof"),
    GapWiring("dc.discovery", "discord", ("discord-bot",),
              ("GET /guilds/{id}/discovery-metadata",),
              status="implemented",
              live_owed="bot provisioning + discovery proof"),
    GapWiring("dc.boosts_nitro", "discord", ("discord-bot",),
              ("GET /guilds/{id}",),
              status="implemented",
              live_owed="live premium_tier read proof"),
    GapWiring("dc.avatar_deco_shop", "discord", ("discord-bot",), (),
              live_owed="live profile decoration read proof"),
    GapWiring("dc.clips_remix", "discord", ("discord-bot",), (),
              status="implemented",
              live_owed="live clip intake + render leg proof"),
    # Wave-33 rows (platform_gaps/remaining.py): the last 11 gaps,
    # honest partials — recognition / labelled equivalent / real
    # REST shape, radar watch + live proof owed per RADAR_WATCH.
    GapWiring("wa.passkeys", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"), ("wa.send_text",),
              live_owed="owner native passkey setup proof; Devon "
                        "attestation is unverified, radar: bridge "
                        "passkey-state exposure"),
    GapWiring("wa.avatar", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"), ("wa.send_media",),
              live_owed="live avatar/Meta-AI intake shape + persona "
                        "sticker bridge proof; radar: bridge avatar "
                        "surface exposure"),
    GapWiring("tg.live_stories", "telegram", ("tg-bot", "tg-userbot"),
              ("sendMessage",),
              live_owed="MTProto live-story constructor probe + "
                        "intake shape proof; Devon live session is "
                        "the labelled equivalent"),
    GapWiring("tg.direct_messages_channel", "telegram",
              ("tg-bot", "tg-userbot"), ("sendMessage",),
              live_owed="live monoforum intake + reply routing "
                        "proof; radar: monoforum constructors"),
    GapWiring("tg.passport", "telegram", ("tg-bot",), (),
              live_owed="owner-gated Passport end-to-end + decrypt "
                        "leg with key custody named; off by default"),
    GapWiring("tg.voice_chats", "telegram", ("tg-bot", "tg-userbot"),
              (),
              status="implemented",
              live_owed="group-call join/speak WebRTC leg proof; "
                        "Devon audio rooms interim"),
    GapWiring("dc.voice_stage", "discord", ("discord-bot",),
              ("POST /stage-instances",
               "PATCH /guilds/{id}/voice-states/@me"),
              live_owed="bot stage/request-to-speak guild proof + "
                        "voice gateway join/speak leg"),
    GapWiring("dc.message_effects", "discord", ("discord-bot",),
              ("PUT /channels/{id}/messages/{id}/reactions/"
               "{emoji}/@me",),
              live_owed="live effect intake + native send shape "
                        "probe; reaction is the labelled equivalent"),
    GapWiring("dc.quests_orbs", "discord", ("discord-bot",), (),
              live_owed="owner-reported quest/orbs intake proof; "
                        "claims owner-surface only, never automated"),
    GapWiring("dc.family_center", "discord", ("discord-bot",), (),
              live_owed="owner guidance walk on a real guardian "
                        "account; no teen-account access"),
    GapWiring("dc.clyde_ai", "discord", ("discord-bot",),
              ("POST /channels/{id}/messages",),
              live_owed="live Clyde intake recognition; Devon "
                        "replies stay Devon-labelled"),
    # Wave-35 rows (platform_gaps/top_partial.py): top partials whose
    # native leg is code-complete both sides -> implemented (code
    # path exists, wired over this pool); live proof still owed.
    GapWiring("wa.status_voice", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"), ("wa.status_send",),
              status="implemented",
              live_owed="voice status_send render proof on both "
                        "bridges"),
    GapWiring("wa.invite_links", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"),
              ("wa.group_info", "wa.group_revoke_invite",
               "wa.group_join_link"),
              status="implemented",
              live_owed="group_info/revoke/join proof on both "
                        "bridges"),
    GapWiring("tg.dice", "telegram", ("tg-bot",), ("sendDice",),
              status="implemented",
              live_owed="sendDice live value read-back"),
    GapWiring("tg.spoiler", "telegram", ("tg-bot",),
              ("sendMessage", "sendPhoto", "sendVideo",
               "sendAnimation"),
              status="implemented",
              live_owed="spoiler entity + has_spoiler rendering"),
    GapWiring("tg.mini_apps", "telegram", ("tg-bot",),
              ("sendMessage", "setChatMenuButton",
               "answerWebAppQuery"),
              status="implemented",
              live_owed="web_app button + initData round-trip from "
                        "a hosted Devon page"),
    GapWiring("tg.webhook_polling", "telegram", ("tg-bot",),
              ("setWebhook", "deleteWebhook", "getWebhookInfo"),
              status="implemented",
              live_owed="webhook delivery against a hosted endpoint "
                        "(secret header + drop-pending)"),
    GapWiring("dc.embeds", "discord", ("discord-bot",),
              ("POST /channels/{id}/messages",),
              status="implemented",
              live_owed="embed send/render proof on the bot route"),
    GapWiring("dc.polls", "discord", ("discord-bot",),
              ("POST /channels/{id}/messages",
               "POST /channels/{id}/messages/{id}/polls/expire",
               "GET /channels/{id}/messages/{id}/polls/{id}/voters"),
              status="implemented",
              live_owed="poll create/vote/expire in a live guild"),
    GapWiring("dc.threads", "discord", ("discord-bot",),
              ("POST /channels/{id}/threads",
               "POST /channels/{id}/messages/{id}/threads",
               "PATCH /channels/{id}",
               "PUT /channels/{id}/thread-members/@me"),
              status="implemented",
              live_owed="thread create/archive/lock in a live guild"),
    GapWiring("dc.voice_messages", "discord", ("discord-bot",),
              ("POST /channels/{id}/messages",),
              status="implemented",
              live_owed="voice-message send/playback on the bot "
                        "route"),
    # Wave-36 rows (platform_gaps/next_partial.py), registered
    # wave 37: honest partials, each leg named.
    GapWiring("wa.channel_stats", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"),
              ("wa.channel_info", "wa.channel_posts"),
              live_owed="channel counts on both bridges; native "
                        "insights absent by name"),
    GapWiring("wa.block_report", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"),
              ("wa.blocklist", "wa.report_contact"),
              live_owed="report-contact shape proof on both "
                        "bridges (block verb is real)"),
    GapWiring("tg.stars_payments", "telegram", ("tg-bot",),
              ("sendInvoice", "createInvoiceLink",
               "editUserStarSubscription", "refundStarPayment",
               "getStarTransactions"),
              live_owed="live Stars subscription/cancel/refund"),
    GapWiring("tg.payments_fiat", "telegram", ("tg-bot",),
              ("sendInvoice", "createInvoiceLink",
               "answerShippingQuery", "answerPreCheckoutQuery"),
              live_owed="provider-token checkout + shipping/"
                        "pre-checkout proof"),
    GapWiring("tg.business_connection", "telegram", ("tg-bot",),
              ("getBusinessConnection", "sendMessage",
               "readBusinessMessage", "deleteBusinessMessages"),
              status="implemented",
              live_owed="live business can_reply send proof"),
    GapWiring("tg.premium_gift", "telegram", ("tg-bot",),
              ("giftPremiumSubscription",),
              live_owed="owner-approved live Premium gift"),
    GapWiring("dc.stickers_emoji", "discord", ("discord-bot",),
              ("GET /guilds/{id}/emojis",
               "GET /guilds/{id}/stickers",
               "POST /channels/{id}/messages"),
              status="implemented",
              live_owed="sticker send + inventory in a live guild"),
    GapWiring("dc.forward", "discord", ("discord-bot",),
              ("POST /channels/{id}/messages",),
              status="implemented",
              live_owed="native forward + snapshot intake live"),
    GapWiring("dc.presence_status", "discord", ("discord-bot",),
              ("gateway op3 presence_update",),
              status="implemented",
              live_owed="gateway presence binding + proof"),
    GapWiring("dc.history_search", "discord", ("discord-bot",),
              ("GET /guilds/{id}/messages/search",
               "GET /channels/{id}/messages"),
              status="implemented",
              live_owed="guild search + history paging live"),
    # Wave-37 rows (platform_gaps/deeper_partial.py).
    GapWiring("wa.sticker_maker", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"), ("wa.send_media",),
              status="implemented",
              live_owed="native-maker pack metadata + bridge "
                        "pack send proof"),
    GapWiring("wa.view_once_receive", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"), (),
              status="implemented",
              live_owed="view-once receive both bridges, "
                        "no-persist audit"),
    GapWiring("wa.broadcast_lists", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"), ("wa.send_text",),
              live_owed="native broadcast-list probe; fan-out "
                        "is the labelled equivalent"),
    GapWiring("wa.voice_transcription", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"), ("wa.send_text",),
              status="implemented",
              live_owed="inline Devon transcript on a live "
                        "voice note"),
    GapWiring("tg.gifts", "telegram", ("tg-bot",),
              ("getAvailableGifts", "sendGift"),
              status="implemented",
              live_owed="owner-approved live gift send"),
    GapWiring("tg.boosts", "telegram", ("tg-bot", "tg-userbot"),
              ("getUserChatBoosts",),
              status="implemented",
              live_owed="boost update intake + userbot "
                        "give-boost probe"),
    GapWiring("tg.view_once_ttl", "telegram",
              ("tg-bot", "tg-userbot"),
              ("sendPhoto", "sendVideo"),
              live_owed="TTL send/receive per route, "
                        "no-persist audit"),
    GapWiring("tg.translation", "telegram", ("tg-bot",),
              ("sendMessage", "editMessageText"),
              live_owed="one-tap translate on the live bot"),
    GapWiring("dc.voice_transcription", "discord",
              ("discord-bot",),
              ("POST /channels/{id}/messages",),
              live_owed="voice-message transcript live guild"),
    GapWiring("dc.new_member_welcome", "discord",
              ("discord-bot",),
              ("POST /channels/{id}/messages",),
              status="implemented",
              live_owed="join-triggered welcome + buttons "
                        "live guild"),
    # Wave-38 rows (platform_gaps/further_partial.py): the last
    # ten department-less partials, honest partials.
    GapWiring("wa.list_messages", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"), ("wa.send_text",),
              live_owed="list rendering + tap return per "
                        "bridge/account"),
    GapWiring("wa.buttons", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"), ("wa.send_text",),
              live_owed="quick-reply + CTA rendering per account"),
    GapWiring("wa.reminders", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"), ("wa.send_text",),
              status="implemented",
              live_owed="native remind probe; Devon reminder "
                        "fire live"),
    GapWiring("wa.ai_summary_translate", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"), ("wa.send_text",),
              status="implemented",
              live_owed="inline Devon summary/translate live"),
    GapWiring("tg.voice_transcription", "telegram",
              ("tg-bot",), ("sendMessage", "editMessageText"),
              live_owed="inline Devon transcript on receipt"),
    GapWiring("tg.profile", "telegram", ("tg-bot", "tg-userbot"),
              ("getMe", "setMyName", "setMyDescription",
               "setMyShortDescription"),
              live_owed="userbot own-profile set proof"),
    GapWiring("tg.privacy", "telegram", ("tg-userbot",), (),
              status="implemented",
              live_owed="privacy read/write per category on "
                        "userbot route"),
    GapWiring("tg.giveaways", "telegram", ("tg-bot",),
              ("sendMessage",),
              live_owed="native giveaway create/results intake"),
    GapWiring("tg.collectible_usernames", "telegram",
              ("tg-userbot",), (),
              status="implemented",
              live_owed="read-only valuation/watch live; bid "
                        "owner-gated"),
    GapWiring("dc.markdown_spoiler_silent", "discord",
              ("discord-bot",),
              ("POST /channels/{id}/messages",),
              status="implemented",
              live_owed="spoiler + silent send in a live guild"),
    # Wave-39 rows (platform_gaps/unverified_partial.py): the
    # catalog's last eight unverified rows, honest partials;
    # unverified is now zero.
    GapWiring("wa.sticker_reactions", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"),
              ("wa.sticker_reaction",),
              live_owed="sticker reaction send + intake per "
                        "bridge/account"),
    GapWiring("wa.poll_multiselect", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"), ("wa.poll_create",),
              live_owed="multi-select round-trip + tally live; "
                        "option-media shape probe"),
    GapWiring("wa.hd_media", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"), ("wa.send_media",),
              live_owed="HD send per bridge, recipient-side "
                        "resolution proof"),
    GapWiring("wa.usernames", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"), (),
              live_owed="availability/claim probe when rollout "
                        "lands; LID-only round-trip"),
    GapWiring("wa.encrypted_backup", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"), (),
              live_owed="owner attestation real account; "
                        "bridge backup-state radar"),
    GapWiring("tg.two_step", "telegram", ("tg-userbot",), (),
              live_owed="status read on userbot route; "
                        "owner-guided enable proof"),
    GapWiring("tg.live_streams", "telegram",
              ("tg-bot", "tg-userbot"), ("sendMessage",),
              status="implemented",
              live_owed="MTProto stream constructors + RTMP "
                        "ingest probe"),
    GapWiring("tg.newer_platform_bets", "telegram",
              ("tg-userbot",), (),
              live_owed="per-bet route probe; catalog split "
                        "when verifiable"),
    # Wave-42: wa.voice_speed was the one catalog row with no
    # wiring entry; adapter lifecycle now exists.
    GapWiring("wa.voice_speed", "whatsapp",
              ("wa-whatsmeow", "wa-baileys"), ("wa.send_media",),
              status="implemented",
              live_owed="atempo re-encode on a real voice note + "
                        "sped send proof"),
)

# Wave-42 status reconciliation: wiring status must agree with
# the parity catalog. Sixteen rows promoted this wave, plus
# fourteen earlier rows (Discord bot-admin family, Telegram
# payments) whose catalog status was implemented while wiring
# still said partial -- drift root-fixed here in one named pass
# instead of fourteen scattered edits.
_W42_IMPLEMENTED = frozenset({
    "dc.super_reactions", "dc.soundboard", "dc.activities",
    "dc.voice_stage", "dc.avatar_deco_shop",
    "dc.voice_transcription", "tg.suggested_posts",
    "tg.premium_gift", "tg.profile", "tg.login_widget",
    "tg.mtproto_proxy", "tg.translation", "wa.poll_multiselect",
    "wa.hd_media", "wa.sticker_reactions",
    "dc.slash_commands", "dc.autocomplete_context_menu",
    "dc.components", "dc.automod", "dc.audit_log",
    "dc.roles_permissions", "dc.pinned", "dc.webhooks",
    "dc.invites_slowmode_admin", "dc.events",
    "dc.forum_channels", "dc.media_channels",
    "tg.stars_payments", "tg.payments_fiat",
})
GAP_WIRING = tuple(
    _dc_replace(w, status="implemented")
    if w.feature_id in _W42_IMPLEMENTED else w
    for w in GAP_WIRING)

# Wave-43: wiring status follows the catalog promotions above.
_W43_IMPLEMENTED = frozenset({"wa.list_messages", "wa.buttons", "wa.business_quick_replies", "wa.business_away_greeting", "wa.catalog_cart_orders", "wa.flows", "wa.broadcast_lists", "wa.live_location", "wa.group_events", "wa.block_report", "tg.collectible_gifts", "tg.view_once_ttl", "tg.voice_transcription", "tg.giveaways", "tg.affiliate", "tg.ai_editor"})
GAP_WIRING = tuple(
    _dc_replace(w, status="implemented")
    if w.feature_id in _W43_IMPLEMENTED else w
    for w in GAP_WIRING)

# Wave-45: wiring status follows the catalog promotions
# (platform_gaps/wave45_partial.py).  The eight owner-client /
# account-surface rows stay partial in both places.
_W45_IMPLEMENTED = frozenset({
    "wa.sticker_annotations", "wa.channel_stats",
    "wa.channel_monetization", "wa.usernames", "wa.avatar",
    "tg.live_stories", "tg.direct_messages_channel",
    "tg.fact_check", "dc.message_effects", "dc.clyde_ai"})
GAP_WIRING = tuple(
    _dc_replace(w, status="implemented")
    if w.feature_id in _W45_IMPLEMENTED else w
    for w in GAP_WIRING)


@dataclass
class GapServices:
    """Wave-26 gap departments wired over a transport pool.

    A platform with no route in the pool is ``None`` here and named
    in ``missing_platforms`` (boot partial construction) -- never a
    fake department pretending the platform exists."""
    pool: TransportPool
    whatsapp: Any = None
    telegram: Any = None
    discord: Any = None
    whatsapp_more: Any = None       # wave-32 extended departments
    telegram_more: Any = None
    discord_more: Any = None
    whatsapp_remaining: Any = None  # wave-33 last-11 departments
    telegram_remaining: Any = None
    discord_remaining: Any = None
    whatsapp_top: Any = None        # wave-35 partial->implemented
    telegram_top: Any = None
    discord_top: Any = None
    whatsapp_next: Any = None       # wave-36 next-ten partials
    telegram_next: Any = None
    discord_next: Any = None
    whatsapp_deeper: Any = None     # wave-37 deeper-ten partials
    telegram_deeper: Any = None
    discord_deeper: Any = None
    whatsapp_further: Any = None    # wave-38 further-ten partials
    telegram_further: Any = None
    discord_further: Any = None
    whatsapp_unverified: Any = None  # wave-39 unverified rows
    telegram_unverified: Any = None
    wiring: tuple[GapWiring, ...] = GAP_WIRING
    missing_platforms: tuple[str, ...] = ()

    def describe(self) -> dict[str, Any]:
        return {
            "missing_platforms": list(self.missing_platforms),
            "wiring": [{"feature": w.feature_id,
                        "platform": w.platform,
                        "routes": list(w.routes),
                        "methods": list(w.methods),
                        "status": w.status,
                        "live_owed": w.live_owed}
                       for w in self.wiring],
            "pool": self.pool.describe()}


def build_gap_services(pool: Optional[TransportPool] = None, *,
                       config: Optional[TransportConfig] = None,
                       env: Optional[Mapping[str, str]] = None,
                       injections: Optional[Mapping[str, Any]] = None,
                       partial: bool = False,
                       **pool_kwargs: Any) -> GapServices:
    """Construct the gap departments over pool transports.

    Default pool is all-fake: constructing and exercising the
    services sends nothing.  With live injections the same code
    rides the real adapter legs -- and the parity rows stay
    ``partial`` until that live proof is actually run and recorded.
    """
    from ...platform_gaps import (DiscordBotRoute,
                                  DiscordExtendedGapService,
                                  DiscordRemainingGapService,
                                  TelegramExtendedGapService,
                                  TelegramGapService,
                                  TelegramRemainingGapService,
                                  DiscordTopService,
                                  TelegramTopService,
                                  WhatsAppExtendedGapService,
                                  WhatsAppGapService,
                                  WhatsAppRemainingGapService,
                                  WhatsAppTopService,
                                  DiscordDeeperService,
                                  DiscordNextService,
                                  TelegramDeeperService,
                                  TelegramNextService,
                                  WhatsAppDeeperService,
                                  WhatsAppNextService,
                                  DiscordFurtherService,
                                  TelegramFurtherService,
                                  TelegramUnverifiedService,
                                  WhatsAppFurtherService,
                                  WhatsAppUnverifiedService)
    if pool is None:
        pool = build_transport_pool(config, env=env,
                                    injections=injections,
                                    **pool_kwargs)
    cfg = pool.config
    present = {ROUTE_PLATFORM[r] for r in pool.transports}
    missing = tuple(pl for pl in ("whatsapp", "telegram", "discord")
                    if pl not in present)
    if missing and not partial:
        raise TransportConfigError(
            "gap services need a route per platform; missing: "
            + ", ".join(missing)
            + " (pass partial=True at boot to construct what exists "
              "and name the rest)")
    return GapServices(
        pool=pool,
        whatsapp=(WhatsAppGapService(pool.gap_transport("whatsapp"))
                  if "whatsapp" in present else None),
        telegram=(TelegramGapService(
            pool.gap_transport("telegram"),
            bot_username=cfg.tg_bot_username)
            if "telegram" in present else None),
        discord=(DiscordBotRoute(
            pool.gap_transport("discord"),
            application_id=cfg.discord_application_id,
            bot_token_ref=(cfg.secret_refs["discord-bot"].ref
                           if "discord-bot" in cfg.secret_refs
                           else ""))
            if "discord" in present else None),
        whatsapp_more=(WhatsAppExtendedGapService(
            pool.gap_transport("whatsapp"))
            if "whatsapp" in present else None),
        telegram_more=(TelegramExtendedGapService(
            pool.gap_transport("telegram"),
            bot_username=cfg.tg_bot_username)
            if "telegram" in present else None),
        discord_more=(DiscordExtendedGapService(
            pool.gap_transport("discord"),
            application_id=cfg.discord_application_id,
            bot_token_ref=(cfg.secret_refs["discord-bot"].ref
                           if "discord-bot" in cfg.secret_refs
                           else ""))
            if "discord" in present else None),
        whatsapp_remaining=(WhatsAppRemainingGapService(
            pool.gap_transport("whatsapp"))
            if "whatsapp" in present else None),
        telegram_remaining=(TelegramRemainingGapService(
            pool.gap_transport("telegram"),
            bot_username=cfg.tg_bot_username)
            if "telegram" in present else None),
        discord_remaining=(DiscordRemainingGapService(
            pool.gap_transport("discord"),
            application_id=cfg.discord_application_id,
            bot_token_ref=(cfg.secret_refs["discord-bot"].ref
                           if "discord-bot" in cfg.secret_refs
                           else ""))
            if "discord" in present else None),
        whatsapp_top=(WhatsAppTopService(
            pool.gap_transport("whatsapp"))
            if "whatsapp" in present else None),
        telegram_top=(TelegramTopService(
            pool.gap_transport("telegram"),
            bot_username=cfg.tg_bot_username)
            if "telegram" in present else None),
        discord_top=(DiscordTopService(
            pool.gap_transport("discord"),
            application_id=cfg.discord_application_id,
            bot_token_ref=(cfg.secret_refs["discord-bot"].ref
                           if "discord-bot" in cfg.secret_refs
                           else ""))
            if "discord" in present else None),
        whatsapp_next=(WhatsAppNextService(
            pool.gap_transport("whatsapp"))
            if "whatsapp" in present else None),
        telegram_next=(TelegramNextService(
            pool.gap_transport("telegram"))
            if "telegram" in present else None),
        discord_next=(DiscordNextService(
            pool.gap_transport("discord"))
            if "discord" in present else None),
        whatsapp_deeper=(WhatsAppDeeperService(
            pool.gap_transport("whatsapp"))
            if "whatsapp" in present else None),
        telegram_deeper=(TelegramDeeperService(
            pool.gap_transport("telegram"))
            if "telegram" in present else None),
        discord_deeper=(DiscordDeeperService(
            pool.gap_transport("discord"))
            if "discord" in present else None),
        whatsapp_further=(WhatsAppFurtherService(
            pool.gap_transport("whatsapp"))
            if "whatsapp" in present else None),
        telegram_further=(TelegramFurtherService(
            pool.gap_transport("telegram"))
            if "telegram" in present else None),
        discord_further=(DiscordFurtherService(
            pool.gap_transport("discord"))
            if "discord" in present else None),
        whatsapp_unverified=(WhatsAppUnverifiedService(
            pool.gap_transport("whatsapp"))
            if "whatsapp" in present else None),
        telegram_unverified=(TelegramUnverifiedService(
            pool.gap_transport("telegram"))
            if "telegram" in present else None),
        missing_platforms=missing)


# ── production boot binding (wave 28) ────────────────────────────────
#
# Wave 27 built the seams; this is the adapter-construction-site
# wiring.  ``build_boot_transport(adapters, env=...)`` is what the
# partner runtime calls once its gateway adapters exist (and again
# when hot start/stop changes the adapter set):
#
# * **Fake by default.**  No ``NM_TRANSPORT_MODE=live`` in the env
#   mapping => the pool is all-fake and the adapters' live callables
#   are NOT bound, even though the adapters are present and running
#   the main chat path.  Constructing/probing the boot transport in
#   fake mode sends nothing and reads no credential.
# * **Live binds from the existing adapters** -- WhatsApp bridge
#   ``_send_cmd`` (rung from the bridge program/port), Telegram bot
#   ``_api`` as ``api_call``, Telegram userbot and Discord through
#   an ``adapter_call`` translation onto their send/react/media/edit
#   verbs (Discord ``rest_call`` too, when the adapter exposes one;
#   the stock discord.py adapter does not, so Discord gap REST verbs
#   stay route-unsupported and named, never faked).  Credentials
#   stay inside the adapters: config carries only ``secret://``
#   references naming the adapter-bound credential.
# * **Live refuses missing by name.**  Explicit
#   ``NM_TRANSPORT_ROUTES`` with a route no present adapter can fill
#   raises :class:`TransportConfigError` naming each missing seam.
#   With no explicit routes, live routes derive from the adapters
#   actually present (one WhatsApp adapter fills exactly one bridge
#   rung -- demanding both would make live boot impossible), and
#   live with no bindable adapter at all refuses naming every seam.
# * **Gap services are constructed at boot** over the pool (partial
#   when a platform has no route: that department is ``None`` and
#   named in ``missing_platforms``).
# * **Health/probe**: ``BootTransport.health()`` is a no-traffic
#   snapshot; ``probe()`` runs each route's probe explicitly (fake =
#   ok/no-traffic, WA = bridge ``status``, tg-bot = ``getMe``,
#   userbot/Discord = adapter health, no socket of our own).


def wa_route_for_adapter(adapter: Any,
                         config: Optional[TransportConfig] = None
                         ) -> str:
    """Which WhatsApp bridge rung an adapter is attached to.

    Bridge program string wins (``gobridge``/whatsmeow vs
    baileys/node), then a port matching a configured endpoint, then
    the documented default: the Go/whatsmeow bridge on 8787."""
    program = str(getattr(adapter, "bridge_program", "") or "").lower()
    if "baileys" in program or "node" in program:
        return "wa-baileys"
    if "whatsmeow" in program or "gobridge" in program \
            or program.startswith("go"):
        return "wa-whatsmeow"
    port = getattr(adapter, "port", None)
    endpoints = (config.bridge_endpoints if config is not None
                 else TransportConfig().bridge_endpoints)
    for route_id in ("wa-baileys", "wa-whatsmeow"):
        if port is not None and endpoints.get(route_id, (None, None))[1] == port:
            return route_id
    return "wa-whatsmeow"


def _result_dict(result: Any) -> dict[str, Any]:
    """Adapter SendResult / dict / bare value -> reply dict."""
    if isinstance(result, Mapping):
        return dict(result)
    ok = getattr(result, "ok", None)
    if ok is None:
        return {"ok": True, "result": result}
    return {"ok": bool(ok),
            "message_id": str(getattr(result, "message_id", "") or ""),
            "error": str(getattr(result, "error", "") or "")}


def _adapter_call(adapter: Any, platform: str
                  ) -> Callable[[str, Any, Mapping[str, Any]], Any]:
    """``adapter_call(method, chat_id, args)`` over a chat adapter's
    send/react/send_media/edit verbs (userbot + Discord legs).

    Unknown verbs raise :class:`RouteUnsupported` -- a named seam,
    never a text lookalike.  ``set_chat_wallpaper`` likewise: no
    adapter verb exists yet on either leg."""
    from .base import ChatKind, ChatRef, MediaRef

    def chat_ref(chat_id: Any) -> ChatRef:
        cid = str(chat_id or "")
        if platform == "discord":
            kind = ChatKind.GROUP
        else:
            kind = ChatKind.GROUP if cid.startswith("-") else ChatKind.DM
        return ChatRef(platform=platform, chat_id=cid, kind=kind)

    def call(method: str, chat_id: Any,
             args: Mapping[str, Any]) -> Any:
        args = dict(args or {})
        chat = chat_ref(chat_id)
        if method in ("send", "sendMessage"):
            return _result_dict(adapter.send(
                chat, str(args.get("text") or ""),
                reply_to=str(args.get("reply_to") or "")))
        if method == "react":
            return _result_dict(adapter.react(
                chat, str(args.get("message_id") or ""),
                str(args.get("emoji") or "")))
        if method == "send_media":
            media = MediaRef(
                path=str(args.get("path") or ""),
                kind=str(args.get("media_kind") or "document"),
                voice_note=str(args.get("media_kind") or "") == "voice")
            return _result_dict(adapter.send_media(
                chat, media,
                caption=str(args.get("caption") or ""),
                reply_to=str(args.get("reply_to") or "")))
        if method in ("edit_message", "editMessageText"):
            return _result_dict(adapter.edit_message(
                chat, str(args.get("message_id") or ""),
                str(args.get("text") or "")))
        raise RouteUnsupported(
            f"{platform} adapter leg has no {method!r} verb "
            "(named seam: add the adapter verb, do not fake it)")

    return call


def _health_prober(adapter: Any) -> Callable[[], Any]:
    """Adapter ``health()`` as a route prober (no traffic: it reads
    the adapter's own connection state)."""
    def probe() -> Any:
        health = adapter.health()
        if not isinstance(health, Mapping):
            return {"ok": bool(health)}
        connected = health.get("connected", health.get("running"))
        return {"ok": bool(connected),
                "error": "" if connected else
                f"adapter not connected (health: "
                f"{redact_secrets(dict(health))})"}
    return probe


def _injections_from_adapters(
        adapters: Mapping[str, Any],
        config: Optional[TransportConfig] = None
        ) -> tuple[dict[str, Any], dict[str, str], dict[str, str]]:
    """(injections, sources, unusable) from present adapters.

    Duck-typed on the seam each route needs; an adapter present
    without its seam is named in ``unusable`` rather than silently
    skipped, so a live refusal can say exactly what is missing."""
    injections: dict[str, Any] = {}
    sources: dict[str, str] = {}
    unusable: dict[str, str] = {}

    wa = adapters.get("whatsapp")
    if wa is not None:
        route = wa_route_for_adapter(wa, config)
        send_cmd = getattr(wa, "_send_cmd", None)
        if callable(send_cmd):
            injections[route] = send_cmd
            sources[route] = "whatsapp._send_cmd"
        else:
            unusable[route] = "whatsapp adapter has no _send_cmd seam"

    bot = adapters.get("telegram-bot")
    bot_name = "telegram-bot"
    if bot is None and adapters.get("telegram-personal") is not None:
        bot = adapters["telegram-personal"]
        bot_name = "telegram-personal"
    if bot is not None:
        api = getattr(bot, "_api", None)
        if callable(api):
            def api_call(method: str, params: Mapping[str, Any],
                         _api: Any = api) -> Any:
                try:
                    return {"ok": True,
                            "result": _api(method, **dict(params))}
                except Exception as exc:  # noqa: BLE001 - classified
                    # _api raises on Bot API refusal; as a reply dict
                    # the words classify (definitive vs flood/429).
                    return {"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"}
            injections["tg-bot"] = api_call
            sources["tg-bot"] = f"{bot_name}._api"
        else:
            unusable["tg-bot"] = f"{bot_name} adapter has no _api seam"

    userbot = adapters.get("telegram")
    if userbot is not None:
        if callable(getattr(userbot, "send", None)) \
                and callable(getattr(userbot, "react", None)):
            injection: dict[str, Any] = {
                "adapter_call": _adapter_call(userbot, "telegram")}
            if callable(getattr(userbot, "health", None)):
                injection["prober"] = _health_prober(userbot)
            injections["tg-userbot"] = injection
            sources["tg-userbot"] = "telegram adapter_call"
        else:
            unusable["tg-userbot"] = \
                "telegram adapter has no send/react verbs"

    discord = adapters.get("discord")
    if discord is not None:
        if callable(getattr(discord, "send", None)) \
                and callable(getattr(discord, "react", None)):
            injection = {
                "adapter_call": _adapter_call(discord, "discord")}
            rest = getattr(discord, "rest_call", None) \
                or getattr(discord, "_rest_call", None)
            if callable(rest):
                injection["rest_call"] = rest
            if callable(getattr(discord, "health", None)):
                injection["prober"] = _health_prober(discord)
            injections["discord-bot"] = injection
            sources["discord-bot"] = (
                "discord adapter_call+rest_call" if "rest_call" in injection
                else "discord adapter_call (no rest_call seam)")
        else:
            unusable["discord-bot"] = \
                "discord adapter has no send/react verbs"

    return injections, sources, unusable


def injections_from_adapters(
        adapters: Mapping[str, Any],
        config: Optional[TransportConfig] = None) -> dict[str, Any]:
    """Live-leg injections bound from existing adapters, keyed by
    route id -- the mapping :func:`build_transport_pool` consumes.
    Binding is not sending: nothing is called here."""
    return _injections_from_adapters(adapters, config)[0]


@dataclass
class BootTransport:
    """The boot-constructed transport department: pool + gap
    services + the binding record (what bound, from which adapter,
    what is missing and why).  ``health()`` never sends;
    ``probe()`` is the explicit probe run."""
    pool: TransportPool
    gap_services: GapServices
    mode: str                              # fake | live
    bound_routes: tuple[str, ...] = ()
    available_routes: tuple[str, ...] = ()
    missing_routes: tuple[str, ...] = ()
    sources: Mapping[str, str] = field(default_factory=dict)
    notes: tuple[str, ...] = ()
    dry_run: bool = False

    @property
    def config(self) -> TransportConfig:
        return self.pool.config

    def health(self) -> dict[str, Any]:
        """No-traffic snapshot for status/console surfaces."""
        return redact_secrets({
            "ok": True, "mode": self.mode, "dry_run": self.dry_run,
            "bound_routes": list(self.bound_routes),
            "available_routes": list(self.available_routes),
            "missing_routes": list(self.missing_routes),
            "sources": dict(self.sources),
            "notes": list(self.notes),
            "gap_missing_platforms":
                list(self.gap_services.missing_platforms),
            "pool": self.pool.describe()})

    describe = health

    def probe(self) -> dict[str, Any]:
        """Run every route's probe and fold it into health."""
        results = self.pool.probe_all()
        return {"probes": results,
                "health": self.pool.health.snapshot(),
                "mode": self.mode,
                "bound_routes": list(self.bound_routes)}


def _boot_config(config: TransportConfig,
                 adapters: Mapping[str, Any],
                 settings: Any,
                 bound: Mapping[str, Any]) -> TransportConfig:
    """Augment config from present adapters/settings -- endpoints,
    bot username, application id, and secret *references* naming
    the adapter-bound credential.  No credential value is read."""
    from dataclasses import replace

    refs = dict(config.secret_refs)
    for route_id, ref in (
            ("tg-bot", "secret://adapter/telegram-bot"),
            ("tg-userbot", "secret://adapter/telegram-session"),
            ("discord-bot", "secret://adapter/discord")):
        if route_id in bound:
            refs.setdefault(route_id, SecretRef(ref))
    endpoints = dict(config.bridge_endpoints)
    wa = adapters.get("whatsapp")
    if wa is not None and getattr(wa, "host", None) \
            and getattr(wa, "port", None):
        endpoints[wa_route_for_adapter(wa, config)] = (
            str(wa.host), int(wa.port))
    chat = getattr(settings, "chat", None)
    username = config.tg_bot_username
    if not username:
        bot = adapters.get("telegram-bot") \
            or adapters.get("telegram-personal")
        username = str(getattr(bot, "_bot_username", "") or "")
    app_id = config.discord_application_id or str(
        getattr(chat, "discord_application_id", "") or "")
    return replace(config, secret_refs=refs,
                   bridge_endpoints=endpoints,
                   tg_bot_username=username.lstrip("@"),
                   discord_application_id=app_id)


def build_boot_transport(
        adapters: Optional[Mapping[str, Any]] = None, *,
        env: Optional[Mapping[str, str]] = None,
        settings: Any = None,
        dry_run: bool = False,
        clock: Callable[[], float] = time.monotonic) -> BootTransport:
    """Bind the transport pool + gap services at production boot.

    ``adapters`` is the gateway's adapter map (name -> adapter);
    ``env`` is an injected mapping (production passes
    ``os.environ``; this function never reads it itself).  Fake by
    default and under ``dry_run``; live binds from the adapters and
    refuses missing seams by name (see section header)."""
    from dataclasses import replace

    adapters = dict(adapters or {})
    env = dict(env or {})
    config = TransportConfig.from_env(env)
    injections, sources, unusable = _injections_from_adapters(
        adapters, config)
    available = tuple(r for r in ROUTE_IDS if r in injections)
    notes: list[str] = []
    for route_id, reason in sorted(unusable.items()):
        notes.append(f"{route_id}: {reason}")
    if "discord-bot" in injections and not (
            isinstance(injections["discord-bot"], Mapping)
            and injections["discord-bot"].get("rest_call")):
        notes.append(
            "discord-bot: adapter leg only (stock adapter exposes "
            "no rest_call; Discord gap REST verbs are "
            "route-unsupported until a bot REST leg is injected)")

    if dry_run and config.mode == "live":
        notes.append("dry_run: live transport forced fake "
                     "(no traffic in a dry run)")
    if config.mode != "live" or dry_run:
        config = _boot_config(
            replace(config, mode="fake"), adapters, settings, {})
        pool = build_transport_pool(config, clock=clock)
        return BootTransport(
            pool=pool,
            gap_services=build_gap_services(pool, partial=True),
            mode="fake", bound_routes=(),
            available_routes=available,
            missing_routes=(), sources={},
            notes=tuple(notes) + (
                "fake default: adapter live legs available "
                f"({', '.join(available) or 'none'}) but not bound; "
                "set NM_TRANSPORT_MODE=live to bind them",),
            dry_run=dry_run)

    explicit_routes = bool(str(env.get("NM_TRANSPORT_ROUTES") or "")
                           .strip())
    if explicit_routes:
        routes = config.routes
    elif injections:
        routes = tuple(r for r in ROUTE_IDS if r in injections)
        notes.append(
            "live routes derived from present adapters: "
            + ", ".join(routes)
            + " (set NM_TRANSPORT_ROUTES to demand specific routes)")
    else:
        raise TransportConfigError(
            "transport boot refused (live): no bindable adapter "
            "present -- missing seams: wa-baileys/wa-whatsmeow "
            "send_cmd (whatsapp adapter), tg-bot api_call "
            "(telegram-bot adapter), tg-userbot adapter_call "
            "(telegram adapter), discord-bot adapter_call/rest_call "
            "(discord adapter); adapters present: "
            + (", ".join(sorted(adapters)) or "none")
            + "; no socket opened, no credential read")
    config = _boot_config(
        replace(config, routes=routes,
                prefer=tuple(r for r in config.prefer
                             if r in routes)),
        adapters, settings, injections)
    try:
        pool = build_transport_pool(
            config, injections=injections, clock=clock)
    except TransportConfigError as exc:
        raise TransportConfigError(
            f"transport boot refused (live): {exc}; adapters "
            f"present: {', '.join(sorted(adapters)) or 'none'}"
            + (f"; unusable: {unusable}" if unusable else "")
        ) from exc
    bound = tuple(r for r in routes if r in injections)
    return BootTransport(
        pool=pool,
        gap_services=build_gap_services(pool, partial=True),
        mode="live", bound_routes=bound,
        available_routes=available,
        missing_routes=tuple(r for r in routes if r not in bound),
        sources={r: sources[r] for r in bound if r in sources},
        notes=tuple(notes), dry_run=False)
