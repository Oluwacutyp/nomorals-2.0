"""Deployment endpoints: ``GET /version`` + WhatsApp self-chat probe.

Wave 21 (builder E).  Wave 20 shipped the live-proof *campaign*
(``scripts/probe_live_proof.py`` + ``docs/LIVE_PROOF_CAMPAIGN.md``)
and named the debt plainly: the deployment-side endpoints that
campaign calls did not exist, so the deployment and WhatsApp
surface probes failed truthfully with 404.  This module is that
deployment side, code-side only — wiring it proves nothing live.
The claim ceiling stays wherever the ladder's fresh probe records
put it; these endpoints never mint, imply, or widen a live claim.

Contract (exactly what ``probe_live_proof.py`` expects):

* ``GET /version`` — authenticated (never public like ``/live``:
  build identity is deployment information).  JSON with a
  ``version`` field the deployment probe can exact-match against
  ``LIVE_PROOF_EXPECTED_VERSION``: the deployment build identity
  when one is configured (context attribute, then
  ``NM_BUILD_SHA`` / ``NM_DEPLOYMENT_VERSION`` env), otherwise the
  package version — labelled via ``build_source`` so a package
  version is never mistaken for a deployed SHA.  ``build`` /
  ``sha`` / ``commit`` appear only when a build identity is
  actually known; nothing is invented.  Also reports, honestly,
  whether the WhatsApp probe runner and the parity remedy senders
  are wired in this process.
* ``POST /probe/whatsapp-selfchat`` — authenticated AND gated on
  the ``social.dm`` capability (the bounded local default grant
  does not carry it, so a tokenless loopback server cannot trigger
  a send).  Body ``{"command": "/help", "target": "self"}`` —
  exactly that probe, nothing else: any other command/target is
  refused before any runner is touched, so this endpoint can never
  become a general send-anything surface.  On an executed probe it
  answers 200 with the ack the campaign checks —
  ``sent`` / ``replied`` booleans, ``latency_ms``, and the reply
  as ``reply_sha256`` only (the reply body is hashed here and
  never returned, logged, or stored).  ``replied=true`` requires
  reply evidence (hash or body from the runner); a runner that
  claims a reply it cannot evidence is downgraded to
  ``replied=false`` with ``error_code=reply_evidence_missing`` —
  the wave-18 silent-failure class must not be papered over by an
  unverifiable ack.  Not-executed outcomes are non-200 with the
  same secret-free shape: 400 invalid request, 409 probe already
  in flight, 429 minimum-interval guard, 503 runner not wired.
  The campaign script treats every non-200 as NOT VERIFIED and
  mints no record, which is the honest result in each case.

Exactly-once: a caller-supplied ``idempotency_key`` (or
``probe_id``) dedupes retries — a repeat of a completed key
returns the cached ack with ``deduped=true`` and sends nothing
again (bounded cache, 1h TTL).  Without a key each POST is a
deliberate new probe.  One probe at a time per process: reply
attribution in self-chat is ambiguous under concurrency, so a
second in-flight probe is refused (409), never queued behind or
raced against the first.  A minimum interval between actual sends
(default 5s, ``NM_WHATSAPP_PROBE_MIN_INTERVAL_S``, 0 disables)
keeps a retry loop from spamming self-chat.

The runner seam: the deployment runtime injects the round-trip —
``register_deployment_routes(server, context,
whatsapp_runner=...)`` or a ``whatsapp_selfchat_probe`` /
``deployment_whatsapp_probe`` callable on the context (or on
``context.partner_runtime`` / ``context.runtime``).  Runner
contract::

    runner(command, target, dedupe_key, timeout_s) -> mapping | object
        sent: bool            # /help actually left via the WA route
        replied: bool         # Devon's /help reply came back
        reply_text: str       # hashed here, never stored/returned
        reply_sha256: str     # ...or pre-hashed evidence
        latency_ms: float     # optional; measured here otherwise
        route: str            # optional route label (whatsmeow/baileys)
        error_code: str       # optional named failure

A runner exception is delivery-unknown, not success: the ack says
``sent=false, replied=false, error_code=runner_error`` with the
exception *type* only (messages can carry session material).
Without a runner the endpoint is 503 ``runner_not_wired`` — that
is the remaining live-owed wiring, named rather than faked.

Parity remedy senders: :func:`gateway_remedy_senders` builds the
``private_sender`` / ``card_sender`` / ``room_sender`` trio
``ParityDispatcher`` (wave 20) injects, from a chat gateway's
``send(platform, chat, text)`` — private/card to the caller's own
lane (``ctx.user_id``), room to ``ctx.chat_id``, platform from the
surface table (multi-route: the gateway owns route choice and
failover below this seam).  Definitive refusal (no target, gateway
``ok=false``) returns ``False``; a gateway exception propagates so
the dispatcher parks the delivery as uncertain and never
blind-resends.  ``register_deployment_routes`` builds and stashes
them on ``server.deployment_parity_senders`` when a gateway is
available (explicit argument or ``context.gateway``), so the
runtime seam is one unpacking:
``ParityDispatcher(handler, **server.deployment_parity_senders)``.
"""

from __future__ import annotations

import hashlib
import os
import re
import threading
import time
from typing import Any, Callable, Mapping

from ..core.policy import Capability
from ..version import __version__

__all__ = [
    "DeploymentProbeState",
    "build_identity",
    "gateway_remedy_senders",
    "register_deployment_routes",
]

SCHEMA = "nomorals.deployment/v1"

#: A build identity is a version/SHA-shaped token, never free text:
#: anything else in the env/context is ignored (and reported as
#: unknown) rather than echoed to an authenticated caller.
_BUILD_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,127}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_ENV_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
#: Secret-shaped values are never a build identity, even when they
#: match the token shape above: echoing one to /version would leak
#: the very credential the operator pasted into the wrong env var.
_SECRET_BUILD_RE = re.compile(
    r"(?i)^(sk-|ghp_|gho_|github_pat_|xox[baprs]-|bearer|"
    r"akia|-----begin)")

_PROBE_COMMAND = "/help"
_PROBE_TARGET = "self"
_DEFAULT_TIMEOUT_S = 30.0
_MAX_TIMEOUT_S = 120.0
_DEDUPE_TTL_S = 3600.0
_DEDUPE_MAX = 128
_RECORDS_MAX = 64


def _clean_build(value: Any) -> str:
    text = str(value or "").strip()
    if not _BUILD_RE.match(text) or _SECRET_BUILD_RE.match(text):
        return ""
    return text


def _raw_build_present(value: Any) -> bool:
    return bool(str(value or "").strip())


def build_identity(context: Any,
                   env: Mapping[str, str] | None = None,
                   ) -> dict[str, Any]:
    """The deployment's build identity, or an honest unknown.

    Precedence: explicit context attributes (the runtime knows what
    it deployed), then deployment env.  Returns ``version`` (what
    the campaign probe exact-matches), ``package_version`` always,
    and ``build_source`` naming where ``version`` came from —
    ``package`` means no deployment identity is configured and the
    version is only the package version, never a claimed SHA.
    """
    environ = os.environ if env is None else env
    findings: list[str] = []
    for attr in ("build_sha", "deployment_version", "build_version"):
        raw = getattr(context, attr, "")
        build = _clean_build(raw)
        if build:
            return {"version": build, "build": build, "sha": build,
                    "commit": build, "package_version": __version__,
                    "build_source": f"context.{attr}",
                    "build_identity_status": "configured",
                    "build_identity_findings": findings}
        if _raw_build_present(raw):
            findings.append(f"bad_input: context.{attr}")
    for name in ("NM_BUILD_SHA", "NM_DEPLOYMENT_VERSION"):
        raw = environ.get(name, "")
        build = _clean_build(raw)
        if build:
            return {"version": build, "build": build, "sha": build,
                    "commit": build, "package_version": __version__,
                    "build_source": f"env.{name}",
                    "build_identity_status": "configured",
                    "build_identity_findings": findings}
        if _raw_build_present(raw):
            findings.append(f"bad_input: {name}")
    # Garbage configured identity is invalid, never a silent
    # package success: a stale/unconfigured deploy must not read
    # as the build Stephanie asked to verify.  Values never echo.
    return {"version": __version__, "package_version": __version__,
            "build_source": "package",
            "build_identity_status": (
                "invalid" if findings else "unconfigured"),
            "build_identity_findings": findings}


def _environment_label(context: Any,
                       env: Mapping[str, str]) -> str:
    for candidate in (getattr(context, "deployment_env", ""),
                      env.get("NM_DEPLOYMENT_ENV", ""),
                      env.get("LIVE_PROOF_DEPLOYMENT_ENV", "")):
        text = str(candidate or "").strip()
        if _ENV_RE.match(text):
            return text
    return "unknown"


def _min_interval_s(env: Mapping[str, str]) -> float:
    try:
        return max(0.0, float(
            env.get("NM_WHATSAPP_PROBE_MIN_INTERVAL_S", "5") or 0))
    except (TypeError, ValueError):
        return 5.0


class DeploymentProbeState:
    """Exactly-once + secret-free record state for the WA probe.

    Holds only hashes, timestamps, booleans and named error codes —
    never a reply body, token, JID, or session material.  One
    in-flight probe at a time; completed idempotency keys replay
    their cached ack inside the TTL instead of resending.
    """

    def __init__(self, *, clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._wall = wall
        self._lock = threading.Lock()
        self._in_flight = False
        self._last_sent_at: float | None = None
        self._completed: dict[str, tuple[float, dict[str, Any]]] = {}
        self.records: list[dict[str, Any]] = []

    def begin(self, key: str, min_interval_s: float,
              ) -> tuple[str, dict[str, Any] | None]:
        """Claim the probe slot.

        Returns ``("run", None)``, ``("deduped", cached_ack)``,
        ``("in_flight", None)`` or ``("too_soon", {"retry_after_s"})``.
        """
        now = self._clock()
        with self._lock:
            if key:
                cached = self._completed.get(key)
                if cached is not None:
                    finished_at, ack = cached
                    if now - finished_at <= _DEDUPE_TTL_S:
                        replay = dict(ack)
                        replay["deduped"] = True
                        return "deduped", replay
                    del self._completed[key]
            if self._in_flight:
                return "in_flight", None
            if (min_interval_s > 0 and self._last_sent_at is not None
                    and now - self._last_sent_at < min_interval_s):
                return "too_soon", {
                    "retry_after_s": round(
                        min_interval_s - (now - self._last_sent_at), 3)}
            self._in_flight = True
            return "run", None

    def finish(self, key: str, ack: Mapping[str, Any], *,
               sent: bool) -> None:
        now = self._clock()
        with self._lock:
            self._in_flight = False
            if sent:
                self._last_sent_at = now
            record = {
                "probe": "whatsapp-selfchat",
                "checked_at": self._wall(),
                "sent": bool(ack.get("sent")),
                "replied": bool(ack.get("replied")),
                "error_code": str(ack.get("error_code") or ""),
                "reply_sha256": str(ack.get("reply_sha256") or ""),
                "latency_ms": ack.get("latency_ms"),
                "route": str(ack.get("route") or ""),
                # The dedupe key is caller-chosen; store its hash so
                # records stay free of anything a caller embedded.
                "dedupe_key_sha256": (
                    hashlib.sha256(key.encode()).hexdigest()
                    if key else ""),
            }
            self.records.append(record)
            del self.records[:-_RECORDS_MAX]
            if key:
                self._completed[key] = (now, dict(ack))
                while len(self._completed) > _DEDUPE_MAX:
                    oldest = min(self._completed,
                                 key=lambda k: self._completed[k][0])
                    del self._completed[oldest]

    def abandon(self) -> None:
        """Release the slot without recording (validation failures
        after ``begin`` must never wedge the endpoint)."""
        with self._lock:
            self._in_flight = False

    @property
    def in_flight(self) -> bool:
        with self._lock:
            return self._in_flight


def _runner_from_context(context: Any) -> Callable[..., Any] | None:
    for holder in (context, getattr(context, "partner_runtime", None),
                   getattr(context, "runtime", None)):
        if holder is None:
            continue
        for attr in ("whatsapp_selfchat_probe",
                     "deployment_whatsapp_probe"):
            runner = getattr(holder, attr, None)
            if callable(runner):
                return runner
    return None


def _field(result: Any, name: str, default: Any = None) -> Any:
    if isinstance(result, Mapping):
        return result.get(name, default)
    return getattr(result, name, default)


def _ack_from_result(result: Any, latency_ms: float) -> dict[str, Any]:
    """Normalise a runner result into the campaign ack shape.

    Secret-free by construction: only booleans, a hash, a latency,
    a route label and a named error code survive.  ``replied``
    without evidence is downgraded — an ack nobody can verify is
    the silent-failure class wearing a success costume.
    """
    sent = _field(result, "sent") is True
    replied = _field(result, "replied") is True
    reply_hash = str(_field(result, "reply_sha256", "") or "").lower()
    if not _SHA256_RE.match(reply_hash):
        reply_text = _field(result, "reply_text", "")
        reply_hash = (hashlib.sha256(
            str(reply_text).encode()).hexdigest()
            if reply_text else "")
    error_code = str(_field(result, "error_code", "") or "")
    if not _KEY_RE.match(error_code):
        error_code = ""
    if replied and not reply_hash:
        replied = False
        error_code = error_code or "reply_evidence_missing"
    if replied and not sent:
        # A reply to a message that never sent is incoherent; the
        # honest reading is that the send leg is unproven.
        replied = False
        error_code = error_code or "reply_without_send"
    if not sent and not error_code:
        error_code = "send_failed"
    elif sent and not replied and not error_code:
        error_code = "no_reply"
    runner_latency = _field(result, "latency_ms")
    if not isinstance(runner_latency, (int, float)) \
            or isinstance(runner_latency, bool) or runner_latency < 0:
        runner_latency = latency_ms
    route = str(_field(result, "route", "") or "")
    if not _KEY_RE.match(route):
        route = ""
    ack: dict[str, Any] = {
        "ok": bool(sent and replied),
        "sent": sent,
        "replied": replied,
        "command": _PROBE_COMMAND,
        "target": _PROBE_TARGET,
        "surface": "whatsapp",
        "latency_ms": round(float(runner_latency), 1),
        "deduped": False,
    }
    if reply_hash:
        ack["reply_sha256"] = reply_hash
    if route:
        ack["route"] = route
    if error_code:
        ack["error_code"] = error_code
    return ack


def _failure_ack(error_code: str, detail: str) -> dict[str, Any]:
    return {"ok": False, "sent": False, "replied": False,
            "command": _PROBE_COMMAND, "target": _PROBE_TARGET,
            "surface": "whatsapp", "error_code": error_code,
            "error": detail, "deduped": False}


# ── parity remedy senders (wave-20 dispatcher seam) ─────────────────

def _platform_for_surface(surface: str) -> str:
    try:
        from ..social.chat.parity import surface_by_id

        return str(surface_by_id(surface).platform or "")
    except Exception:  # noqa: BLE001 - unknown surface: no platform
        return ""


def gateway_remedy_senders(
        gateway: Any, *,
        platform_of: Callable[[Any], str] | None = None,
        ) -> dict[str, Callable[[Any, str, str], Any]]:
    """Build ParityDispatcher remedy senders over a chat gateway.

    ``gateway.send(platform, chat, text)`` is the ChatGateway shape
    (``chat`` a ChatRef; a plain string chat id is passed through
    when ChatRef is unavailable).  Private/card deliver to the
    caller's own lane (``ctx.user_id`` — TG DM id == user id, WA DM
    == sender JID), room delivers to ``ctx.chat_id``.  Returns
    ``{"private_sender": ..., "card_sender": ...,
    "room_sender": ...}`` ready to unpack into ``ParityDispatcher``.
    A missing platform/target or a gateway ``ok=false`` is a
    definitive ``False``; gateway exceptions propagate so the
    dispatcher parks the delivery uncertain instead of resending.
    The dedupe key rides as ``send_id`` when the gateway accepts it
    (exactly-once below the dispatcher ledger too).
    """
    import inspect

    send = gateway.send
    try:
        params = inspect.signature(send).parameters
        accepts_send_id = "send_id" in params or any(
            p.kind is inspect.Parameter.VAR_KEYWORD
            for p in params.values())
    except (TypeError, ValueError):
        accepts_send_id = False

    def _deliver(ctx: Any, text: str, dedupe_key: str,
                 chat_id: str) -> Any:
        platform = (platform_of(ctx) if platform_of is not None
                    else _platform_for_surface(
                        str(getattr(ctx, "surface", "") or "")))
        if not platform or not chat_id:
            return False
        try:
            from ..social.chat.base import ChatRef

            chat: Any = ChatRef(platform=platform, chat_id=chat_id)
        except Exception:  # noqa: BLE001 - string chat ids still work
            chat = chat_id
        kwargs: dict[str, Any] = {}
        if accepts_send_id and dedupe_key:
            kwargs["send_id"] = dedupe_key
        result = send(platform, chat, text, **kwargs)
        if result is False:
            return False
        if getattr(result, "ok", None) is False:
            return False
        message_id = getattr(result, "message_id", "")
        return str(message_id) if message_id else True

    def private_sender(ctx: Any, text: str, dedupe_key: str) -> Any:
        return _deliver(ctx, text, dedupe_key,
                        str(getattr(ctx, "user_id", "") or ""))

    def card_sender(ctx: Any, text: str, dedupe_key: str) -> Any:
        # Voice host card: the host chat is the caller's own lane on
        # the surface the voice note came from.
        return _deliver(ctx, text, dedupe_key,
                        str(getattr(ctx, "user_id", "") or "")
                        or str(getattr(ctx, "chat_id", "") or ""))

    def room_sender(ctx: Any, text: str, dedupe_key: str) -> Any:
        return _deliver(ctx, text, dedupe_key,
                        str(getattr(ctx, "chat_id", "") or ""))

    return {"private_sender": private_sender,
            "card_sender": card_sender,
            "room_sender": room_sender}


# ── route registration ───────────────────────────────────────────────

def register_deployment_routes(
        server: Any, context: Any, *,
        whatsapp_runner: Callable[..., Any] | None = None,
        gateway: Any = None,
        env: Mapping[str, str] | None = None,
        state: DeploymentProbeState | None = None) -> Any:
    """Register ``GET /version`` + ``POST /probe/whatsapp-selfchat``.

    Authenticated by the server's normal bearer resolution (never
    ``public=True``); the probe additionally requires the
    ``social.dm`` capability.  Stashes the probe state on
    ``server.deployment_probe_state`` and, when a gateway is
    available, the parity remedy senders on
    ``server.deployment_parity_senders``.
    """
    from .server import _require_capability

    environ = os.environ if env is None else env
    probe_state = state if state is not None else DeploymentProbeState()
    server.deployment_probe_state = probe_state

    def _gateway() -> Any:
        # Per request: the runtime may attach the gateway after
        # the API server starts (adapter pairing is async), so a
        # registration-time capture would report parity unwired
        # forever on a correctly deployed process.
        return gateway if gateway is not None else getattr(
            context, "gateway", None)

    def _senders() -> dict[str, Any]:
        resolved = _gateway()
        senders: dict[str, Any] = {}
        if resolved is not None and callable(
                getattr(resolved, "send", None)):
            try:
                senders = gateway_remedy_senders(resolved)
            except Exception:  # noqa: BLE001 - wiring must not break API
                senders = {}
        server.deployment_parity_senders = senders
        return senders

    _senders()

    def _runner() -> Callable[..., Any] | None:
        # Resolved per request: the runtime may attach its runner
        # after the API server starts (adapter pairing is async).
        if whatsapp_runner is not None:
            return whatsapp_runner
        return _runner_from_context(context)

    @server.route(
        "GET", "/version",
        description="Deployment build identity (authenticated): "
                    "version/build/sha for the live-proof deployment "
                    "probe, package version, environment label, and "
                    "honest wiring state (WhatsApp probe runner, "
                    "parity remedy senders). No secrets, no live claim.")
    def version(body: dict[str, Any],
                query: dict[str, str]) -> dict[str, Any]:
        _require_capability(server._current_principal(),  # noqa: SLF001
                            Capability.DB_READ)
        payload: dict[str, Any] = {
            "ok": True,
            "service": "nomorals",
            "schema": SCHEMA,
            "environment": _environment_label(context, environ),
            **build_identity(context, environ),
            "endpoints": {
                "version": "GET /version",
                "whatsapp_selfchat_probe":
                    "POST /probe/whatsapp-selfchat",
            },
            "wiring": {
                "whatsapp_probe_runner": _runner() is not None,
                "parity_remedy_senders": sorted(_senders()),
                "gateway_present": _gateway() is not None,
                # Verdict doors Stephanie's tap path exercises;
                # presence only, never a live claim.
                "gateway_verdict_doors": sorted(
                    name for name in (
                        "send", "broadcast",
                        "escalate_stale_notifications",
                        "resolve_notification_unknown")
                    if callable(getattr(_gateway(), name, None))),
            },
            "whatsapp_probe_records": len(probe_state.records),
            # This endpoint attests build identity only.  Live
            # capability is the ladder's call on fresh probe
            # records; nothing here raises that ceiling.
            "live_claim": "not_attested_here",
        }
        return payload

    @server.route(
        "POST", "/probe/whatsapp-selfchat",
        description="WhatsApp self-chat /help round-trip probe "
                    "(authenticated, social.dm): sends exactly one "
                    "/help to self-chat via the injected runner and "
                    "acks sent/replied with the reply hashed, never "
                    "raw. Idempotency-key deduped, one in flight, "
                    "503 when no runner is wired.")
    def whatsapp_selfchat(body: dict[str, Any],
                          query: dict[str, str]) -> Any:
        _require_capability(server._current_principal(),  # noqa: SLF001
                            Capability.SOCIAL_DM)
        data = body or {}
        command = str(data.get("command") or "")
        target = str(data.get("target") or "")
        if command != _PROBE_COMMAND or target != _PROBE_TARGET:
            return 400, _failure_ack(
                "invalid_probe_request",
                "probe accepts exactly {command: '/help', "
                "target: 'self'}; nothing was sent")
        key = str(data.get("idempotency_key")
                  or data.get("probe_id") or "").strip()
        if key and not _KEY_RE.match(key):
            return 400, _failure_ack(
                "invalid_probe_request",
                "idempotency_key must be a short token; "
                "nothing was sent")
        try:
            timeout_s = float(data.get("timeout_s")
                              or _DEFAULT_TIMEOUT_S)
        except (TypeError, ValueError):
            return 400, _failure_ack(
                "invalid_probe_request",
                "timeout_s must be a number; nothing was sent")
        timeout_s = min(max(timeout_s, 1.0), _MAX_TIMEOUT_S)

        runner = _runner()
        if runner is None:
            return 503, _failure_ack(
                "runner_not_wired",
                "no WhatsApp self-chat probe runner is wired in "
                "this deployment yet; nothing was sent and no "
                "round-trip is claimed")
        verdict, extra = probe_state.begin(
            key, _min_interval_s(environ))
        if verdict == "deduped":
            return 200, extra
        if verdict == "in_flight":
            return 409, _failure_ack(
                "probe_in_flight",
                "a WhatsApp self-chat probe is already running; "
                "retry after it completes (same idempotency_key "
                "replays its ack instead of resending)")
        if verdict == "too_soon":
            ack = _failure_ack(
                "probe_too_soon",
                "minimum interval between self-chat probes has "
                "not elapsed; nothing was sent")
            ack.update(extra or {})
            return 429, ack
        started = time.monotonic()
        try:
            result = runner(_PROBE_COMMAND, _PROBE_TARGET, key,
                            timeout_s)
        except Exception as exc:  # noqa: BLE001 - type only, no leak
            ack = _failure_ack(
                "runner_error",
                f"probe runner raised {type(exc).__name__}; "
                "delivery unknown, no round-trip claimed")
            ack["latency_ms"] = round(
                (time.monotonic() - started) * 1000, 1)
            # Delivery unknown: the send may have landed before the
            # raise, so the minimum-interval guard still applies and
            # a same-key retry replays this ack instead of resending.
            probe_state.finish(key, ack, sent=True)
            return 200, ack
        except BaseException:
            probe_state.abandon()
            raise
        ack = _ack_from_result(
            result, (time.monotonic() - started) * 1000)
        probe_state.finish(key, ack, sent=bool(ack["sent"]))
        return 200, ack

    return server
