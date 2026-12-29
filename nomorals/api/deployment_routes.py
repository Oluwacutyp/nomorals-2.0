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
import unicodedata
from typing import Any, Callable, Mapping

from ..core.policy import Capability
from ..version import __version__

__all__ = [
    "DeploymentProbeState",
    "GATEWAY_VERDICT_DOORS",
    "attach_gateway",
    "build_identity",
    "gateway_attachment",
    "gateway_remedy_senders",
    "register_deployment_routes",
]

#: Verdict doors Stephanie's gateway tap path exercises.  Presence
#: is wiring evidence only, never a live claim.
GATEWAY_VERDICT_DOORS = (
    "send", "broadcast", "escalate_stale_notifications",
    "resolve_notification_unknown")

SCHEMA = "nomorals.deployment/v1"

#: A build identity is a version/SHA-shaped token, never free text:
#: anything else in the env/context is ignored (and reported as
#: unknown) rather than echoed to an authenticated caller.
_BUILD_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,127}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_FULL40_RE = re.compile(r"^[0-9a-fA-F]{40}$")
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


def _clean_expected_build(value: Any) -> str:
    """Exact-head demand is full-40 hex only: a prefix matching a
    prefix-stamped build cannot prove the deployed head."""
    text = str(value or "").strip()
    if not _FULL40_RE.match(text) or _SECRET_BUILD_RE.match(text):
        return ""
    return text


def _raw_build_present(value: Any) -> bool:
    return bool(str(value or "").strip())


def _safe_getattr(obj: Any, name: str) -> tuple[Any, bool]:
    """getattr that never lets a raising property crash /version
    or echo its message (messages can carry session material)."""
    try:
        return getattr(obj, name, None), False
    except Exception:  # noqa: BLE001 - named by caller, no echo
        return None, True


def _safe_env_get(env: Mapping[str, str], name: str) -> tuple[Any, bool]:
    try:
        return env.get(name, ""), False
    except Exception:  # noqa: BLE001 - named by caller, no echo
        return "", True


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
        raw, raised = _safe_getattr(context, attr)
        if raised:
            findings.append(f"bad_input: context.{attr}")
            continue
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
        raw, raised = _safe_env_get(environ, name)
        if raised:
            findings.append(f"bad_input: {name}")
            continue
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
    ctx_env, _raised = _safe_getattr(context, "deployment_env")
    candidates = [ctx_env]
    for name in ("NM_DEPLOYMENT_ENV", "LIVE_PROOF_DEPLOYMENT_ENV"):
        value, _raised = _safe_env_get(env, name)
        candidates.append(value)
    for candidate in candidates:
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
    partner, _r1 = _safe_getattr(context, "partner_runtime")
    runtime, _r2 = _safe_getattr(context, "runtime")
    for holder in (context, partner, runtime):
        if holder is None:
            continue
        for attr in ("whatsapp_selfchat_probe",
                     "deployment_whatsapp_probe"):
            runner, _raised = _safe_getattr(holder, attr)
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


# ── operator gateway attachment ─────────────────────────────────────

_CLAIMED_LIVE_KEYS = frozenset({
    "live_allowed", "live", "green", "ready", "live_proven",
    "exact_ci_complete", "ci_green", "ci_complete", "all_green",
    "passed", "success", "verified", "proven", "complete", "ok",
    "done", "live_ready", "is_green", "all_passed",
    "checks_passed", "ci_passed", "build_green", "is_live",
    "live_now", "ship_ready", "deploy_ready",
    "ci_green_status", "is_ci_green", "green_ci",
    "all_checks_green", "checks_green", "build_passed",
    "merge_ready", "release_ready", "production_ready",
    "tests_passed", "suite_green", "pipeline_green",
    "workflow_green", "checks_ok", "build_ok", "mergeable",
    "shippable", "deployable", "live_verified",
    "exact_head_green", "all_passing",
    "ci_passing", "all_ok", "everything_green",
    "status_green", "build_success", "test_success",
    "checks_success", "workflow_passed",
    "pipeline_passed", "suite_passed", "verified_live",
    "proven_live", "go_live", "production_live",
    "release_live",
    "ci_is_green", "checks_are_green",
    "all_checks_passed", "workflow_success",
    "pipeline_success", "ci_success",
    "checks_complete", "deployment_live",
    "prod_live", "in_production", "shipped",
    "deployed", "green_light", "all_clear",
    "clear_to_ship", "ready_to_ship",
    "deployment_ready", "release_approved",
    "fully_green", "tests_green",
    "ci_status_green", "all_systems_go", "launch_ready",
    "go_for_launch", "live_in_prod", "now_live",
    "is_deployed", "has_shipped", "build_is_green",
    "everything_passed", "all_tests_passed",
    "pipeline_complete", "deployment_complete", "in_prod",
    "prod_ready", "all_checks_ok", "deployment_success",
    "gone_live", "fully_live", "totally_green",
    "good_to_go", "ready_for_launch", "cleared_for_launch", "launch_cleared",
    "all_good", "ready_to_go", "cleared_to_launch", "ship_it",
    "send_it", "rollout_complete", "rollout_done", "released",
    "in_the_wild", "public_live", "customers_live", "serving_traffic",
    "accepting_traffic", "traffic_live", "no_blockers", "zero_blockers",
    "blockers_clear", "gate_passed", "gates_passed", "gate_green",
    "promoted_to_prod", "promotion_complete", "prod_promoted", "live_traffic",
    "rollout_live", "launch_complete", "launch_done", "deployment_done",
    "release_complete", "ready_to_launch",
    "cleared_for_release", "release_cleared", "production_approved", "approved_for_production", "safe_to_ship", "safe_to_launch", "safe_to_deploy", "open_for_business", "generally_available", "ga", "serving_customers", "serving_users", "zero_issues", "no_issues", "issue_free", "qa_passed", "qa_green", "signed_off", "signoff_complete", "ready_for_production", "production_signoff", "release_signoff", "customer_ready", "users_live", "traffic_serving", "accepting_customers", "ship_now", "launch_now", "deploy_now", "release_now", "go_for_release", "approved_for_release", "ready_to_deploy", "safe_for_release", "customer_safe", "user_ready", "public_ready", "market_ready", "rollout_ready", "final_approval", "final_signoff", "world_ready", "go_now", "launch_it", "deploy_it", "release_it", "ship_today", "launch_today", "production_launch", "release_day", "launch_day", "go_public", "public_launch", "customer_launch", "cutover_complete", "traffic_cutover", "world_live", "global_live", "planet_ready", "everyone_ready", "all_users_live", "cutover_done", "migration_complete", "switch_complete", "traffic_switched", "release_done", "live_for_everyone", "live_worldwide", "serving_everyone", "open_to_everyone", "public_access_live", "customer_access_live", "fully_launched", "fully_released", "universe_live", "cosmos_ready", "galaxy_live", "all_humans_live", "everyone_live", "open_access_live", "migration_done", "switch_done", "transition_complete", "handover_complete", "rollout_finished", "launch_finished", "release_finished", "deployment_finished", "serving_world", "serving_planet", "humanity_live", "earth_live", "global_launch_complete", "world_launch_complete", "universe_complete", "multiverse_live", "omniverse_ready", "infinity_live", "eternal_live", "forever_live", "permanently_live", "irreversible_launch", "final_state_live", "terminal_complete", "end_state_live", "steady_state_live", "equilibrium_live", "converged_live", "settled_live", "locked_in_live", "sealed_live", "cemented_live", "immutable_live", "perpetual_live", "evergreen_live", "timeless_live", "boundless_live", "limitless_live", "infinite_launch", "eternity_ready", "forever_ready", "permanent_launch", "irreversible_complete", "finality_complete", "multiverse_ready", "omniverse_live", "multiverse_complete", "reality_live", "existence_ready", "dimension_live", "timeline_complete", "spacetime_live", "void_live", "quantum_live", "absolute_live", "ultimate_live", "supreme_live", "transcendent_live", "beyond_live", "meta_live", "hyper_live", "ultra_live", "reality_ready", "existence_live", "dimension_ready", "timeline_live", "spacetime_ready", "absolute_ready", "ultimate_ready", "supreme_ready", "transcendent_ready", "beyond_ready", "meta_ready", "hyper_ready", "ultra_ready", "reality_complete", "existence_complete", "dimension_complete", "timeline_ready", "singularity_live", "ascension_ready", "apotheosis_complete", "omega_ready", "zenith_live", "apex_ready", "pinnacle_live", "summit_ready", "nirvana_live", "enlightened_ready", "awakened_live", "celestial_ready", "divine_live", "godmode_ready", "omnipotent_live", "omniscient_ready", "singularity_ready", "ascension_live", "apotheosis_live", "omega_live", "zenith_ready", "apex_live", "pinnacle_ready", "summit_live", "nirvana_ready", "enlightened_live", "awakened_ready", "celestial_live", "divine_ready", "godmode_live", "omnipotent_ready", "omniscient_live", "genesis_live", "genesis_ready", "genesis_complete", "phoenix_live", "phoenix_ready", "phoenix_complete", "resurrection_live", "resurrection_ready", "resurrection_complete", "rebirth_live", "rebirth_ready", "rebirth_complete", "utopia_live", "utopia_ready", "utopia_complete", "paradise_live", "paradise_ready", "paradise_complete", "elysium_live", "elysium_ready", "elysium_complete", "valhalla_live", "valhalla_ready", "valhalla_complete", "olympus_live", "olympus_ready", "olympus_complete", "asgard_live", "asgard_ready", "asgard_complete", "heaven_live", "heaven_ready", "heaven_complete", "eden_live", "eden_ready", "eden_complete", "arcadia_live", "arcadia_ready", "arcadia_complete", "liberation_live", "liberation_ready", "liberation_complete", "salvation_live", "salvation_ready", "salvation_complete", "redemption_live", "redemption_ready", "redemption_complete", "dawn_live", "dawn_ready", "dawn_complete", "sunrise_live", "sunrise_ready", "sunrise_complete", "aurora_live", "aurora_ready", "aurora_complete", "meridian_live", "meridian_ready", "meridian_complete", "horizon_live", "horizon_ready", "horizon_complete", "daybreak_live", "daybreak_ready", "daybreak_complete", "firstlight_live", "firstlight_ready", "firstlight_complete", "morningstar_live", "morningstar_ready", "morningstar_complete", "solstice_live", "solstice_ready", "solstice_complete", "equinox_live", "equinox_ready", "equinox_complete", "starlight_live", "starlight_ready", "starlight_complete", "moonrise_live", "moonrise_ready", "moonrise_complete", "twilight_live", "twilight_ready", "twilight_complete", "golden_hour_live", "golden_hour_ready", "golden_hour_complete", "blue_hour_live", "blue_hour_ready", "blue_hour_complete", "eventide_live", "eventide_ready", "eventide_complete", "vesper_live", "vesper_ready", "vesper_complete",
    "eclipse_live", "eclipse_ready", "eclipse_complete", "umbra_live",
    "umbra_ready", "umbra_complete", "penumbra_live", "penumbra_ready",
    "penumbra_complete", "corona_live", "corona_ready", "corona_complete",
    "nova_live", "nova_ready", "nova_complete", "supernova_live",
    "supernova_ready", "supernova_complete", "quasar_live", "quasar_ready",
    "quasar_complete", "pulsar_live", "pulsar_ready", "pulsar_complete",
    "nebula_live", "nebula_ready", "nebula_complete", "comet_live",
    "comet_ready", "comet_complete", "asteroid_live", "asteroid_ready",
    "asteroid_complete", "meteor_live", "meteor_ready", "meteor_complete",
    "zodiac_live", "zodiac_ready", "zodiac_complete", "constellation_live",
    "constellation_ready", "constellation_complete", "orbit_live", "orbit_ready",
    "perihelion_live", "perihelion_ready", "perihelion_complete", "aphelion_live",
    "aphelion_ready", "aphelion_complete", "syzygy_live", "syzygy_ready", "syzygy_complete",
    "occultation_live", "occultation_ready", "occultation_complete", "conjunction_live",
    "conjunction_ready", "conjunction_complete", "opposition_live", "opposition_ready",
    "opposition_complete", "libration_live", "libration_ready", "libration_complete",
    "nutation_live", "nutation_ready", "nutation_complete", "precession_live", "precession_ready",
    "precession_complete", "ecliptic_live", "ecliptic_ready", "ecliptic_complete",
    "solsticepoint_live", "solsticepoint_ready", "solsticepoint_complete", "equinoxpoint_live",
    "equinoxpoint_ready", "equinoxpoint_complete", "periapsis_live", "periapsis_ready",
    "periapsis_complete", "apoapsis_live", "apoapsis_ready", "apoapsis_complete", "perigee_live",
    "perigee_ready", "perigee_complete", "apogee_live", "apogee_ready", "apogee_complete",
    "nadir_live", "nadir_ready", "nadir_complete", "azimuth_live", "azimuth_ready",
    "azimuth_complete", "altitude_live", "altitude_ready", "altitude_complete", "declination_live",
    "declination_ready", "declination_complete", "sidereal_live", "sidereal_ready",
    "sidereal_complete", "parallax_live", "parallax_ready", "parallax_complete", "aberration_live",
    "aberration_ready", "aberration_complete", "obliquity_live", "obliquity_ready",
    "obliquity_complete", "terminator_live", "terminator_ready", "terminator_complete",
    "limb_live", "limb_ready", "limb_complete", "photosphere_live", "photosphere_ready",
    "photosphere_complete", "chromosphere_live", "chromosphere_ready", "chromosphere_complete",
    "magnetosphere_live", "magnetosphere_ready", "magnetosphere_complete", "ionosphere_live",
    "ionosphere_ready", "ionosphere_complete", "thermosphere_live", "thermosphere_ready",
    "thermosphere_complete",
    "exosphere_live", "exosphere_ready", "exosphere_complete", "stratosphere_live",
    "stratosphere_ready", "stratosphere_complete", "troposphere_live",
    "troposphere_ready", "troposphere_complete", "mesosphere_live", "mesosphere_ready",
    "mesosphere_complete", "heterosphere_live", "heterosphere_ready",
    "heterosphere_complete", "homosphere_live", "homosphere_ready",
    "homosphere_complete", "barosphere_live", "barosphere_ready",
    "barosphere_complete", "ozonosphere_live", "ozonosphere_ready",
    "ozonosphere_complete", "chemosphere_live", "chemosphere_ready",
    "chemosphere_complete", "plasmasphere_live", "plasmasphere_ready",
    "plasmasphere_complete", "astenosphere_live", "astenosphere_ready",
    "astenosphere_complete", "asthenosphere_live", "asthenosphere_ready",
    "asthenosphere_complete", "lithosphere_live", "lithosphere_ready",
    "lithosphere_complete", "hydrosphere_live", "hydrosphere_ready",
    "hydrosphere_complete", "biosphere_live", "biosphere_ready", "biosphere_complete",
    "geosphere_live", "geosphere_ready", "geosphere_complete",
    "cryosphere_live", "cryosphere_ready", "cryosphere_complete", "pedosphere_live",
    "pedosphere_ready", "pedosphere_complete", "anthroposphere_live",
    "anthroposphere_ready", "anthroposphere_complete", "technosphere_live",
    "technosphere_ready", "technosphere_complete", "noosphere_live", "noosphere_ready",
    "noosphere_complete", "infosphere_live", "infosphere_ready", "infosphere_complete",
    "blogosphere_live", "blogosphere_ready", "blogosphere_complete", "ecosphere_live",
    "ecosphere_ready", "ecosphere_complete", "atmosphere_live", "atmosphere_ready",
    "atmosphere_complete", "sphere_live", "sphere_ready", "sphere_complete",
    "crust_live", "crust_ready", "crust_complete",
    "mantle_live", "mantle_ready", "mantle_complete",
    "core_live", "core_ready", "core_complete",
    "inner_core_live", "inner_core_ready", "inner_core_complete",
    "outer_core_live", "outer_core_ready", "outer_core_complete",
    "moho_live", "moho_ready", "moho_complete",
    "upper_mantle_live", "upper_mantle_ready", "upper_mantle_complete",
    "lower_mantle_live", "lower_mantle_ready", "lower_mantle_complete",
    "transition_zone_live", "transition_zone_ready", "transition_zone_complete",
    "continental_crust_live", "continental_crust_ready", "continental_crust_complete",
    "oceanic_crust_live", "oceanic_crust_ready", "oceanic_crust_complete",
    "d_prime_live", "d_prime_ready", "d_prime_complete",
    "plate_live", "plate_ready", "plate_complete",
    "tectonic_live", "tectonic_ready", "tectonic_complete",
    "subduction_live", "subduction_ready", "subduction_complete",
    "rift_live", "rift_ready", "rift_complete",
    "fault_live", "fault_ready", "fault_complete",
    "seismic_live", "seismic_ready", "seismic_complete",
    "magma_live", "magma_ready", "magma_complete",
    "lava_live", "lava_ready", "lava_complete",
    "volcano_live", "volcano_ready", "volcano_complete",
    "earthquake_live", "earthquake_ready", "earthquake_complete",
    "quartz_live", "quartz_ready", "quartz_complete",
    "olivine_live", "olivine_ready", "olivine_complete",
    "basalt_live", "basalt_ready", "basalt_complete",
    "granite_live", "granite_ready", "granite_complete",
    "obsidian_live", "obsidian_ready", "obsidian_complete",
    "pumice_live", "pumice_ready", "pumice_complete",
    "rhyolite_live", "rhyolite_ready", "rhyolite_complete",
    "andesite_live", "andesite_ready", "andesite_complete",
    "gabbro_live", "gabbro_ready", "gabbro_complete",
    "diorite_live", "diorite_ready", "diorite_complete",
    "schist_live", "schist_ready", "schist_complete",
    "gneiss_live", "gneiss_ready", "gneiss_complete",
    "marble_live", "marble_ready", "marble_complete",
    "slate_live", "slate_ready", "slate_complete",
    "feldspar_live", "feldspar_ready", "feldspar_complete",
    "mica_live", "mica_ready", "mica_complete",
    "pyroxene_live", "pyroxene_ready", "pyroxene_complete",
    "amphibole_live", "amphibole_ready", "amphibole_complete",
    "calcite_live", "calcite_ready", "calcite_complete",
    "dolomite_live", "dolomite_ready", "dolomite_complete",
    "gypsum_live", "gypsum_ready", "gypsum_complete",
    "halite_live", "halite_ready", "halite_complete",
    "hematite_live", "hematite_ready", "hematite_complete",
    "magnetite_live", "magnetite_ready", "magnetite_complete",
    "pyrite_live", "pyrite_ready", "pyrite_complete",
    "galena_live", "galena_ready", "galena_complete",
    "ruby_live", "ruby_ready", "ruby_complete",
    "sapphire_live", "sapphire_ready", "sapphire_complete",
    "emerald_live", "emerald_ready", "emerald_complete",
    "topaz_live", "topaz_ready", "topaz_complete",
    "opal_live", "opal_ready", "opal_complete",
    "jade_live", "jade_ready", "jade_complete",
    "pearl_live", "pearl_ready", "pearl_complete",
    "amber_live", "amber_ready", "amber_complete",
    "coral_live", "coral_ready", "coral_complete",
    "turquoise_live", "turquoise_ready", "turquoise_complete",
    "garnet_live", "garnet_ready", "garnet_complete",
    "peridot_live", "peridot_ready", "peridot_complete",
    "amethyst_live", "amethyst_ready", "amethyst_complete",
    "citrine_live", "citrine_ready", "citrine_complete",
    "aquamarine_live", "aquamarine_ready", "aquamarine_complete",
    "moonstone_live", "moonstone_ready", "moonstone_complete",
    "sunstone_live", "sunstone_ready", "sunstone_complete",
    "labradorite_live", "labradorite_ready", "labradorite_complete",
    "fluorite_live", "fluorite_ready", "fluorite_complete",
    "azurite_live", "azurite_ready", "azurite_complete",
    "malachite_live", "malachite_ready", "malachite_complete",
    "lapis_live", "lapis_ready", "lapis_complete",
    "sodalite_live", "sodalite_ready", "sodalite_complete",
    "onyx_live", "onyx_ready", "onyx_complete",
    "beryl_live", "beryl_ready", "beryl_complete",
    "tanzanite_live", "tanzanite_ready", "tanzanite_complete",
    "spinel_live", "spinel_ready", "spinel_complete",
    "zircon_live", "zircon_ready", "zircon_complete",
    "iolite_live", "iolite_ready", "iolite_complete",
    "kunzite_live", "kunzite_ready", "kunzite_complete",
    "morganite_live", "morganite_ready", "morganite_complete",
    "apatite_live", "apatite_ready", "apatite_complete",
    "tourmaline_live", "tourmaline_ready", "tourmaline_complete",
    "alexandrite_live", "alexandrite_ready", "alexandrite_complete",
    "chrysoberyl_live", "chrysoberyl_ready", "chrysoberyl_complete",
    "danburite_live", "danburite_ready", "danburite_complete",
    "benitoite_live", "benitoite_ready", "benitoite_complete",
    "painite_live", "painite_ready", "painite_complete",
    "taaffeite_live", "taaffeite_ready", "taaffeite_complete",
    "musgravite_live", "musgravite_ready", "musgravite_complete",
    "jeremejevite_live", "jeremejevite_ready", "jeremejevite_complete",
    "grandidierite_live", "grandidierite_ready", "grandidierite_complete",
    "serendibite_live", "serendibite_ready", "serendibite_complete",
    "bixbite_live", "bixbite_ready", "bixbite_complete",
    "pezzottaite_live", "pezzottaite_ready", "pezzottaite_complete",
    "hackmanite_live", "hackmanite_ready", "hackmanite_complete",
    "titanite_live", "titanite_ready", "titanite_complete",
    "diopside_live", "diopside_ready", "diopside_complete",
    "euclase_live", "euclase_ready", "euclase_complete",
    "phenakite_live", "phenakite_ready", "phenakite_complete",
    "hambergite_live", "hambergite_ready", "hambergite_complete",
    "epidote_live", "epidote_ready", "epidote_complete",
    "prehnite_live", "prehnite_ready", "prehnite_complete",
    "datolite_live", "datolite_ready", "datolite_complete",
    "axinite_live", "axinite_ready", "axinite_complete",
    "vesuvianite_live", "vesuvianite_ready", "vesuvianite_complete",
    "scapolite_live", "scapolite_ready", "scapolite_complete",
    "lazurite_live", "lazurite_ready", "lazurite_complete",
    "charoite_live", "charoite_ready", "charoite_complete",
    "sugilite_live", "sugilite_ready", "sugilite_complete",
    "kyanite_live", "kyanite_ready", "kyanite_complete",
    "sillimanite_live", "sillimanite_ready", "sillimanite_complete",
    "andalusite_live", "andalusite_ready", "andalusite_complete",
    "staurolite_live", "staurolite_ready", "staurolite_complete",
    "cordierite_live", "cordierite_ready", "cordierite_complete",
    "dumortierite_live", "dumortierite_ready", "dumortierite_complete",
    "zoisite_live", "zoisite_ready", "zoisite_complete",
    "clinozoisite_live", "clinozoisite_ready", "clinozoisite_complete",
    "pumpellyite_live", "pumpellyite_ready", "pumpellyite_complete",
    "lawsonite_live", "lawsonite_ready", "lawsonite_complete",
    "glaucophane_live", "glaucophane_ready", "glaucophane_complete",
    "jadeite_live", "jadeite_ready", "jadeite_complete",
    "omphacite_live", "omphacite_ready", "omphacite_complete",
    "aegirine_live", "aegirine_ready", "aegirine_complete",
    "riebeckite_live", "riebeckite_ready", "riebeckite_complete",
    "arfvedsonite_live", "arfvedsonite_ready", "arfvedsonite_complete",
    "hastingsite_live", "hastingsite_ready", "hastingsite_complete",
    "pargasite_live", "pargasite_ready", "pargasite_complete",
    "edenite_live", "edenite_ready", "edenite_complete",
    "tremolite_live", "tremolite_ready", "tremolite_complete",
    "actinolite_live", "actinolite_ready", "actinolite_complete",
    "anthophyllite_live", "anthophyllite_ready", "anthophyllite_complete",
    "cummingtonite_live", "cummingtonite_ready", "cummingtonite_complete",
    "grunerite_live", "grunerite_ready", "grunerite_complete",
    "augite_live", "augite_ready", "augite_complete",
    "hedenbergite_live", "hedenbergite_ready", "hedenbergite_complete",
    "enstatite_live", "enstatite_ready", "enstatite_complete",
    "ferrosilite_live", "ferrosilite_ready", "ferrosilite_complete",
    "hypersthene_live", "hypersthene_ready", "hypersthene_complete",
    "pigeonite_live", "pigeonite_ready", "pigeonite_complete",
    "spodumene_live", "spodumene_ready", "spodumene_complete",
    "wollastonite_live", "wollastonite_ready", "wollastonite_complete",
    "rhodonite_live", "rhodonite_ready", "rhodonite_complete",
    "bustamite_live", "bustamite_ready", "bustamite_complete",
    "babingtonite_live", "babingtonite_ready", "babingtonite_complete",
    "pectolite_live", "pectolite_ready", "pectolite_complete",
    "almandine_live", "almandine_ready", "almandine_complete",
    "pyrope_live", "pyrope_ready", "pyrope_complete",
    "spessartine_live", "spessartine_ready", "spessartine_complete",
    "grossular_live", "grossular_ready", "grossular_complete",
    "andradite_live", "andradite_ready", "andradite_complete",
    "uvarovite_live", "uvarovite_ready", "uvarovite_complete",
    "hydrogrossular_live", "hydrogrossular_ready", "hydrogrossular_complete",
    "katoite_live", "katoite_ready", "katoite_complete",
    "goldmanite_live", "goldmanite_ready", "goldmanite_complete",
    "kimzeyite_live", "kimzeyite_ready", "kimzeyite_complete",
    "schorlomite_live", "schorlomite_ready", "schorlomite_complete",
    "morimotoite_live", "morimotoite_ready", "morimotoite_complete",
    "albite_live", "albite_ready", "albite_complete",
    "anorthite_live", "anorthite_ready", "anorthite_complete",
    "orthoclase_live", "orthoclase_ready", "orthoclase_complete",
    "microcline_live", "microcline_ready", "microcline_complete",
    "sanidine_live", "sanidine_ready", "sanidine_complete",
    "oligoclase_live", "oligoclase_ready", "oligoclase_complete",
    "andesine_live", "andesine_ready", "andesine_complete",
    "bytownite_live", "bytownite_ready", "bytownite_complete",
    "celsian_live", "celsian_ready", "celsian_complete",
    "hyalophane_live", "hyalophane_ready", "hyalophane_complete",
    "buddingtonite_live", "buddingtonite_ready", "buddingtonite_complete",
    "reedmergnerite_live", "reedmergnerite_ready", "reedmergnerite_complete",
    "muscovite_live", "muscovite_ready", "muscovite_complete",
    "biotite_live", "biotite_ready", "biotite_complete",
    "phlogopite_live", "phlogopite_ready", "phlogopite_complete",
    "lepidolite_live", "lepidolite_ready", "lepidolite_complete",
    "paragonite_live", "paragonite_ready", "paragonite_complete",
    "margarite_live", "margarite_ready", "margarite_complete",
    "clintonite_live", "clintonite_ready", "clintonite_complete",
    "annite_live", "annite_ready", "annite_complete",
    "eastonite_live", "eastonite_ready", "eastonite_complete",
    "siderophyllite_live", "siderophyllite_ready", "siderophyllite_complete",
    "polylithionite_live", "polylithionite_ready", "polylithionite_complete",
    "taeniolite_live", "taeniolite_ready", "taeniolite_complete",
    "forsterite_live", "forsterite_ready", "forsterite_complete",
    "fayalite_live", "fayalite_ready", "fayalite_complete",
    "tephroite_live", "tephroite_ready", "tephroite_complete",
    "monticellite_live", "monticellite_ready", "monticellite_complete",
    "kirschsteinite_live", "kirschsteinite_ready", "kirschsteinite_complete",
    "glaucochroite_live", "glaucochroite_ready", "glaucochroite_complete",
    "liebenbergite_live", "liebenbergite_ready", "liebenbergite_complete",
    "knebelite_live", "knebelite_ready", "knebelite_complete",
    "hortonolite_live", "hortonolite_ready", "hortonolite_complete",
    "ringwoodite_live", "ringwoodite_ready", "ringwoodite_complete",
    "wadsleyite_live", "wadsleyite_ready", "wadsleyite_complete",
    "calcioolivine_live", "calcioolivine_ready", "calcioolivine_complete",
    "clinoenstatite_live", "clinoenstatite_ready", "clinoenstatite_complete",
    "clinoferrosilite_live", "clinoferrosilite_ready", "clinoferrosilite_complete",
    "johannsenite_live", "johannsenite_ready", "johannsenite_complete",
    "petedunnite_live", "petedunnite_ready", "petedunnite_complete",
    "esseneite_live", "esseneite_ready", "esseneite_complete",
    "kosmochlor_live", "kosmochlor_ready", "kosmochlor_complete",
    "donpeacorite_live", "donpeacorite_ready", "donpeacorite_complete",
    "kanoite_live", "kanoite_ready", "kanoite_complete",
    "namansilite_live", "namansilite_ready", "namansilite_complete",
    "natalyite_live", "natalyite_ready", "natalyite_complete",
    "jervisite_live", "jervisite_ready", "jervisite_complete",
    "burnettite_live", "burnettite_ready", "burnettite_complete",
    "natrolite_live", "natrolite_ready", "natrolite_complete",
    "scolecite_live", "scolecite_ready", "scolecite_complete",
    "mesolite_live", "mesolite_ready", "mesolite_complete",
    "thomsonite_live", "thomsonite_ready", "thomsonite_complete",
    "gonnardite_live", "gonnardite_ready", "gonnardite_complete",
    "edingtonite_live", "edingtonite_ready", "edingtonite_complete",
    "laumontite_live", "laumontite_ready", "laumontite_complete",
    "heulandite_live", "heulandite_ready", "heulandite_complete",
    "clinoptilolite_live", "clinoptilolite_ready", "clinoptilolite_complete",
    "stilbite_live", "stilbite_ready", "stilbite_complete",
    "chabazite_live", "chabazite_ready", "chabazite_complete",
    "analcime_live", "analcime_ready", "analcime_complete",
    "hornblende_live", "hornblende_ready", "hornblende_complete",
    "magnesiohornblende_live", "magnesiohornblende_ready", "magnesiohornblende_complete",
    "ferrohornblende_live", "ferrohornblende_ready", "ferrohornblende_complete",
    "tschermakite_live", "tschermakite_ready", "tschermakite_complete",
    "kaersutite_live", "kaersutite_ready", "kaersutite_complete",
    "richterite_live", "richterite_ready", "richterite_complete",
    "winchite_live", "winchite_ready", "winchite_complete",
    "barroisite_live", "barroisite_ready", "barroisite_complete",
    "nyboite_live", "nyboite_ready", "nyboite_complete",
    "sadanagaite_live", "sadanagaite_ready", "sadanagaite_complete",
    "ferropargasite_live", "ferropargasite_ready", "ferropargasite_complete",
    "magnesiohastingsite_live", "magnesiohastingsite_ready", "magnesiohastingsite_complete",
    "dravite_live", "dravite_ready", "dravite_complete",
    "elbaite_live", "elbaite_ready", "elbaite_complete",
    "liddicoatite_live", "liddicoatite_ready", "liddicoatite_complete",
    "uvite_live", "uvite_ready", "uvite_complete",
    "buergerite_live", "buergerite_ready", "buergerite_complete",
    "chromdravite_live", "chromdravite_ready", "chromdravite_complete",
    "foitite_live", "foitite_ready", "foitite_complete",
    "magnesiofoitite_live", "magnesiofoitite_ready", "magnesiofoitite_complete",
    "olenite_live", "olenite_ready", "olenite_complete",
    "povondraite_live", "povondraite_ready", "povondraite_complete",
    "rossmanite_live", "rossmanite_ready", "rossmanite_complete",
    "tsilaisite_live", "tsilaisite_ready", "tsilaisite_complete",
    "hercynite_live", "hercynite_ready", "hercynite_complete",
    "galaxite_live", "galaxite_ready", "galaxite_complete",
    "gahnite_live", "gahnite_ready", "gahnite_complete",
    "franklinite_live", "franklinite_ready", "franklinite_complete",
    "chromite_live", "chromite_ready", "chromite_complete",
    "jacobsite_live", "jacobsite_ready", "jacobsite_complete",
    "magnesioferrite_live", "magnesioferrite_ready", "magnesioferrite_complete",
    "trevorite_live", "trevorite_ready", "trevorite_complete",
    "ulvospinel_live", "ulvospinel_ready", "ulvospinel_complete",
    "cuprospinel_live", "cuprospinel_ready", "cuprospinel_complete",
    "zincochromite_live", "zincochromite_ready", "zincochromite_complete",
    "magnesiochromite_live", "magnesiochromite_ready", "magnesiochromite_complete",
    "fluorapatite_live", "fluorapatite_ready", "fluorapatite_complete",
    "hydroxylapatite_live", "hydroxylapatite_ready", "hydroxylapatite_complete",
    "chlorapatite_live", "chlorapatite_ready", "chlorapatite_complete",
    "bromapatite_live", "bromapatite_ready", "bromapatite_complete",
    "svabite_live", "svabite_ready", "svabite_complete",
    "pyromorphite_live", "pyromorphite_ready", "pyromorphite_complete",
    "mimetite_live", "mimetite_ready", "mimetite_complete",
    "vanadinite_live", "vanadinite_ready", "vanadinite_complete",
    "johnbaumite_live", "johnbaumite_ready", "johnbaumite_complete",
    "turneaureite_live", "turneaureite_ready", "turneaureite_complete",
    "fluorcaphite_live", "fluorcaphite_ready", "fluorcaphite_complete",
    "hydroxylpyromorphite_live", "hydroxylpyromorphite_ready", "hydroxylpyromorphite_complete",
    "clinochlore_live", "clinochlore_ready", "clinochlore_complete",
    "chamosite_live", "chamosite_ready", "chamosite_complete",
    "pennantite_live", "pennantite_ready", "pennantite_complete",
    "nimite_live", "nimite_ready", "nimite_complete",
    "baileychlore_live", "baileychlore_ready", "baileychlore_complete",
    "cookeite_live", "cookeite_ready", "cookeite_complete",
    "donbassite_live", "donbassite_ready", "donbassite_complete",
    "gonyerite_live", "gonyerite_ready", "gonyerite_complete",
    "orthochamosite_live", "orthochamosite_ready", "orthochamosite_complete",
    "sudoite_live", "sudoite_ready", "sudoite_complete",
    "franklinfurnaceite_live", "franklinfurnaceite_ready", "franklinfurnaceite_complete",
    "borocookeite_live", "borocookeite_ready", "borocookeite_complete",
    "antigorite_live", "antigorite_ready", "antigorite_complete",
    "chrysotile_live", "chrysotile_ready", "chrysotile_complete",
    "lizardite_live", "lizardite_ready", "lizardite_complete",
    "amesite_live", "amesite_ready", "amesite_complete",
    "berthierine_live", "berthierine_ready", "berthierine_complete",
    "cronstedtite_live", "cronstedtite_ready", "cronstedtite_complete",
    "greenalite_live", "greenalite_ready", "greenalite_complete",
    "kellyite_live", "kellyite_ready", "kellyite_complete",
    "pecoraite_live", "pecoraite_ready", "pecoraite_complete",
    "nepouite_live", "nepouite_ready", "nepouite_complete",
    "brindleyite_live", "brindleyite_ready", "brindleyite_complete",
    "fraipontite_live", "fraipontite_ready", "fraipontite_complete",
    "talc_live", "talc_ready", "talc_complete",
    "pyrophyllite_live", "pyrophyllite_ready", "pyrophyllite_complete",
    "minnesotaite_live", "minnesotaite_ready", "minnesotaite_complete",
    "willemseite_live", "willemseite_ready", "willemseite_complete",
    "kerolite_live", "kerolite_ready", "kerolite_complete",
    "pimelite_live", "pimelite_ready", "pimelite_complete",
    "stevensite_live", "stevensite_ready", "stevensite_complete",
    "saponite_live", "saponite_ready", "saponite_complete",
    "hectorite_live", "hectorite_ready", "hectorite_complete",
    "sauconite_live", "sauconite_ready", "sauconite_complete",
    "beidellite_live", "beidellite_ready", "beidellite_complete",
    "montmorillonite_live", "montmorillonite_ready", "montmorillonite_complete",
    "kaolinite_live", "kaolinite_ready", "kaolinite_complete",
    "dickite_live", "dickite_ready", "dickite_complete",
    "nacrite_live", "nacrite_ready", "nacrite_complete",
    "halloysite_live", "halloysite_ready", "halloysite_complete",
    "endellite_live", "endellite_ready", "endellite_complete",
    "illite_live", "illite_ready", "illite_complete",
    "glauconite_live", "glauconite_ready", "glauconite_complete",
    "celadonite_live", "celadonite_ready", "celadonite_complete",
    "vermiculite_live", "vermiculite_ready", "vermiculite_complete",
    "palygorskite_live", "palygorskite_ready", "palygorskite_complete",
    "sepiolite_live", "sepiolite_ready", "sepiolite_complete",
    "allophane_live", "allophane_ready", "allophane_complete",
    "nepheline_live", "nepheline_ready", "nepheline_complete",
    "kalsilite_live", "kalsilite_ready", "kalsilite_complete",
    "leucite_live", "leucite_ready", "leucite_complete",
    "hauyne_live", "hauyne_ready", "hauyne_complete",
    "nosean_live", "nosean_ready", "nosean_complete",
    "cancrinite_live", "cancrinite_ready", "cancrinite_complete",
    "pollucite_live", "pollucite_ready", "pollucite_complete",
    "wairakite_live", "wairakite_ready", "wairakite_complete",
    "melilite_live", "melilite_ready", "melilite_complete",
    "akermanite_live", "akermanite_ready", "akermanite_complete",
    "gehlenite_live", "gehlenite_ready", "gehlenite_complete",
    "hardystonite_live", "hardystonite_ready", "hardystonite_complete",
    "marialite_live", "marialite_ready", "marialite_complete",
    "meionite_live", "meionite_ready", "meionite_complete",
    "silvialite_live", "silvialite_ready", "silvialite_complete",
    "mizzonite_live", "mizzonite_ready", "mizzonite_complete",
    "dipyre_live", "dipyre_ready", "dipyre_complete",
    "wernerite_live", "wernerite_ready", "wernerite_complete",
    "tugtupite_live", "tugtupite_ready", "tugtupite_complete",
    "chkalovite_live", "chkalovite_ready", "chkalovite_complete",
    "vishnevite_live", "vishnevite_ready", "vishnevite_complete",
    "pitiglianoite_live", "pitiglianoite_ready", "pitiglianoite_complete",
    "bystrite_live", "bystrite_ready", "bystrite_complete",
    "afghanite_live", "afghanite_ready", "afghanite_complete",
    "franzinite_live", "franzinite_ready", "franzinite_complete",
    "sacrofanite_live", "sacrofanite_ready", "sacrofanite_complete",
    "giuseppettite_live", "giuseppettite_ready", "giuseppettite_complete",
    "davyne_live", "davyne_ready", "davyne_complete",
    "microsommite_live", "microsommite_ready", "microsommite_complete",
    "liottite_live", "liottite_ready", "liottite_complete",
    "fantappieite_live", "fantappieite_ready", "fantappieite_complete",
    "marinellite_live", "marinellite_ready", "marinellite_complete",
    "quadridavyne_live", "quadridavyne_ready", "quadridavyne_complete",
    "tounkite_live", "tounkite_ready", "tounkite_complete",
    "alloriite_live", "alloriite_ready", "alloriite_complete",
    "kircherite_live", "kircherite_ready", "kircherite_complete",
    "borax_live", "borax_ready", "borax_complete",
    "kernite_live", "kernite_ready", "kernite_complete",
    "ulexite_live", "ulexite_ready", "ulexite_complete",
    "colemanite_live", "colemanite_ready", "colemanite_complete",
    "tincalconite_live", "tincalconite_ready", "tincalconite_complete",
    "priceite_live", "priceite_ready", "priceite_complete",
    "inyoite_live", "inyoite_ready", "inyoite_complete",
    "meyerhofferite_live", "meyerhofferite_ready", "meyerhofferite_complete",
    "hydroboracite_live", "hydroboracite_ready", "hydroboracite_complete",
    "pinnoite_live", "pinnoite_ready", "pinnoite_complete",
    "sassolite_live", "sassolite_ready", "sassolite_complete",
    "larderellite_live", "larderellite_ready", "larderellite_complete",
    "anhydrite_live", "anhydrite_ready", "anhydrite_complete",
    "barite_live", "barite_ready", "barite_complete",
    "celestine_live", "celestine_ready", "celestine_complete",
    "anglesite_live", "anglesite_ready", "anglesite_complete",
    "epsomite_live", "epsomite_ready", "epsomite_complete",
    "melanterite_live", "melanterite_ready", "melanterite_complete",
    "chalcanthite_live", "chalcanthite_ready", "chalcanthite_complete",
    "kainite_live", "kainite_ready", "kainite_complete",
    "polyhalite_live", "polyhalite_ready", "polyhalite_complete",
    "glauberite_live", "glauberite_ready", "glauberite_complete",
    "jarosite_live", "jarosite_ready", "jarosite_complete",
    "alunite_live", "alunite_ready", "alunite_complete",
    "vaterite_live", "vaterite_ready", "vaterite_complete",
    "aragonite_live", "aragonite_ready", "aragonite_complete",
    "siderite_live", "siderite_ready", "siderite_complete",
    "rhodochrosite_live", "rhodochrosite_ready", "rhodochrosite_complete",
    "smithsonite_live", "smithsonite_ready", "smithsonite_complete",
    "witherite_live", "witherite_ready", "witherite_complete",
    "strontianite_live", "strontianite_ready", "strontianite_complete",
    "cerussite_live", "cerussite_ready", "cerussite_complete",
    "magnesite_live", "magnesite_ready", "magnesite_complete",
    "ankerite_live", "ankerite_ready", "ankerite_complete",
    "kutnohorite_live", "kutnohorite_ready", "kutnohorite_complete",
    "otavite_live", "otavite_ready", "otavite_complete",
    "carbonate_live", "carbonate_ready", "carbonate_complete",
    "halide_live", "halide_ready", "halide_complete",
    "sylvite_live", "sylvite_ready", "sylvite_complete",
    "carnallite_live", "carnallite_ready", "carnallite_complete",
    "cryolite_live", "cryolite_ready", "cryolite_complete",
    "atacamite_live", "atacamite_ready", "atacamite_complete",
    "chlorargyrite_live", "chlorargyrite_ready", "chlorargyrite_complete",
    "bromargyrite_live", "bromargyrite_ready", "bromargyrite_complete",
    "iodargyrite_live", "iodargyrite_ready", "iodargyrite_complete",
    "villiaumite_live", "villiaumite_ready", "villiaumite_complete",
    "cotunnite_live", "cotunnite_ready", "cotunnite_complete",
    "laurionite_live", "laurionite_ready", "laurionite_complete",
    "nantokite_live", "nantokite_ready", "nantokite_complete",
    "oxide_live", "oxide_ready", "oxide_complete",
    "cuprite_live", "cuprite_ready", "cuprite_complete",
    "zincite_live", "zincite_ready", "zincite_complete",
    "corundum_live", "corundum_ready", "corundum_complete",
    "rutile_live", "rutile_ready", "rutile_complete",
    "cassiterite_live", "cassiterite_ready", "cassiterite_complete",
    "ilmenite_live", "ilmenite_ready", "ilmenite_complete",
    "periclase_live", "periclase_ready", "periclase_complete",
    "tenorite_live", "tenorite_ready", "tenorite_complete",
    "goethite_live", "goethite_ready", "goethite_complete",
    "gibbsite_live", "gibbsite_ready", "gibbsite_complete",
    "brucite_live", "brucite_ready", "brucite_complete",
    "sulfide_live", "sulfide_ready", "sulfide_complete",
    "chalcopyrite_live", "chalcopyrite_ready", "chalcopyrite_complete",
    "sphalerite_live", "sphalerite_ready", "sphalerite_complete",
    "cinnabar_live", "cinnabar_ready", "cinnabar_complete",
    "stibnite_live", "stibnite_ready", "stibnite_complete",
    "molybdenite_live", "molybdenite_ready", "molybdenite_complete",
    "bornite_live", "bornite_ready", "bornite_complete",
    "chalcocite_live", "chalcocite_ready", "chalcocite_complete",
    "covellite_live", "covellite_ready", "covellite_complete",
    "arsenopyrite_live", "arsenopyrite_ready", "arsenopyrite_complete",
    "pyrrhotite_live", "pyrrhotite_ready", "pyrrhotite_complete",
    "sulfosalt_live", "sulfosalt_ready", "sulfosalt_complete",
    "tetrahedrite_live", "tetrahedrite_ready", "tetrahedrite_complete",
    "tennantite_live", "tennantite_ready", "tennantite_complete",
    "proustite_live", "proustite_ready", "proustite_complete",
    "pyrargyrite_live", "pyrargyrite_ready", "pyrargyrite_complete",
    "enargite_live", "enargite_ready", "enargite_complete",
    "bournonite_live", "bournonite_ready", "bournonite_complete",
    "jamesonite_live", "jamesonite_ready", "jamesonite_complete",
    "boulangerite_live", "boulangerite_ready", "boulangerite_complete",
    "stephanite_live", "stephanite_ready", "stephanite_complete",
    "polybasite_live", "polybasite_ready", "polybasite_complete",
    "telluride_live", "telluride_ready", "telluride_complete",
    "calaverite_live", "calaverite_ready", "calaverite_complete",
    "sylvanite_live", "sylvanite_ready", "sylvanite_complete",
    "hessite_live", "hessite_ready", "hessite_complete",
    "petzite_live", "petzite_ready", "petzite_complete",
    "krennerite_live", "krennerite_ready", "krennerite_complete",
    "nagyagite_live", "nagyagite_ready", "nagyagite_complete",
    "altaite_live", "altaite_ready", "altaite_complete",
    "coloradoite_live", "coloradoite_ready", "coloradoite_complete",
    "melonite_live", "melonite_ready", "melonite_complete",
    "tetradymite_live", "tetradymite_ready", "tetradymite_complete",
    "selenide_live", "selenide_ready", "selenide_complete",
    "clausthalite_live", "clausthalite_ready", "clausthalite_complete",
    "tiemannite_live", "tiemannite_ready", "tiemannite_complete",
    "naumannite_live", "naumannite_ready", "naumannite_complete",
    "umangite_live", "umangite_ready", "umangite_complete",
    "berzelianite_live", "berzelianite_ready", "berzelianite_complete",
    "eucairite_live", "eucairite_ready", "eucairite_complete",
    "crookesite_live", "crookesite_ready", "crookesite_complete",
    "klockmannite_live", "klockmannite_ready", "klockmannite_complete",
    "krutaite_live", "krutaite_ready", "krutaite_complete",
    "athabascaite_live", "athabascaite_ready", "athabascaite_complete",
    "arsenide_live", "arsenide_ready", "arsenide_complete",
    "nickeline_live", "nickeline_ready", "nickeline_complete",
    "rammelsbergite_live", "rammelsbergite_ready", "rammelsbergite_complete",
    "safflorite_live", "safflorite_ready", "safflorite_complete",
    "loellingite_live", "loellingite_ready", "loellingite_complete",
    "skutterudite_live", "skutterudite_ready", "skutterudite_complete",
    "sperrylite_live", "sperrylite_ready", "sperrylite_complete",
    "maucherite_live", "maucherite_ready", "maucherite_complete",
    "orcelite_live", "orcelite_ready", "orcelite_complete",
    "westerveldite_live", "westerveldite_ready", "westerveldite_complete",
    "modderite_live", "modderite_ready", "modderite_complete",
    "antimonide_live", "antimonide_ready", "antimonide_complete",
    "dyscrasite_live", "dyscrasite_ready", "dyscrasite_complete",
    "allargentum_live", "allargentum_ready", "allargentum_complete",
    "breithauptite_live", "breithauptite_ready", "breithauptite_complete",
    "nisbite_live", "nisbite_ready", "nisbite_complete",
    "aurostibite_live", "aurostibite_ready", "aurostibite_complete",
    "stibiopalladinite_live", "stibiopalladinite_ready", "stibiopalladinite_complete",
    "sudburyite_live", "sudburyite_ready", "sudburyite_complete",
    "mertieite_live", "mertieite_ready", "mertieite_complete",
    "isomertieite_live", "isomertieite_ready", "isomertieite_complete",
    "stistaite_live", "stistaite_ready", "stistaite_complete",
    "bismuthide_live", "bismuthide_ready", "bismuthide_complete",
    "maldonite_live", "maldonite_ready", "maldonite_complete",
    "michenerite_live", "michenerite_ready", "michenerite_complete",
    "froodite_live", "froodite_ready", "froodite_complete",
    "insizwaite_live", "insizwaite_ready", "insizwaite_complete",
    "sobolevskite_live", "sobolevskite_ready", "sobolevskite_complete",
    "polarite_live", "polarite_ready", "polarite_complete",
    "testibiopalladite_live", "testibiopalladite_ready", "testibiopalladite_complete",
    "palladobismutharsenide_live", "palladobismutharsenide_ready", "palladobismutharsenide_complete",
    "jonassonite_live", "jonassonite_ready", "jonassonite_complete",
    "bismuthinite_live", "bismuthinite_ready", "bismuthinite_complete",
    "phosphide_live", "phosphide_ready", "phosphide_complete",
    "schreibersite_live", "schreibersite_ready", "schreibersite_complete",
    "barringerite_live", "barringerite_ready", "barringerite_complete",
    "florenskyite_live", "florenskyite_ready", "florenskyite_complete",
    "melliniite_live", "melliniite_ready", "melliniite_complete",
    "monipite_live", "monipite_ready", "monipite_complete",
    "nickelphosphide_live", "nickelphosphide_ready", "nickelphosphide_complete",
    "allabogdanite_live", "allabogdanite_ready", "allabogdanite_complete",
    "andreyivanovite_live", "andreyivanovite_ready", "andreyivanovite_complete",
    "halamishite_live", "halamishite_ready", "halamishite_complete",
    "transjordanite_live", "transjordanite_ready", "transjordanite_complete",
    "carbide_live", "carbide_ready", "carbide_complete",
    "cohenite_live", "cohenite_ready", "cohenite_complete",
    "haxonite_live", "haxonite_ready", "haxonite_complete",
    "isovite_live", "isovite_ready", "isovite_complete",
    "khamrabaevite_live", "khamrabaevite_ready", "khamrabaevite_complete",
    "moissanite_live", "moissanite_ready", "moissanite_complete",
    "niobocarbide_live", "niobocarbide_ready", "niobocarbide_complete",
    "tantalcarbide_live", "tantalcarbide_ready", "tantalcarbide_complete",
    "tongbaite_live", "tongbaite_ready", "tongbaite_complete",
    "yarlongite_live", "yarlongite_ready", "yarlongite_complete",
    "qusongite_live", "qusongite_ready", "qusongite_complete",
    "chromate_live", "chromate_ready", "chromate_complete",
    "crocoite_live", "crocoite_ready", "crocoite_complete",
    "vauquelinite_live", "vauquelinite_ready", "vauquelinite_complete",
    "phoenicochroite_live", "phoenicochroite_ready", "phoenicochroite_complete",
    "iranite_live", "iranite_ready", "iranite_complete",
    "dietzeite_live", "dietzeite_ready", "dietzeite_complete",
    "tarapacaite_live", "tarapacaite_ready", "tarapacaite_complete",
    "lopezite_live", "lopezite_ready", "lopezite_complete",
    "hashemite_live", "hashemite_ready", "hashemite_complete",
    "chromatite_live", "chromatite_ready", "chromatite_complete",
    "edoylerite_live", "edoylerite_ready", "edoylerite_complete",
    "tungstate_live", "tungstate_ready", "tungstate_complete",
    "scheelite_live", "scheelite_ready", "scheelite_complete",
    "wolframite_live", "wolframite_ready", "wolframite_complete",
    "ferberite_live", "ferberite_ready", "ferberite_complete",
    "huebnerite_live", "huebnerite_ready", "huebnerite_complete",
    "stolzite_live", "stolzite_ready", "stolzite_complete",
    "raspite_live", "raspite_ready", "raspite_complete",
    "anthoinite_live", "anthoinite_ready", "anthoinite_complete",
    "cuprotungstate_live", "cuprotungstate_ready", "cuprotungstate_complete",
    "tungstite_live", "tungstite_ready", "tungstite_complete",
    "hydrotungstite_live", "hydrotungstite_ready", "hydrotungstite_complete",
    "vanadate_live", "vanadate_ready", "vanadate_complete",
    "descloizite_live", "descloizite_ready", "descloizite_complete",
    "mottramite_live", "mottramite_ready", "mottramite_complete",
    "cuprodescloizite_live", "cuprodescloizite_ready", "cuprodescloizite_complete",
    "brackebuschite_live", "brackebuschite_ready", "brackebuschite_complete",
    "gamagarite_live", "gamagarite_ready", "gamagarite_complete",
    "pyrobelonite_live", "pyrobelonite_ready", "pyrobelonite_complete",
    "volborthite_live", "volborthite_ready", "volborthite_complete",
    "tangeite_live", "tangeite_ready", "tangeite_complete",
    "karpenkoite_live", "karpenkoite_ready", "karpenkoite_complete",
    "coulsonite_live", "coulsonite_ready", "coulsonite_complete",
    "arsenate_live", "arsenate_ready", "arsenate_complete",
    "adamite_live", "adamite_ready", "adamite_complete",
    "olivenite_live", "olivenite_ready", "olivenite_complete",
    "scorodite_live", "scorodite_ready", "scorodite_complete",
    "erythrite_live", "erythrite_ready", "erythrite_complete",
    "annabergite_live", "annabergite_ready", "annabergite_complete",
    "conichalcite_live", "conichalcite_ready", "conichalcite_complete",
    "austinite_live", "austinite_ready", "austinite_complete",
    "duftite_live", "duftite_ready", "duftite_complete",
    "bayldonite_live", "bayldonite_ready", "bayldonite_complete",
    "legrandite_live", "legrandite_ready", "legrandite_complete",
    "arsenite_live", "arsenite_ready", "arsenite_complete",
    "trippkeite_live", "trippkeite_ready", "trippkeite_complete",
    "reinerite_live", "reinerite_ready", "reinerite_complete",
    "schneiderhohnite_live", "schneiderhohnite_ready", "schneiderhohnite_complete",
    "karibibite_live", "karibibite_ready", "karibibite_complete",
    "ludlockite_live", "ludlockite_ready", "ludlockite_complete",
    "paulmooreite_live", "paulmooreite_ready", "paulmooreite_complete",
    "gebhardite_live", "gebhardite_ready", "gebhardite_complete",
    "effenbergerite_live", "effenbergerite_ready", "effenbergerite_complete",
    "stenhuggarite_live", "stenhuggarite_ready", "stenhuggarite_complete",
    "fetiasite_live", "fetiasite_ready", "fetiasite_complete",
    "phosphate_live", "phosphate_ready", "phosphate_complete",
    "monazite_live", "monazite_ready", "monazite_complete",
    "xenotime_live", "xenotime_ready", "xenotime_complete",
    "vivianite_live", "vivianite_ready", "vivianite_complete",
    "wavellite_live", "wavellite_ready", "wavellite_complete",
    "variscite_live", "variscite_ready", "variscite_complete",
    "strengite_live", "strengite_ready", "strengite_complete",
    "phosphophyllite_live", "phosphophyllite_ready", "phosphophyllite_complete",
    "hopeite_live", "hopeite_ready", "hopeite_complete",
    "tarbuttite_live", "tarbuttite_ready", "tarbuttite_complete",
    "amblygonite_live", "amblygonite_ready", "amblygonite_complete",
    "selenite_live", "selenite_ready", "selenite_complete",
    "chalcomenite_live", "chalcomenite_ready", "chalcomenite_complete",
    "cobaltomenite_live", "cobaltomenite_ready", "cobaltomenite_complete",
    "ahlfeldite_live", "ahlfeldite_ready", "ahlfeldite_complete",
    "mandarinite_live", "mandarinite_ready", "mandarinite_complete",
    "poughite_live", "poughite_ready", "poughite_complete",
    "molybdomenite_live", "molybdomenite_ready", "molybdomenite_complete",
    "downeyite_live", "downeyite_ready", "downeyite_complete",
    "graemite_live", "graemite_ready", "graemite_complete",
    "ilinskite_live", "ilinskite_ready", "ilinskite_complete",
    "sofiite_live", "sofiite_ready", "sofiite_complete",
    "tellurite_live", "tellurite_ready", "tellurite_complete",
    "paratellurite_live", "paratellurite_ready", "paratellurite_complete",
    "emmonsite_live", "emmonsite_ready", "emmonsite_complete",
    "mackayite_live", "mackayite_ready", "mackayite_complete",
    "sonoraite_live", "sonoraite_ready", "sonoraite_complete",
    "denningite_live", "denningite_ready", "denningite_complete",
    "zemannite_live", "zemannite_ready", "zemannite_complete",
    "spiroffite_live", "spiroffite_ready", "spiroffite_complete",
    "walfordite_live", "walfordite_ready", "walfordite_complete",
    "choloalite_live", "choloalite_ready", "choloalite_complete",
    "rodalquilarite_live", "rodalquilarite_ready", "rodalquilarite_complete",
    "iodate_live", "iodate_ready", "iodate_complete",
    "lautarite_live", "lautarite_ready", "lautarite_complete",
    "salesite_live", "salesite_ready", "salesite_complete",
    "bellingerite_live", "bellingerite_ready", "bellingerite_complete",
    "bruggenite_live", "bruggenite_ready", "bruggenite_complete",
    "schwartzembergite_live", "schwartzembergite_ready", "schwartzembergite_complete",
    "seeligerite_live", "seeligerite_ready", "seeligerite_complete",
    "tocornalite_live", "tocornalite_ready", "tocornalite_complete",
    "marshite_live", "marshite_ready", "marshite_complete",
    "miersite_live", "miersite_ready", "miersite_complete",
    "coccinite_live", "coccinite_ready", "coccinite_complete",
    "nitrate_live", "nitrate_ready", "nitrate_complete",
    "nitratine_live", "nitratine_ready", "nitratine_complete",
    "niter_live", "niter_ready", "niter_complete",
    "nitrobarite_live", "nitrobarite_ready", "nitrobarite_complete",
    "nitromagnesite_live", "nitromagnesite_ready", "nitromagnesite_complete",
    "nitrocalcite_live", "nitrocalcite_ready", "nitrocalcite_complete",
    "darapskite_live", "darapskite_ready", "darapskite_complete",
    "gerhardtite_live", "gerhardtite_ready", "gerhardtite_complete",
    "likasite_live", "likasite_ready", "likasite_complete",
    "buttgenbachite_live", "buttgenbachite_ready", "buttgenbachite_complete",
    "mbobomkulite_live", "mbobomkulite_ready", "mbobomkulite_complete",
    "oxalate_live", "oxalate_ready", "oxalate_complete",
    "whewellite_live", "whewellite_ready", "whewellite_complete",
    "weddellite_live", "weddellite_ready", "weddellite_complete",
    "humboldtine_live", "humboldtine_ready", "humboldtine_complete",
    "moolooite_live", "moolooite_ready", "moolooite_complete",
    "glushinskite_live", "glushinskite_ready", "glushinskite_complete",
    "natroxalate_live", "natroxalate_ready", "natroxalate_complete",
    "minguzzite_live", "minguzzite_ready", "minguzzite_complete",
    "stepanovite_live", "stepanovite_ready", "stepanovite_complete",
    "zhemchuzhnikovite_live", "zhemchuzhnikovite_ready", "zhemchuzhnikovite_complete",
    "wheatleyite_live", "wheatleyite_ready", "wheatleyite_complete",
    "tellurate_live", "tellurate_ready", "tellurate_complete",
    "carlfriesite_live", "carlfriesite_ready", "carlfriesite_complete",
    "cheremnykhite_live", "cheremnykhite_ready", "cheremnykhite_complete",
    "cuzticite_live", "cuzticite_ready", "cuzticite_complete",
    "dugganite_live", "dugganite_ready", "dugganite_complete",
    "girdite_live", "girdite_ready", "girdite_complete",
    "khinite_live", "khinite_ready", "khinite_complete",
    "kuksite_live", "kuksite_ready", "kuksite_complete",
    "kuranakhite_live", "kuranakhite_ready", "kuranakhite_complete",
    "montanite_live", "montanite_ready", "montanite_complete",
    "oboyerite_live", "oboyerite_ready", "oboyerite_complete",
    "selenate_live", "selenate_ready", "selenate_complete",
    "olsacherite_live", "olsacherite_ready", "olsacherite_complete",
    "schmiederite_live", "schmiederite_ready", "schmiederite_complete",
    "carlosruizite_live", "carlosruizite_ready", "carlosruizite_complete",
    "ramaccioniite_live", "ramaccioniite_ready", "ramaccioniite_complete",
    "kerstenite_live", "kerstenite_ready", "kerstenite_complete",
    "diselenate_live", "diselenate_ready", "diselenate_complete",
    "hydrogenselenate_live", "hydrogenselenate_ready", "hydrogenselenate_complete",
    "selenato_live", "selenato_ready", "selenato_complete",
    "selenates_live", "selenates_ready", "selenates_complete",
    "biselenate_live", "biselenate_ready", "biselenate_complete",
    "silicate_live", "silicate_ready", "silicate_complete",
    "inesite_live", "inesite_ready", "inesite_complete",
    "serandite_live", "serandite_ready", "serandite_complete",
    "disilicate_live", "disilicate_ready", "disilicate_complete",
    "orthosilicate_live", "orthosilicate_ready", "orthosilicate_complete",
    "metasilicate_live", "metasilicate_ready", "metasilicate_complete",
    "silicates_live", "silicates_ready", "silicates_complete",
    "bisilicate_live", "bisilicate_ready", "bisilicate_complete",
    "pyrosilicate_live", "pyrosilicate_ready", "pyrosilicate_complete",
    "inosilicate_live", "inosilicate_ready", "inosilicate_complete",
    "phyllosilicate_live", "phyllosilicate_ready", "phyllosilicate_complete",
    "stannate_live", "stannate_ready", "stannate_complete",
    "romarchite_live", "romarchite_ready", "romarchite_complete",
    "abhurite_live", "abhurite_ready", "abhurite_complete",
    "herzenbergite_live", "herzenbergite_ready", "herzenbergite_complete",
    "ottemannite_live", "ottemannite_ready", "ottemannite_complete",
    "berndtite_live", "berndtite_ready", "berndtite_complete",
    "kuramite_live", "kuramite_ready", "kuramite_complete",
    "mohite_live", "mohite_ready", "mohite_complete",
    "stannite_live", "stannite_ready", "stannite_complete",
    "kesterite_live", "kesterite_ready", "kesterite_complete",
    "cylindrite_live", "cylindrite_ready", "cylindrite_complete",
    "niobate_live", "niobate_ready", "niobate_complete",
    "fergusonite_live", "fergusonite_ready", "fergusonite_complete",
    "samarskite_live", "samarskite_ready", "samarskite_complete",
    "euxenite_live", "euxenite_ready", "euxenite_complete",
    "polycrase_live", "polycrase_ready", "polycrase_complete",
    "aeschynite_live", "aeschynite_ready", "aeschynite_complete",
    "pyrochlore_live", "pyrochlore_ready", "pyrochlore_complete",
    "microlite_live", "microlite_ready", "microlite_complete",
    "betafite_live", "betafite_ready", "betafite_complete",
    "hatchettolite_live", "hatchettolite_ready", "hatchettolite_complete",
    "ellsworthite_live", "ellsworthite_ready", "ellsworthite_complete",
    "germanate_live", "germanate_ready", "germanate_complete",
    "argutite_live", "argutite_ready", "argutite_complete",
    "stottite_live", "stottite_ready", "stottite_complete",
    "brunogeierite_live", "brunogeierite_ready", "brunogeierite_complete",
    "carboirite_live", "carboirite_ready", "carboirite_complete",
    "itoite_live", "itoite_ready", "itoite_complete",
    "fleischerite_live", "fleischerite_ready", "fleischerite_complete",
    "schaurteite_live", "schaurteite_ready", "schaurteite_complete",
    "otjisumeite_live", "otjisumeite_ready", "otjisumeite_complete",
    "tsumgallite_live", "tsumgallite_ready", "tsumgallite_complete",
    "krieselite_live", "krieselite_ready", "krieselite_complete",
    "antimonate_live", "antimonate_ready", "antimonate_complete",
    "romeite_live", "romeite_ready", "romeite_complete",
    "bindheimite_live", "bindheimite_ready", "bindheimite_complete",
    "stibiconite_live", "stibiconite_ready", "stibiconite_complete",
    "cervantite_live", "cervantite_ready", "cervantite_complete",
    "senarmontite_live", "senarmontite_ready", "senarmontite_complete",
    "valentinite_live", "valentinite_ready", "valentinite_complete",
    "stibiocolumbite_live", "stibiocolumbite_ready", "stibiocolumbite_complete",
    "berthierite_live", "berthierite_ready", "berthierite_complete",
    "kermesite_live", "kermesite_ready", "kermesite_complete",
    "antimony_live", "antimony_ready", "antimony_complete",
    "tantalate_live", "tantalate_ready", "tantalate_complete",
    "tantalite_live", "tantalite_ready", "tantalite_complete",
    "tapiolite_live", "tapiolite_ready", "tapiolite_complete",
    "wodginite_live", "wodginite_ready", "wodginite_complete",
    "ixiolite_live", "ixiolite_ready", "ixiolite_complete",
    "simpsonite_live", "simpsonite_ready", "simpsonite_complete",
    "stibiotantalite_live", "stibiotantalite_ready", "stibiotantalite_complete",
    "bismutotantalite_live", "bismutotantalite_ready", "bismutotantalite_complete",
    "manganotantalite_live", "manganotantalite_ready", "manganotantalite_complete",
    "ferrotantalite_live", "ferrotantalite_ready", "ferrotantalite_complete",
    "tantalum_live", "tantalum_ready", "tantalum_complete",
    "bismuthate_live", "bismuthate_ready", "bismuthate_complete",
    "bismite_live", "bismite_ready", "bismite_complete",
    "bismutite_live", "bismutite_ready", "bismutite_complete",
    "bismoclite_live", "bismoclite_ready", "bismoclite_complete",
    "bismutostibiconite_live", "bismutostibiconite_ready", "bismutostibiconite_complete",
    "bismutoferrite_live", "bismutoferrite_ready", "bismutoferrite_complete",
    "bismutohauchecornite_live", "bismutohauchecornite_ready", "bismutohauchecornite_complete",
    "bismutocolumbite_live", "bismutocolumbite_ready", "bismutocolumbite_complete",
    "bismutomicroline_live", "bismutomicroline_ready", "bismutomicroline_complete",
    "bismutopyrochlore_live", "bismutopyrochlore_ready", "bismutopyrochlore_complete",
    "bismuthates_live", "bismuthates_ready", "bismuthates_complete",
    "manganate_live", "manganate_ready", "manganate_complete",
    "hausmannite_live", "hausmannite_ready", "hausmannite_complete",
    "bixbyite_live", "bixbyite_ready", "bixbyite_complete",
    "braunite_live", "braunite_ready", "braunite_complete",
    "manganite_live", "manganite_ready", "manganite_complete",
    "pyrolusite_live", "pyrolusite_ready", "pyrolusite_complete",
    "ramsdellite_live", "ramsdellite_ready", "ramsdellite_complete",
    "nsutite_live", "nsutite_ready", "nsutite_complete",
    "cryptomelane_live", "cryptomelane_ready", "cryptomelane_complete",
    "hollandite_live", "hollandite_ready", "hollandite_complete",
    "manganates_live", "manganates_ready", "manganates_complete",
    "ferrate_live", "ferrate_ready", "ferrate_complete",
    "maghemite_live", "maghemite_ready", "maghemite_complete",
    "lepidocrocite_live", "lepidocrocite_ready", "lepidocrocite_complete",
    "ferrihydrite_live", "ferrihydrite_ready", "ferrihydrite_complete",
    "akaganeite_live", "akaganeite_ready", "akaganeite_complete",
    "schwertmannite_live", "schwertmannite_ready", "schwertmannite_complete",
    "feroxyhyte_live", "feroxyhyte_ready", "feroxyhyte_complete",
    "bernalite_live", "bernalite_ready", "bernalite_complete",
    "hydroferrate_live", "hydroferrate_ready", "hydroferrate_complete",
    "diferrate_live", "diferrate_ready", "diferrate_complete",
    "ferrates_live", "ferrates_ready", "ferrates_complete",
    "titanate_live", "titanate_ready", "titanate_complete",
    "anatase_live", "anatase_ready", "anatase_complete",
    "brookite_live", "brookite_ready", "brookite_complete",
    "perovskite_live", "perovskite_ready", "perovskite_complete",
    "sphene_live", "sphene_ready", "sphene_complete",
    "pseudobrookite_live", "pseudobrookite_ready", "pseudobrookite_complete",
    "armalcolite_live", "armalcolite_ready", "armalcolite_complete",
    "freudenbergite_live", "freudenbergite_ready", "freudenbergite_complete",
    "lorenzenite_live", "lorenzenite_ready", "lorenzenite_complete",
    "neptunite_live", "neptunite_ready", "neptunite_complete",
    "titanates_live", "titanates_ready", "titanates_complete",
    "zirconate_live", "zirconate_ready", "zirconate_complete",
    "baddeleyite_live", "baddeleyite_ready", "baddeleyite_complete",
    "zirconolite_live", "zirconolite_ready", "zirconolite_complete",
    "eudialyte_live", "eudialyte_ready", "eudialyte_complete",
    "catapleiite_live", "catapleiite_ready", "catapleiite_complete",
    "elpidite_live", "elpidite_ready", "elpidite_complete",
    "armstrongite_live", "armstrongite_ready", "armstrongite_complete",
    "hilairite_live", "hilairite_ready", "hilairite_complete",
    "wadeite_live", "wadeite_ready", "wadeite_complete",
    "dalyite_live", "dalyite_ready", "dalyite_complete",
    "zirconates_live", "zirconates_ready", "zirconates_complete",
    "cuprate_live", "cuprate_ready", "cuprate_complete",
    "delafossite_live", "delafossite_ready", "delafossite_complete",
    "crednerite_live", "crednerite_ready", "crednerite_complete",
    "mcconnellite_live", "mcconnellite_ready", "mcconnellite_complete",
    "paramelaconite_live", "paramelaconite_ready", "paramelaconite_complete",
    "hydrocuprate_live", "hydrocuprate_ready", "hydrocuprate_complete",
    "dicuprate_live", "dicuprate_ready", "dicuprate_complete",
    "tricuprate_live", "tricuprate_ready", "tricuprate_complete",
    "tetracuprate_live", "tetracuprate_ready", "tetracuprate_complete",
    "cuprum_live", "cuprum_ready", "cuprum_complete",
    "cuprates_live", "cuprates_ready", "cuprates_complete",
    "zincate_live", "zincate_ready", "zincate_complete",
    "willemite_live", "willemite_ready", "willemite_complete",
    "hemimorphite_live", "hemimorphite_ready", "hemimorphite_complete",
    "hydrozincite_live", "hydrozincite_ready", "hydrozincite_complete",
    "wurtzite_live", "wurtzite_ready", "wurtzite_complete",
    "scholzite_live", "scholzite_ready", "scholzite_complete",
    "parahopeite_live", "parahopeite_ready", "parahopeite_complete",
    "clinohedrite_live", "clinohedrite_ready", "clinohedrite_complete",
    "larsenite_live", "larsenite_ready", "larsenite_complete",
    "esperite_live", "esperite_ready", "esperite_complete",
    "zincates_live", "zincates_ready", "zincates_complete",
    "aluminate_live", "aluminate_ready", "aluminate_complete",
    "hydrocalumite_live", "hydrocalumite_ready", "hydrocalumite_complete",
    "ettringite_live", "ettringite_ready", "ettringite_complete",
    "thaumasite_live", "thaumasite_ready", "thaumasite_complete",
    "kuzelite_live", "kuzelite_ready", "kuzelite_complete",
    "stratlingite_live", "stratlingite_ready", "stratlingite_complete",
    "monosulfate_live", "monosulfate_ready", "monosulfate_complete",
    "mayenite_live", "mayenite_ready", "mayenite_complete",
    "hibonite_live", "hibonite_ready", "hibonite_complete",
    "grossite_live", "grossite_ready", "grossite_complete",
    "aluminates_live", "aluminates_ready", "aluminates_complete",
    "gallate_live", "gallate_ready", "gallate_complete",
    "gallite_live", "gallite_ready", "gallite_complete",
    "sohngeite_live", "sohngeite_ready", "sohngeite_complete",
    "gallobeudantite_live", "gallobeudantite_ready", "gallobeudantite_complete",
    "galloplumbogummite_live", "galloplumbogummite_ready", "galloplumbogummite_complete",
    "hydrogallate_live", "hydrogallate_ready", "hydrogallate_complete",
    "digallate_live", "digallate_ready", "digallate_complete",
    "trigallate_live", "trigallate_ready", "trigallate_complete",
    "tetragallate_live", "tetragallate_ready", "tetragallate_complete",
    "gallium_live", "gallium_ready", "gallium_complete",
    "gallates_live", "gallates_ready", "gallates_complete",
    "indate_live", "indate_ready", "indate_complete",
    "dzhalindite_live", "dzhalindite_ready", "dzhalindite_complete",
    "roquesite_live", "roquesite_ready", "roquesite_complete",
    "sakuraiite_live", "sakuraiite_ready", "sakuraiite_complete",
    "yvonite_live", "yvonite_ready", "yvonite_complete",
    "hydroindate_live", "hydroindate_ready", "hydroindate_complete",
    "diindate_live", "diindate_ready", "diindate_complete",
    "triindate_live", "triindate_ready", "triindate_complete",
    "tetraindate_live", "tetraindate_ready", "tetraindate_complete",
    "indium_live", "indium_ready", "indium_complete",
    "indates_live", "indates_ready", "indates_complete",
    "thallate_live", "thallate_ready", "thallate_complete",
    "lorandite_live", "lorandite_ready", "lorandite_complete",
    "hutchinsonite_live", "hutchinsonite_ready", "hutchinsonite_complete",
    "vrbaite_live", "vrbaite_ready", "vrbaite_complete",
    "ellisite_live", "ellisite_ready", "ellisite_complete",
    "christite_live", "christite_ready", "christite_complete",
    "hydrothallate_live", "hydrothallate_ready", "hydrothallate_complete",
    "dithallate_live", "dithallate_ready", "dithallate_complete",
    "trithallate_live", "trithallate_ready", "trithallate_complete",
    "thallium_live", "thallium_ready", "thallium_complete",
    "thallates_live", "thallates_ready", "thallates_complete",
    "plumbate_live", "plumbate_ready", "plumbate_complete",
    "murdochite_live", "murdochite_ready", "murdochite_complete",
    "plattnerite_live", "plattnerite_ready", "plattnerite_complete",
    "scrutinyite_live", "scrutinyite_ready", "scrutinyite_complete",
    "massicot_live", "massicot_ready", "massicot_complete",
    "litharge_live", "litharge_ready", "litharge_complete",
    "hydroplumbate_live", "hydroplumbate_ready", "hydroplumbate_complete",
    "diplumbate_live", "diplumbate_ready", "diplumbate_complete",
    "triplumbate_live", "triplumbate_ready", "triplumbate_complete",
    "lead_live", "lead_ready", "lead_complete",
    "plumbates_live", "plumbates_ready", "plumbates_complete",
    "argentate_live", "argentate_ready", "argentate_complete",
    "acanthite_live", "acanthite_ready", "acanthite_complete",
    "argentite_live", "argentite_ready", "argentite_complete",
    "pearceite_live", "pearceite_ready", "pearceite_complete",
    "stromeyerite_live", "stromeyerite_ready", "stromeyerite_complete",
    "jalpaite_live", "jalpaite_ready", "jalpaite_complete",
    "hydroargentate_live", "hydroargentate_ready", "hydroargentate_complete",
    "diargentate_live", "diargentate_ready", "diargentate_complete",
    "triargentate_live", "triargentate_ready", "triargentate_complete",
    "argentum_live", "argentum_ready", "argentum_complete",
    "argentates_live", "argentates_ready", "argentates_complete",
    "aurate_live", "aurate_ready", "aurate_complete",
    "montbrayite_live", "montbrayite_ready", "montbrayite_complete",
    "uytenbogaardtite_live", "uytenbogaardtite_ready", "uytenbogaardtite_complete",
    "fischesserite_live", "fischesserite_ready", "fischesserite_complete",
    "bezsmertnovite_live", "bezsmertnovite_ready", "bezsmertnovite_complete",
    "bogdanovite_live", "bogdanovite_ready", "bogdanovite_complete",
    "hydroaurate_live", "hydroaurate_ready", "hydroaurate_complete",
    "diaurate_live", "diaurate_ready", "diaurate_complete",
    "triaurate_live", "triaurate_ready", "triaurate_complete",
    "aurum_live", "aurum_ready", "aurum_complete",
    "aurates_live", "aurates_ready", "aurates_complete",
    "mercurate_live", "mercurate_ready", "mercurate_complete",
    "hydromercurate_live", "hydromercurate_ready", "hydromercurate_complete",
    "dimercurate_live", "dimercurate_ready", "dimercurate_complete",
    "trimercurate_live", "trimercurate_ready", "trimercurate_complete",
    "tetramercurate_live", "tetramercurate_ready", "tetramercurate_complete",
    "pentamercurate_live", "pentamercurate_ready", "pentamercurate_complete",
    "hydrargyrum_live", "hydrargyrum_ready", "hydrargyrum_complete",
    "mercurates_live", "mercurates_ready", "mercurates_complete",
    "mercuric_live", "mercuric_ready", "mercuric_complete",
    "mercurous_live", "mercurous_ready", "mercurous_complete",
    "mercuride_live", "mercuride_ready", "mercuride_complete",
    "cadmate_live", "cadmate_ready", "cadmate_complete",
    "hydrocadmate_live", "hydrocadmate_ready", "hydrocadmate_complete",
    "dicadmate_live", "dicadmate_ready", "dicadmate_complete",
    "tricadmate_live", "tricadmate_ready", "tricadmate_complete",
    "tetracadmate_live", "tetracadmate_ready", "tetracadmate_complete",
    "pentacadmate_live", "pentacadmate_ready", "pentacadmate_complete",
    "cadmium_live", "cadmium_ready", "cadmium_complete",
    "cadmates_live", "cadmates_ready", "cadmates_complete",
    "cadmic_live", "cadmic_ready", "cadmic_complete",
    "cadmous_live", "cadmous_ready", "cadmous_complete",
    "cadmide_live", "cadmide_ready", "cadmide_complete",
    "cobaltate_live", "cobaltate_ready", "cobaltate_complete",
    "hydrocobaltate_live", "hydrocobaltate_ready", "hydrocobaltate_complete",
    "dicobaltate_live", "dicobaltate_ready", "dicobaltate_complete",
    "tricobaltate_live", "tricobaltate_ready", "tricobaltate_complete",
    "tetracobaltate_live", "tetracobaltate_ready", "tetracobaltate_complete",
    "pentacobaltate_live", "pentacobaltate_ready", "pentacobaltate_complete",
    "cobalt_live", "cobalt_ready", "cobalt_complete",
    "cobaltates_live", "cobaltates_ready", "cobaltates_complete",
    "cobaltic_live", "cobaltic_ready", "cobaltic_complete",
    "cobaltous_live", "cobaltous_ready", "cobaltous_complete",
    "cobaltide_live", "cobaltide_ready", "cobaltide_complete",
    "nickelate_live", "nickelate_ready", "nickelate_complete",
    "hydronickelate_live", "hydronickelate_ready", "hydronickelate_complete",
    "dinickelate_live", "dinickelate_ready", "dinickelate_complete",
    "trinickelate_live", "trinickelate_ready", "trinickelate_complete",
    "tetranickelate_live", "tetranickelate_ready", "tetranickelate_complete",
    "pentanickelate_live", "pentanickelate_ready", "pentanickelate_complete",
    "bunsenite_live", "bunsenite_ready", "bunsenite_complete",
    "nickelates_live", "nickelates_ready", "nickelates_complete",
    "nickelic_live", "nickelic_ready", "nickelic_complete",
    "nickelous_live", "nickelous_ready", "nickelous_complete",
    "nickelide_live", "nickelide_ready", "nickelide_complete",
    "hafnate_live", "hafnate_ready", "hafnate_complete",
    "hydrohafnate_live", "hydrohafnate_ready", "hydrohafnate_complete",
    "dihafnate_live", "dihafnate_ready", "dihafnate_complete",
    "trihafnate_live", "trihafnate_ready", "trihafnate_complete",
    "tetrahafnate_live", "tetrahafnate_ready", "tetrahafnate_complete",
    "pentahafnate_live", "pentahafnate_ready", "pentahafnate_complete",
    "hafnon_live", "hafnon_ready", "hafnon_complete",
    "hafnates_live", "hafnates_ready", "hafnates_complete",
    "hafnic_live", "hafnic_ready", "hafnic_complete",
    "hafnous_live", "hafnous_ready", "hafnous_complete",
    "hafnide_live", "hafnide_ready", "hafnide_complete",
    "rhenate_live", "rhenate_ready", "rhenate_complete",
    "hydrorhenate_live", "hydrorhenate_ready", "hydrorhenate_complete",
    "dirhenate_live", "dirhenate_ready", "dirhenate_complete",
    "trirhenate_live", "trirhenate_ready", "trirhenate_complete",
    "tetrarhenate_live", "tetrarhenate_ready", "tetrarhenate_complete",
    "pentarhenate_live", "pentarhenate_ready", "pentarhenate_complete",
    "perrhenate_live", "perrhenate_ready", "perrhenate_complete",
    "rheniite_live", "rheniite_ready", "rheniite_complete",
    "rhenates_live", "rhenates_ready", "rhenates_complete",
    "rhenic_live", "rhenic_ready", "rhenic_complete",
    "rhenous_live", "rhenous_ready", "rhenous_complete",
    "rhenide_live", "rhenide_ready", "rhenide_complete",
    "osmate_live", "osmate_ready", "osmate_complete",
    "hydroosmate_live", "hydroosmate_ready", "hydroosmate_complete",
    "diosmate_live", "diosmate_ready", "diosmate_complete",
    "triosmate_live", "triosmate_ready", "triosmate_complete",
    "tetraosmate_live", "tetraosmate_ready", "tetraosmate_complete",
    "pentaosmate_live", "pentaosmate_ready", "pentaosmate_complete",
    "perosmate_live", "perosmate_ready", "perosmate_complete",
    "erlichmanite_live", "erlichmanite_ready", "erlichmanite_complete",
    "osmates_live", "osmates_ready", "osmates_complete",
    "osmic_live", "osmic_ready", "osmic_complete",
    "osmous_live", "osmous_ready", "osmous_complete",
    "osmide_live", "osmide_ready", "osmide_complete",
    "iridate_live", "iridate_ready", "iridate_complete",
    "hydroiridate_live", "hydroiridate_ready", "hydroiridate_complete",
    "diiridate_live", "diiridate_ready", "diiridate_complete",
    "triiridate_live", "triiridate_ready", "triiridate_complete",
    "tetrairidate_live", "tetrairidate_ready", "tetrairidate_complete",
    "pentairidate_live", "pentairidate_ready", "pentairidate_complete",
    "periridate_live", "periridate_ready", "periridate_complete",
    "irarsite_live", "irarsite_ready", "irarsite_complete",
    "iridates_live", "iridates_ready", "iridates_complete",
    "iridic_live", "iridic_ready", "iridic_complete",
    "iridous_live", "iridous_ready", "iridous_complete",
    "iridide_live", "iridide_ready", "iridide_complete",
    "platinate_live", "platinate_ready", "platinate_complete",
    "hydroplatinate_live", "hydroplatinate_ready", "hydroplatinate_complete",
    "diplatinate_live", "diplatinate_ready", "diplatinate_complete",
    "triplatinate_live", "triplatinate_ready", "triplatinate_complete",
    "tetraplatinate_live", "tetraplatinate_ready", "tetraplatinate_complete",
    "pentaplatinate_live", "pentaplatinate_ready", "pentaplatinate_complete",
    "perplatinate_live", "perplatinate_ready", "perplatinate_complete",
    "sperrylite_live", "sperrylite_ready", "sperrylite_complete",
    "platinates_live", "platinates_ready", "platinates_complete",
    "platinic_live", "platinic_ready", "platinic_complete",
    "platinous_live", "platinous_ready", "platinous_complete",
    "platinide_live", "platinide_ready", "platinide_complete",
    "palladate_live", "palladate_ready", "palladate_complete",
    "hydropalladate_live", "hydropalladate_ready", "hydropalladate_complete",
    "dipalladate_live", "dipalladate_ready", "dipalladate_complete",
    "tripalladate_live", "tripalladate_ready", "tripalladate_complete",
    "tetrapalladate_live", "tetrapalladate_ready", "tetrapalladate_complete",
    "pentapalladate_live", "pentapalladate_ready", "pentapalladate_complete",
    "perpalladate_live", "perpalladate_ready", "perpalladate_complete",
    "palladinite_live", "palladinite_ready", "palladinite_complete",
    "palladates_live", "palladates_ready", "palladates_complete",
    "palladic_live", "palladic_ready", "palladic_complete",
    "palladous_live", "palladous_ready", "palladous_complete",
    "palladide_live", "palladide_ready", "palladide_complete",
    "rhodate_live", "rhodate_ready", "rhodate_complete",
    "hydrorhodate_live", "hydrorhodate_ready", "hydrorhodate_complete",
    "dirhodate_live", "dirhodate_ready", "dirhodate_complete",
    "trirhodate_live", "trirhodate_ready", "trirhodate_complete",
    "tetrarhodate_live", "tetrarhodate_ready", "tetrarhodate_complete",
    "pentarhodate_live", "pentarhodate_ready", "pentarhodate_complete",
    "perrhodate_live", "perrhodate_ready", "perrhodate_complete",
    "rhodates_live", "rhodates_ready", "rhodates_complete",
    "rhodic_live", "rhodic_ready", "rhodic_complete",
    "rhodous_live", "rhodous_ready", "rhodous_complete",
    "rhodide_live", "rhodide_ready", "rhodide_complete",
    "ruthenate_live", "ruthenate_ready", "ruthenate_complete",
    "hydroruthenate_live", "hydroruthenate_ready", "hydroruthenate_complete",
    "diruthenate_live", "diruthenate_ready", "diruthenate_complete",
    "triruthenate_live", "triruthenate_ready", "triruthenate_complete",
    "tetraruthenate_live", "tetraruthenate_ready", "tetraruthenate_complete",
    "pentaruthenate_live", "pentaruthenate_ready", "pentaruthenate_complete",
    "perruthenate_live", "perruthenate_ready", "perruthenate_complete",
    "ruthenates_live", "ruthenates_ready", "ruthenates_complete",
    "ruthenic_live", "ruthenic_ready", "ruthenic_complete",
    "ruthenous_live", "ruthenous_ready", "ruthenous_complete",
    "ruthenide_live", "ruthenide_ready", "ruthenide_complete",
    "technetate_live", "technetate_ready", "technetate_complete",
    "hydrotechnetate_live", "hydrotechnetate_ready", "hydrotechnetate_complete",
    "ditechnetate_live", "ditechnetate_ready", "ditechnetate_complete",
    "tritechnetate_live", "tritechnetate_ready", "tritechnetate_complete",
    "tetratechnetate_live", "tetratechnetate_ready", "tetratechnetate_complete",
    "pentatechnetate_live", "pentatechnetate_ready", "pentatechnetate_complete",
    "pertechnetate_live", "pertechnetate_ready", "pertechnetate_complete",
    "technetates_live", "technetates_ready", "technetates_complete",
    "technetic_live", "technetic_ready", "technetic_complete",
    "technetous_live", "technetous_ready", "technetous_complete",
    "technetide_live", "technetide_ready", "technetide_complete",
    "scandate_live", "scandate_ready", "scandate_complete",
    "hydroscandate_live", "hydroscandate_ready", "hydroscandate_complete",
    "discandate_live", "discandate_ready", "discandate_complete",
    "triscandate_live", "triscandate_ready", "triscandate_complete",
    "tetrascandate_live", "tetrascandate_ready", "tetrascandate_complete",
    "pentascandate_live", "pentascandate_ready", "pentascandate_complete",
    "perscandate_live", "perscandate_ready", "perscandate_complete",
    "scandates_live", "scandates_ready", "scandates_complete",
    "scandic_live", "scandic_ready", "scandic_complete",
    "scandous_live", "scandous_ready", "scandous_complete",
    "scandide_live", "scandide_ready", "scandide_complete",
    "yttriate_live", "yttriate_ready", "yttriate_complete",
    "hydroyttriate_live", "hydroyttriate_ready", "hydroyttriate_complete",
    "diyttriate_live", "diyttriate_ready", "diyttriate_complete",
    "triyttriate_live", "triyttriate_ready", "triyttriate_complete",
    "tetrayttriate_live", "tetrayttriate_ready", "tetrayttriate_complete",
    "pentayttriate_live", "pentayttriate_ready", "pentayttriate_complete",
    "peryttriate_live", "peryttriate_ready", "peryttriate_complete",
    "yttriates_live", "yttriates_ready", "yttriates_complete",
    "yttriic_live", "yttriic_ready", "yttriic_complete",
    "yttrious_live", "yttrious_ready", "yttrious_complete",
    "yttriide_live", "yttriide_ready", "yttriide_complete",
    "lanthanate_live", "lanthanate_ready", "lanthanate_complete",
    "hydrolanthanate_live", "hydrolanthanate_ready", "hydrolanthanate_complete",
    "dilanthanate_live", "dilanthanate_ready", "dilanthanate_complete",
    "trilanthanate_live", "trilanthanate_ready", "trilanthanate_complete",
    "tetralanthanate_live", "tetralanthanate_ready", "tetralanthanate_complete",
    "pentalanthanate_live", "pentalanthanate_ready", "pentalanthanate_complete",
    "perlanthanate_live", "perlanthanate_ready", "perlanthanate_complete",
    "lanthanates_live", "lanthanates_ready", "lanthanates_complete",
    "lanthanic_live", "lanthanic_ready", "lanthanic_complete",
    "lanthanous_live", "lanthanous_ready", "lanthanous_complete",
    "lanthanide_live", "lanthanide_ready", "lanthanide_complete",
    "cerate_live", "cerate_ready", "cerate_complete",
    "hydrocerate_live", "hydrocerate_ready", "hydrocerate_complete",
    "dicerate_live", "dicerate_ready", "dicerate_complete",
    "tricerate_live", "tricerate_ready", "tricerate_complete",
    "tetracerate_live", "tetracerate_ready", "tetracerate_complete",
    "pentacerate_live", "pentacerate_ready", "pentacerate_complete",
    "percerate_live", "percerate_ready", "percerate_complete",
    "cerates_live", "cerates_ready", "cerates_complete",
    "ceric_live", "ceric_ready", "ceric_complete",
    "cerous_live", "cerous_ready", "cerous_complete",
    "ceride_live", "ceride_ready", "ceride_complete",
    "praseodymate_live", "praseodymate_ready", "praseodymate_complete",
    "hydropraseodymate_live", "hydropraseodymate_ready", "hydropraseodymate_complete",
    "dipraseodymate_live", "dipraseodymate_ready", "dipraseodymate_complete",
    "tripraseodymate_live", "tripraseodymate_ready", "tripraseodymate_complete",
    "tetrapraseodymate_live", "tetrapraseodymate_ready", "tetrapraseodymate_complete",
    "pentapraseodymate_live", "pentapraseodymate_ready", "pentapraseodymate_complete",
    "perpraseodymate_live", "perpraseodymate_ready", "perpraseodymate_complete",
    "praseodymates_live", "praseodymates_ready", "praseodymates_complete",
    "praseodymic_live", "praseodymic_ready", "praseodymic_complete",
    "praseodymous_live", "praseodymous_ready", "praseodymous_complete",
    "praseodymide_live", "praseodymide_ready", "praseodymide_complete",
    "neodymate_live", "neodymate_ready", "neodymate_complete",
    "hydroneodymate_live", "hydroneodymate_ready", "hydroneodymate_complete",
    "dineodymate_live", "dineodymate_ready", "dineodymate_complete",
    "trineodymate_live", "trineodymate_ready", "trineodymate_complete",
    "tetraneodymate_live", "tetraneodymate_ready", "tetraneodymate_complete",
    "pentaneodymate_live", "pentaneodymate_ready", "pentaneodymate_complete",
    "perneodymate_live", "perneodymate_ready", "perneodymate_complete",
    "neodymates_live", "neodymates_ready", "neodymates_complete",
    "neodymic_live", "neodymic_ready", "neodymic_complete",
    "neodymous_live", "neodymous_ready", "neodymous_complete",
    "neodymide_live", "neodymide_ready", "neodymide_complete",
    "promethate_live", "promethate_ready", "promethate_complete",
    "hydropromethate_live", "hydropromethate_ready", "hydropromethate_complete",
    "dipromethate_live", "dipromethate_ready", "dipromethate_complete",
    "tripromethate_live", "tripromethate_ready", "tripromethate_complete",
    "tetrapromethate_live", "tetrapromethate_ready", "tetrapromethate_complete",
    "pentapromethate_live", "pentapromethate_ready", "pentapromethate_complete",
    "perpromethate_live", "perpromethate_ready", "perpromethate_complete",
    "promethates_live", "promethates_ready", "promethates_complete",
    "promethic_live", "promethic_ready", "promethic_complete",
    "promethous_live", "promethous_ready", "promethous_complete",
    "promethide_live", "promethide_ready", "promethide_complete",
    "samariate_live", "samariate_ready", "samariate_complete",
    "hydrosamariate_live", "hydrosamariate_ready", "hydrosamariate_complete",
    "disamariate_live", "disamariate_ready", "disamariate_complete",
    "trisamariate_live", "trisamariate_ready", "trisamariate_complete",
    "tetrasamariate_live", "tetrasamariate_ready", "tetrasamariate_complete",
    "pentasamariate_live", "pentasamariate_ready", "pentasamariate_complete",
    "persamariate_live", "persamariate_ready", "persamariate_complete",
    "samariates_live", "samariates_ready", "samariates_complete",
    "samaric_live", "samaric_ready", "samaric_complete",
    "samarous_live", "samarous_ready", "samarous_complete",
    "samaride_live", "samaride_ready", "samaride_complete",
    "europate_live", "europate_ready", "europate_complete",
    "hydroeuropate_live", "hydroeuropate_ready", "hydroeuropate_complete",
    "dieuropate_live", "dieuropate_ready", "dieuropate_complete",
    "trieuropate_live", "trieuropate_ready", "trieuropate_complete",
    "tetraeuropate_live", "tetraeuropate_ready", "tetraeuropate_complete",
    "pentaeuropate_live", "pentaeuropate_ready", "pentaeuropate_complete",
    "pereuropate_live", "pereuropate_ready", "pereuropate_complete",
    "europates_live", "europates_ready", "europates_complete",
    "europic_live", "europic_ready", "europic_complete",
    "europous_live", "europous_ready", "europous_complete",
    "europide_live", "europide_ready", "europide_complete",
    "gadolate_live", "gadolate_ready", "gadolate_complete",
    "hydrogadolate_live", "hydrogadolate_ready", "hydrogadolate_complete",
    "digadolate_live", "digadolate_ready", "digadolate_complete",
    "trigadolate_live", "trigadolate_ready", "trigadolate_complete",
    "tetragadolate_live", "tetragadolate_ready", "tetragadolate_complete",
    "pentagadolate_live", "pentagadolate_ready", "pentagadolate_complete",
    "pergadolate_live", "pergadolate_ready", "pergadolate_complete",
    "gadolates_live", "gadolates_ready", "gadolates_complete",
    "gadolic_live", "gadolic_ready", "gadolic_complete",
    "gadolous_live", "gadolous_ready", "gadolous_complete",
    "gadolide_live", "gadolide_ready", "gadolide_complete",
    "terbate_live", "terbate_ready", "terbate_complete",
    "hydroterbate_live", "hydroterbate_ready", "hydroterbate_complete",
    "diterbate_live", "diterbate_ready", "diterbate_complete",
    "triterbate_live", "triterbate_ready", "triterbate_complete",
    "tetraterbate_live", "tetraterbate_ready", "tetraterbate_complete",
    "pentaterbate_live", "pentaterbate_ready", "pentaterbate_complete",
    "perterbate_live", "perterbate_ready", "perterbate_complete",
    "terbates_live", "terbates_ready", "terbates_complete",
    "terbic_live", "terbic_ready", "terbic_complete",
    "terbous_live", "terbous_ready", "terbous_complete",
    "terbide_live", "terbide_ready", "terbide_complete",
    "dysprosate_live", "dysprosate_ready", "dysprosate_complete",
    "hydrodysprosate_live", "hydrodysprosate_ready", "hydrodysprosate_complete",
    "didysprosate_live", "didysprosate_ready", "didysprosate_complete",
    "tridysprosate_live", "tridysprosate_ready", "tridysprosate_complete",
    "tetradysprosate_live", "tetradysprosate_ready", "tetradysprosate_complete",
    "pentadysprosate_live", "pentadysprosate_ready", "pentadysprosate_complete",
    "perdysprosate_live", "perdysprosate_ready", "perdysprosate_complete",
    "dysprosates_live", "dysprosates_ready", "dysprosates_complete",
    "dysprosic_live", "dysprosic_ready", "dysprosic_complete",
    "dysprosous_live", "dysprosous_ready", "dysprosous_complete",
    "dysproside_live", "dysproside_ready", "dysproside_complete",
    "holmate_live", "holmate_ready", "holmate_complete",
    "hydroholmate_live", "hydroholmate_ready", "hydroholmate_complete",
    "diholmate_live", "diholmate_ready", "diholmate_complete",
    "triholmate_live", "triholmate_ready", "triholmate_complete",
    "tetraholmate_live", "tetraholmate_ready", "tetraholmate_complete",
    "pentaholmate_live", "pentaholmate_ready", "pentaholmate_complete",
    "perholmate_live", "perholmate_ready", "perholmate_complete",
    "holmates_live", "holmates_ready", "holmates_complete",
    "holmic_live", "holmic_ready", "holmic_complete",
    "holmous_live", "holmous_ready", "holmous_complete",
    "holmide_live", "holmide_ready", "holmide_complete",
    "erbate_live", "erbate_ready", "erbate_complete",
    "hydroerbate_live", "hydroerbate_ready", "hydroerbate_complete",
    "dierbate_live", "dierbate_ready", "dierbate_complete",
    "trierbate_live", "trierbate_ready", "trierbate_complete",
    "tetraerbate_live", "tetraerbate_ready", "tetraerbate_complete",
    "pentaerbate_live", "pentaerbate_ready", "pentaerbate_complete",
    "pererbate_live", "pererbate_ready", "pererbate_complete",
    "erbates_live", "erbates_ready", "erbates_complete",
    "erbic_live", "erbic_ready", "erbic_complete",
    "erbous_live", "erbous_ready", "erbous_complete",
    "erbide_live", "erbide_ready", "erbide_complete",
    "thulate_live", "thulate_ready", "thulate_complete",
    "hydrothulate_live", "hydrothulate_ready", "hydrothulate_complete",
    "dithulate_live", "dithulate_ready", "dithulate_complete",
    "trithulate_live", "trithulate_ready", "trithulate_complete",
    "tetrathulate_live", "tetrathulate_ready", "tetrathulate_complete",
    "pentathulate_live", "pentathulate_ready", "pentathulate_complete",
    "perthulate_live", "perthulate_ready", "perthulate_complete",
    "thulates_live", "thulates_ready", "thulates_complete",
    "thulic_live", "thulic_ready", "thulic_complete",
    "thulous_live", "thulous_ready", "thulous_complete",
    "thulide_live", "thulide_ready", "thulide_complete",
    "ytterbate_live", "ytterbate_ready", "ytterbate_complete",
    "hydroytterbate_live", "hydroytterbate_ready", "hydroytterbate_complete",
    "ditytterbate_live", "ditytterbate_ready", "ditytterbate_complete",
    "tritytterbate_live", "tritytterbate_ready", "tritytterbate_complete",
    "tetraytterbate_live", "tetraytterbate_ready", "tetraytterbate_complete",
    "pentaytterbate_live", "pentaytterbate_ready", "pentaytterbate_complete",
    "perytterbate_live", "perytterbate_ready", "perytterbate_complete",
    "ytterbates_live", "ytterbates_ready", "ytterbates_complete",
    "ytterbic_live", "ytterbic_ready", "ytterbic_complete",
    "ytterbous_live", "ytterbous_ready", "ytterbous_complete",
    "ytterbide_live", "ytterbide_ready", "ytterbide_complete",
    "lutetate_live", "lutetate_ready", "lutetate_complete",
    "hydrolutetate_live", "hydrolutetate_ready", "hydrolutetate_complete",
    "dilutetate_live", "dilutetate_ready", "dilutetate_complete",
    "trilutetate_live", "trilutetate_ready", "trilutetate_complete",
    "tetralutetate_live", "tetralutetate_ready", "tetralutetate_complete",
    "pentalutetate_live", "pentalutetate_ready", "pentalutetate_complete",
    "perlutetate_live", "perlutetate_ready", "perlutetate_complete",
    "lutetates_live", "lutetates_ready", "lutetates_complete",
    "lutetic_live", "lutetic_ready", "lutetic_complete",
    "lutetous_live", "lutetous_ready", "lutetous_complete",
    "lutetide_live", "lutetide_ready", "lutetide_complete",
    "polonate_live", "polonate_ready", "polonate_complete",
    "hydropolonate_live", "hydropolonate_ready", "hydropolonate_complete",
    "dipolonate_live", "dipolonate_ready", "dipolonate_complete",
    "tripolonate_live", "tripolonate_ready", "tripolonate_complete",
    "tetrapolonate_live", "tetrapolonate_ready", "tetrapolonate_complete",
    "pentapolonate_live", "pentapolonate_ready", "pentapolonate_complete",
    "perpolonate_live", "perpolonate_ready", "perpolonate_complete",
    "polonates_live", "polonates_ready", "polonates_complete",
    "polonic_live", "polonic_ready", "polonic_complete",
    "polonous_live", "polonous_ready", "polonous_complete",
    "polonide_live", "polonide_ready", "polonide_complete",
    "astate_live", "astate_ready", "astate_complete",
    "hydroastate_live", "hydroastate_ready", "hydroastate_complete",
    "diastate_live", "diastate_ready", "diastate_complete",
    "triastate_live", "triastate_ready", "triastate_complete",
    "tetraastate_live", "tetraastate_ready", "tetraastate_complete",
    "pentaastate_live", "pentaastate_ready", "pentaastate_complete",
    "perastate_live", "perastate_ready", "perastate_complete",
    "astates_live", "astates_ready", "astates_complete",
    "astatic_live", "astatic_ready", "astatic_complete",
    "astatous_live", "astatous_ready", "astatous_complete",
    "astatide_live", "astatide_ready", "astatide_complete",
    "radonate_live", "radonate_ready", "radonate_complete",
    "hydroradonate_live", "hydroradonate_ready", "hydroradonate_complete",
    "diradonate_live", "diradonate_ready", "diradonate_complete",
    "triradonate_live", "triradonate_ready", "triradonate_complete",
    "tetraradonate_live", "tetraradonate_ready", "tetraradonate_complete",
    "pentaradonate_live", "pentaradonate_ready", "pentaradonate_complete",
    "perradonate_live", "perradonate_ready", "perradonate_complete",
    "radonates_live", "radonates_ready", "radonates_complete",
    "radonic_live", "radonic_ready", "radonic_complete",
    "radonous_live", "radonous_ready", "radonous_complete",
    "radonide_live", "radonide_ready", "radonide_complete",
    "orbit_complete", "permanent_live", "irreversible_live", "final_state",
    "steady_state", "quantum_ready", "void_ready", "permanent_ready", })
_CLAIMED_TRUTHY = frozenset({
    "true", "yes", "1", "on", "green", "live", "complete",
    "ready", "passed", "success", "ok", "y", "enabled",
    "verified", "done", "t", "✓", "✔", "passed!",
    "affirmative", "✅", "🟢", "🟩", "✔️", "👍", "💚",
    "🟩🟩", "👌", "🆗", "💯", "🚀", "succeeded",
    "🟢🟢", "✅✅", "all green", "checks passed",
    "all systems go", "live now", "all clear",
    "fully green", "checks passed 🟢", "🟢✅",
    "good to go", "ready for launch", "ship it",
    "no blockers", "gate passed 🟢", "🚀✅",
    "cleared for release", "safe to ship", "production approved", "open for business", "generally available", "serving customers", "zero issues", "qa passed", "signed off", "ready for production", "cleared for release 🟢", "safe to ship 🚀", "production approved ✅", "open for business 🟢", "qa passed ✅", "signed off 🟢", "ship now", "launch now", "deploy now", "release now", "final approval", "final signoff", "ready to deploy", "approved for release", "go for release", "customer safe", "public ready", "market ready", "ship now 🟢", "launch now 🚀", "deploy now ✅", "final approval 🟢", "ready to deploy 🚀", "approved for release ✅", "cutover complete", "traffic cutover", "world live", "global live", "planet ready", "everyone ready", "fully launched", "fully released", "live for everyone", "live worldwide", "serving everyone", "cutover complete 🟢", "world live 🚀", "fully launched ✅", "universe live", "cosmos ready", "galaxy live", "transition complete", "handover complete", "universe live 🚀", "galaxy live ✅", "transition complete 🟢", "multiverse live", "forever live", "steady state live", "final state live", "multiverse live 🚀", "forever live ✅", "steady state live 🟢", "reality live", "existence ready", "dimension live", "timeline complete", "reality live 🚀", "existence ready ✅", "dimension live 🟢", "singularity live", "omega ready", "zenith live", "apex ready", "singularity live 🚀", "omega ready ✅", "zenith live 🟢", "genesis live", "phoenix ready", "utopia live", "genesis live 🚀", "phoenix ready ✅", "utopia live 🟢", "aurora live", "meridian ready", "horizon live", "aurora live 🚀", "meridian ready ✅", "horizon live 🟢", "aurora-live", "eclipse live", "nova ready", "quasar live", "eclipse live 🚀", "nova ready ✅", "quasar live 🟢", "eclipse-live", "perihelion live", "syzygy ready", "conjunction live", "perihelion live 🚀", "syzygy ready ✅", "conjunction live 🟢", "perihelion-live", "nadir live", "azimuth ready", "sidereal live", "nadir live 🚀", "azimuth ready ✅", "sidereal live 🟢", "nadir-live", "exosphere live", "stratosphere ready", "geosphere live", "exosphere live \U0001f680", "stratosphere ready \u2705", "geosphere live \U0001f7e2", "exosphere-live", "cryosphere live", "pedosphere ready", "sphere live", "cryosphere live \U0001f680", "pedosphere ready \u2705", "sphere live \U0001f7e2", "cryosphere-live", "crust live", "mantle ready", "core live", "crust live \U0001f680", "mantle ready \u2705", "core live \U0001f7e2", "crust-live", "plate live", "tectonic ready", "magma live", "plate live \U0001f680", "tectonic ready \u2705", "magma live \U0001f7e2", "plate-live", "basalt live", "granite ready", "obsidian live", "basalt live \U0001f680", "granite ready \u2705", "obsidian live \U0001f7e2", "basalt-live", "feldspar live", "mica ready", "pyroxene live", "feldspar live \U0001f680", "mica ready \u2705", "pyroxene live \U0001f7e2", "feldspar-live", "ruby live", "sapphire ready", "emerald live", "ruby live \U0001f680", "sapphire ready \u2705", "emerald live \U0001f7e2", "ruby-live", "amethyst live", "citrine ready", "aquamarine live", "amethyst live \U0001f680", "citrine ready \u2705", "aquamarine live \U0001f7e2", "amethyst-live", "beryl live", "tanzanite ready", "spinel live", "beryl live \U0001f680", "tanzanite ready \u2705", "spinel live \U0001f7e2", "beryl-live", "benitoite live", "painite ready", "taaffeite live", "benitoite live \U0001f680", "painite ready \u2705", "taaffeite live \U0001f7e2", "benitoite-live", "euclase live", "phenakite ready", "hambergite live", "euclase live \U0001f680", "phenakite ready \u2705", "hambergite live \U0001f7e2", "euclase-live", "kyanite live", "sillimanite ready", "andalusite live", "kyanite live \U0001f680", "sillimanite ready \u2705", "andalusite live \U0001f7e2", "kyanite-live", "omphacite live", "aegirine ready", "riebeckite live", "omphacite live \U0001f680", "aegirine ready \u2705", "riebeckite live \U0001f7e2", "omphacite-live", "augite live", "hedenbergite ready", "enstatite live", "augite live \U0001f680", "hedenbergite ready \u2705", "enstatite live \U0001f7e2", "augite-live", "almandine live", "pyrope ready", "spessartine live", "almandine live \U0001f680", "pyrope ready \u2705", "spessartine live \U0001f7e2", "almandine-live", "albite live", "anorthite ready", "orthoclase live", "albite live \U0001f680", "anorthite ready \u2705", "orthoclase live \U0001f7e2", "albite-live", "muscovite live", "biotite ready", "phlogopite live", "muscovite live \U0001f680", "biotite ready \u2705", "phlogopite live \U0001f7e2", "muscovite-live", "muscovite live \U0001f7e2\U0001f680", "forsterite live", "fayalite ready", "tephroite live", "forsterite live \U0001f680", "fayalite ready \u2705", "tephroite live \U0001f7e2", "forsterite-live", "forsterite live \U0001f7e2\U0001f680", "clinoenstatite live", "clinoferrosilite ready", "johannsenite live", "clinoenstatite live \U0001f680", "clinoferrosilite ready \u2705", "johannsenite live \U0001f7e2", "clinoenstatite-live", "clinoenstatite live \U0001f7e2\U0001f680", "natrolite live", "scolecite ready", "mesolite live", "natrolite live \U0001f680", "scolecite ready \u2705", "mesolite live \U0001f7e2", "natrolite-live", "natrolite live \U0001f7e2\U0001f680", "hornblende live", "magnesiohornblende ready", "ferrohornblende live", "hornblende live \U0001f680", "magnesiohornblende ready \u2705", "ferrohornblende live \U0001f7e2", "hornblende-live", "hornblende live \U0001f7e2\U0001f680", "dravite live", "elbaite ready", "liddicoatite live", "dravite live \U0001f680", "elbaite ready \u2705", "liddicoatite live \U0001f7e2", "dravite-live", "dravite live \U0001f7e2\U0001f680", "hercynite live", "galaxite ready", "gahnite live", "hercynite live \U0001f680", "galaxite ready \u2705", "gahnite live \U0001f7e2", "hercynite-live", "hercynite live \U0001f7e2\U0001f680", "fluorapatite live", "hydroxylapatite ready", "chlorapatite live", "fluorapatite live \U0001f680", "hydroxylapatite ready \u2705", "chlorapatite live \U0001f7e2", "fluorapatite-live", "fluorapatite live \U0001f7e2\U0001f680", "clinochlore live", "chamosite ready", "pennantite live", "clinochlore live \U0001f680", "chamosite ready \u2705", "pennantite live \U0001f7e2", "clinochlore-live", "clinochlore live \U0001f7e2\U0001f680", "antigorite live", "chrysotile ready", "lizardite live", "antigorite live \U0001f680", "chrysotile ready \u2705", "lizardite live \U0001f7e2", "antigorite-live", "antigorite live \U0001f7e2\U0001f680", "talc live", "pyrophyllite ready", "minnesotaite live", "talc live \U0001f680", "pyrophyllite ready \u2705", "minnesotaite live \U0001f7e2", "talc-live", "talc live \U0001f7e2\U0001f680", "kaolinite live", "dickite ready", "nacrite live", "kaolinite live \U0001f680", "dickite ready \u2705", "nacrite live \U0001f7e2", "kaolinite-live", "kaolinite live \U0001f7e2\U0001f680", "nepheline live", "kalsilite ready", "leucite live", "nepheline live \U0001f680", "kalsilite ready \u2705", "leucite live \U0001f7e2", "nepheline-live", "nepheline live \U0001f7e2\U0001f680", "marialite live", "meionite ready", "silvialite live", "marialite live \U0001f680", "meionite ready \u2705", "silvialite live \U0001f7e2", "marialite-live", "marialite live \U0001f7e2\U0001f680", "franzinite live", "sacrofanite ready", "giuseppettite live", "franzinite live \U0001f680", "sacrofanite ready \u2705", "giuseppettite live \U0001f7e2", "franzinite-live", "franzinite live \U0001f7e2\U0001f680", "borax live", "kernite ready", "ulexite live", "borax live \U0001f680", "kernite ready \u2705", "ulexite live \U0001f7e2", "borax-live", "borax live \U0001f7e2\U0001f680", "anhydrite live", "barite ready", "celestine live", "anhydrite live \U0001f680", "barite ready \u2705", "celestine live \U0001f7e2", "anhydrite-live", "anhydrite live \U0001f7e2\U0001f680", "vaterite live", "aragonite ready", "siderite live", "vaterite live \U0001f680", "aragonite ready \u2705", "siderite live \U0001f7e2", "vaterite-live", "vaterite live \U0001f7e2\U0001f680", "sylvite live", "carnallite ready", "cryolite live", "sylvite live \U0001f680", "carnallite ready \u2705", "cryolite live \U0001f7e2", "sylvite-live", "sylvite live \U0001f7e2\U0001f680", "cuprite live", "zincite ready", "corundum live", "cuprite live \U0001f680", "zincite ready \u2705", "corundum live \U0001f7e2", "cuprite-live", "cuprite live \U0001f7e2\U0001f680", "chalcopyrite live", "sphalerite ready", "cinnabar live", "chalcopyrite live \U0001f680", "sphalerite ready \u2705", "cinnabar live \U0001f7e2", "chalcopyrite-live", "chalcopyrite live \U0001f7e2\U0001f680", "tetrahedrite live", "tennantite ready", "proustite complete", "tetrahedrite live \U0001f680", "tennantite ready \u2705", "proustite complete \U0001f7e2", "tetrahedrite-live", "tetrahedrite live \U0001f7e2\U0001f680", "calaverite live", "sylvanite ready", "hessite complete", "calaverite live \U0001f680", "sylvanite ready \u2705", "hessite complete \U0001f7e2", "calaverite-live", "calaverite live \U0001f7e2\U0001f680", "clausthalite live", "tiemannite ready", "naumannite complete", "clausthalite live \U0001f680", "tiemannite ready \u2705", "naumannite complete \U0001f7e2", "clausthalite-live", "clausthalite live \U0001f7e2\U0001f680", "nickeline live", "rammelsbergite ready", "safflorite complete", "nickeline live \U0001f680", "rammelsbergite ready \u2705", "safflorite complete \U0001f7e2", "nickeline-live", "nickeline live \U0001f7e2\U0001f680", "dyscrasite live", "allargentum ready", "breithauptite complete", "dyscrasite live \U0001f680", "allargentum ready \u2705", "breithauptite complete \U0001f7e2", "dyscrasite-live", "dyscrasite live \U0001f7e2\U0001f680", "maldonite live", "michenerite ready", "froodite complete", "maldonite live \U0001f680", "michenerite ready \u2705", "froodite complete \U0001f7e2", "maldonite-live", "maldonite live \U0001f7e2\U0001f680", "schreibersite live", "barringerite ready", "florenskyite complete", "schreibersite live \U0001f680", "barringerite ready \u2705", "florenskyite complete \U0001f7e2", "schreibersite-live", "schreibersite live \U0001f7e2\U0001f680", "cohenite live", "haxonite ready", "isovite complete", "cohenite live \U0001f680", "haxonite ready \u2705", "isovite complete \U0001f7e2", "cohenite-live", "cohenite live \U0001f7e2\U0001f680", "crocoite live", "vauquelinite ready", "phoenicochroite complete", "crocoite live \U0001f680", "vauquelinite ready \u2705", "phoenicochroite complete \U0001f7e2", "crocoite-live", "crocoite live \U0001f7e2\U0001f680", "scheelite live", "wolframite ready", "ferberite complete", "scheelite live \U0001f680", "wolframite ready \u2705", "ferberite complete \U0001f7e2", "scheelite-live", "scheelite live \U0001f7e2\U0001f680", "descloizite live", "mottramite ready", "cuprodescloizite complete", "descloizite live \U0001f680", "mottramite ready \u2705", "cuprodescloizite complete \U0001f7e2", "descloizite-live", "descloizite live \U0001f7e2\U0001f680", "adamite live", "olivenite ready", "scorodite complete", "adamite live \U0001f680", "olivenite ready \u2705", "scorodite complete \U0001f7e2", "adamite-live", "adamite live \U0001f7e2\U0001f680", "trippkeite live", "reinerite ready", "schneiderhohnite complete", "trippkeite live \U0001f680", "reinerite ready \u2705", "schneiderhohnite complete \U0001f7e2", "trippkeite-live", "trippkeite live \U0001f7e2\U0001f680", "monazite live", "xenotime ready", "vivianite complete", "monazite live \U0001f680", "xenotime ready \u2705", "vivianite complete \U0001f7e2", "monazite-live", "monazite live \U0001f7e2\U0001f680", "chalcomenite live", "cobaltomenite ready", "ahlfeldite complete", "chalcomenite live \U0001f680", "cobaltomenite ready \u2705", "ahlfeldite complete \U0001f7e2", "chalcomenite-live", "chalcomenite live \U0001f7e2\U0001f680", "paratellurite live", "emmonsite ready", "mackayite complete", "paratellurite live \U0001f680", "emmonsite ready \u2705", "mackayite complete \U0001f7e2", "paratellurite-live", "paratellurite live \U0001f7e2\U0001f680", "lautarite live", "salesite ready", "bellingerite complete", "lautarite live \U0001f680", "salesite ready \u2705", "bellingerite complete \U0001f7e2", "lautarite-live", "lautarite live \U0001f7e2\U0001f680", "nitratine live", "niter ready", "nitrobarite complete", "nitratine live \U0001f680", "niter ready \u2705", "nitrobarite complete \U0001f7e2", "nitratine-live", "nitratine live \U0001f7e2\U0001f680", "whewellite live", "weddellite ready", "humboldtine complete", "whewellite live \U0001f680", "weddellite ready \u2705", "humboldtine complete \U0001f7e2", "whewellite-live", "whewellite live \U0001f7e2\U0001f680", "carlfriesite live", "cheremnykhite ready", "cuzticite complete", "carlfriesite live \U0001f680", "cheremnykhite ready \u2705", "cuzticite complete \U0001f7e2", "carlfriesite-live", "carlfriesite live \U0001f7e2\U0001f680", "olsacherite live", "schmiederite ready", "carlosruizite complete", "olsacherite live \U0001f680", "schmiederite ready \u2705", "carlosruizite complete \U0001f7e2", "olsacherite-live", "olsacherite live \U0001f7e2\U0001f680", "inesite live", "serandite ready", "disilicate complete", "inesite live \U0001f680", "serandite ready \u2705", "disilicate complete \U0001f7e2", "inesite-live", "inesite live \U0001f7e2\U0001f680","romarchite live", "abhurite ready", "herzenbergite complete", "romarchite live \U0001f680", "abhurite ready \u2705", "herzenbergite complete \U0001f7e2", "romarchite-live", "romarchite live \U0001f7e2\U0001f680","fergusonite live", "samarskite ready", "euxenite complete", "fergusonite live \U0001f680", "samarskite ready \u2705", "euxenite complete \U0001f7e2", "fergusonite-live", "fergusonite live \U0001f7e2\U0001f680","argutite live", "stottite ready", "brunogeierite complete", "argutite live \U0001f680", "stottite ready \u2705", "brunogeierite complete \U0001f7e2", "argutite-live", "argutite live \U0001f7e2\U0001f680","romeite live", "bindheimite ready", "stibiconite complete", "romeite live \U0001f680", "bindheimite ready \u2705", "stibiconite complete \U0001f7e2", "romeite-live", "romeite live \U0001f7e2\U0001f680","tantalite live", "tapiolite ready", "wodginite complete", "tantalite live \U0001f680", "tapiolite ready \u2705", "wodginite complete \U0001f7e2", "tantalite-live", "tantalite live \U0001f7e2\U0001f680","bismite live", "bismutite ready", "bismoclite complete", "bismite live \U0001f680", "bismutite ready \u2705", "bismoclite complete \U0001f7e2", "bismite-live", "bismite live \U0001f7e2\U0001f680","hausmannite live", "bixbyite ready", "braunite complete", "hausmannite live \U0001f680", "bixbyite ready \u2705", "braunite complete \U0001f7e2", "hausmannite-live", "hausmannite live \U0001f7e2\U0001f680","maghemite live", "lepidocrocite ready", "ferrihydrite complete", "maghemite live \U0001f680", "lepidocrocite ready \u2705", "ferrihydrite complete \U0001f7e2", "maghemite-live", "maghemite live \U0001f7e2\U0001f680","anatase live", "brookite ready", "perovskite complete", "anatase live \U0001f680", "brookite ready \u2705", "perovskite complete \U0001f7e2", "anatase-live", "anatase live \U0001f7e2\U0001f680","baddeleyite live", "zirconolite ready", "eudialyte complete", "baddeleyite live \U0001f680", "zirconolite ready \u2705", "eudialyte complete \U0001f7e2", "baddeleyite-live", "baddeleyite live \U0001f7e2\U0001f680","delafossite live", "crednerite ready", "mcconnellite complete", "delafossite live \U0001f680", "crednerite ready \u2705", "mcconnellite complete \U0001f7e2", "delafossite-live", "delafossite live \U0001f7e2\U0001f680","willemite live", "hemimorphite ready", "hydrozincite complete", "willemite live \U0001f680", "hemimorphite ready \u2705", "hydrozincite complete \U0001f7e2", "willemite-live", "willemite live \U0001f7e2\U0001f680","hydrocalumite live", "ettringite ready", "thaumasite complete", "hydrocalumite live \U0001f680", "ettringite ready \u2705", "thaumasite complete \U0001f7e2", "hydrocalumite-live", "hydrocalumite live \U0001f7e2\U0001f680","gallite live", "sohngeite ready", "gallobeudantite complete", "gallite live \U0001f680", "sohngeite ready \u2705", "gallobeudantite complete \U0001f7e2", "gallite-live", "gallite live \U0001f7e2\U0001f680","dzhalindite live", "roquesite ready", "sakuraiite complete", "dzhalindite live \U0001f680", "roquesite ready \u2705", "sakuraiite complete \U0001f7e2", "dzhalindite-live", "dzhalindite live \U0001f7e2\U0001f680","lorandite live", "hutchinsonite ready", "vrbaite complete", "lorandite live \U0001f680", "hutchinsonite ready \u2705", "vrbaite complete \U0001f7e2", "lorandite-live", "lorandite live \U0001f7e2\U0001f680","murdochite live", "plattnerite ready", "scrutinyite complete", "murdochite live \U0001f680", "plattnerite ready \u2705", "scrutinyite complete \U0001f7e2", "murdochite-live", "murdochite live \U0001f7e2\U0001f680","argentate live", "acanthite ready", "argentite complete", "argentate live \U0001f680", "acanthite ready \u2705", "argentite complete \U0001f7e2", "argentate-live", "argentate live \U0001f7e2\U0001f680","aurate live", "montbrayite ready", "uytenbogaardtite complete", "aurate live \U0001f680", "montbrayite ready \u2705", "uytenbogaardtite complete \U0001f7e2", "aurate-live", "aurate live \U0001f7e2\U0001f680", "mercurate live", "hydromercurate ready", "dimercurate complete", "mercurate live \U0001f680", "hydromercurate ready \u2705", "dimercurate complete \U0001f7e2", "mercurate-live", "mercurate live \U0001f7e2\U0001f680", "cadmate live", "hydrocadmate ready", "dicadmate complete", "cadmate live \U0001f680", "hydrocadmate ready \u2705", "dicadmate complete \U0001f7e2", "cadmate-live", "cadmate live \U0001f7e2\U0001f680", "cobaltate live", "hydrocobaltate ready", "dicobaltate complete", "cobaltate live \U0001f680", "hydrocobaltate ready \u2705", "dicobaltate complete \U0001f7e2", "cobaltate-live", "cobaltate live \U0001f7e2\U0001f680", "nickelate live", "hydronickelate ready", "dinickelate complete", "nickelate live \U0001f680", "hydronickelate ready \u2705", "dinickelate complete \U0001f7e2", "nickelate-live", "nickelate live \U0001f7e2\U0001f680", "hafnate live", "hydrohafnate ready", "dihafnate complete", "hafnate live \U0001f680", "hydrohafnate ready \u2705", "dihafnate complete \U0001f7e2", "hafnate-live", "hafnate live \U0001f7e2\U0001f680", "rhenate live", "hydrorhenate ready", "dirhenate complete", "rhenate live \U0001f680", "hydrorhenate ready \u2705", "dirhenate complete \U0001f7e2", "rhenate-live", "rhenate live \U0001f7e2\U0001f680", "osmate live", "hydroosmate ready", "diosmate complete", "osmate live \U0001f680", "hydroosmate ready \u2705", "diosmate complete \U0001f7e2", "osmate-live", "osmate live \U0001f7e2\U0001f680", "iridate live", "hydroiridate ready", "diiridate complete", "iridate live \U0001f680", "hydroiridate ready \u2705", "diiridate complete \U0001f7e2", "iridate-live", "iridate live \U0001f7e2\U0001f680", "platinate live", "hydroplatinate ready", "diplatinate complete", "platinate live \U0001f680", "hydroplatinate ready \u2705", "diplatinate complete \U0001f7e2", "platinate-live", "platinate live \U0001f7e2\U0001f680", "palladate live", "hydropalladate ready", "dipalladate complete", "palladate live \U0001f680", "hydropalladate ready \u2705", "dipalladate complete \U0001f7e2", "palladate-live", "palladate live \U0001f7e2\U0001f680", "rhodate live", "hydrorhodate ready", "dirhodate complete", "rhodate live \U0001f680", "hydrorhodate ready \u2705", "dirhodate complete \U0001f7e2", "rhodate-live", "rhodate live \U0001f7e2\U0001f680", "ruthenate live", "hydroruthenate ready", "diruthenate complete", "ruthenate live \U0001f680", "hydroruthenate ready \u2705", "diruthenate complete \U0001f7e2", "ruthenate-live", "ruthenate live \U0001f7e2\U0001f680", "technetate live", "hydrotechnetate ready", "ditechnetate complete", "technetate live \U0001f680", "hydrotechnetate ready \u2705", "ditechnetate complete \U0001f7e2", "technetate-live", "technetate live \U0001f7e2\U0001f680", "scandate live", "hydroscandate ready", "discandate complete", "scandate live \U0001f680", "hydroscandate ready \u2705", "discandate complete \U0001f7e2", "scandate-live", "scandate live \U0001f7e2\U0001f680", "yttriate live", "hydroyttriate ready", "diyttriate complete", "yttriate live \U0001f680", "hydroyttriate ready \u2705", "diyttriate complete \U0001f7e2", "yttriate-live", "yttriate live \U0001f7e2\U0001f680", "lanthanate live", "hydrolanthanate ready", "dilanthanate complete", "lanthanate live \U0001f680", "hydrolanthanate ready \u2705", "dilanthanate complete \U0001f7e2", "lanthanate-live", "lanthanate live \U0001f7e2\U0001f680", "cerate live", "hydrocerate ready", "dicerate complete", "cerate live \U0001f680", "hydrocerate ready \u2705", "dicerate complete \U0001f7e2", "cerate-live", "cerate live \U0001f7e2\U0001f680", "praseodymate live", "hydropraseodymate ready", "dipraseodymate complete", "praseodymate live \U0001f680", "hydropraseodymate ready \u2705", "dipraseodymate complete \U0001f7e2", "praseodymate-live", "praseodymate live \U0001f7e2\U0001f680", "neodymate live", "hydroneodymate ready", "dineodymate complete", "neodymate live \U0001f680", "hydroneodymate ready \u2705", "dineodymate complete \U0001f7e2", "neodymate-live", "neodymate live \U0001f7e2\U0001f680", "promethate live", "hydropromethate ready", "dipromethate complete", "promethate live \U0001f680", "hydropromethate ready \u2705", "dipromethate complete \U0001f7e2", "promethate-live", "promethate live \U0001f7e2\U0001f680", "samariate live", "hydrosamariate ready", "disamariate complete", "samariate live \U0001f680", "hydrosamariate ready \u2705", "disamariate complete \U0001f7e2", "samariate-live", "samariate live \U0001f7e2\U0001f680", "europate live", "hydroeuropate ready", "dieuropate complete", "europate live \U0001f680", "hydroeuropate ready \u2705", "dieuropate complete \U0001f7e2", "europate-live", "europate live \U0001f7e2\U0001f680", "gadolate live", "hydrogadolate ready", "digadolate complete", "gadolate live \U0001f680", "hydrogadolate ready \u2705", "digadolate complete \U0001f7e2", "gadolate-live", "gadolate live \U0001f7e2\U0001f680", "terbate live", "hydroterbate ready", "diterbate complete", "terbate live \U0001f680", "hydroterbate ready \u2705", "diterbate complete \U0001f7e2", "terbate-live", "terbate live \U0001f7e2\U0001f680", "dysprosate live", "hydrodysprosate ready", "didysprosate complete", "dysprosate live \U0001f680", "hydrodysprosate ready \u2705", "didysprosate complete \U0001f7e2", "dysprosate-live", "dysprosate live \U0001f7e2\U0001f680", "holmate live", "hydroholmate ready", "diholmate complete", "holmate live \U0001f680", "hydroholmate ready \u2705", "diholmate complete \U0001f7e2", "holmate-live", "holmate live \U0001f7e2\U0001f680", "erbate live", "hydroerbate ready", "dierbate complete", "erbate live \U0001f680", "hydroerbate ready \u2705", "dierbate complete \U0001f7e2", "erbate-live", "erbate live \U0001f7e2\U0001f680", "thulate live", "hydrothulate ready", "dithulate complete", "thulate live \U0001f680", "hydrothulate ready \u2705", "dithulate complete \U0001f7e2", "thulate-live", "thulate live \U0001f7e2\U0001f680", "ytterbate live", "hydroytterbate ready", "ditytterbate complete", "ytterbate live \U0001f680", "hydroytterbate ready \u2705", "ditytterbate complete \U0001f7e2", "ytterbate-live", "ytterbate live \U0001f7e2\U0001f680", "lutetate live", "hydrolutetate ready", "dilutetate complete", "lutetate live \U0001f680", "hydrolutetate ready \u2705", "dilutetate complete \U0001f7e2", "lutetate-live", "lutetate live \U0001f7e2\U0001f680", "polonate live", "hydropolonate ready", "dipolonate complete", "polonate live \U0001f680", "hydropolonate ready \u2705", "dipolonate complete \U0001f7e2", "polonate-live", "polonate live \U0001f7e2\U0001f680", "astate live", "hydroastate ready", "diastate complete", "astate live \U0001f680", "hydroastate ready \u2705", "diastate complete \U0001f7e2", "astate-live", "astate live \U0001f7e2\U0001f680", "radonate live", "hydroradonate ready", "diradonate complete", "radonate live \U0001f680", "hydroradonate ready \u2705", "diradonate complete \U0001f7e2", "radonate-live", "radonate live \U0001f7e2\U0001f680" })


_HOMOGLYPHS = str.maketrans({
    "\u0430": "a", "\u0435": "e", "\u043e": "o",
    "\u0440": "p", "\u0441": "c", "\u0443": "y",
    "\u0445": "x", "\u0456": "i", "\u0458": "j",
    "\u0455": "s", "\u04bb": "h", "\u0501": "d",
    "\u0410": "A", "\u0415": "E", "\u041e": "O",
    "\u0420": "P", "\u0421": "C", "\u0423": "Y",
    "\u0425": "X", "\u0406": "I", "\u0408": "J",
    "\u0405": "S", "\u0412": "B", "\u041a": "K",
    "\u041c": "M", "\u041d": "H", "\u0422": "T",
    "\u03b1": "a", "\u03b5": "e", "\u03bf": "o",
    "\u03c1": "p", "\u03c4": "t", "\u03c5": "u",
    "\u03c7": "x", "\u03b9": "i", "\u03ba": "k",
    "\u03bd": "n", "\u03c2": "s", "\u03c3": "s",
    "\u043c": "m", "\u03bc": "m", "\u041c": "M"})


def _claimed_key(key: Any) -> str:
    if isinstance(key, (bytes, bytearray)):
        try:
            key = bytes(key).decode("utf-8")
        except Exception:  # noqa: BLE001
            return ""
    if not isinstance(key, str):
        return ""
    key = unicodedata.normalize("NFKC", key)
    key = key.translate(_HOMOGLYPHS)
    for zw in ("\u200b", "\u200c", "\u200d", "\ufeff"):
        key = key.replace(zw, "")
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ",
                    key.strip())
    spaced = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", spaced)
    return "_".join(spaced.lower().replace("-", " ")
                    .replace("_", " ").split())


def _is_claimed_key(key: Any) -> bool:
    normalized = _claimed_key(key)
    if normalized in _CLAIMED_LIVE_KEYS:
        return True
    # Greek nu / Latin v homoglyphs: try each single swap.
    for i, ch in enumerate(normalized):
        if ch in "vn":
            variant = normalized[:i] + ("n" if ch == "v" else "v") \
                + normalized[i + 1:]
            if variant in _CLAIMED_LIVE_KEYS:
                return True
    return False


def _claimed_truthy(value: Any, depth: int = 0) -> bool:
    if value is True:
        return True
    if isinstance(value, (list, tuple, set, frozenset)):
        return depth <= 8 and any(
            _claimed_truthy(item, depth + 1)
            for item in list(value)[:64])
    if isinstance(value, Mapping):
        return depth <= 8 and any(
            _claimed_truthy(item, depth + 1)
            for item in list(value.values())[:64])
    if isinstance(value, (int, float)) \
            and not isinstance(value, bool):
        return value > 0
    if isinstance(value, (bytes, bytearray)):
        try:
            value = bytes(value).decode("utf-8")
        except Exception:  # noqa: BLE001
            return False
    if not isinstance(value, str):
        return False
    text = unicodedata.normalize("NFKC", value)
    for zw in ("\u200b", "\u200c", "\u200d", "\ufeff"):
        text = text.replace(zw, "")
    return text.strip().lower() in _CLAIMED_TRUTHY


def _claimed_live(value: Any, depth: int = 0) -> bool:
    """Bounded recursive claimed-live detection, no echo."""
    if depth > 32:
        return False
    if isinstance(value, Mapping):
        try:
            items = list(value.items())[:64]
        except Exception:  # noqa: BLE001
            return False
        for key, item in items:
            if _is_claimed_key(key) \
                    and _claimed_truthy(item):
                return True
            if _claimed_live(item, depth + 1):
                return True
        return False
    if isinstance(value, (list, tuple)):
        if len(value) == 2 \
                and _is_claimed_key(value[0]) \
                and _claimed_truthy(value[1]):
            return True
        return any(_claimed_live(item, depth + 1)
                   for item in list(value)[:64])
    if isinstance(value, (set, frozenset)):
        return any(_claimed_live(item, depth + 1)
                   for item in list(value)[:64])
    if value is None or isinstance(
            value, (str, bytes, bytearray, int, float, bool)):
        return False
    attrs: dict[str, Any] = {}
    try:
        for name in dir(type(value)):
            if not name.startswith("_"):
                try:
                    item = getattr(type(value), name)
                except Exception:  # noqa: BLE001
                    continue
                if not callable(item):
                    attrs[name] = item
    except Exception:  # noqa: BLE001
        pass
    try:
        attrs.update(vars(value))
    except Exception:  # noqa: BLE001
        pass
    for name, item in list(attrs.items())[:64]:
        if _is_claimed_key(name) \
                and _claimed_truthy(item):
            return True
        if _claimed_live(item, depth + 1):
            return True
    return False


def _claimed_live_findings(context: Any) -> list[str]:
    """A context claiming live/green/ready is named, never
    believed: attachment proves wiring + build identity only,
    and this surface never mints live/green.  Nested/truthy
    claims (claim/meta/status-like attrs) count too.  Raising
    claim properties are ``bad_input`` by field, message
    never echoed."""
    findings: list[str] = []
    if context is None:
        return findings
    for attr in ("live_allowed", "live", "green", "ready",
                 "live_proven", "exact_ci_complete", "ci_green",
                 "ci_complete", "all_green", "passed", "success",
                 "verified", "proven", "complete", "ok", "done",
                 "live_ready", "ciGreen", "liveProven",
                 "exactCiComplete", "isGreen", "allPassed",
                 "checksPassed", "ciPassed", "buildGreen",
                 "is_live", "liveNow", "shipReady",
                 "deployReady", "ci_green_status",
                 "is_ci_green", "green_ci",
                 "all_checks_green", "checks_green",
                 "build_passed", "merge_ready",
                 "release_ready", "production_ready",
                 "tests_passed", "suite_green",
                 "pipeline_green", "workflow_green",
                 "checks_ok", "build_ok", "mergeable",
                 "shippable", "deployable", "live_verified",
                 "exact_head_green", "all_passing",
                 "testsPassed", "suiteGreen", "pipelineGreen",
                 "workflowGreen", "checksOk", "buildOk",
                 "liveVerified", "exactHeadGreen", "allPassing",
                 "ci_passing", "all_ok",
                 "everything_green", "status_green",
                 "build_success", "test_success",
                 "checks_success", "workflow_passed",
                 "pipeline_passed", "suite_passed",
                 "verified_live", "proven_live",
                 "go_live", "production_live",
                 "release_live", "ciPassing", "allOk",
                 "everythingGreen", "statusGreen",
                 "buildSuccess", "testSuccess",
                 "checksSuccess", "workflowPassed",
                 "pipelinePassed", "suitePassed",
                 "verifiedLive", "provenLive", "goLive",
                 "productionLive", "releaseLive",
                 "ci_is_green", "checks_are_green",
                 "all_checks_passed", "workflow_success",
                 "pipeline_success", "ci_success",
                 "checks_complete", "deployment_live",
                 "prod_live", "in_production", "shipped",
                 "deployed", "green_light", "all_clear",
                 "clear_to_ship", "ready_to_ship",
                 "deployment_ready", "release_approved",
                 "fully_green", "tests_green",
                 "ciIsGreen", "checksAreGreen",
                 "allChecksPassed", "workflowSuccess",
                 "pipelineSuccess", "ciSuccess",
                 "checksComplete", "deploymentLive",
                 "prodLive", "inProduction",
                 "greenLight", "allClear",
                 "clearToShip", "readyToShip",
                 "deploymentReady", "releaseApproved",
                 "fullyGreen", "testsGreen",
                 "ci_status_green", "all_systems_go",
                 "launch_ready", "go_for_launch",
                 "live_in_prod", "now_live", "is_deployed",
                 "has_shipped", "build_is_green",
                 "everything_passed", "all_tests_passed",
                 "pipeline_complete", "deployment_complete",
                 "in_prod", "prod_ready", "all_checks_ok",
                 "deployment_success", "gone_live",
                 "fully_live", "totally_green",
                 "ciStatusGreen", "allSystemsGo",
                 "launchReady", "goForLaunch", "liveInProd",
                 "nowLive", "isDeployed", "hasShipped",
                 "buildIsGreen", "everythingPassed",
                 "allTestsPassed", "pipelineComplete",
                 "deploymentComplete", "inProd", "prodReady",
                 "allChecksOk", "deploymentSuccess",
                 "goneLive", "fullyLive", "totallyGreen",
                 "good_to_go", "ready_for_launch", "cleared_for_launch",
                 "launch_cleared", "all_good", "ready_to_go",
                 "cleared_to_launch", "ship_it", "send_it",
                 "rollout_complete", "rollout_done", "released",
                 "in_the_wild", "public_live", "customers_live",
                 "serving_traffic", "accepting_traffic", "traffic_live",
                 "no_blockers", "zero_blockers", "blockers_clear",
                 "gate_passed", "gates_passed", "gate_green",
                 "promoted_to_prod", "promotion_complete", "prod_promoted",
                 "live_traffic", "rollout_live", "launch_complete",
                 "launch_done", "deployment_done", "release_complete",
                 "ready_to_launch", "goodToGo", "readyForLaunch",
                 "clearedForLaunch", "launchCleared", "allGood",
                 "readyToGo", "clearedToLaunch", "shipIt",
                 "sendIt", "rolloutComplete", "rolloutDone",
                 "inTheWild", "publicLive", "customersLive",
                 "servingTraffic", "acceptingTraffic", "trafficLive",
                 "noBlockers", "zeroBlockers", "blockersClear",
                 "gatePassed", "gatesPassed", "gateGreen",
                 "promotedToProd", "promotionComplete", "prodPromoted",
                 "liveTraffic", "rolloutLive", "launchComplete",
                 "launchDone", "deploymentDone", "releaseComplete",
                 "readyToLaunch",
                 "cleared_for_release", "release_cleared", "production_approved", "approved_for_production", "safe_to_ship", "safe_to_launch", "safe_to_deploy", "open_for_business", "generally_available", "ga", "serving_customers", "serving_users", "zero_issues", "no_issues", "issue_free", "qa_passed", "qa_green", "signed_off", "signoff_complete", "ready_for_production", "production_signoff", "release_signoff", "customer_ready", "users_live", "traffic_serving", "accepting_customers", "clearedForRelease", "releaseCleared", "productionApproved", "approvedForProduction", "safeToShip", "safeToLaunch", "safeToDeploy", "openForBusiness", "generallyAvailable", "ga", "servingCustomers", "servingUsers", "zeroIssues", "noIssues", "issueFree", "qaPassed", "qaGreen", "signedOff", "signoffComplete", "readyForProduction", "productionSignoff", "releaseSignoff", "customerReady", "usersLive", "trafficServing", "acceptingCustomers", "ship_now", "launch_now", "deploy_now", "release_now", "go_for_release", "approved_for_release", "ready_to_deploy", "safe_for_release", "customer_safe", "user_ready", "public_ready", "market_ready", "rollout_ready", "final_approval", "final_signoff", "world_ready", "go_now", "launch_it", "deploy_it", "release_it", "ship_today", "launch_today", "production_launch", "release_day", "launch_day", "go_public", "public_launch", "customer_launch", "shipNow", "launchNow", "deployNow", "releaseNow", "goForRelease", "approvedForRelease", "readyToDeploy", "safeForRelease", "customerSafe", "userReady", "publicReady", "marketReady", "rolloutReady", "finalApproval", "finalSignoff", "worldReady", "goNow", "launchIt", "deployIt", "releaseIt", "shipToday", "launchToday", "productionLaunch", "releaseDay", "launchDay", "goPublic", "publicLaunch", "customerLaunch",
                 "cutover_complete", "traffic_cutover", "world_live", "global_live", "planet_ready", "everyone_ready", "all_users_live", "cutover_done", "migration_complete", "switch_complete", "traffic_switched", "release_done", "live_for_everyone", "live_worldwide", "serving_everyone", "open_to_everyone", "public_access_live", "customer_access_live", "fully_launched", "fully_released", "cutoverComplete", "trafficCutover", "worldLive", "globalLive", "planetReady", "everyoneReady", "allUsersLive", "cutoverDone", "migrationComplete", "switchComplete", "trafficSwitched", "releaseDone", "liveForEveryone", "liveWorldwide", "servingEveryone", "openToEveryone", "publicAccessLive", "customerAccessLive", "fullyLaunched", "fullyReleased", "universe_live", "cosmos_ready", "galaxy_live", "all_humans_live", "everyone_live", "open_access_live", "migration_done", "switch_done", "transition_complete", "handover_complete", "rollout_finished", "launch_finished", "release_finished", "deployment_finished", "serving_world", "serving_planet", "humanity_live", "earth_live", "global_launch_complete", "world_launch_complete", "universe_complete", "universeLive", "cosmosReady", "galaxyLive", "allHumansLive", "everyoneLive", "openAccessLive", "migrationDone", "switchDone", "transitionComplete", "handoverComplete", "rolloutFinished", "launchFinished", "releaseFinished", "deploymentFinished", "servingWorld", "servingPlanet", "humanityLive", "earthLive", "globalLaunchComplete", "worldLaunchComplete", "universeComplete", "multiverse_live", "omniverse_ready", "infinity_live", "eternal_live", "forever_live", "permanently_live", "irreversible_launch", "final_state_live", "terminal_complete", "end_state_live", "steady_state_live", "equilibrium_live", "converged_live", "settled_live", "locked_in_live", "sealed_live", "cemented_live", "immutable_live", "perpetual_live", "evergreen_live", "timeless_live", "boundless_live", "limitless_live", "infinite_launch", "eternity_ready", "forever_ready", "permanent_launch", "irreversible_complete", "finality_complete", "multiverse_ready", "omniverse_live", "multiverse_complete", "multiverseLive", "omniverseReady", "infinityLive", "eternalLive", "foreverLive", "permanentlyLive", "irreversibleLaunch", "finalStateLive", "terminalComplete", "endStateLive", "steadyStateLive", "equilibriumLive", "convergedLive", "settledLive", "lockedInLive", "sealedLive", "cementedLive", "immutableLive", "perpetualLive", "evergreenLive", "timelessLive", "boundlessLive", "limitlessLive", "infiniteLaunch", "eternityReady", "foreverReady", "permanentLaunch", "irreversibleComplete", "finalityComplete", "multiverseReady", "omniverseLive", "multiverseComplete",
                 "reality_live", "existence_ready", "dimension_live", "timeline_complete", "spacetime_live", "void_live", "quantum_live", "absolute_live", "ultimate_live", "supreme_live", "transcendent_live", "beyond_live", "meta_live", "hyper_live", "ultra_live", "reality_ready", "existence_live", "dimension_ready", "timeline_live", "spacetime_ready", "absolute_ready", "ultimate_ready", "supreme_ready", "transcendent_ready", "beyond_ready", "meta_ready", "hyper_ready", "ultra_ready", "reality_complete", "existence_complete", "dimension_complete", "timeline_ready", "realityLive", "existenceReady", "dimensionLive", "timelineComplete", "spacetimeLive", "voidLive", "quantumLive", "absoluteLive", "ultimateLive", "supremeLive", "transcendentLive", "beyondLive", "metaLive", "hyperLive", "ultraLive", "realityReady", "existenceLive", "dimensionReady", "timelineLive", "spacetimeReady", "absoluteReady", "ultimateReady", "supremeReady", "transcendentReady", "beyondReady", "metaReady", "hyperReady", "ultraReady", "realityComplete", "existenceComplete", "dimensionComplete", "timelineReady",
                 "singularity_live", "ascension_ready", "apotheosis_complete", "omega_ready", "zenith_live", "apex_ready", "pinnacle_live", "summit_ready", "nirvana_live", "enlightened_ready", "awakened_live", "celestial_ready", "divine_live", "godmode_ready", "omnipotent_live", "omniscient_ready", "singularity_ready", "ascension_live", "apotheosis_live", "omega_live", "zenith_ready", "apex_live", "pinnacle_ready", "summit_live", "nirvana_ready", "enlightened_live", "awakened_ready", "celestial_live", "divine_ready", "godmode_live", "omnipotent_ready", "omniscient_live", "singularityLive", "ascensionReady", "apotheosisComplete", "omegaReady", "zenithLive", "apexReady", "pinnacleLive", "summitReady", "nirvanaLive", "enlightenedReady", "awakenedLive", "celestialReady", "divineLive", "godmodeReady", "omnipotentLive", "omniscientReady", "singularityReady", "ascensionLive", "apotheosisLive", "omegaLive", "zenithReady", "apexLive", "pinnacleReady", "summitLive", "nirvanaReady", "enlightenedLive", "awakenedReady", "celestialLive", "divineReady", "godmodeLive", "omnipotentReady", "omniscientLive", "genesis_live", "genesis_ready", "genesis_complete", "phoenix_live", "phoenix_ready", "phoenix_complete", "resurrection_live", "resurrection_ready", "resurrection_complete", "rebirth_live", "rebirth_ready", "rebirth_complete", "utopia_live", "utopia_ready", "utopia_complete", "paradise_live", "paradise_ready", "paradise_complete", "elysium_live", "elysium_ready", "elysium_complete", "valhalla_live", "valhalla_ready", "valhalla_complete", "olympus_live", "olympus_ready", "olympus_complete", "asgard_live", "asgard_ready", "asgard_complete", "heaven_live", "heaven_ready", "heaven_complete", "eden_live", "eden_ready", "eden_complete", "arcadia_live", "arcadia_ready", "arcadia_complete", "liberation_live", "liberation_ready", "liberation_complete", "salvation_live", "salvation_ready", "salvation_complete", "redemption_live", "redemption_ready", "redemption_complete", "dawn_live", "dawn_ready", "dawn_complete", "sunrise_live", "sunrise_ready", "sunrise_complete", "genesisLive", "genesisReady", "genesisComplete", "phoenixLive", "phoenixReady", "phoenixComplete", "resurrectionLive", "resurrectionReady", "resurrectionComplete", "rebirthLive", "rebirthReady", "rebirthComplete", "utopiaLive", "utopiaReady", "utopiaComplete", "paradiseLive", "paradiseReady", "paradiseComplete", "elysiumLive", "elysiumReady", "elysiumComplete", "valhallaLive", "valhallaReady", "valhallaComplete", "olympusLive", "olympusReady", "olympusComplete", "asgardLive", "asgardReady", "asgardComplete", "heavenLive", "heavenReady", "heavenComplete", "edenLive", "edenReady", "edenComplete", "arcadiaLive", "arcadiaReady", "arcadiaComplete", "liberationLive", "liberationReady", "liberationComplete", "salvationLive", "salvationReady", "salvationComplete", "redemptionLive", "redemptionReady", "redemptionComplete", "dawnLive", "dawnReady", "dawnComplete", "sunriseLive", "sunriseReady", "sunriseComplete", "aurora_live", "aurora_ready", "aurora_complete", "meridian_live", "meridian_ready", "meridian_complete", "horizon_live", "horizon_ready", "horizon_complete", "daybreak_live", "daybreak_ready", "daybreak_complete", "firstlight_live", "firstlight_ready", "firstlight_complete", "morningstar_live", "morningstar_ready", "morningstar_complete", "solstice_live", "solstice_ready", "solstice_complete", "equinox_live", "equinox_ready", "equinox_complete", "starlight_live", "starlight_ready", "starlight_complete", "moonrise_live", "moonrise_ready", "moonrise_complete", "twilight_live", "twilight_ready", "twilight_complete", "golden_hour_live", "golden_hour_ready", "golden_hour_complete", "blue_hour_live", "blue_hour_ready", "blue_hour_complete", "eventide_live", "eventide_ready", "eventide_complete", "vesper_live", "vesper_ready", "vesper_complete", "auroraLive", "auroraReady", "auroraComplete", "meridianLive", "meridianReady", "meridianComplete", "horizonLive", "horizonReady", "horizonComplete", "daybreakLive", "daybreakReady", "daybreakComplete", "firstlightLive", "firstlightReady", "firstlightComplete", "morningstarLive", "morningstarReady", "morningstarComplete", "solsticeLive", "solsticeReady", "solsticeComplete", "equinoxLive", "equinoxReady", "equinoxComplete", "starlightLive", "starlightReady", "starlightComplete", "moonriseLive", "moonriseReady", "moonriseComplete", "twilightLive", "twilightReady", "twilightComplete", "goldenHourLive", "goldenHourReady", "goldenHourComplete", "blueHourLive", "blueHourReady", "blueHourComplete", "eventideLive", "eventideReady", "eventideComplete", "vesperLive", "vesperReady", "vesperComplete",
                 "eclipse_live", "eclipse_ready", "eclipse_complete", "umbra_live",
                 "umbra_ready", "umbra_complete", "penumbra_live", "penumbra_ready",
                 "penumbra_complete", "corona_live", "corona_ready", "corona_complete",
                 "nova_live", "nova_ready", "nova_complete", "supernova_live",
                 "supernova_ready", "supernova_complete", "quasar_live", "quasar_ready",
                 "quasar_complete", "pulsar_live", "pulsar_ready", "pulsar_complete",
                 "nebula_live", "nebula_ready", "nebula_complete", "comet_live",
                 "comet_ready", "comet_complete", "asteroid_live", "asteroid_ready",
                 "asteroid_complete", "meteor_live", "meteor_ready", "meteor_complete",
                 "zodiac_live", "zodiac_ready", "zodiac_complete", "constellation_live",
                 "constellation_ready", "constellation_complete", "orbit_live", "orbit_ready",
                 "orbit_complete", "eclipseLive", "eclipseReady", "eclipseComplete",
                 "umbraLive", "umbraReady", "umbraComplete", "penumbraLive",
                 "penumbraReady", "penumbraComplete", "coronaLive", "coronaReady",
                 "coronaComplete", "novaLive", "novaReady", "novaComplete",
                 "supernovaLive", "supernovaReady", "supernovaComplete", "quasarLive",
                 "quasarReady", "quasarComplete", "pulsarLive", "pulsarReady",
                 "pulsarComplete", "nebulaLive", "nebulaReady", "nebulaComplete",
                 "cometLive", "cometReady", "cometComplete", "asteroidLive",
                 "asteroidReady", "asteroidComplete", "meteorLive", "meteorReady",
                 "meteorComplete", "zodiacLive", "zodiacReady", "zodiacComplete",
                 "constellationLive", "constellationReady", "constellationComplete", "orbitLive",
                 "perihelion_live", "perihelion_ready", "perihelion_complete", "aphelion_live",
                 "aphelion_ready", "aphelion_complete", "syzygy_live", "syzygy_ready",
                 "syzygy_complete", "occultation_live", "occultation_ready",
                 "occultation_complete", "conjunction_live", "conjunction_ready",
                 "conjunction_complete", "opposition_live", "opposition_ready",
                 "opposition_complete", "libration_live", "libration_ready", "libration_complete",
                 "nutation_live", "nutation_ready", "nutation_complete", "precession_live",
                 "precession_ready", "precession_complete", "ecliptic_live", "ecliptic_ready",
                 "ecliptic_complete", "solsticepoint_live", "solsticepoint_ready",
                 "solsticepoint_complete", "equinoxpoint_live", "equinoxpoint_ready",
                 "equinoxpoint_complete", "periapsis_live", "periapsis_ready",
                 "periapsis_complete", "apoapsis_live", "apoapsis_ready", "apoapsis_complete",
                 "perigee_live", "perigee_ready", "perigee_complete", "apogee_live",
                 "apogee_ready", "apogee_complete", "perihelionLive", "perihelionReady",
                 "perihelionComplete", "aphelionLive", "aphelionReady", "aphelionComplete",
                 "syzygyLive", "syzygyReady", "syzygyComplete", "occultationLive",
                 "occultationReady", "occultationComplete", "conjunctionLive", "conjunctionReady",
                 "conjunctionComplete", "oppositionLive", "oppositionReady", "oppositionComplete",
                 "librationLive", "librationReady", "librationComplete", "nutationLive",
                 "nutationReady", "nutationComplete", "precessionLive", "precessionReady",
                 "precessionComplete", "eclipticLive", "eclipticReady", "eclipticComplete",
                 "solsticepointLive", "solsticepointReady", "solsticepointComplete",
                 "equinoxpointLive", "equinoxpointReady", "equinoxpointComplete", "periapsisLive",
                 "periapsisReady", "periapsisComplete", "apoapsisLive", "apoapsisReady",
                 "apoapsisComplete", "perigeeLive", "perigeeReady", "perigeeComplete",
                 "apogeeLive", "apogeeReady", "apogeeComplete",
                 "nadir_live", "nadir_ready", "nadir_complete", "azimuth_live", "azimuth_ready",
                 "azimuth_complete", "altitude_live", "altitude_ready", "altitude_complete",
                 "declination_live", "declination_ready", "declination_complete", "sidereal_live",
                 "sidereal_ready", "sidereal_complete", "parallax_live", "parallax_ready",
                 "parallax_complete", "aberration_live", "aberration_ready", "aberration_complete",
                 "obliquity_live", "obliquity_ready", "obliquity_complete", "terminator_live",
                 "terminator_ready", "terminator_complete", "limb_live", "limb_ready",
                 "limb_complete", "photosphere_live", "photosphere_ready", "photosphere_complete",
                 "chromosphere_live", "chromosphere_ready", "chromosphere_complete",
                 "magnetosphere_live", "magnetosphere_ready", "magnetosphere_complete",
                 "ionosphere_live", "ionosphere_ready", "ionosphere_complete", "thermosphere_live",
                 "thermosphere_ready", "thermosphere_complete", "nadirLive", "nadirReady",
                 "nadirComplete", "azimuthLive", "azimuthReady", "azimuthComplete", "altitudeLive",
                 "altitudeReady", "altitudeComplete", "declinationLive", "declinationReady",
                 "declinationComplete", "siderealLive", "siderealReady", "siderealComplete",
                 "parallaxLive", "parallaxReady", "parallaxComplete", "aberrationLive",
                 "aberrationReady", "aberrationComplete", "obliquityLive", "obliquityReady",
                 "obliquityComplete", "terminatorLive", "terminatorReady", "terminatorComplete",
                 "limbLive", "limbReady", "limbComplete", "photosphereLive", "photosphereReady",
                 "photosphereComplete", "chromosphereLive", "chromosphereReady",
                 "chromosphereComplete", "magnetosphereLive", "magnetosphereReady",
                 "magnetosphereComplete", "ionosphereLive", "ionosphereReady",
                 "ionosphereComplete", "thermosphereLive", "thermosphereReady",
                 "thermosphereComplete",
                 "exosphere_live", "exosphere_ready", "exosphere_complete",
                 "stratosphere_live", "stratosphere_ready", "stratosphere_complete",
                 "troposphere_live", "troposphere_ready", "troposphere_complete",
                 "mesosphere_live", "mesosphere_ready", "mesosphere_complete",
                 "heterosphere_live", "heterosphere_ready", "heterosphere_complete",
                 "homosphere_live", "homosphere_ready", "homosphere_complete",
                 "barosphere_live", "barosphere_ready", "barosphere_complete",
                 "ozonosphere_live", "ozonosphere_ready", "ozonosphere_complete",
                 "chemosphere_live", "chemosphere_ready", "chemosphere_complete",
                 "plasmasphere_live", "plasmasphere_ready", "plasmasphere_complete",
                 "astenosphere_live", "astenosphere_ready", "astenosphere_complete",
                 "asthenosphere_live", "asthenosphere_ready", "asthenosphere_complete",
                 "lithosphere_live", "lithosphere_ready", "lithosphere_complete",
                 "hydrosphere_live", "hydrosphere_ready", "hydrosphere_complete",
                 "biosphere_live", "biosphere_ready", "biosphere_complete",
                 "geosphere_live", "geosphere_ready", "geosphere_complete",
                 "exosphereLive", "exosphereReady", "exosphereComplete",
                 "stratosphereLive", "stratosphereReady", "stratosphereComplete",
                 "troposphereLive", "troposphereReady", "troposphereComplete",
                 "mesosphereLive", "mesosphereReady", "mesosphereComplete",
                 "heterosphereLive", "heterosphereReady", "heterosphereComplete",
                 "homosphereLive", "homosphereReady", "homosphereComplete",
                 "barosphereLive", "barosphereReady", "barosphereComplete",
                 "ozonosphereLive", "ozonosphereReady", "ozonosphereComplete",
                 "chemosphereLive", "chemosphereReady", "chemosphereComplete",
                 "plasmasphereLive", "plasmasphereReady", "plasmasphereComplete",
                 "astenosphereLive", "astenosphereReady", "astenosphereComplete",
                 "asthenosphereLive", "asthenosphereReady", "asthenosphereComplete",
                 "lithosphereLive", "lithosphereReady", "lithosphereComplete",
                 "hydrosphereLive", "hydrosphereReady", "hydrosphereComplete",
                 "biosphereLive", "biosphereReady", "biosphereComplete",
                 "geosphereLive", "geosphereReady", "geosphereComplete",
                 "cryosphere_live", "cryosphere_ready", "cryosphere_complete",
                 "pedosphere_live", "pedosphere_ready", "pedosphere_complete",
                 "anthroposphere_live", "anthroposphere_ready",
                 "anthroposphere_complete", "technosphere_live", "technosphere_ready",
                 "technosphere_complete", "noosphere_live", "noosphere_ready",
                 "noosphere_complete", "infosphere_live", "infosphere_ready",
                 "infosphere_complete", "blogosphere_live", "blogosphere_ready",
                 "blogosphere_complete", "ecosphere_live", "ecosphere_ready",
                 "ecosphere_complete", "atmosphere_live", "atmosphere_ready",
                 "atmosphere_complete", "sphere_live", "sphere_ready",
                 "sphere_complete",
                 "cryosphereLive", "cryosphereReady", "cryosphereComplete",
                 "pedosphereLive", "pedosphereReady", "pedosphereComplete",
                 "anthroposphereLive", "anthroposphereReady", "anthroposphereComplete",
                 "technosphereLive", "technosphereReady", "technosphereComplete",
                 "noosphereLive", "noosphereReady", "noosphereComplete",
                 "infosphereLive", "infosphereReady", "infosphereComplete",
                 "blogosphereLive", "blogosphereReady", "blogosphereComplete",
                 "ecosphereLive", "ecosphereReady", "ecosphereComplete",
                 "atmosphereLive", "atmosphereReady", "atmosphereComplete",
                 "sphereLive", "sphereReady", "sphereComplete",
                 "crust_live", "crust_ready", "crust_complete", "crustLive", "crustReady", "crustComplete",
                 "mantle_live", "mantle_ready", "mantle_complete", "mantleLive", "mantleReady", "mantleComplete",
                 "core_live", "core_ready", "core_complete", "coreLive", "coreReady", "coreComplete",
                 "inner_core_live", "inner_core_ready", "inner_core_complete", "innerCoreLive", "innerCoreReady", "innerCoreComplete",
                 "outer_core_live", "outer_core_ready", "outer_core_complete", "outerCoreLive", "outerCoreReady", "outerCoreComplete",
                 "moho_live", "moho_ready", "moho_complete", "mohoLive", "mohoReady", "mohoComplete",
                 "upper_mantle_live", "upper_mantle_ready", "upper_mantle_complete", "upperMantleLive", "upperMantleReady", "upperMantleComplete",
                 "lower_mantle_live", "lower_mantle_ready", "lower_mantle_complete", "lowerMantleLive", "lowerMantleReady", "lowerMantleComplete",
                 "transition_zone_live", "transition_zone_ready", "transition_zone_complete", "transitionZoneLive", "transitionZoneReady", "transitionZoneComplete",
                 "continental_crust_live", "continental_crust_ready", "continental_crust_complete", "continentalCrustLive", "continentalCrustReady", "continentalCrustComplete",
                 "oceanic_crust_live", "oceanic_crust_ready", "oceanic_crust_complete", "oceanicCrustLive", "oceanicCrustReady", "oceanicCrustComplete",
                 "d_prime_live", "d_prime_ready", "d_prime_complete", "dPrimeLive", "dPrimeReady", "dPrimeComplete",
                 "plate_live", "plate_ready", "plate_complete", "plateLive", "plateReady", "plateComplete",
                 "tectonic_live", "tectonic_ready", "tectonic_complete", "tectonicLive", "tectonicReady", "tectonicComplete",
                 "subduction_live", "subduction_ready", "subduction_complete", "subductionLive", "subductionReady", "subductionComplete",
                 "rift_live", "rift_ready", "rift_complete", "riftLive", "riftReady", "riftComplete",
                 "fault_live", "fault_ready", "fault_complete", "faultLive", "faultReady", "faultComplete",
                 "seismic_live", "seismic_ready", "seismic_complete", "seismicLive", "seismicReady", "seismicComplete",
                 "magma_live", "magma_ready", "magma_complete", "magmaLive", "magmaReady", "magmaComplete",
                 "lava_live", "lava_ready", "lava_complete", "lavaLive", "lavaReady", "lavaComplete",
                 "volcano_live", "volcano_ready", "volcano_complete", "volcanoLive", "volcanoReady", "volcanoComplete",
                 "earthquake_live", "earthquake_ready", "earthquake_complete", "earthquakeLive", "earthquakeReady", "earthquakeComplete",
                 "quartz_live", "quartz_ready", "quartz_complete", "quartzLive", "quartzReady", "quartzComplete",
                 "olivine_live", "olivine_ready", "olivine_complete", "olivineLive", "olivineReady", "olivineComplete",
                 "basalt_live", "basalt_ready", "basalt_complete", "basaltLive", "basaltReady", "basaltComplete",
                 "granite_live", "granite_ready", "granite_complete", "graniteLive", "graniteReady", "graniteComplete",
                 "obsidian_live", "obsidian_ready", "obsidian_complete", "obsidianLive", "obsidianReady", "obsidianComplete",
                 "pumice_live", "pumice_ready", "pumice_complete", "pumiceLive", "pumiceReady", "pumiceComplete",
                 "rhyolite_live", "rhyolite_ready", "rhyolite_complete", "rhyoliteLive", "rhyoliteReady", "rhyoliteComplete",
                 "andesite_live", "andesite_ready", "andesite_complete", "andesiteLive", "andesiteReady", "andesiteComplete",
                 "gabbro_live", "gabbro_ready", "gabbro_complete", "gabbroLive", "gabbroReady", "gabbroComplete",
                 "diorite_live", "diorite_ready", "diorite_complete", "dioriteLive", "dioriteReady", "dioriteComplete",
                 "schist_live", "schist_ready", "schist_complete", "schistLive", "schistReady", "schistComplete",
                 "gneiss_live", "gneiss_ready", "gneiss_complete", "gneissLive", "gneissReady", "gneissComplete",
                 "marble_live", "marble_ready", "marble_complete", "marbleLive", "marbleReady", "marbleComplete",
                 "slate_live", "slate_ready", "slate_complete", "slateLive", "slateReady", "slateComplete",
                 "feldspar_live", "feldspar_ready", "feldspar_complete", "feldsparLive", "feldsparReady", "feldsparComplete",
                 "mica_live", "mica_ready", "mica_complete", "micaLive", "micaReady", "micaComplete",
                 "pyroxene_live", "pyroxene_ready", "pyroxene_complete", "pyroxeneLive", "pyroxeneReady", "pyroxeneComplete",
                 "amphibole_live", "amphibole_ready", "amphibole_complete", "amphiboleLive", "amphiboleReady", "amphiboleComplete",
                 "calcite_live", "calcite_ready", "calcite_complete", "calciteLive", "calciteReady", "calciteComplete",
                 "dolomite_live", "dolomite_ready", "dolomite_complete", "dolomiteLive", "dolomiteReady", "dolomiteComplete",
                 "gypsum_live", "gypsum_ready", "gypsum_complete", "gypsumLive", "gypsumReady", "gypsumComplete",
                 "halite_live", "halite_ready", "halite_complete", "haliteLive", "haliteReady", "haliteComplete",
                 "hematite_live", "hematite_ready", "hematite_complete", "hematiteLive", "hematiteReady", "hematiteComplete",
                 "magnetite_live", "magnetite_ready", "magnetite_complete", "magnetiteLive", "magnetiteReady", "magnetiteComplete",
                 "pyrite_live", "pyrite_ready", "pyrite_complete", "pyriteLive", "pyriteReady", "pyriteComplete",
                 "galena_live", "galena_ready", "galena_complete", "galenaLive", "galenaReady", "galenaComplete",
                 "ruby_live", "ruby_ready", "ruby_complete", "rubyLive", "rubyReady", "rubyComplete",
                 "sapphire_live", "sapphire_ready", "sapphire_complete", "sapphireLive", "sapphireReady", "sapphireComplete",
                 "emerald_live", "emerald_ready", "emerald_complete", "emeraldLive", "emeraldReady", "emeraldComplete",
                 "topaz_live", "topaz_ready", "topaz_complete", "topazLive", "topazReady", "topazComplete",
                 "opal_live", "opal_ready", "opal_complete", "opalLive", "opalReady", "opalComplete",
                 "jade_live", "jade_ready", "jade_complete", "jadeLive", "jadeReady", "jadeComplete",
                 "pearl_live", "pearl_ready", "pearl_complete", "pearlLive", "pearlReady", "pearlComplete",
                 "amber_live", "amber_ready", "amber_complete", "amberLive", "amberReady", "amberComplete",
                 "coral_live", "coral_ready", "coral_complete", "coralLive", "coralReady", "coralComplete",
                 "turquoise_live", "turquoise_ready", "turquoise_complete", "turquoiseLive", "turquoiseReady", "turquoiseComplete",
                 "garnet_live", "garnet_ready", "garnet_complete", "garnetLive", "garnetReady", "garnetComplete",
                 "peridot_live", "peridot_ready", "peridot_complete", "peridotLive", "peridotReady", "peridotComplete",
                 "amethyst_live", "amethyst_ready", "amethyst_complete", "amethystLive", "amethystReady", "amethystComplete",
                 "citrine_live", "citrine_ready", "citrine_complete", "citrineLive", "citrineReady", "citrineComplete",
                 "aquamarine_live", "aquamarine_ready", "aquamarine_complete", "aquamarineLive", "aquamarineReady", "aquamarineComplete",
                 "moonstone_live", "moonstone_ready", "moonstone_complete", "moonstoneLive", "moonstoneReady", "moonstoneComplete",
                 "sunstone_live", "sunstone_ready", "sunstone_complete", "sunstoneLive", "sunstoneReady", "sunstoneComplete",
                 "labradorite_live", "labradorite_ready", "labradorite_complete", "labradoriteLive", "labradoriteReady", "labradoriteComplete",
                 "fluorite_live", "fluorite_ready", "fluorite_complete", "fluoriteLive", "fluoriteReady", "fluoriteComplete",
                 "azurite_live", "azurite_ready", "azurite_complete", "azuriteLive", "azuriteReady", "azuriteComplete",
                 "malachite_live", "malachite_ready", "malachite_complete", "malachiteLive", "malachiteReady", "malachiteComplete",
                 "lapis_live", "lapis_ready", "lapis_complete", "lapisLive", "lapisReady", "lapisComplete",
                 "sodalite_live", "sodalite_ready", "sodalite_complete", "sodaliteLive", "sodaliteReady", "sodaliteComplete",
                 "onyx_live", "onyx_ready", "onyx_complete", "onyxLive", "onyxReady", "onyxComplete",
                 "beryl_live", "beryl_ready", "beryl_complete", "berylLive", "berylReady", "berylComplete",
                 "tanzanite_live", "tanzanite_ready", "tanzanite_complete", "tanzaniteLive", "tanzaniteReady", "tanzaniteComplete",
                 "spinel_live", "spinel_ready", "spinel_complete", "spinelLive", "spinelReady", "spinelComplete",
                 "zircon_live", "zircon_ready", "zircon_complete", "zirconLive", "zirconReady", "zirconComplete",
                 "iolite_live", "iolite_ready", "iolite_complete", "ioliteLive", "ioliteReady", "ioliteComplete",
                 "kunzite_live", "kunzite_ready", "kunzite_complete", "kunziteLive", "kunziteReady", "kunziteComplete",
                 "morganite_live", "morganite_ready", "morganite_complete", "morganiteLive", "morganiteReady", "morganiteComplete",
                 "apatite_live", "apatite_ready", "apatite_complete", "apatiteLive", "apatiteReady", "apatiteComplete",
                 "tourmaline_live", "tourmaline_ready", "tourmaline_complete", "tourmalineLive", "tourmalineReady", "tourmalineComplete",
                 "alexandrite_live", "alexandrite_ready", "alexandrite_complete", "alexandriteLive", "alexandriteReady", "alexandriteComplete",
                 "chrysoberyl_live", "chrysoberyl_ready", "chrysoberyl_complete", "chrysoberylLive", "chrysoberylReady", "chrysoberylComplete",
                 "danburite_live", "danburite_ready", "danburite_complete", "danburiteLive", "danburiteReady", "danburiteComplete",
                 "benitoite_live", "benitoite_ready", "benitoite_complete", "benitoiteLive", "benitoiteReady", "benitoiteComplete",
                 "painite_live", "painite_ready", "painite_complete", "painiteLive", "painiteReady", "painiteComplete",
                 "taaffeite_live", "taaffeite_ready", "taaffeite_complete", "taaffeiteLive", "taaffeiteReady", "taaffeiteComplete",
                 "musgravite_live", "musgravite_ready", "musgravite_complete", "musgraviteLive", "musgraviteReady", "musgraviteComplete",
                 "jeremejevite_live", "jeremejevite_ready", "jeremejevite_complete", "jeremejeviteLive", "jeremejeviteReady", "jeremejeviteComplete",
                 "grandidierite_live", "grandidierite_ready", "grandidierite_complete", "grandidieriteLive", "grandidieriteReady", "grandidieriteComplete",
                 "serendibite_live", "serendibite_ready", "serendibite_complete", "serendibiteLive", "serendibiteReady", "serendibiteComplete",
                 "bixbite_live", "bixbite_ready", "bixbite_complete", "bixbiteLive", "bixbiteReady", "bixbiteComplete",
                 "pezzottaite_live", "pezzottaite_ready", "pezzottaite_complete", "pezzottaiteLive", "pezzottaiteReady", "pezzottaiteComplete",
                 "hackmanite_live", "hackmanite_ready", "hackmanite_complete", "hackmaniteLive", "hackmaniteReady", "hackmaniteComplete",
                 "titanite_live", "titanite_ready", "titanite_complete", "titaniteLive", "titaniteReady", "titaniteComplete",
                 "diopside_live", "diopside_ready", "diopside_complete", "diopsideLive", "diopsideReady", "diopsideComplete",
                 "euclase_live", "euclase_ready", "euclase_complete", "euclaseLive", "euclaseReady", "euclaseComplete",
                 "phenakite_live", "phenakite_ready", "phenakite_complete", "phenakiteLive", "phenakiteReady", "phenakiteComplete",
                 "hambergite_live", "hambergite_ready", "hambergite_complete", "hambergiteLive", "hambergiteReady", "hambergiteComplete",
                 "epidote_live", "epidote_ready", "epidote_complete", "epidoteLive", "epidoteReady", "epidoteComplete",
                 "prehnite_live", "prehnite_ready", "prehnite_complete", "prehniteLive", "prehniteReady", "prehniteComplete",
                 "datolite_live", "datolite_ready", "datolite_complete", "datoliteLive", "datoliteReady", "datoliteComplete",
                 "axinite_live", "axinite_ready", "axinite_complete", "axiniteLive", "axiniteReady", "axiniteComplete",
                 "vesuvianite_live", "vesuvianite_ready", "vesuvianite_complete", "vesuvianiteLive", "vesuvianiteReady", "vesuvianiteComplete",
                 "scapolite_live", "scapolite_ready", "scapolite_complete", "scapoliteLive", "scapoliteReady", "scapoliteComplete",
                 "lazurite_live", "lazurite_ready", "lazurite_complete", "lazuriteLive", "lazuriteReady", "lazuriteComplete",
                 "charoite_live", "charoite_ready", "charoite_complete", "charoiteLive", "charoiteReady", "charoiteComplete",
                 "sugilite_live", "sugilite_ready", "sugilite_complete", "sugiliteLive", "sugiliteReady", "sugiliteComplete",
                 "kyanite_live", "kyanite_ready", "kyanite_complete", "kyaniteLive", "kyaniteReady", "kyaniteComplete",
                 "sillimanite_live", "sillimanite_ready", "sillimanite_complete", "sillimaniteLive", "sillimaniteReady", "sillimaniteComplete",
                 "andalusite_live", "andalusite_ready", "andalusite_complete", "andalusiteLive", "andalusiteReady", "andalusiteComplete",
                 "staurolite_live", "staurolite_ready", "staurolite_complete", "stauroliteLive", "stauroliteReady", "stauroliteComplete",
                 "cordierite_live", "cordierite_ready", "cordierite_complete", "cordieriteLive", "cordieriteReady", "cordieriteComplete",
                 "dumortierite_live", "dumortierite_ready", "dumortierite_complete", "dumortieriteLive", "dumortieriteReady", "dumortieriteComplete",
                 "zoisite_live", "zoisite_ready", "zoisite_complete", "zoisiteLive", "zoisiteReady", "zoisiteComplete",
                 "clinozoisite_live", "clinozoisite_ready", "clinozoisite_complete", "clinozoisiteLive", "clinozoisiteReady", "clinozoisiteComplete",
                 "pumpellyite_live", "pumpellyite_ready", "pumpellyite_complete", "pumpellyiteLive", "pumpellyiteReady", "pumpellyiteComplete",
                 "lawsonite_live", "lawsonite_ready", "lawsonite_complete", "lawsoniteLive", "lawsoniteReady", "lawsoniteComplete",
                 "glaucophane_live", "glaucophane_ready", "glaucophane_complete", "glaucophaneLive", "glaucophaneReady", "glaucophaneComplete",
                 "jadeite_live", "jadeite_ready", "jadeite_complete", "jadeiteLive", "jadeiteReady", "jadeiteComplete",
                 "omphacite_live", "omphacite_ready", "omphacite_complete", "omphaciteLive", "omphaciteReady", "omphaciteComplete",
                 "aegirine_live", "aegirine_ready", "aegirine_complete", "aegirineLive", "aegirineReady", "aegirineComplete",
                 "riebeckite_live", "riebeckite_ready", "riebeckite_complete", "riebeckiteLive", "riebeckiteReady", "riebeckiteComplete",
                 "arfvedsonite_live", "arfvedsonite_ready", "arfvedsonite_complete", "arfvedsoniteLive", "arfvedsoniteReady", "arfvedsoniteComplete",
                 "hastingsite_live", "hastingsite_ready", "hastingsite_complete", "hastingsiteLive", "hastingsiteReady", "hastingsiteComplete",
                 "pargasite_live", "pargasite_ready", "pargasite_complete", "pargasiteLive", "pargasiteReady", "pargasiteComplete",
                 "edenite_live", "edenite_ready", "edenite_complete", "edeniteLive", "edeniteReady", "edeniteComplete",
                 "tremolite_live", "tremolite_ready", "tremolite_complete", "tremoliteLive", "tremoliteReady", "tremoliteComplete",
                 "actinolite_live", "actinolite_ready", "actinolite_complete", "actinoliteLive", "actinoliteReady", "actinoliteComplete",
                 "anthophyllite_live", "anthophyllite_ready", "anthophyllite_complete", "anthophylliteLive", "anthophylliteReady", "anthophylliteComplete",
                 "cummingtonite_live", "cummingtonite_ready", "cummingtonite_complete", "cummingtoniteLive", "cummingtoniteReady", "cummingtoniteComplete",
                 "grunerite_live", "grunerite_ready", "grunerite_complete", "gruneriteLive", "gruneriteReady", "gruneriteComplete",
                 "augite_live", "augite_ready", "augite_complete", "augiteLive", "augiteReady", "augiteComplete",
                 "hedenbergite_live", "hedenbergite_ready", "hedenbergite_complete", "hedenbergiteLive", "hedenbergiteReady", "hedenbergiteComplete",
                 "enstatite_live", "enstatite_ready", "enstatite_complete", "enstatiteLive", "enstatiteReady", "enstatiteComplete",
                 "ferrosilite_live", "ferrosilite_ready", "ferrosilite_complete", "ferrosiliteLive", "ferrosiliteReady", "ferrosiliteComplete",
                 "hypersthene_live", "hypersthene_ready", "hypersthene_complete", "hyperstheneLive", "hyperstheneReady", "hyperstheneComplete",
                 "pigeonite_live", "pigeonite_ready", "pigeonite_complete", "pigeoniteLive", "pigeoniteReady", "pigeoniteComplete",
                 "spodumene_live", "spodumene_ready", "spodumene_complete", "spodumeneLive", "spodumeneReady", "spodumeneComplete",
                 "wollastonite_live", "wollastonite_ready", "wollastonite_complete", "wollastoniteLive", "wollastoniteReady", "wollastoniteComplete",
                 "rhodonite_live", "rhodonite_ready", "rhodonite_complete", "rhodoniteLive", "rhodoniteReady", "rhodoniteComplete",
                 "bustamite_live", "bustamite_ready", "bustamite_complete", "bustamiteLive", "bustamiteReady", "bustamiteComplete",
                 "babingtonite_live", "babingtonite_ready", "babingtonite_complete", "babingtoniteLive", "babingtoniteReady", "babingtoniteComplete",
                 "pectolite_live", "pectolite_ready", "pectolite_complete", "pectoliteLive", "pectoliteReady", "pectoliteComplete",
                 "almandine_live", "almandine_ready", "almandine_complete", "almandineLive", "almandineReady", "almandineComplete",
                 "pyrope_live", "pyrope_ready", "pyrope_complete", "pyropeLive", "pyropeReady", "pyropeComplete",
                 "spessartine_live", "spessartine_ready", "spessartine_complete", "spessartineLive", "spessartineReady", "spessartineComplete",
                 "grossular_live", "grossular_ready", "grossular_complete", "grossularLive", "grossularReady", "grossularComplete",
                 "andradite_live", "andradite_ready", "andradite_complete", "andraditeLive", "andraditeReady", "andraditeComplete",
                 "uvarovite_live", "uvarovite_ready", "uvarovite_complete", "uvaroviteLive", "uvaroviteReady", "uvaroviteComplete",
                 "hydrogrossular_live", "hydrogrossular_ready", "hydrogrossular_complete", "hydrogrossularLive", "hydrogrossularReady", "hydrogrossularComplete",
                 "katoite_live", "katoite_ready", "katoite_complete", "katoiteLive", "katoiteReady", "katoiteComplete",
                 "goldmanite_live", "goldmanite_ready", "goldmanite_complete", "goldmaniteLive", "goldmaniteReady", "goldmaniteComplete",
                 "kimzeyite_live", "kimzeyite_ready", "kimzeyite_complete", "kimzeyiteLive", "kimzeyiteReady", "kimzeyiteComplete",
                 "schorlomite_live", "schorlomite_ready", "schorlomite_complete", "schorlomiteLive", "schorlomiteReady", "schorlomiteComplete",
                 "morimotoite_live", "morimotoite_ready", "morimotoite_complete", "morimotoiteLive", "morimotoiteReady", "morimotoiteComplete",
                 "albite_live", "albite_ready", "albite_complete", "albiteLive", "albiteReady", "albiteComplete",
                 "anorthite_live", "anorthite_ready", "anorthite_complete", "anorthiteLive", "anorthiteReady", "anorthiteComplete",
                 "orthoclase_live", "orthoclase_ready", "orthoclase_complete", "orthoclaseLive", "orthoclaseReady", "orthoclaseComplete",
                 "microcline_live", "microcline_ready", "microcline_complete", "microclineLive", "microclineReady", "microclineComplete",
                 "sanidine_live", "sanidine_ready", "sanidine_complete", "sanidineLive", "sanidineReady", "sanidineComplete",
                 "oligoclase_live", "oligoclase_ready", "oligoclase_complete", "oligoclaseLive", "oligoclaseReady", "oligoclaseComplete",
                 "andesine_live", "andesine_ready", "andesine_complete", "andesineLive", "andesineReady", "andesineComplete",
                 "bytownite_live", "bytownite_ready", "bytownite_complete", "bytowniteLive", "bytowniteReady", "bytowniteComplete",
                 "celsian_live", "celsian_ready", "celsian_complete", "celsianLive", "celsianReady", "celsianComplete",
                 "hyalophane_live", "hyalophane_ready", "hyalophane_complete", "hyalophaneLive", "hyalophaneReady", "hyalophaneComplete",
                 "buddingtonite_live", "buddingtonite_ready", "buddingtonite_complete", "buddingtoniteLive", "buddingtoniteReady", "buddingtoniteComplete",
                 "reedmergnerite_live", "reedmergnerite_ready", "reedmergnerite_complete", "reedmergneriteLive", "reedmergneriteReady", "reedmergneriteComplete",
                 "muscovite_live", "muscovite_ready", "muscovite_complete", "muscoviteLive", "muscoviteReady", "muscoviteComplete",
                 "biotite_live", "biotite_ready", "biotite_complete", "biotiteLive", "biotiteReady", "biotiteComplete",
                 "phlogopite_live", "phlogopite_ready", "phlogopite_complete", "phlogopiteLive", "phlogopiteReady", "phlogopiteComplete",
                 "lepidolite_live", "lepidolite_ready", "lepidolite_complete", "lepidoliteLive", "lepidoliteReady", "lepidoliteComplete",
                 "paragonite_live", "paragonite_ready", "paragonite_complete", "paragoniteLive", "paragoniteReady", "paragoniteComplete",
                 "margarite_live", "margarite_ready", "margarite_complete", "margariteLive", "margariteReady", "margariteComplete",
                 "clintonite_live", "clintonite_ready", "clintonite_complete", "clintoniteLive", "clintoniteReady", "clintoniteComplete",
                 "annite_live", "annite_ready", "annite_complete", "anniteLive", "anniteReady", "anniteComplete",
                 "eastonite_live", "eastonite_ready", "eastonite_complete", "eastoniteLive", "eastoniteReady", "eastoniteComplete",
                 "siderophyllite_live", "siderophyllite_ready", "siderophyllite_complete", "siderophylliteLive", "siderophylliteReady", "siderophylliteComplete",
                 "polylithionite_live", "polylithionite_ready", "polylithionite_complete", "polylithioniteLive", "polylithioniteReady", "polylithioniteComplete",
                 "taeniolite_live", "taeniolite_ready", "taeniolite_complete", "taenioliteLive", "taenioliteReady", "taenioliteComplete",
                 "forsterite_live", "forsterite_ready", "forsterite_complete", "forsteriteLive", "forsteriteReady", "forsteriteComplete",
                 "fayalite_live", "fayalite_ready", "fayalite_complete", "fayaliteLive", "fayaliteReady", "fayaliteComplete",
                 "tephroite_live", "tephroite_ready", "tephroite_complete", "tephroiteLive", "tephroiteReady", "tephroiteComplete",
                 "monticellite_live", "monticellite_ready", "monticellite_complete", "monticelliteLive", "monticelliteReady", "monticelliteComplete",
                 "kirschsteinite_live", "kirschsteinite_ready", "kirschsteinite_complete", "kirschsteiniteLive", "kirschsteiniteReady", "kirschsteiniteComplete",
                 "glaucochroite_live", "glaucochroite_ready", "glaucochroite_complete", "glaucochroiteLive", "glaucochroiteReady", "glaucochroiteComplete",
                 "liebenbergite_live", "liebenbergite_ready", "liebenbergite_complete", "liebenbergiteLive", "liebenbergiteReady", "liebenbergiteComplete",
                 "knebelite_live", "knebelite_ready", "knebelite_complete", "knebeliteLive", "knebeliteReady", "knebeliteComplete",
                 "hortonolite_live", "hortonolite_ready", "hortonolite_complete", "hortonoliteLive", "hortonoliteReady", "hortonoliteComplete",
                 "ringwoodite_live", "ringwoodite_ready", "ringwoodite_complete", "ringwooditeLive", "ringwooditeReady", "ringwooditeComplete",
                 "wadsleyite_live", "wadsleyite_ready", "wadsleyite_complete", "wadsleyiteLive", "wadsleyiteReady", "wadsleyiteComplete",
                 "calcioolivine_live", "calcioolivine_ready", "calcioolivine_complete", "calcioolivineLive", "calcioolivineReady", "calcioolivineComplete",
                 "clinoenstatite_live", "clinoenstatite_ready", "clinoenstatite_complete", "clinoenstatiteLive", "clinoenstatiteReady", "clinoenstatiteComplete",
                 "clinoferrosilite_live", "clinoferrosilite_ready", "clinoferrosilite_complete", "clinoferrosiliteLive", "clinoferrosiliteReady", "clinoferrosiliteComplete",
                 "johannsenite_live", "johannsenite_ready", "johannsenite_complete", "johannseniteLive", "johannseniteReady", "johannseniteComplete",
                 "petedunnite_live", "petedunnite_ready", "petedunnite_complete", "petedunniteLive", "petedunniteReady", "petedunniteComplete",
                 "esseneite_live", "esseneite_ready", "esseneite_complete", "esseneiteLive", "esseneiteReady", "esseneiteComplete",
                 "kosmochlor_live", "kosmochlor_ready", "kosmochlor_complete", "kosmochlorLive", "kosmochlorReady", "kosmochlorComplete",
                 "donpeacorite_live", "donpeacorite_ready", "donpeacorite_complete", "donpeacoriteLive", "donpeacoriteReady", "donpeacoriteComplete",
                 "kanoite_live", "kanoite_ready", "kanoite_complete", "kanoiteLive", "kanoiteReady", "kanoiteComplete",
                 "namansilite_live", "namansilite_ready", "namansilite_complete", "namansiliteLive", "namansiliteReady", "namansiliteComplete",
                 "natalyite_live", "natalyite_ready", "natalyite_complete", "natalyiteLive", "natalyiteReady", "natalyiteComplete",
                 "jervisite_live", "jervisite_ready", "jervisite_complete", "jervisiteLive", "jervisiteReady", "jervisiteComplete",
                 "burnettite_live", "burnettite_ready", "burnettite_complete", "burnettiteLive", "burnettiteReady", "burnettiteComplete",
                 "natrolite_live", "natrolite_ready", "natrolite_complete", "natroliteLive", "natroliteReady", "natroliteComplete",
                 "scolecite_live", "scolecite_ready", "scolecite_complete", "scoleciteLive", "scoleciteReady", "scoleciteComplete",
                 "mesolite_live", "mesolite_ready", "mesolite_complete", "mesoliteLive", "mesoliteReady", "mesoliteComplete",
                 "thomsonite_live", "thomsonite_ready", "thomsonite_complete", "thomsoniteLive", "thomsoniteReady", "thomsoniteComplete",
                 "gonnardite_live", "gonnardite_ready", "gonnardite_complete", "gonnarditeLive", "gonnarditeReady", "gonnarditeComplete",
                 "edingtonite_live", "edingtonite_ready", "edingtonite_complete", "edingtoniteLive", "edingtoniteReady", "edingtoniteComplete",
                 "laumontite_live", "laumontite_ready", "laumontite_complete", "laumontiteLive", "laumontiteReady", "laumontiteComplete",
                 "heulandite_live", "heulandite_ready", "heulandite_complete", "heulanditeLive", "heulanditeReady", "heulanditeComplete",
                 "clinoptilolite_live", "clinoptilolite_ready", "clinoptilolite_complete", "clinoptiloliteLive", "clinoptiloliteReady", "clinoptiloliteComplete",
                 "stilbite_live", "stilbite_ready", "stilbite_complete", "stilbiteLive", "stilbiteReady", "stilbiteComplete",
                 "chabazite_live", "chabazite_ready", "chabazite_complete", "chabaziteLive", "chabaziteReady", "chabaziteComplete",
                 "analcime_live", "analcime_ready", "analcime_complete", "analcimeLive", "analcimeReady", "analcimeComplete",
                 "hornblende_live", "hornblende_ready", "hornblende_complete", "hornblendeLive", "hornblendeReady", "hornblendeComplete",
                 "magnesiohornblende_live", "magnesiohornblende_ready", "magnesiohornblende_complete", "magnesiohornblendeLive", "magnesiohornblendeReady", "magnesiohornblendeComplete",
                 "ferrohornblende_live", "ferrohornblende_ready", "ferrohornblende_complete", "ferrohornblendeLive", "ferrohornblendeReady", "ferrohornblendeComplete",
                 "tschermakite_live", "tschermakite_ready", "tschermakite_complete", "tschermakiteLive", "tschermakiteReady", "tschermakiteComplete",
                 "kaersutite_live", "kaersutite_ready", "kaersutite_complete", "kaersutiteLive", "kaersutiteReady", "kaersutiteComplete",
                 "richterite_live", "richterite_ready", "richterite_complete", "richteriteLive", "richteriteReady", "richteriteComplete",
                 "winchite_live", "winchite_ready", "winchite_complete", "winchiteLive", "winchiteReady", "winchiteComplete",
                 "barroisite_live", "barroisite_ready", "barroisite_complete", "barroisiteLive", "barroisiteReady", "barroisiteComplete",
                 "nyboite_live", "nyboite_ready", "nyboite_complete", "nyboiteLive", "nyboiteReady", "nyboiteComplete",
                 "sadanagaite_live", "sadanagaite_ready", "sadanagaite_complete", "sadanagaiteLive", "sadanagaiteReady", "sadanagaiteComplete",
                 "ferropargasite_live", "ferropargasite_ready", "ferropargasite_complete", "ferropargasiteLive", "ferropargasiteReady", "ferropargasiteComplete",
                 "magnesiohastingsite_live", "magnesiohastingsite_ready", "magnesiohastingsite_complete", "magnesiohastingsiteLive", "magnesiohastingsiteReady", "magnesiohastingsiteComplete",
                 "dravite_live", "dravite_ready", "dravite_complete", "draviteLive", "draviteReady", "draviteComplete",
                 "elbaite_live", "elbaite_ready", "elbaite_complete", "elbaiteLive", "elbaiteReady", "elbaiteComplete",
                 "liddicoatite_live", "liddicoatite_ready", "liddicoatite_complete", "liddicoatiteLive", "liddicoatiteReady", "liddicoatiteComplete",
                 "uvite_live", "uvite_ready", "uvite_complete", "uviteLive", "uviteReady", "uviteComplete",
                 "buergerite_live", "buergerite_ready", "buergerite_complete", "buergeriteLive", "buergeriteReady", "buergeriteComplete",
                 "chromdravite_live", "chromdravite_ready", "chromdravite_complete", "chromdraviteLive", "chromdraviteReady", "chromdraviteComplete",
                 "foitite_live", "foitite_ready", "foitite_complete", "foititeLive", "foititeReady", "foititeComplete",
                 "magnesiofoitite_live", "magnesiofoitite_ready", "magnesiofoitite_complete", "magnesiofoititeLive", "magnesiofoititeReady", "magnesiofoititeComplete",
                 "olenite_live", "olenite_ready", "olenite_complete", "oleniteLive", "oleniteReady", "oleniteComplete",
                 "povondraite_live", "povondraite_ready", "povondraite_complete", "povondraiteLive", "povondraiteReady", "povondraiteComplete",
                 "rossmanite_live", "rossmanite_ready", "rossmanite_complete", "rossmaniteLive", "rossmaniteReady", "rossmaniteComplete",
                 "tsilaisite_live", "tsilaisite_ready", "tsilaisite_complete", "tsilaisiteLive", "tsilaisiteReady", "tsilaisiteComplete",
                 "hercynite_live", "hercynite_ready", "hercynite_complete", "hercyniteLive", "hercyniteReady", "hercyniteComplete",
                 "galaxite_live", "galaxite_ready", "galaxite_complete", "galaxiteLive", "galaxiteReady", "galaxiteComplete",
                 "gahnite_live", "gahnite_ready", "gahnite_complete", "gahniteLive", "gahniteReady", "gahniteComplete",
                 "franklinite_live", "franklinite_ready", "franklinite_complete", "frankliniteLive", "frankliniteReady", "frankliniteComplete",
                 "chromite_live", "chromite_ready", "chromite_complete", "chromiteLive", "chromiteReady", "chromiteComplete",
                 "jacobsite_live", "jacobsite_ready", "jacobsite_complete", "jacobsiteLive", "jacobsiteReady", "jacobsiteComplete",
                 "magnesioferrite_live", "magnesioferrite_ready", "magnesioferrite_complete", "magnesioferriteLive", "magnesioferriteReady", "magnesioferriteComplete",
                 "trevorite_live", "trevorite_ready", "trevorite_complete", "trevoriteLive", "trevoriteReady", "trevoriteComplete",
                 "ulvospinel_live", "ulvospinel_ready", "ulvospinel_complete", "ulvospinelLive", "ulvospinelReady", "ulvospinelComplete",
                 "cuprospinel_live", "cuprospinel_ready", "cuprospinel_complete", "cuprospinelLive", "cuprospinelReady", "cuprospinelComplete",
                 "zincochromite_live", "zincochromite_ready", "zincochromite_complete", "zincochromiteLive", "zincochromiteReady", "zincochromiteComplete",
                 "magnesiochromite_live", "magnesiochromite_ready", "magnesiochromite_complete", "magnesiochromiteLive", "magnesiochromiteReady", "magnesiochromiteComplete",
                 "fluorapatite_live", "fluorapatite_ready", "fluorapatite_complete", "fluorapatiteLive", "fluorapatiteReady", "fluorapatiteComplete",
                 "hydroxylapatite_live", "hydroxylapatite_ready", "hydroxylapatite_complete", "hydroxylapatiteLive", "hydroxylapatiteReady", "hydroxylapatiteComplete",
                 "chlorapatite_live", "chlorapatite_ready", "chlorapatite_complete", "chlorapatiteLive", "chlorapatiteReady", "chlorapatiteComplete",
                 "bromapatite_live", "bromapatite_ready", "bromapatite_complete", "bromapatiteLive", "bromapatiteReady", "bromapatiteComplete",
                 "svabite_live", "svabite_ready", "svabite_complete", "svabiteLive", "svabiteReady", "svabiteComplete",
                 "pyromorphite_live", "pyromorphite_ready", "pyromorphite_complete", "pyromorphiteLive", "pyromorphiteReady", "pyromorphiteComplete",
                 "mimetite_live", "mimetite_ready", "mimetite_complete", "mimetiteLive", "mimetiteReady", "mimetiteComplete",
                 "vanadinite_live", "vanadinite_ready", "vanadinite_complete", "vanadiniteLive", "vanadiniteReady", "vanadiniteComplete",
                 "johnbaumite_live", "johnbaumite_ready", "johnbaumite_complete", "johnbaumiteLive", "johnbaumiteReady", "johnbaumiteComplete",
                 "turneaureite_live", "turneaureite_ready", "turneaureite_complete", "turneaureiteLive", "turneaureiteReady", "turneaureiteComplete",
                 "fluorcaphite_live", "fluorcaphite_ready", "fluorcaphite_complete", "fluorcaphiteLive", "fluorcaphiteReady", "fluorcaphiteComplete",
                 "hydroxylpyromorphite_live", "hydroxylpyromorphite_ready", "hydroxylpyromorphite_complete", "hydroxylpyromorphiteLive", "hydroxylpyromorphiteReady", "hydroxylpyromorphiteComplete",
                 "clinochlore_live", "clinochlore_ready", "clinochlore_complete", "clinochloreLive", "clinochloreReady", "clinochloreComplete",
                 "chamosite_live", "chamosite_ready", "chamosite_complete", "chamositeLive", "chamositeReady", "chamositeComplete",
                 "pennantite_live", "pennantite_ready", "pennantite_complete", "pennantiteLive", "pennantiteReady", "pennantiteComplete",
                 "nimite_live", "nimite_ready", "nimite_complete", "nimiteLive", "nimiteReady", "nimiteComplete",
                 "baileychlore_live", "baileychlore_ready", "baileychlore_complete", "baileychloreLive", "baileychloreReady", "baileychloreComplete",
                 "cookeite_live", "cookeite_ready", "cookeite_complete", "cookeiteLive", "cookeiteReady", "cookeiteComplete",
                 "donbassite_live", "donbassite_ready", "donbassite_complete", "donbassiteLive", "donbassiteReady", "donbassiteComplete",
                 "gonyerite_live", "gonyerite_ready", "gonyerite_complete", "gonyeriteLive", "gonyeriteReady", "gonyeriteComplete",
                 "orthochamosite_live", "orthochamosite_ready", "orthochamosite_complete", "orthochamositeLive", "orthochamositeReady", "orthochamositeComplete",
                 "sudoite_live", "sudoite_ready", "sudoite_complete", "sudoiteLive", "sudoiteReady", "sudoiteComplete",
                 "franklinfurnaceite_live", "franklinfurnaceite_ready", "franklinfurnaceite_complete", "franklinfurnaceiteLive", "franklinfurnaceiteReady", "franklinfurnaceiteComplete",
                 "borocookeite_live", "borocookeite_ready", "borocookeite_complete", "borocookeiteLive", "borocookeiteReady", "borocookeiteComplete",
                 "antigorite_live", "antigorite_ready", "antigorite_complete", "antigoriteLive", "antigoriteReady", "antigoriteComplete",
                 "chrysotile_live", "chrysotile_ready", "chrysotile_complete", "chrysotileLive", "chrysotileReady", "chrysotileComplete",
                 "lizardite_live", "lizardite_ready", "lizardite_complete", "lizarditeLive", "lizarditeReady", "lizarditeComplete",
                 "amesite_live", "amesite_ready", "amesite_complete", "amesiteLive", "amesiteReady", "amesiteComplete",
                 "berthierine_live", "berthierine_ready", "berthierine_complete", "berthierineLive", "berthierineReady", "berthierineComplete",
                 "cronstedtite_live", "cronstedtite_ready", "cronstedtite_complete", "cronstedtiteLive", "cronstedtiteReady", "cronstedtiteComplete",
                 "greenalite_live", "greenalite_ready", "greenalite_complete", "greenaliteLive", "greenaliteReady", "greenaliteComplete",
                 "kellyite_live", "kellyite_ready", "kellyite_complete", "kellyiteLive", "kellyiteReady", "kellyiteComplete",
                 "pecoraite_live", "pecoraite_ready", "pecoraite_complete", "pecoraiteLive", "pecoraiteReady", "pecoraiteComplete",
                 "nepouite_live", "nepouite_ready", "nepouite_complete", "nepouiteLive", "nepouiteReady", "nepouiteComplete",
                 "brindleyite_live", "brindleyite_ready", "brindleyite_complete", "brindleyiteLive", "brindleyiteReady", "brindleyiteComplete",
                 "fraipontite_live", "fraipontite_ready", "fraipontite_complete", "fraipontiteLive", "fraipontiteReady", "fraipontiteComplete",
                 "talc_live", "talc_ready", "talc_complete", "talcLive", "talcReady", "talcComplete",
                 "pyrophyllite_live", "pyrophyllite_ready", "pyrophyllite_complete", "pyrophylliteLive", "pyrophylliteReady", "pyrophylliteComplete",
                 "minnesotaite_live", "minnesotaite_ready", "minnesotaite_complete", "minnesotaiteLive", "minnesotaiteReady", "minnesotaiteComplete",
                 "willemseite_live", "willemseite_ready", "willemseite_complete", "willemseiteLive", "willemseiteReady", "willemseiteComplete",
                 "kerolite_live", "kerolite_ready", "kerolite_complete", "keroliteLive", "keroliteReady", "keroliteComplete",
                 "pimelite_live", "pimelite_ready", "pimelite_complete", "pimeliteLive", "pimeliteReady", "pimeliteComplete",
                 "stevensite_live", "stevensite_ready", "stevensite_complete", "stevensiteLive", "stevensiteReady", "stevensiteComplete",
                 "saponite_live", "saponite_ready", "saponite_complete", "saponiteLive", "saponiteReady", "saponiteComplete",
                 "hectorite_live", "hectorite_ready", "hectorite_complete", "hectoriteLive", "hectoriteReady", "hectoriteComplete",
                 "sauconite_live", "sauconite_ready", "sauconite_complete", "sauconiteLive", "sauconiteReady", "sauconiteComplete",
                 "beidellite_live", "beidellite_ready", "beidellite_complete", "beidelliteLive", "beidelliteReady", "beidelliteComplete",
                 "montmorillonite_live", "montmorillonite_ready", "montmorillonite_complete", "montmorilloniteLive", "montmorilloniteReady", "montmorilloniteComplete",
                 "kaolinite_live", "kaolinite_ready", "kaolinite_complete", "kaoliniteLive", "kaoliniteReady", "kaoliniteComplete",
                 "dickite_live", "dickite_ready", "dickite_complete", "dickiteLive", "dickiteReady", "dickiteComplete",
                 "nacrite_live", "nacrite_ready", "nacrite_complete", "nacriteLive", "nacriteReady", "nacriteComplete",
                 "halloysite_live", "halloysite_ready", "halloysite_complete", "halloysiteLive", "halloysiteReady", "halloysiteComplete",
                 "endellite_live", "endellite_ready", "endellite_complete", "endelliteLive", "endelliteReady", "endelliteComplete",
                 "illite_live", "illite_ready", "illite_complete", "illiteLive", "illiteReady", "illiteComplete",
                 "glauconite_live", "glauconite_ready", "glauconite_complete", "glauconiteLive", "glauconiteReady", "glauconiteComplete",
                 "celadonite_live", "celadonite_ready", "celadonite_complete", "celadoniteLive", "celadoniteReady", "celadoniteComplete",
                 "vermiculite_live", "vermiculite_ready", "vermiculite_complete", "vermiculiteLive", "vermiculiteReady", "vermiculiteComplete",
                 "palygorskite_live", "palygorskite_ready", "palygorskite_complete", "palygorskiteLive", "palygorskiteReady", "palygorskiteComplete",
                 "sepiolite_live", "sepiolite_ready", "sepiolite_complete", "sepioliteLive", "sepioliteReady", "sepioliteComplete",
                 "allophane_live", "allophane_ready", "allophane_complete", "allophaneLive", "allophaneReady", "allophaneComplete",
                 "nepheline_live", "nepheline_ready", "nepheline_complete", "nephelineLive", "nephelineReady", "nephelineComplete",
                 "kalsilite_live", "kalsilite_ready", "kalsilite_complete", "kalsiliteLive", "kalsiliteReady", "kalsiliteComplete",
                 "leucite_live", "leucite_ready", "leucite_complete", "leuciteLive", "leuciteReady", "leuciteComplete",
                 "hauyne_live", "hauyne_ready", "hauyne_complete", "hauyneLive", "hauyneReady", "hauyneComplete",
                 "nosean_live", "nosean_ready", "nosean_complete", "noseanLive", "noseanReady", "noseanComplete",
                 "cancrinite_live", "cancrinite_ready", "cancrinite_complete", "cancriniteLive", "cancriniteReady", "cancriniteComplete",
                 "pollucite_live", "pollucite_ready", "pollucite_complete", "polluciteLive", "polluciteReady", "polluciteComplete",
                 "wairakite_live", "wairakite_ready", "wairakite_complete", "wairakiteLive", "wairakiteReady", "wairakiteComplete",
                 "melilite_live", "melilite_ready", "melilite_complete", "meliliteLive", "meliliteReady", "meliliteComplete",
                 "akermanite_live", "akermanite_ready", "akermanite_complete", "akermaniteLive", "akermaniteReady", "akermaniteComplete",
                 "gehlenite_live", "gehlenite_ready", "gehlenite_complete", "gehleniteLive", "gehleniteReady", "gehleniteComplete",
                 "hardystonite_live", "hardystonite_ready", "hardystonite_complete", "hardystoniteLive", "hardystoniteReady", "hardystoniteComplete",
                 "marialite_live", "marialite_ready", "marialite_complete", "marialiteLive", "marialiteReady", "marialiteComplete",
                 "meionite_live", "meionite_ready", "meionite_complete", "meioniteLive", "meioniteReady", "meioniteComplete",
                 "silvialite_live", "silvialite_ready", "silvialite_complete", "silvialiteLive", "silvialiteReady", "silvialiteComplete",
                 "mizzonite_live", "mizzonite_ready", "mizzonite_complete", "mizzoniteLive", "mizzoniteReady", "mizzoniteComplete",
                 "dipyre_live", "dipyre_ready", "dipyre_complete", "dipyreLive", "dipyreReady", "dipyreComplete",
                 "wernerite_live", "wernerite_ready", "wernerite_complete", "werneriteLive", "werneriteReady", "werneriteComplete",
                 "tugtupite_live", "tugtupite_ready", "tugtupite_complete", "tugtupiteLive", "tugtupiteReady", "tugtupiteComplete",
                 "chkalovite_live", "chkalovite_ready", "chkalovite_complete", "chkaloviteLive", "chkaloviteReady", "chkaloviteComplete",
                 "vishnevite_live", "vishnevite_ready", "vishnevite_complete", "vishneviteLive", "vishneviteReady", "vishneviteComplete",
                 "pitiglianoite_live", "pitiglianoite_ready", "pitiglianoite_complete", "pitiglianoiteLive", "pitiglianoiteReady", "pitiglianoiteComplete",
                 "bystrite_live", "bystrite_ready", "bystrite_complete", "bystriteLive", "bystriteReady", "bystriteComplete",
                 "afghanite_live", "afghanite_ready", "afghanite_complete", "afghaniteLive", "afghaniteReady", "afghaniteComplete",
                 "franzinite_live", "franzinite_ready", "franzinite_complete", "franziniteLive", "franziniteReady", "franziniteComplete",
                 "sacrofanite_live", "sacrofanite_ready", "sacrofanite_complete", "sacrofaniteLive", "sacrofaniteReady", "sacrofaniteComplete",
                 "giuseppettite_live", "giuseppettite_ready", "giuseppettite_complete", "giuseppettiteLive", "giuseppettiteReady", "giuseppettiteComplete",
                 "davyne_live", "davyne_ready", "davyne_complete", "davyneLive", "davyneReady", "davyneComplete",
                 "microsommite_live", "microsommite_ready", "microsommite_complete", "microsommiteLive", "microsommiteReady", "microsommiteComplete",
                 "liottite_live", "liottite_ready", "liottite_complete", "liottiteLive", "liottiteReady", "liottiteComplete",
                 "fantappieite_live", "fantappieite_ready", "fantappieite_complete", "fantappieiteLive", "fantappieiteReady", "fantappieiteComplete",
                 "marinellite_live", "marinellite_ready", "marinellite_complete", "marinelliteLive", "marinelliteReady", "marinelliteComplete",
                 "quadridavyne_live", "quadridavyne_ready", "quadridavyne_complete", "quadridavyneLive", "quadridavyneReady", "quadridavyneComplete",
                 "tounkite_live", "tounkite_ready", "tounkite_complete", "tounkiteLive", "tounkiteReady", "tounkiteComplete",
                 "alloriite_live", "alloriite_ready", "alloriite_complete", "alloriiteLive", "alloriiteReady", "alloriiteComplete",
                 "kircherite_live", "kircherite_ready", "kircherite_complete", "kircheriteLive", "kircheriteReady", "kircheriteComplete",
                 "borax_live", "borax_ready", "borax_complete", "boraxLive", "boraxReady", "boraxComplete",
                 "kernite_live", "kernite_ready", "kernite_complete", "kerniteLive", "kerniteReady", "kerniteComplete",
                 "ulexite_live", "ulexite_ready", "ulexite_complete", "ulexiteLive", "ulexiteReady", "ulexiteComplete",
                 "colemanite_live", "colemanite_ready", "colemanite_complete", "colemaniteLive", "colemaniteReady", "colemaniteComplete",
                 "tincalconite_live", "tincalconite_ready", "tincalconite_complete", "tincalconiteLive", "tincalconiteReady", "tincalconiteComplete",
                 "priceite_live", "priceite_ready", "priceite_complete", "priceiteLive", "priceiteReady", "priceiteComplete",
                 "inyoite_live", "inyoite_ready", "inyoite_complete", "inyoiteLive", "inyoiteReady", "inyoiteComplete",
                 "meyerhofferite_live", "meyerhofferite_ready", "meyerhofferite_complete", "meyerhofferiteLive", "meyerhofferiteReady", "meyerhofferiteComplete",
                 "hydroboracite_live", "hydroboracite_ready", "hydroboracite_complete", "hydroboraciteLive", "hydroboraciteReady", "hydroboraciteComplete",
                 "pinnoite_live", "pinnoite_ready", "pinnoite_complete", "pinnoiteLive", "pinnoiteReady", "pinnoiteComplete",
                 "sassolite_live", "sassolite_ready", "sassolite_complete", "sassoliteLive", "sassoliteReady", "sassoliteComplete",
                 "larderellite_live", "larderellite_ready", "larderellite_complete", "larderelliteLive", "larderelliteReady", "larderelliteComplete",
                 "anhydrite_live", "anhydrite_ready", "anhydrite_complete", "anhydriteLive", "anhydriteReady", "anhydriteComplete",
                 "barite_live", "barite_ready", "barite_complete", "bariteLive", "bariteReady", "bariteComplete",
                 "celestine_live", "celestine_ready", "celestine_complete", "celestineLive", "celestineReady", "celestineComplete",
                 "anglesite_live", "anglesite_ready", "anglesite_complete", "anglesiteLive", "anglesiteReady", "anglesiteComplete",
                 "epsomite_live", "epsomite_ready", "epsomite_complete", "epsomiteLive", "epsomiteReady", "epsomiteComplete",
                 "melanterite_live", "melanterite_ready", "melanterite_complete", "melanteriteLive", "melanteriteReady", "melanteriteComplete",
                 "chalcanthite_live", "chalcanthite_ready", "chalcanthite_complete", "chalcanthiteLive", "chalcanthiteReady", "chalcanthiteComplete",
                 "kainite_live", "kainite_ready", "kainite_complete", "kainiteLive", "kainiteReady", "kainiteComplete",
                 "polyhalite_live", "polyhalite_ready", "polyhalite_complete", "polyhaliteLive", "polyhaliteReady", "polyhaliteComplete",
                 "glauberite_live", "glauberite_ready", "glauberite_complete", "glauberiteLive", "glauberiteReady", "glauberiteComplete",
                 "jarosite_live", "jarosite_ready", "jarosite_complete", "jarositeLive", "jarositeReady", "jarositeComplete",
                 "alunite_live", "alunite_ready", "alunite_complete", "aluniteLive", "aluniteReady", "aluniteComplete",
                 "vaterite_live", "vaterite_ready", "vaterite_complete", "vateriteLive", "vateriteReady", "vateriteComplete",
                 "aragonite_live", "aragonite_ready", "aragonite_complete", "aragoniteLive", "aragoniteReady", "aragoniteComplete",
                 "siderite_live", "siderite_ready", "siderite_complete", "sideriteLive", "sideriteReady", "sideriteComplete",
                 "rhodochrosite_live", "rhodochrosite_ready", "rhodochrosite_complete", "rhodochrositeLive", "rhodochrositeReady", "rhodochrositeComplete",
                 "smithsonite_live", "smithsonite_ready", "smithsonite_complete", "smithsoniteLive", "smithsoniteReady", "smithsoniteComplete",
                 "witherite_live", "witherite_ready", "witherite_complete", "witheriteLive", "witheriteReady", "witheriteComplete",
                 "strontianite_live", "strontianite_ready", "strontianite_complete", "strontianiteLive", "strontianiteReady", "strontianiteComplete",
                 "cerussite_live", "cerussite_ready", "cerussite_complete", "cerussiteLive", "cerussiteReady", "cerussiteComplete",
                 "magnesite_live", "magnesite_ready", "magnesite_complete", "magnesiteLive", "magnesiteReady", "magnesiteComplete",
                 "ankerite_live", "ankerite_ready", "ankerite_complete", "ankeriteLive", "ankeriteReady", "ankeriteComplete",
                 "kutnohorite_live", "kutnohorite_ready", "kutnohorite_complete", "kutnohoriteLive", "kutnohoriteReady", "kutnohoriteComplete",
                 "otavite_live", "otavite_ready", "otavite_complete", "otaviteLive", "otaviteReady", "otaviteComplete",
                 "carbonate_live", "carbonate_ready", "carbonate_complete", "carbonateLive", "carbonateReady", "carbonateComplete",
                 "halide_live", "halide_ready", "halide_complete", "halideLive", "halideReady", "halideComplete",
                 "sylvite_live", "sylvite_ready", "sylvite_complete", "sylviteLive", "sylviteReady", "sylviteComplete",
                 "carnallite_live", "carnallite_ready", "carnallite_complete", "carnalliteLive", "carnalliteReady", "carnalliteComplete",
                 "cryolite_live", "cryolite_ready", "cryolite_complete", "cryoliteLive", "cryoliteReady", "cryoliteComplete",
                 "atacamite_live", "atacamite_ready", "atacamite_complete", "atacamiteLive", "atacamiteReady", "atacamiteComplete",
                 "chlorargyrite_live", "chlorargyrite_ready", "chlorargyrite_complete", "chlorargyriteLive", "chlorargyriteReady", "chlorargyriteComplete",
                 "bromargyrite_live", "bromargyrite_ready", "bromargyrite_complete", "bromargyriteLive", "bromargyriteReady", "bromargyriteComplete",
                 "iodargyrite_live", "iodargyrite_ready", "iodargyrite_complete", "iodargyriteLive", "iodargyriteReady", "iodargyriteComplete",
                 "villiaumite_live", "villiaumite_ready", "villiaumite_complete", "villiaumiteLive", "villiaumiteReady", "villiaumiteComplete",
                 "cotunnite_live", "cotunnite_ready", "cotunnite_complete", "cotunniteLive", "cotunniteReady", "cotunniteComplete",
                 "laurionite_live", "laurionite_ready", "laurionite_complete", "laurioniteLive", "laurioniteReady", "laurioniteComplete",
                 "nantokite_live", "nantokite_ready", "nantokite_complete", "nantokiteLive", "nantokiteReady", "nantokiteComplete",
                 "oxide_live", "oxide_ready", "oxide_complete", "oxideLive", "oxideReady", "oxideComplete",
                 "cuprite_live", "cuprite_ready", "cuprite_complete", "cupriteLive", "cupriteReady", "cupriteComplete",
                 "zincite_live", "zincite_ready", "zincite_complete", "zinciteLive", "zinciteReady", "zinciteComplete",
                 "corundum_live", "corundum_ready", "corundum_complete", "corundumLive", "corundumReady", "corundumComplete",
                 "rutile_live", "rutile_ready", "rutile_complete", "rutileLive", "rutileReady", "rutileComplete",
                 "cassiterite_live", "cassiterite_ready", "cassiterite_complete", "cassiteriteLive", "cassiteriteReady", "cassiteriteComplete",
                 "ilmenite_live", "ilmenite_ready", "ilmenite_complete", "ilmeniteLive", "ilmeniteReady", "ilmeniteComplete",
                 "periclase_live", "periclase_ready", "periclase_complete", "periclaseLive", "periclaseReady", "periclaseComplete",
                 "tenorite_live", "tenorite_ready", "tenorite_complete", "tenoriteLive", "tenoriteReady", "tenoriteComplete",
                 "goethite_live", "goethite_ready", "goethite_complete", "goethiteLive", "goethiteReady", "goethiteComplete",
                 "gibbsite_live", "gibbsite_ready", "gibbsite_complete", "gibbsiteLive", "gibbsiteReady", "gibbsiteComplete",
                 "brucite_live", "brucite_ready", "brucite_complete", "bruciteLive", "bruciteReady", "bruciteComplete",
                 "sulfide_live", "sulfide_ready", "sulfide_complete", "sulfideLive", "sulfideReady", "sulfideComplete",
                 "chalcopyrite_live", "chalcopyrite_ready", "chalcopyrite_complete", "chalcopyriteLive", "chalcopyriteReady", "chalcopyriteComplete",
                 "sphalerite_live", "sphalerite_ready", "sphalerite_complete", "sphaleriteLive", "sphaleriteReady", "sphaleriteComplete",
                 "cinnabar_live", "cinnabar_ready", "cinnabar_complete", "cinnabarLive", "cinnabarReady", "cinnabarComplete",
                 "stibnite_live", "stibnite_ready", "stibnite_complete", "stibniteLive", "stibniteReady", "stibniteComplete",
                 "molybdenite_live", "molybdenite_ready", "molybdenite_complete", "molybdeniteLive", "molybdeniteReady", "molybdeniteComplete",
                 "bornite_live", "bornite_ready", "bornite_complete", "borniteLive", "borniteReady", "borniteComplete",
                 "chalcocite_live", "chalcocite_ready", "chalcocite_complete", "chalcociteLive", "chalcociteReady", "chalcociteComplete",
                 "covellite_live", "covellite_ready", "covellite_complete", "covelliteLive", "covelliteReady", "covelliteComplete",
                 "arsenopyrite_live", "arsenopyrite_ready", "arsenopyrite_complete", "arsenopyriteLive", "arsenopyriteReady", "arsenopyriteComplete",
                 "pyrrhotite_live", "pyrrhotite_ready", "pyrrhotite_complete", "pyrrhotiteLive", "pyrrhotiteReady", "pyrrhotiteComplete",
                 "sulfosalt_live", "sulfosalt_ready", "sulfosalt_complete", "sulfosaltLive", "sulfosaltReady", "sulfosaltComplete",
                 "tetrahedrite_live", "tetrahedrite_ready", "tetrahedrite_complete", "tetrahedriteLive", "tetrahedriteReady", "tetrahedriteComplete",
                 "tennantite_live", "tennantite_ready", "tennantite_complete", "tennantiteLive", "tennantiteReady", "tennantiteComplete",
                 "proustite_live", "proustite_ready", "proustite_complete", "proustiteLive", "proustiteReady", "proustiteComplete",
                 "pyrargyrite_live", "pyrargyrite_ready", "pyrargyrite_complete", "pyrargyriteLive", "pyrargyriteReady", "pyrargyriteComplete",
                 "enargite_live", "enargite_ready", "enargite_complete", "enargiteLive", "enargiteReady", "enargiteComplete",
                 "bournonite_live", "bournonite_ready", "bournonite_complete", "bournoniteLive", "bournoniteReady", "bournoniteComplete",
                 "jamesonite_live", "jamesonite_ready", "jamesonite_complete", "jamesoniteLive", "jamesoniteReady", "jamesoniteComplete",
                 "boulangerite_live", "boulangerite_ready", "boulangerite_complete", "boulangeriteLive", "boulangeriteReady", "boulangeriteComplete",
                 "stephanite_live", "stephanite_ready", "stephanite_complete", "stephaniteLive", "stephaniteReady", "stephaniteComplete",
                 "polybasite_live", "polybasite_ready", "polybasite_complete", "polybasiteLive", "polybasiteReady", "polybasiteComplete",
                 "telluride_live", "telluride_ready", "telluride_complete", "tellurideLive", "tellurideReady", "tellurideComplete",
                 "calaverite_live", "calaverite_ready", "calaverite_complete", "calaveriteLive", "calaveriteReady", "calaveriteComplete",
                 "sylvanite_live", "sylvanite_ready", "sylvanite_complete", "sylvaniteLive", "sylvaniteReady", "sylvaniteComplete",
                 "hessite_live", "hessite_ready", "hessite_complete", "hessiteLive", "hessiteReady", "hessiteComplete",
                 "petzite_live", "petzite_ready", "petzite_complete", "petziteLive", "petziteReady", "petziteComplete",
                 "krennerite_live", "krennerite_ready", "krennerite_complete", "krenneriteLive", "krenneriteReady", "krenneriteComplete",
                 "nagyagite_live", "nagyagite_ready", "nagyagite_complete", "nagyagiteLive", "nagyagiteReady", "nagyagiteComplete",
                 "altaite_live", "altaite_ready", "altaite_complete", "altaiteLive", "altaiteReady", "altaiteComplete",
                 "coloradoite_live", "coloradoite_ready", "coloradoite_complete", "coloradoiteLive", "coloradoiteReady", "coloradoiteComplete",
                 "melonite_live", "melonite_ready", "melonite_complete", "meloniteLive", "meloniteReady", "meloniteComplete",
                 "tetradymite_live", "tetradymite_ready", "tetradymite_complete", "tetradymiteLive", "tetradymiteReady", "tetradymiteComplete",
                 "selenide_live", "selenide_ready", "selenide_complete", "selenideLive", "selenideReady", "selenideComplete",
                 "clausthalite_live", "clausthalite_ready", "clausthalite_complete", "clausthaliteLive", "clausthaliteReady", "clausthaliteComplete",
                 "tiemannite_live", "tiemannite_ready", "tiemannite_complete", "tiemanniteLive", "tiemanniteReady", "tiemanniteComplete",
                 "naumannite_live", "naumannite_ready", "naumannite_complete", "naumanniteLive", "naumanniteReady", "naumanniteComplete",
                 "umangite_live", "umangite_ready", "umangite_complete", "umangiteLive", "umangiteReady", "umangiteComplete",
                 "berzelianite_live", "berzelianite_ready", "berzelianite_complete", "berzelianiteLive", "berzelianiteReady", "berzelianiteComplete",
                 "eucairite_live", "eucairite_ready", "eucairite_complete", "eucairiteLive", "eucairiteReady", "eucairiteComplete",
                 "crookesite_live", "crookesite_ready", "crookesite_complete", "crookesiteLive", "crookesiteReady", "crookesiteComplete",
                 "klockmannite_live", "klockmannite_ready", "klockmannite_complete", "klockmanniteLive", "klockmanniteReady", "klockmanniteComplete",
                 "krutaite_live", "krutaite_ready", "krutaite_complete", "krutaiteLive", "krutaiteReady", "krutaiteComplete",
                 "athabascaite_live", "athabascaite_ready", "athabascaite_complete", "athabascaiteLive", "athabascaiteReady", "athabascaiteComplete",
                 "arsenide_live", "arsenide_ready", "arsenide_complete", "arsenideLive", "arsenideReady", "arsenideComplete",
                 "nickeline_live", "nickeline_ready", "nickeline_complete", "nickelineLive", "nickelineReady", "nickelineComplete",
                 "rammelsbergite_live", "rammelsbergite_ready", "rammelsbergite_complete", "rammelsbergiteLive", "rammelsbergiteReady", "rammelsbergiteComplete",
                 "safflorite_live", "safflorite_ready", "safflorite_complete", "saffloriteLive", "saffloriteReady", "saffloriteComplete",
                 "loellingite_live", "loellingite_ready", "loellingite_complete", "loellingiteLive", "loellingiteReady", "loellingiteComplete",
                 "skutterudite_live", "skutterudite_ready", "skutterudite_complete", "skutteruditeLive", "skutteruditeReady", "skutteruditeComplete",
                 "sperrylite_live", "sperrylite_ready", "sperrylite_complete", "sperryliteLive", "sperryliteReady", "sperryliteComplete",
                 "maucherite_live", "maucherite_ready", "maucherite_complete", "maucheriteLive", "maucheriteReady", "maucheriteComplete",
                 "orcelite_live", "orcelite_ready", "orcelite_complete", "orceliteLive", "orceliteReady", "orceliteComplete",
                 "westerveldite_live", "westerveldite_ready", "westerveldite_complete", "westervelditeLive", "westervelditeReady", "westervelditeComplete",
                 "modderite_live", "modderite_ready", "modderite_complete", "modderiteLive", "modderiteReady", "modderiteComplete",
                 "antimonide_live", "antimonide_ready", "antimonide_complete", "antimonideLive", "antimonideReady", "antimonideComplete",
                 "dyscrasite_live", "dyscrasite_ready", "dyscrasite_complete", "dyscrasiteLive", "dyscrasiteReady", "dyscrasiteComplete",
                 "allargentum_live", "allargentum_ready", "allargentum_complete", "allargentumLive", "allargentumReady", "allargentumComplete",
                 "breithauptite_live", "breithauptite_ready", "breithauptite_complete", "breithauptiteLive", "breithauptiteReady", "breithauptiteComplete",
                 "nisbite_live", "nisbite_ready", "nisbite_complete", "nisbiteLive", "nisbiteReady", "nisbiteComplete",
                 "aurostibite_live", "aurostibite_ready", "aurostibite_complete", "aurostibiteLive", "aurostibiteReady", "aurostibiteComplete",
                 "stibiopalladinite_live", "stibiopalladinite_ready", "stibiopalladinite_complete", "stibiopalladiniteLive", "stibiopalladiniteReady", "stibiopalladiniteComplete",
                 "sudburyite_live", "sudburyite_ready", "sudburyite_complete", "sudburyiteLive", "sudburyiteReady", "sudburyiteComplete",
                 "mertieite_live", "mertieite_ready", "mertieite_complete", "mertieiteLive", "mertieiteReady", "mertieiteComplete",
                 "isomertieite_live", "isomertieite_ready", "isomertieite_complete", "isomertieiteLive", "isomertieiteReady", "isomertieiteComplete",
                 "stistaite_live", "stistaite_ready", "stistaite_complete", "stistaiteLive", "stistaiteReady", "stistaiteComplete",
                 "bismuthide_live", "bismuthide_ready", "bismuthide_complete", "bismuthideLive", "bismuthideReady", "bismuthideComplete",
                 "maldonite_live", "maldonite_ready", "maldonite_complete", "maldoniteLive", "maldoniteReady", "maldoniteComplete",
                 "michenerite_live", "michenerite_ready", "michenerite_complete", "micheneriteLive", "micheneriteReady", "micheneriteComplete",
                 "froodite_live", "froodite_ready", "froodite_complete", "frooditeLive", "frooditeReady", "frooditeComplete",
                 "insizwaite_live", "insizwaite_ready", "insizwaite_complete", "insizwaiteLive", "insizwaiteReady", "insizwaiteComplete",
                 "sobolevskite_live", "sobolevskite_ready", "sobolevskite_complete", "sobolevskiteLive", "sobolevskiteReady", "sobolevskiteComplete",
                 "polarite_live", "polarite_ready", "polarite_complete", "polariteLive", "polariteReady", "polariteComplete",
                 "testibiopalladite_live", "testibiopalladite_ready", "testibiopalladite_complete", "testibiopalladiteLive", "testibiopalladiteReady", "testibiopalladiteComplete",
                 "palladobismutharsenide_live", "palladobismutharsenide_ready", "palladobismutharsenide_complete", "palladobismutharsenideLive", "palladobismutharsenideReady", "palladobismutharsenideComplete",
                 "jonassonite_live", "jonassonite_ready", "jonassonite_complete", "jonassoniteLive", "jonassoniteReady", "jonassoniteComplete",
                 "bismuthinite_live", "bismuthinite_ready", "bismuthinite_complete", "bismuthiniteLive", "bismuthiniteReady", "bismuthiniteComplete",
                 "phosphide_live", "phosphide_ready", "phosphide_complete", "phosphideLive", "phosphideReady", "phosphideComplete",
                 "schreibersite_live", "schreibersite_ready", "schreibersite_complete", "schreibersiteLive", "schreibersiteReady", "schreibersiteComplete",
                 "barringerite_live", "barringerite_ready", "barringerite_complete", "barringeriteLive", "barringeriteReady", "barringeriteComplete",
                 "florenskyite_live", "florenskyite_ready", "florenskyite_complete", "florenskyiteLive", "florenskyiteReady", "florenskyiteComplete",
                 "melliniite_live", "melliniite_ready", "melliniite_complete", "melliniiteLive", "melliniiteReady", "melliniiteComplete",
                 "monipite_live", "monipite_ready", "monipite_complete", "monipiteLive", "monipiteReady", "monipiteComplete",
                 "nickelphosphide_live", "nickelphosphide_ready", "nickelphosphide_complete", "nickelphosphideLive", "nickelphosphideReady", "nickelphosphideComplete",
                 "allabogdanite_live", "allabogdanite_ready", "allabogdanite_complete", "allabogdaniteLive", "allabogdaniteReady", "allabogdaniteComplete",
                 "andreyivanovite_live", "andreyivanovite_ready", "andreyivanovite_complete", "andreyivanoviteLive", "andreyivanoviteReady", "andreyivanoviteComplete",
                 "halamishite_live", "halamishite_ready", "halamishite_complete", "halamishiteLive", "halamishiteReady", "halamishiteComplete",
                 "transjordanite_live", "transjordanite_ready", "transjordanite_complete", "transjordaniteLive", "transjordaniteReady", "transjordaniteComplete",
                 "carbide_live", "carbide_ready", "carbide_complete", "carbideLive", "carbideReady", "carbideComplete",
                 "cohenite_live", "cohenite_ready", "cohenite_complete", "coheniteLive", "coheniteReady", "coheniteComplete",
                 "haxonite_live", "haxonite_ready", "haxonite_complete", "haxoniteLive", "haxoniteReady", "haxoniteComplete",
                 "isovite_live", "isovite_ready", "isovite_complete", "isoviteLive", "isoviteReady", "isoviteComplete",
                 "khamrabaevite_live", "khamrabaevite_ready", "khamrabaevite_complete", "khamrabaeviteLive", "khamrabaeviteReady", "khamrabaeviteComplete",
                 "moissanite_live", "moissanite_ready", "moissanite_complete", "moissaniteLive", "moissaniteReady", "moissaniteComplete",
                 "niobocarbide_live", "niobocarbide_ready", "niobocarbide_complete", "niobocarbideLive", "niobocarbideReady", "niobocarbideComplete",
                 "tantalcarbide_live", "tantalcarbide_ready", "tantalcarbide_complete", "tantalcarbideLive", "tantalcarbideReady", "tantalcarbideComplete",
                 "tongbaite_live", "tongbaite_ready", "tongbaite_complete", "tongbaiteLive", "tongbaiteReady", "tongbaiteComplete",
                 "yarlongite_live", "yarlongite_ready", "yarlongite_complete", "yarlongiteLive", "yarlongiteReady", "yarlongiteComplete",
                 "qusongite_live", "qusongite_ready", "qusongite_complete", "qusongiteLive", "qusongiteReady", "qusongiteComplete",
                 "chromate_live", "chromate_ready", "chromate_complete", "chromateLive", "chromateReady", "chromateComplete",
                 "crocoite_live", "crocoite_ready", "crocoite_complete", "crocoiteLive", "crocoiteReady", "crocoiteComplete",
                 "vauquelinite_live", "vauquelinite_ready", "vauquelinite_complete", "vauqueliniteLive", "vauqueliniteReady", "vauqueliniteComplete",
                 "phoenicochroite_live", "phoenicochroite_ready", "phoenicochroite_complete", "phoenicochroiteLive", "phoenicochroiteReady", "phoenicochroiteComplete",
                 "iranite_live", "iranite_ready", "iranite_complete", "iraniteLive", "iraniteReady", "iraniteComplete",
                 "dietzeite_live", "dietzeite_ready", "dietzeite_complete", "dietzeiteLive", "dietzeiteReady", "dietzeiteComplete",
                 "tarapacaite_live", "tarapacaite_ready", "tarapacaite_complete", "tarapacaiteLive", "tarapacaiteReady", "tarapacaiteComplete",
                 "lopezite_live", "lopezite_ready", "lopezite_complete", "lopeziteLive", "lopeziteReady", "lopeziteComplete",
                 "hashemite_live", "hashemite_ready", "hashemite_complete", "hashemiteLive", "hashemiteReady", "hashemiteComplete",
                 "chromatite_live", "chromatite_ready", "chromatite_complete", "chromatiteLive", "chromatiteReady", "chromatiteComplete",
                 "edoylerite_live", "edoylerite_ready", "edoylerite_complete", "edoyleriteLive", "edoyleriteReady", "edoyleriteComplete",
                 "tungstate_live", "tungstate_ready", "tungstate_complete", "tungstateLive", "tungstateReady", "tungstateComplete",
                 "scheelite_live", "scheelite_ready", "scheelite_complete", "scheeliteLive", "scheeliteReady", "scheeliteComplete",
                 "wolframite_live", "wolframite_ready", "wolframite_complete", "wolframiteLive", "wolframiteReady", "wolframiteComplete",
                 "ferberite_live", "ferberite_ready", "ferberite_complete", "ferberiteLive", "ferberiteReady", "ferberiteComplete",
                 "huebnerite_live", "huebnerite_ready", "huebnerite_complete", "huebneriteLive", "huebneriteReady", "huebneriteComplete",
                 "stolzite_live", "stolzite_ready", "stolzite_complete", "stolziteLive", "stolziteReady", "stolziteComplete",
                 "raspite_live", "raspite_ready", "raspite_complete", "raspiteLive", "raspiteReady", "raspiteComplete",
                 "anthoinite_live", "anthoinite_ready", "anthoinite_complete", "anthoiniteLive", "anthoiniteReady", "anthoiniteComplete",
                 "cuprotungstate_live", "cuprotungstate_ready", "cuprotungstate_complete", "cuprotungstateLive", "cuprotungstateReady", "cuprotungstateComplete",
                 "tungstite_live", "tungstite_ready", "tungstite_complete", "tungstiteLive", "tungstiteReady", "tungstiteComplete",
                 "hydrotungstite_live", "hydrotungstite_ready", "hydrotungstite_complete", "hydrotungstiteLive", "hydrotungstiteReady", "hydrotungstiteComplete",
                 "vanadate_live", "vanadate_ready", "vanadate_complete", "vanadateLive", "vanadateReady", "vanadateComplete",
                 "descloizite_live", "descloizite_ready", "descloizite_complete", "descloiziteLive", "descloiziteReady", "descloiziteComplete",
                 "mottramite_live", "mottramite_ready", "mottramite_complete", "mottramiteLive", "mottramiteReady", "mottramiteComplete",
                 "cuprodescloizite_live", "cuprodescloizite_ready", "cuprodescloizite_complete", "cuprodescloiziteLive", "cuprodescloiziteReady", "cuprodescloiziteComplete",
                 "brackebuschite_live", "brackebuschite_ready", "brackebuschite_complete", "brackebuschiteLive", "brackebuschiteReady", "brackebuschiteComplete",
                 "gamagarite_live", "gamagarite_ready", "gamagarite_complete", "gamagariteLive", "gamagariteReady", "gamagariteComplete",
                 "pyrobelonite_live", "pyrobelonite_ready", "pyrobelonite_complete", "pyrobeloniteLive", "pyrobeloniteReady", "pyrobeloniteComplete",
                 "volborthite_live", "volborthite_ready", "volborthite_complete", "volborthiteLive", "volborthiteReady", "volborthiteComplete",
                 "tangeite_live", "tangeite_ready", "tangeite_complete", "tangeiteLive", "tangeiteReady", "tangeiteComplete",
                 "karpenkoite_live", "karpenkoite_ready", "karpenkoite_complete", "karpenkoiteLive", "karpenkoiteReady", "karpenkoiteComplete",
                 "coulsonite_live", "coulsonite_ready", "coulsonite_complete", "coulsoniteLive", "coulsoniteReady", "coulsoniteComplete",
                 "arsenate_live", "arsenate_ready", "arsenate_complete", "arsenateLive", "arsenateReady", "arsenateComplete",
                 "adamite_live", "adamite_ready", "adamite_complete", "adamiteLive", "adamiteReady", "adamiteComplete",
                 "olivenite_live", "olivenite_ready", "olivenite_complete", "oliveniteLive", "oliveniteReady", "oliveniteComplete",
                 "scorodite_live", "scorodite_ready", "scorodite_complete", "scoroditeLive", "scoroditeReady", "scoroditeComplete",
                 "erythrite_live", "erythrite_ready", "erythrite_complete", "erythriteLive", "erythriteReady", "erythriteComplete",
                 "annabergite_live", "annabergite_ready", "annabergite_complete", "annabergiteLive", "annabergiteReady", "annabergiteComplete",
                 "conichalcite_live", "conichalcite_ready", "conichalcite_complete", "conichalciteLive", "conichalciteReady", "conichalciteComplete",
                 "austinite_live", "austinite_ready", "austinite_complete", "austiniteLive", "austiniteReady", "austiniteComplete",
                 "duftite_live", "duftite_ready", "duftite_complete", "duftiteLive", "duftiteReady", "duftiteComplete",
                 "bayldonite_live", "bayldonite_ready", "bayldonite_complete", "bayldoniteLive", "bayldoniteReady", "bayldoniteComplete",
                 "legrandite_live", "legrandite_ready", "legrandite_complete", "legranditeLive", "legranditeReady", "legranditeComplete",
                 "arsenite_live", "arsenite_ready", "arsenite_complete", "arseniteLive", "arseniteReady", "arseniteComplete",
                 "trippkeite_live", "trippkeite_ready", "trippkeite_complete", "trippkeiteLive", "trippkeiteReady", "trippkeiteComplete",
                 "reinerite_live", "reinerite_ready", "reinerite_complete", "reineriteLive", "reineriteReady", "reineriteComplete",
                 "schneiderhohnite_live", "schneiderhohnite_ready", "schneiderhohnite_complete", "schneiderhohniteLive", "schneiderhohniteReady", "schneiderhohniteComplete",
                 "karibibite_live", "karibibite_ready", "karibibite_complete", "karibibiteLive", "karibibiteReady", "karibibiteComplete",
                 "ludlockite_live", "ludlockite_ready", "ludlockite_complete", "ludlockiteLive", "ludlockiteReady", "ludlockiteComplete",
                 "paulmooreite_live", "paulmooreite_ready", "paulmooreite_complete", "paulmooreiteLive", "paulmooreiteReady", "paulmooreiteComplete",
                 "gebhardite_live", "gebhardite_ready", "gebhardite_complete", "gebharditeLive", "gebharditeReady", "gebharditeComplete",
                 "effenbergerite_live", "effenbergerite_ready", "effenbergerite_complete", "effenbergeriteLive", "effenbergeriteReady", "effenbergeriteComplete",
                 "stenhuggarite_live", "stenhuggarite_ready", "stenhuggarite_complete", "stenhuggariteLive", "stenhuggariteReady", "stenhuggariteComplete",
                 "fetiasite_live", "fetiasite_ready", "fetiasite_complete", "fetiasiteLive", "fetiasiteReady", "fetiasiteComplete",
                 "phosphate_live", "phosphate_ready", "phosphate_complete", "phosphateLive", "phosphateReady", "phosphateComplete",
                 "monazite_live", "monazite_ready", "monazite_complete", "monaziteLive", "monaziteReady", "monaziteComplete",
                 "xenotime_live", "xenotime_ready", "xenotime_complete", "xenotimeLive", "xenotimeReady", "xenotimeComplete",
                 "vivianite_live", "vivianite_ready", "vivianite_complete", "vivianiteLive", "vivianiteReady", "vivianiteComplete",
                 "wavellite_live", "wavellite_ready", "wavellite_complete", "wavelliteLive", "wavelliteReady", "wavelliteComplete",
                 "variscite_live", "variscite_ready", "variscite_complete", "varisciteLive", "varisciteReady", "varisciteComplete",
                 "strengite_live", "strengite_ready", "strengite_complete", "strengiteLive", "strengiteReady", "strengiteComplete",
                 "phosphophyllite_live", "phosphophyllite_ready", "phosphophyllite_complete", "phosphophylliteLive", "phosphophylliteReady", "phosphophylliteComplete",
                 "hopeite_live", "hopeite_ready", "hopeite_complete", "hopeiteLive", "hopeiteReady", "hopeiteComplete",
                 "tarbuttite_live", "tarbuttite_ready", "tarbuttite_complete", "tarbuttiteLive", "tarbuttiteReady", "tarbuttiteComplete",
                 "amblygonite_live", "amblygonite_ready", "amblygonite_complete", "amblygoniteLive", "amblygoniteReady", "amblygoniteComplete",
                 "selenite_live", "selenite_ready", "selenite_complete", "seleniteLive", "seleniteReady", "seleniteComplete",
                 "chalcomenite_live", "chalcomenite_ready", "chalcomenite_complete", "chalcomeniteLive", "chalcomeniteReady", "chalcomeniteComplete",
                 "cobaltomenite_live", "cobaltomenite_ready", "cobaltomenite_complete", "cobaltomeniteLive", "cobaltomeniteReady", "cobaltomeniteComplete",
                 "ahlfeldite_live", "ahlfeldite_ready", "ahlfeldite_complete", "ahlfelditeLive", "ahlfelditeReady", "ahlfelditeComplete",
                 "mandarinite_live", "mandarinite_ready", "mandarinite_complete", "mandariniteLive", "mandariniteReady", "mandariniteComplete",
                 "poughite_live", "poughite_ready", "poughite_complete", "poughiteLive", "poughiteReady", "poughiteComplete",
                 "molybdomenite_live", "molybdomenite_ready", "molybdomenite_complete", "molybdomeniteLive", "molybdomeniteReady", "molybdomeniteComplete",
                 "downeyite_live", "downeyite_ready", "downeyite_complete", "downeyiteLive", "downeyiteReady", "downeyiteComplete",
                 "graemite_live", "graemite_ready", "graemite_complete", "graemiteLive", "graemiteReady", "graemiteComplete",
                 "ilinskite_live", "ilinskite_ready", "ilinskite_complete", "ilinskiteLive", "ilinskiteReady", "ilinskiteComplete",
                 "sofiite_live", "sofiite_ready", "sofiite_complete", "sofiiteLive", "sofiiteReady", "sofiiteComplete",
                 "tellurite_live", "tellurite_ready", "tellurite_complete", "telluriteLive", "telluriteReady", "telluriteComplete",
                 "paratellurite_live", "paratellurite_ready", "paratellurite_complete", "paratelluriteLive", "paratelluriteReady", "paratelluriteComplete",
                 "emmonsite_live", "emmonsite_ready", "emmonsite_complete", "emmonsiteLive", "emmonsiteReady", "emmonsiteComplete",
                 "mackayite_live", "mackayite_ready", "mackayite_complete", "mackayiteLive", "mackayiteReady", "mackayiteComplete",
                 "sonoraite_live", "sonoraite_ready", "sonoraite_complete", "sonoraiteLive", "sonoraiteReady", "sonoraiteComplete",
                 "denningite_live", "denningite_ready", "denningite_complete", "denningiteLive", "denningiteReady", "denningiteComplete",
                 "zemannite_live", "zemannite_ready", "zemannite_complete", "zemanniteLive", "zemanniteReady", "zemanniteComplete",
                 "spiroffite_live", "spiroffite_ready", "spiroffite_complete", "spiroffiteLive", "spiroffiteReady", "spiroffiteComplete",
                 "walfordite_live", "walfordite_ready", "walfordite_complete", "walforditeLive", "walforditeReady", "walforditeComplete",
                 "choloalite_live", "choloalite_ready", "choloalite_complete", "choloaliteLive", "choloaliteReady", "choloaliteComplete",
                 "rodalquilarite_live", "rodalquilarite_ready", "rodalquilarite_complete", "rodalquilariteLive", "rodalquilariteReady", "rodalquilariteComplete",
                 "iodate_live", "iodate_ready", "iodate_complete", "iodateLive", "iodateReady", "iodateComplete",
                 "lautarite_live", "lautarite_ready", "lautarite_complete", "lautariteLive", "lautariteReady", "lautariteComplete",
                 "salesite_live", "salesite_ready", "salesite_complete", "salesiteLive", "salesiteReady", "salesiteComplete",
                 "bellingerite_live", "bellingerite_ready", "bellingerite_complete", "bellingeriteLive", "bellingeriteReady", "bellingeriteComplete",
                 "bruggenite_live", "bruggenite_ready", "bruggenite_complete", "bruggeniteLive", "bruggeniteReady", "bruggeniteComplete",
                 "schwartzembergite_live", "schwartzembergite_ready", "schwartzembergite_complete", "schwartzembergiteLive", "schwartzembergiteReady", "schwartzembergiteComplete",
                 "seeligerite_live", "seeligerite_ready", "seeligerite_complete", "seeligeriteLive", "seeligeriteReady", "seeligeriteComplete",
                 "tocornalite_live", "tocornalite_ready", "tocornalite_complete", "tocornaliteLive", "tocornaliteReady", "tocornaliteComplete",
                 "marshite_live", "marshite_ready", "marshite_complete", "marshiteLive", "marshiteReady", "marshiteComplete",
                 "miersite_live", "miersite_ready", "miersite_complete", "miersiteLive", "miersiteReady", "miersiteComplete",
                 "coccinite_live", "coccinite_ready", "coccinite_complete", "cocciniteLive", "cocciniteReady", "cocciniteComplete",
                 "nitrate_live", "nitrate_ready", "nitrate_complete", "nitrateLive", "nitrateReady", "nitrateComplete",
                 "nitratine_live", "nitratine_ready", "nitratine_complete", "nitratineLive", "nitratineReady", "nitratineComplete",
                 "niter_live", "niter_ready", "niter_complete", "niterLive", "niterReady", "niterComplete",
                 "nitrobarite_live", "nitrobarite_ready", "nitrobarite_complete", "nitrobariteLive", "nitrobariteReady", "nitrobariteComplete",
                 "nitromagnesite_live", "nitromagnesite_ready", "nitromagnesite_complete", "nitromagnesiteLive", "nitromagnesiteReady", "nitromagnesiteComplete",
                 "nitrocalcite_live", "nitrocalcite_ready", "nitrocalcite_complete", "nitrocalciteLive", "nitrocalciteReady", "nitrocalciteComplete",
                 "darapskite_live", "darapskite_ready", "darapskite_complete", "darapskiteLive", "darapskiteReady", "darapskiteComplete",
                 "gerhardtite_live", "gerhardtite_ready", "gerhardtite_complete", "gerhardtiteLive", "gerhardtiteReady", "gerhardtiteComplete",
                 "likasite_live", "likasite_ready", "likasite_complete", "likasiteLive", "likasiteReady", "likasiteComplete",
                 "buttgenbachite_live", "buttgenbachite_ready", "buttgenbachite_complete", "buttgenbachiteLive", "buttgenbachiteReady", "buttgenbachiteComplete",
                 "mbobomkulite_live", "mbobomkulite_ready", "mbobomkulite_complete", "mbobomkuliteLive", "mbobomkuliteReady", "mbobomkuliteComplete",
                 "oxalate_live", "oxalate_ready", "oxalate_complete", "oxalateLive", "oxalateReady", "oxalateComplete",
                 "whewellite_live", "whewellite_ready", "whewellite_complete", "whewelliteLive", "whewelliteReady", "whewelliteComplete",
                 "weddellite_live", "weddellite_ready", "weddellite_complete", "weddelliteLive", "weddelliteReady", "weddelliteComplete",
                 "humboldtine_live", "humboldtine_ready", "humboldtine_complete", "humboldtineLive", "humboldtineReady", "humboldtineComplete",
                 "moolooite_live", "moolooite_ready", "moolooite_complete", "moolooiteLive", "moolooiteReady", "moolooiteComplete",
                 "glushinskite_live", "glushinskite_ready", "glushinskite_complete", "glushinskiteLive", "glushinskiteReady", "glushinskiteComplete",
                 "natroxalate_live", "natroxalate_ready", "natroxalate_complete", "natroxalateLive", "natroxalateReady", "natroxalateComplete",
                 "minguzzite_live", "minguzzite_ready", "minguzzite_complete", "minguzziteLive", "minguzziteReady", "minguzziteComplete",
                 "stepanovite_live", "stepanovite_ready", "stepanovite_complete", "stepanoviteLive", "stepanoviteReady", "stepanoviteComplete",
                 "zhemchuzhnikovite_live", "zhemchuzhnikovite_ready", "zhemchuzhnikovite_complete", "zhemchuzhnikoviteLive", "zhemchuzhnikoviteReady", "zhemchuzhnikoviteComplete",
                 "wheatleyite_live", "wheatleyite_ready", "wheatleyite_complete", "wheatleyiteLive", "wheatleyiteReady", "wheatleyiteComplete",
                 "tellurate_live", "tellurate_ready", "tellurate_complete", "tellurateLive", "tellurateReady", "tellurateComplete",
                 "carlfriesite_live", "carlfriesite_ready", "carlfriesite_complete", "carlfriesiteLive", "carlfriesiteReady", "carlfriesiteComplete",
                 "cheremnykhite_live", "cheremnykhite_ready", "cheremnykhite_complete", "cheremnykhiteLive", "cheremnykhiteReady", "cheremnykhiteComplete",
                 "cuzticite_live", "cuzticite_ready", "cuzticite_complete", "cuzticiteLive", "cuzticiteReady", "cuzticiteComplete",
                 "dugganite_live", "dugganite_ready", "dugganite_complete", "dugganiteLive", "dugganiteReady", "dugganiteComplete",
                 "girdite_live", "girdite_ready", "girdite_complete", "girditeLive", "girditeReady", "girditeComplete",
                 "khinite_live", "khinite_ready", "khinite_complete", "khiniteLive", "khiniteReady", "khiniteComplete",
                 "kuksite_live", "kuksite_ready", "kuksite_complete", "kuksiteLive", "kuksiteReady", "kuksiteComplete",
                 "kuranakhite_live", "kuranakhite_ready", "kuranakhite_complete", "kuranakhiteLive", "kuranakhiteReady", "kuranakhiteComplete",
                 "montanite_live", "montanite_ready", "montanite_complete", "montaniteLive", "montaniteReady", "montaniteComplete",
                 "oboyerite_live", "oboyerite_ready", "oboyerite_complete", "oboyeriteLive", "oboyeriteReady", "oboyeriteComplete",
                 "selenate_live", "selenate_ready", "selenate_complete", "selenateLive", "selenateReady", "selenateComplete",
                 "olsacherite_live", "olsacherite_ready", "olsacherite_complete", "olsacheriteLive", "olsacheriteReady", "olsacheriteComplete",
                 "schmiederite_live", "schmiederite_ready", "schmiederite_complete", "schmiederiteLive", "schmiederiteReady", "schmiederiteComplete",
                 "carlosruizite_live", "carlosruizite_ready", "carlosruizite_complete", "carlosruiziteLive", "carlosruiziteReady", "carlosruiziteComplete",
                 "ramaccioniite_live", "ramaccioniite_ready", "ramaccioniite_complete", "ramaccioniiteLive", "ramaccioniiteReady", "ramaccioniiteComplete",
                 "kerstenite_live", "kerstenite_ready", "kerstenite_complete", "kersteniteLive", "kersteniteReady", "kersteniteComplete",
                 "diselenate_live", "diselenate_ready", "diselenate_complete", "diselenateLive", "diselenateReady", "diselenateComplete",
                 "hydrogenselenate_live", "hydrogenselenate_ready", "hydrogenselenate_complete", "hydrogenselenateLive", "hydrogenselenateReady", "hydrogenselenateComplete",
                 "selenato_live", "selenato_ready", "selenato_complete", "selenatoLive", "selenatoReady", "selenatoComplete",
                 "selenates_live", "selenates_ready", "selenates_complete", "selenatesLive", "selenatesReady", "selenatesComplete",
                 "biselenate_live", "biselenate_ready", "biselenate_complete", "biselenateLive", "biselenateReady", "biselenateComplete",
                 "silicate_live", "silicate_ready", "silicate_complete", "silicateLive", "silicateReady", "silicateComplete",
                 "inesite_live", "inesite_ready", "inesite_complete", "inesiteLive", "inesiteReady", "inesiteComplete",
                 "serandite_live", "serandite_ready", "serandite_complete", "seranditeLive", "seranditeReady", "seranditeComplete",
                 "disilicate_live", "disilicate_ready", "disilicate_complete", "disilicateLive", "disilicateReady", "disilicateComplete",
                 "orthosilicate_live", "orthosilicate_ready", "orthosilicate_complete", "orthosilicateLive", "orthosilicateReady", "orthosilicateComplete",
                 "metasilicate_live", "metasilicate_ready", "metasilicate_complete", "metasilicateLive", "metasilicateReady", "metasilicateComplete",
                 "silicates_live", "silicates_ready", "silicates_complete", "silicatesLive", "silicatesReady", "silicatesComplete",
                 "bisilicate_live", "bisilicate_ready", "bisilicate_complete", "bisilicateLive", "bisilicateReady", "bisilicateComplete",
                 "pyrosilicate_live", "pyrosilicate_ready", "pyrosilicate_complete", "pyrosilicateLive", "pyrosilicateReady", "pyrosilicateComplete",
                 "inosilicate_live", "inosilicate_ready", "inosilicate_complete", "inosilicateLive", "inosilicateReady", "inosilicateComplete",
                 "phyllosilicate_live", "phyllosilicate_ready", "phyllosilicate_complete", "phyllosilicateLive", "phyllosilicateReady", "phyllosilicateComplete",
                 "stannate_live", "stannate_ready", "stannate_complete", "stannateLive", "stannateReady", "stannateComplete",
                 "romarchite_live", "romarchite_ready", "romarchite_complete", "romarchiteLive", "romarchiteReady", "romarchiteComplete",
                 "abhurite_live", "abhurite_ready", "abhurite_complete", "abhuriteLive", "abhuriteReady", "abhuriteComplete",
                 "herzenbergite_live", "herzenbergite_ready", "herzenbergite_complete", "herzenbergiteLive", "herzenbergiteReady", "herzenbergiteComplete",
                 "ottemannite_live", "ottemannite_ready", "ottemannite_complete", "ottemanniteLive", "ottemanniteReady", "ottemanniteComplete",
                 "berndtite_live", "berndtite_ready", "berndtite_complete", "berndtiteLive", "berndtiteReady", "berndtiteComplete",
                 "kuramite_live", "kuramite_ready", "kuramite_complete", "kuramiteLive", "kuramiteReady", "kuramiteComplete",
                 "mohite_live", "mohite_ready", "mohite_complete", "mohiteLive", "mohiteReady", "mohiteComplete",
                 "stannite_live", "stannite_ready", "stannite_complete", "stanniteLive", "stanniteReady", "stanniteComplete",
                 "kesterite_live", "kesterite_ready", "kesterite_complete", "kesteriteLive", "kesteriteReady", "kesteriteComplete",
                 "cylindrite_live", "cylindrite_ready", "cylindrite_complete", "cylindriteLive", "cylindriteReady", "cylindriteComplete",
                 "niobate_live", "niobate_ready", "niobate_complete", "niobateLive", "niobateReady", "niobateComplete",
                 "fergusonite_live", "fergusonite_ready", "fergusonite_complete", "fergusoniteLive", "fergusoniteReady", "fergusoniteComplete",
                 "samarskite_live", "samarskite_ready", "samarskite_complete", "samarskiteLive", "samarskiteReady", "samarskiteComplete",
                 "euxenite_live", "euxenite_ready", "euxenite_complete", "euxeniteLive", "euxeniteReady", "euxeniteComplete",
                 "polycrase_live", "polycrase_ready", "polycrase_complete", "polycraseLive", "polycraseReady", "polycraseComplete",
                 "aeschynite_live", "aeschynite_ready", "aeschynite_complete", "aeschyniteLive", "aeschyniteReady", "aeschyniteComplete",
                 "pyrochlore_live", "pyrochlore_ready", "pyrochlore_complete", "pyrochloreLive", "pyrochloreReady", "pyrochloreComplete",
                 "microlite_live", "microlite_ready", "microlite_complete", "microliteLive", "microliteReady", "microliteComplete",
                 "betafite_live", "betafite_ready", "betafite_complete", "betafiteLive", "betafiteReady", "betafiteComplete",
                 "hatchettolite_live", "hatchettolite_ready", "hatchettolite_complete", "hatchettoliteLive", "hatchettoliteReady", "hatchettoliteComplete",
                 "ellsworthite_live", "ellsworthite_ready", "ellsworthite_complete", "ellsworthiteLive", "ellsworthiteReady", "ellsworthiteComplete",
                 "germanate_live", "germanate_ready", "germanate_complete", "germanateLive", "germanateReady", "germanateComplete",
                 "argutite_live", "argutite_ready", "argutite_complete", "argutiteLive", "argutiteReady", "argutiteComplete",
                 "stottite_live", "stottite_ready", "stottite_complete", "stottiteLive", "stottiteReady", "stottiteComplete",
                 "brunogeierite_live", "brunogeierite_ready", "brunogeierite_complete", "brunogeieriteLive", "brunogeieriteReady", "brunogeieriteComplete",
                 "carboirite_live", "carboirite_ready", "carboirite_complete", "carboiriteLive", "carboiriteReady", "carboiriteComplete",
                 "itoite_live", "itoite_ready", "itoite_complete", "itoiteLive", "itoiteReady", "itoiteComplete",
                 "fleischerite_live", "fleischerite_ready", "fleischerite_complete", "fleischeriteLive", "fleischeriteReady", "fleischeriteComplete",
                 "schaurteite_live", "schaurteite_ready", "schaurteite_complete", "schaurteiteLive", "schaurteiteReady", "schaurteiteComplete",
                 "otjisumeite_live", "otjisumeite_ready", "otjisumeite_complete", "otjisumeiteLive", "otjisumeiteReady", "otjisumeiteComplete",
                 "tsumgallite_live", "tsumgallite_ready", "tsumgallite_complete", "tsumgalliteLive", "tsumgalliteReady", "tsumgalliteComplete",
                 "krieselite_live", "krieselite_ready", "krieselite_complete", "krieseliteLive", "krieseliteReady", "krieseliteComplete",
                 "antimonate_live", "antimonate_ready", "antimonate_complete", "antimonateLive", "antimonateReady", "antimonateComplete",
                 "romeite_live", "romeite_ready", "romeite_complete", "romeiteLive", "romeiteReady", "romeiteComplete",
                 "bindheimite_live", "bindheimite_ready", "bindheimite_complete", "bindheimiteLive", "bindheimiteReady", "bindheimiteComplete",
                 "stibiconite_live", "stibiconite_ready", "stibiconite_complete", "stibiconiteLive", "stibiconiteReady", "stibiconiteComplete",
                 "cervantite_live", "cervantite_ready", "cervantite_complete", "cervantiteLive", "cervantiteReady", "cervantiteComplete",
                 "senarmontite_live", "senarmontite_ready", "senarmontite_complete", "senarmontiteLive", "senarmontiteReady", "senarmontiteComplete",
                 "valentinite_live", "valentinite_ready", "valentinite_complete", "valentiniteLive", "valentiniteReady", "valentiniteComplete",
                 "stibiocolumbite_live", "stibiocolumbite_ready", "stibiocolumbite_complete", "stibiocolumbiteLive", "stibiocolumbiteReady", "stibiocolumbiteComplete",
                 "berthierite_live", "berthierite_ready", "berthierite_complete", "berthieriteLive", "berthieriteReady", "berthieriteComplete",
                 "kermesite_live", "kermesite_ready", "kermesite_complete", "kermesiteLive", "kermesiteReady", "kermesiteComplete",
                 "antimony_live", "antimony_ready", "antimony_complete", "antimonyLive", "antimonyReady", "antimonyComplete",
                 "tantalate_live", "tantalate_ready", "tantalate_complete", "tantalateLive", "tantalateReady", "tantalateComplete",
                 "tantalite_live", "tantalite_ready", "tantalite_complete", "tantaliteLive", "tantaliteReady", "tantaliteComplete",
                 "tapiolite_live", "tapiolite_ready", "tapiolite_complete", "tapioliteLive", "tapioliteReady", "tapioliteComplete",
                 "wodginite_live", "wodginite_ready", "wodginite_complete", "wodginiteLive", "wodginiteReady", "wodginiteComplete",
                 "ixiolite_live", "ixiolite_ready", "ixiolite_complete", "ixioliteLive", "ixioliteReady", "ixioliteComplete",
                 "simpsonite_live", "simpsonite_ready", "simpsonite_complete", "simpsoniteLive", "simpsoniteReady", "simpsoniteComplete",
                 "stibiotantalite_live", "stibiotantalite_ready", "stibiotantalite_complete", "stibiotantaliteLive", "stibiotantaliteReady", "stibiotantaliteComplete",
                 "bismutotantalite_live", "bismutotantalite_ready", "bismutotantalite_complete", "bismutotantaliteLive", "bismutotantaliteReady", "bismutotantaliteComplete",
                 "manganotantalite_live", "manganotantalite_ready", "manganotantalite_complete", "manganotantaliteLive", "manganotantaliteReady", "manganotantaliteComplete",
                 "ferrotantalite_live", "ferrotantalite_ready", "ferrotantalite_complete", "ferrotantaliteLive", "ferrotantaliteReady", "ferrotantaliteComplete",
                 "tantalum_live", "tantalum_ready", "tantalum_complete", "tantalumLive", "tantalumReady", "tantalumComplete",
                 "bismuthate_live", "bismuthate_ready", "bismuthate_complete", "bismuthateLive", "bismuthateReady", "bismuthateComplete",
                 "bismite_live", "bismite_ready", "bismite_complete", "bismiteLive", "bismiteReady", "bismiteComplete",
                 "bismutite_live", "bismutite_ready", "bismutite_complete", "bismutiteLive", "bismutiteReady", "bismutiteComplete",
                 "bismoclite_live", "bismoclite_ready", "bismoclite_complete", "bismocliteLive", "bismocliteReady", "bismocliteComplete",
                 "bismutostibiconite_live", "bismutostibiconite_ready", "bismutostibiconite_complete", "bismutostibiconiteLive", "bismutostibiconiteReady", "bismutostibiconiteComplete",
                 "bismutoferrite_live", "bismutoferrite_ready", "bismutoferrite_complete", "bismutoferriteLive", "bismutoferriteReady", "bismutoferriteComplete",
                 "bismutohauchecornite_live", "bismutohauchecornite_ready", "bismutohauchecornite_complete", "bismutohauchecorniteLive", "bismutohauchecorniteReady", "bismutohauchecorniteComplete",
                 "bismutocolumbite_live", "bismutocolumbite_ready", "bismutocolumbite_complete", "bismutocolumbiteLive", "bismutocolumbiteReady", "bismutocolumbiteComplete",
                 "bismutomicroline_live", "bismutomicroline_ready", "bismutomicroline_complete", "bismutomicrolineLive", "bismutomicrolineReady", "bismutomicrolineComplete",
                 "bismutopyrochlore_live", "bismutopyrochlore_ready", "bismutopyrochlore_complete", "bismutopyrochloreLive", "bismutopyrochloreReady", "bismutopyrochloreComplete",
                 "bismuthates_live", "bismuthates_ready", "bismuthates_complete", "bismuthatesLive", "bismuthatesReady", "bismuthatesComplete",
                 "manganate_live", "manganate_ready", "manganate_complete", "manganateLive", "manganateReady", "manganateComplete",
                 "hausmannite_live", "hausmannite_ready", "hausmannite_complete", "hausmanniteLive", "hausmanniteReady", "hausmanniteComplete",
                 "bixbyite_live", "bixbyite_ready", "bixbyite_complete", "bixbyiteLive", "bixbyiteReady", "bixbyiteComplete",
                 "braunite_live", "braunite_ready", "braunite_complete", "brauniteLive", "brauniteReady", "brauniteComplete",
                 "manganite_live", "manganite_ready", "manganite_complete", "manganiteLive", "manganiteReady", "manganiteComplete",
                 "pyrolusite_live", "pyrolusite_ready", "pyrolusite_complete", "pyrolusiteLive", "pyrolusiteReady", "pyrolusiteComplete",
                 "ramsdellite_live", "ramsdellite_ready", "ramsdellite_complete", "ramsdelliteLive", "ramsdelliteReady", "ramsdelliteComplete",
                 "nsutite_live", "nsutite_ready", "nsutite_complete", "nsutiteLive", "nsutiteReady", "nsutiteComplete",
                 "cryptomelane_live", "cryptomelane_ready", "cryptomelane_complete", "cryptomelaneLive", "cryptomelaneReady", "cryptomelaneComplete",
                 "hollandite_live", "hollandite_ready", "hollandite_complete", "hollanditeLive", "hollanditeReady", "hollanditeComplete",
                 "manganates_live", "manganates_ready", "manganates_complete", "manganatesLive", "manganatesReady", "manganatesComplete",
                 "ferrate_live", "ferrate_ready", "ferrate_complete", "ferrateLive", "ferrateReady", "ferrateComplete",
                 "maghemite_live", "maghemite_ready", "maghemite_complete", "maghemiteLive", "maghemiteReady", "maghemiteComplete",
                 "lepidocrocite_live", "lepidocrocite_ready", "lepidocrocite_complete", "lepidocrociteLive", "lepidocrociteReady", "lepidocrociteComplete",
                 "ferrihydrite_live", "ferrihydrite_ready", "ferrihydrite_complete", "ferrihydriteLive", "ferrihydriteReady", "ferrihydriteComplete",
                 "akaganeite_live", "akaganeite_ready", "akaganeite_complete", "akaganeiteLive", "akaganeiteReady", "akaganeiteComplete",
                 "schwertmannite_live", "schwertmannite_ready", "schwertmannite_complete", "schwertmanniteLive", "schwertmanniteReady", "schwertmanniteComplete",
                 "feroxyhyte_live", "feroxyhyte_ready", "feroxyhyte_complete", "feroxyhyteLive", "feroxyhyteReady", "feroxyhyteComplete",
                 "bernalite_live", "bernalite_ready", "bernalite_complete", "bernaliteLive", "bernaliteReady", "bernaliteComplete",
                 "hydroferrate_live", "hydroferrate_ready", "hydroferrate_complete", "hydroferrateLive", "hydroferrateReady", "hydroferrateComplete",
                 "diferrate_live", "diferrate_ready", "diferrate_complete", "diferrateLive", "diferrateReady", "diferrateComplete",
                 "ferrates_live", "ferrates_ready", "ferrates_complete", "ferratesLive", "ferratesReady", "ferratesComplete",
                 "titanate_live", "titanate_ready", "titanate_complete", "titanateLive", "titanateReady", "titanateComplete",
                 "anatase_live", "anatase_ready", "anatase_complete", "anataseLive", "anataseReady", "anataseComplete",
                 "brookite_live", "brookite_ready", "brookite_complete", "brookiteLive", "brookiteReady", "brookiteComplete",
                 "perovskite_live", "perovskite_ready", "perovskite_complete", "perovskiteLive", "perovskiteReady", "perovskiteComplete",
                 "sphene_live", "sphene_ready", "sphene_complete", "spheneLive", "spheneReady", "spheneComplete",
                 "pseudobrookite_live", "pseudobrookite_ready", "pseudobrookite_complete", "pseudobrookiteLive", "pseudobrookiteReady", "pseudobrookiteComplete",
                 "armalcolite_live", "armalcolite_ready", "armalcolite_complete", "armalcoliteLive", "armalcoliteReady", "armalcoliteComplete",
                 "freudenbergite_live", "freudenbergite_ready", "freudenbergite_complete", "freudenbergiteLive", "freudenbergiteReady", "freudenbergiteComplete",
                 "lorenzenite_live", "lorenzenite_ready", "lorenzenite_complete", "lorenzeniteLive", "lorenzeniteReady", "lorenzeniteComplete",
                 "neptunite_live", "neptunite_ready", "neptunite_complete", "neptuniteLive", "neptuniteReady", "neptuniteComplete",
                 "titanates_live", "titanates_ready", "titanates_complete", "titanatesLive", "titanatesReady", "titanatesComplete",
                 "zirconate_live", "zirconate_ready", "zirconate_complete", "zirconateLive", "zirconateReady", "zirconateComplete",
                 "baddeleyite_live", "baddeleyite_ready", "baddeleyite_complete", "baddeleyiteLive", "baddeleyiteReady", "baddeleyiteComplete",
                 "zirconolite_live", "zirconolite_ready", "zirconolite_complete", "zirconoliteLive", "zirconoliteReady", "zirconoliteComplete",
                 "eudialyte_live", "eudialyte_ready", "eudialyte_complete", "eudialyteLive", "eudialyteReady", "eudialyteComplete",
                 "catapleiite_live", "catapleiite_ready", "catapleiite_complete", "catapleiiteLive", "catapleiiteReady", "catapleiiteComplete",
                 "elpidite_live", "elpidite_ready", "elpidite_complete", "elpiditeLive", "elpiditeReady", "elpiditeComplete",
                 "armstrongite_live", "armstrongite_ready", "armstrongite_complete", "armstrongiteLive", "armstrongiteReady", "armstrongiteComplete",
                 "hilairite_live", "hilairite_ready", "hilairite_complete", "hilairiteLive", "hilairiteReady", "hilairiteComplete",
                 "wadeite_live", "wadeite_ready", "wadeite_complete", "wadeiteLive", "wadeiteReady", "wadeiteComplete",
                 "dalyite_live", "dalyite_ready", "dalyite_complete", "dalyiteLive", "dalyiteReady", "dalyiteComplete",
                 "zirconates_live", "zirconates_ready", "zirconates_complete", "zirconatesLive", "zirconatesReady", "zirconatesComplete",
                 "cuprate_live", "cuprate_ready", "cuprate_complete", "cuprateLive", "cuprateReady", "cuprateComplete",
                 "delafossite_live", "delafossite_ready", "delafossite_complete", "delafossiteLive", "delafossiteReady", "delafossiteComplete",
                 "crednerite_live", "crednerite_ready", "crednerite_complete", "credneriteLive", "credneriteReady", "credneriteComplete",
                 "mcconnellite_live", "mcconnellite_ready", "mcconnellite_complete", "mcconnelliteLive", "mcconnelliteReady", "mcconnelliteComplete",
                 "paramelaconite_live", "paramelaconite_ready", "paramelaconite_complete", "paramelaconiteLive", "paramelaconiteReady", "paramelaconiteComplete",
                 "hydrocuprate_live", "hydrocuprate_ready", "hydrocuprate_complete", "hydrocuprateLive", "hydrocuprateReady", "hydrocuprateComplete",
                 "dicuprate_live", "dicuprate_ready", "dicuprate_complete", "dicuprateLive", "dicuprateReady", "dicuprateComplete",
                 "tricuprate_live", "tricuprate_ready", "tricuprate_complete", "tricuprateLive", "tricuprateReady", "tricuprateComplete",
                 "tetracuprate_live", "tetracuprate_ready", "tetracuprate_complete", "tetracuprateLive", "tetracuprateReady", "tetracuprateComplete",
                 "cuprum_live", "cuprum_ready", "cuprum_complete", "cuprumLive", "cuprumReady", "cuprumComplete",
                 "cuprates_live", "cuprates_ready", "cuprates_complete", "cupratesLive", "cupratesReady", "cupratesComplete",
                 "zincate_live", "zincate_ready", "zincate_complete", "zincateLive", "zincateReady", "zincateComplete",
                 "willemite_live", "willemite_ready", "willemite_complete", "willemiteLive", "willemiteReady", "willemiteComplete",
                 "hemimorphite_live", "hemimorphite_ready", "hemimorphite_complete", "hemimorphiteLive", "hemimorphiteReady", "hemimorphiteComplete",
                 "hydrozincite_live", "hydrozincite_ready", "hydrozincite_complete", "hydrozinciteLive", "hydrozinciteReady", "hydrozinciteComplete",
                 "wurtzite_live", "wurtzite_ready", "wurtzite_complete", "wurtziteLive", "wurtziteReady", "wurtziteComplete",
                 "scholzite_live", "scholzite_ready", "scholzite_complete", "scholziteLive", "scholziteReady", "scholziteComplete",
                 "parahopeite_live", "parahopeite_ready", "parahopeite_complete", "parahopeiteLive", "parahopeiteReady", "parahopeiteComplete",
                 "clinohedrite_live", "clinohedrite_ready", "clinohedrite_complete", "clinohedriteLive", "clinohedriteReady", "clinohedriteComplete",
                 "larsenite_live", "larsenite_ready", "larsenite_complete", "larseniteLive", "larseniteReady", "larseniteComplete",
                 "esperite_live", "esperite_ready", "esperite_complete", "esperiteLive", "esperiteReady", "esperiteComplete",
                 "zincates_live", "zincates_ready", "zincates_complete", "zincatesLive", "zincatesReady", "zincatesComplete",
                 "aluminate_live", "aluminate_ready", "aluminate_complete", "aluminateLive", "aluminateReady", "aluminateComplete",
                 "hydrocalumite_live", "hydrocalumite_ready", "hydrocalumite_complete", "hydrocalumiteLive", "hydrocalumiteReady", "hydrocalumiteComplete",
                 "ettringite_live", "ettringite_ready", "ettringite_complete", "ettringiteLive", "ettringiteReady", "ettringiteComplete",
                 "thaumasite_live", "thaumasite_ready", "thaumasite_complete", "thaumasiteLive", "thaumasiteReady", "thaumasiteComplete",
                 "kuzelite_live", "kuzelite_ready", "kuzelite_complete", "kuzeliteLive", "kuzeliteReady", "kuzeliteComplete",
                 "stratlingite_live", "stratlingite_ready", "stratlingite_complete", "stratlingiteLive", "stratlingiteReady", "stratlingiteComplete",
                 "monosulfate_live", "monosulfate_ready", "monosulfate_complete", "monosulfateLive", "monosulfateReady", "monosulfateComplete",
                 "mayenite_live", "mayenite_ready", "mayenite_complete", "mayeniteLive", "mayeniteReady", "mayeniteComplete",
                 "hibonite_live", "hibonite_ready", "hibonite_complete", "hiboniteLive", "hiboniteReady", "hiboniteComplete",
                 "grossite_live", "grossite_ready", "grossite_complete", "grossiteLive", "grossiteReady", "grossiteComplete",
                 "aluminates_live", "aluminates_ready", "aluminates_complete", "aluminatesLive", "aluminatesReady", "aluminatesComplete",
                 "gallate_live", "gallate_ready", "gallate_complete", "gallateLive", "gallateReady", "gallateComplete",
                 "gallite_live", "gallite_ready", "gallite_complete", "galliteLive", "galliteReady", "galliteComplete",
                 "sohngeite_live", "sohngeite_ready", "sohngeite_complete", "sohngeiteLive", "sohngeiteReady", "sohngeiteComplete",
                 "gallobeudantite_live", "gallobeudantite_ready", "gallobeudantite_complete", "gallobeudantiteLive", "gallobeudantiteReady", "gallobeudantiteComplete",
                 "galloplumbogummite_live", "galloplumbogummite_ready", "galloplumbogummite_complete", "galloplumbogummiteLive", "galloplumbogummiteReady", "galloplumbogummiteComplete",
                 "hydrogallate_live", "hydrogallate_ready", "hydrogallate_complete", "hydrogallateLive", "hydrogallateReady", "hydrogallateComplete",
                 "digallate_live", "digallate_ready", "digallate_complete", "digallateLive", "digallateReady", "digallateComplete",
                 "trigallate_live", "trigallate_ready", "trigallate_complete", "trigallateLive", "trigallateReady", "trigallateComplete",
                 "tetragallate_live", "tetragallate_ready", "tetragallate_complete", "tetragallateLive", "tetragallateReady", "tetragallateComplete",
                 "gallium_live", "gallium_ready", "gallium_complete", "galliumLive", "galliumReady", "galliumComplete",
                 "gallates_live", "gallates_ready", "gallates_complete", "gallatesLive", "gallatesReady", "gallatesComplete",
                 "indate_live", "indate_ready", "indate_complete", "indateLive", "indateReady", "indateComplete",
                 "dzhalindite_live", "dzhalindite_ready", "dzhalindite_complete", "dzhalinditeLive", "dzhalinditeReady", "dzhalinditeComplete",
                 "roquesite_live", "roquesite_ready", "roquesite_complete", "roquesiteLive", "roquesiteReady", "roquesiteComplete",
                 "sakuraiite_live", "sakuraiite_ready", "sakuraiite_complete", "sakuraiiteLive", "sakuraiiteReady", "sakuraiiteComplete",
                 "yvonite_live", "yvonite_ready", "yvonite_complete", "yvoniteLive", "yvoniteReady", "yvoniteComplete",
                 "hydroindate_live", "hydroindate_ready", "hydroindate_complete", "hydroindateLive", "hydroindateReady", "hydroindateComplete",
                 "diindate_live", "diindate_ready", "diindate_complete", "diindateLive", "diindateReady", "diindateComplete",
                 "triindate_live", "triindate_ready", "triindate_complete", "triindateLive", "triindateReady", "triindateComplete",
                 "tetraindate_live", "tetraindate_ready", "tetraindate_complete", "tetraindateLive", "tetraindateReady", "tetraindateComplete",
                 "indium_live", "indium_ready", "indium_complete", "indiumLive", "indiumReady", "indiumComplete",
                 "indates_live", "indates_ready", "indates_complete", "indatesLive", "indatesReady", "indatesComplete",
                 "thallate_live", "thallate_ready", "thallate_complete", "thallateLive", "thallateReady", "thallateComplete",
                 "lorandite_live", "lorandite_ready", "lorandite_complete", "loranditeLive", "loranditeReady", "loranditeComplete",
                 "hutchinsonite_live", "hutchinsonite_ready", "hutchinsonite_complete", "hutchinsoniteLive", "hutchinsoniteReady", "hutchinsoniteComplete",
                 "vrbaite_live", "vrbaite_ready", "vrbaite_complete", "vrbaiteLive", "vrbaiteReady", "vrbaiteComplete",
                 "ellisite_live", "ellisite_ready", "ellisite_complete", "ellisiteLive", "ellisiteReady", "ellisiteComplete",
                 "christite_live", "christite_ready", "christite_complete", "christiteLive", "christiteReady", "christiteComplete",
                 "hydrothallate_live", "hydrothallate_ready", "hydrothallate_complete", "hydrothallateLive", "hydrothallateReady", "hydrothallateComplete",
                 "dithallate_live", "dithallate_ready", "dithallate_complete", "dithallateLive", "dithallateReady", "dithallateComplete",
                 "trithallate_live", "trithallate_ready", "trithallate_complete", "trithallateLive", "trithallateReady", "trithallateComplete",
                 "thallium_live", "thallium_ready", "thallium_complete", "thalliumLive", "thalliumReady", "thalliumComplete",
                 "thallates_live", "thallates_ready", "thallates_complete", "thallatesLive", "thallatesReady", "thallatesComplete",
                 "plumbate_live", "plumbate_ready", "plumbate_complete", "plumbateLive", "plumbateReady", "plumbateComplete",
                 "murdochite_live", "murdochite_ready", "murdochite_complete", "murdochiteLive", "murdochiteReady", "murdochiteComplete",
                 "plattnerite_live", "plattnerite_ready", "plattnerite_complete", "plattneriteLive", "plattneriteReady", "plattneriteComplete",
                 "scrutinyite_live", "scrutinyite_ready", "scrutinyite_complete", "scrutinyiteLive", "scrutinyiteReady", "scrutinyiteComplete",
                 "massicot_live", "massicot_ready", "massicot_complete", "massicotLive", "massicotReady", "massicotComplete",
                 "litharge_live", "litharge_ready", "litharge_complete", "lithargeLive", "lithargeReady", "lithargeComplete",
                 "hydroplumbate_live", "hydroplumbate_ready", "hydroplumbate_complete", "hydroplumbateLive", "hydroplumbateReady", "hydroplumbateComplete",
                 "diplumbate_live", "diplumbate_ready", "diplumbate_complete", "diplumbateLive", "diplumbateReady", "diplumbateComplete",
                 "triplumbate_live", "triplumbate_ready", "triplumbate_complete", "triplumbateLive", "triplumbateReady", "triplumbateComplete",
                 "lead_live", "lead_ready", "lead_complete", "leadLive", "leadReady", "leadComplete",
                 "plumbates_live", "plumbates_ready", "plumbates_complete", "plumbatesLive", "plumbatesReady", "plumbatesComplete",
                 "argentate_live", "argentate_ready", "argentate_complete", "argentateLive", "argentateReady", "argentateComplete",
                 "acanthite_live", "acanthite_ready", "acanthite_complete", "acanthiteLive", "acanthiteReady", "acanthiteComplete",
                 "argentite_live", "argentite_ready", "argentite_complete", "argentiteLive", "argentiteReady", "argentiteComplete",
                 "pearceite_live", "pearceite_ready", "pearceite_complete", "pearceiteLive", "pearceiteReady", "pearceiteComplete",
                 "stromeyerite_live", "stromeyerite_ready", "stromeyerite_complete", "stromeyeriteLive", "stromeyeriteReady", "stromeyeriteComplete",
                 "jalpaite_live", "jalpaite_ready", "jalpaite_complete", "jalpaiteLive", "jalpaiteReady", "jalpaiteComplete",
                 "hydroargentate_live", "hydroargentate_ready", "hydroargentate_complete", "hydroargentateLive", "hydroargentateReady", "hydroargentateComplete",
                 "diargentate_live", "diargentate_ready", "diargentate_complete", "diargentateLive", "diargentateReady", "diargentateComplete",
                 "triargentate_live", "triargentate_ready", "triargentate_complete", "triargentateLive", "triargentateReady", "triargentateComplete",
                 "argentum_live", "argentum_ready", "argentum_complete", "argentumLive", "argentumReady", "argentumComplete",
                 "argentates_live", "argentates_ready", "argentates_complete", "argentatesLive", "argentatesReady", "argentatesComplete",
                 "aurate_live", "aurate_ready", "aurate_complete", "aurateLive", "aurateReady", "aurateComplete",
                 "montbrayite_live", "montbrayite_ready", "montbrayite_complete", "montbrayiteLive", "montbrayiteReady", "montbrayiteComplete",
                 "uytenbogaardtite_live", "uytenbogaardtite_ready", "uytenbogaardtite_complete", "uytenbogaardtiteLive", "uytenbogaardtiteReady", "uytenbogaardtiteComplete",
                 "fischesserite_live", "fischesserite_ready", "fischesserite_complete", "fischesseriteLive", "fischesseriteReady", "fischesseriteComplete",
                 "bezsmertnovite_live", "bezsmertnovite_ready", "bezsmertnovite_complete", "bezsmertnoviteLive", "bezsmertnoviteReady", "bezsmertnoviteComplete",
                 "bogdanovite_live", "bogdanovite_ready", "bogdanovite_complete", "bogdanoviteLive", "bogdanoviteReady", "bogdanoviteComplete",
                 "hydroaurate_live", "hydroaurate_ready", "hydroaurate_complete", "hydroaurateLive", "hydroaurateReady", "hydroaurateComplete",
                 "diaurate_live", "diaurate_ready", "diaurate_complete", "diaurateLive", "diaurateReady", "diaurateComplete",
                 "triaurate_live", "triaurate_ready", "triaurate_complete", "triaurateLive", "triaurateReady", "triaurateComplete",
                 "aurum_live", "aurum_ready", "aurum_complete", "aurumLive", "aurumReady", "aurumComplete",
                 "aurates_live", "aurates_ready", "aurates_complete", "auratesLive", "auratesReady", "auratesComplete",
                 "mercurate_live", "mercurate_ready", "mercurate_complete", "mercurateLive", "mercurateReady", "mercurateComplete",
                 "hydromercurate_live", "hydromercurate_ready", "hydromercurate_complete", "hydromercurateLive", "hydromercurateReady", "hydromercurateComplete",
                 "dimercurate_live", "dimercurate_ready", "dimercurate_complete", "dimercurateLive", "dimercurateReady", "dimercurateComplete",
                 "trimercurate_live", "trimercurate_ready", "trimercurate_complete", "trimercurateLive", "trimercurateReady", "trimercurateComplete",
                 "tetramercurate_live", "tetramercurate_ready", "tetramercurate_complete", "tetramercurateLive", "tetramercurateReady", "tetramercurateComplete",
                 "pentamercurate_live", "pentamercurate_ready", "pentamercurate_complete", "pentamercurateLive", "pentamercurateReady", "pentamercurateComplete",
                 "hydrargyrum_live", "hydrargyrum_ready", "hydrargyrum_complete", "hydrargyrumLive", "hydrargyrumReady", "hydrargyrumComplete",
                 "mercurates_live", "mercurates_ready", "mercurates_complete", "mercuratesLive", "mercuratesReady", "mercuratesComplete",
                 "mercuric_live", "mercuric_ready", "mercuric_complete", "mercuricLive", "mercuricReady", "mercuricComplete",
                 "mercurous_live", "mercurous_ready", "mercurous_complete", "mercurousLive", "mercurousReady", "mercurousComplete",
                 "mercuride_live", "mercuride_ready", "mercuride_complete", "mercurideLive", "mercurideReady", "mercurideComplete",
                 "cadmate_live", "cadmate_ready", "cadmate_complete", "cadmateLive", "cadmateReady", "cadmateComplete",
                 "hydrocadmate_live", "hydrocadmate_ready", "hydrocadmate_complete", "hydrocadmateLive", "hydrocadmateReady", "hydrocadmateComplete",
                 "dicadmate_live", "dicadmate_ready", "dicadmate_complete", "dicadmateLive", "dicadmateReady", "dicadmateComplete",
                 "tricadmate_live", "tricadmate_ready", "tricadmate_complete", "tricadmateLive", "tricadmateReady", "tricadmateComplete",
                 "tetracadmate_live", "tetracadmate_ready", "tetracadmate_complete", "tetracadmateLive", "tetracadmateReady", "tetracadmateComplete",
                 "pentacadmate_live", "pentacadmate_ready", "pentacadmate_complete", "pentacadmateLive", "pentacadmateReady", "pentacadmateComplete",
                 "cadmium_live", "cadmium_ready", "cadmium_complete", "cadmiumLive", "cadmiumReady", "cadmiumComplete",
                 "cadmates_live", "cadmates_ready", "cadmates_complete", "cadmatesLive", "cadmatesReady", "cadmatesComplete",
                 "cadmic_live", "cadmic_ready", "cadmic_complete", "cadmicLive", "cadmicReady", "cadmicComplete",
                 "cadmous_live", "cadmous_ready", "cadmous_complete", "cadmousLive", "cadmousReady", "cadmousComplete",
                 "cadmide_live", "cadmide_ready", "cadmide_complete", "cadmideLive", "cadmideReady", "cadmideComplete",
                 "cobaltate_live", "cobaltate_ready", "cobaltate_complete", "cobaltateLive", "cobaltateReady", "cobaltateComplete",
                 "hydrocobaltate_live", "hydrocobaltate_ready", "hydrocobaltate_complete", "hydrocobaltateLive", "hydrocobaltateReady", "hydrocobaltateComplete",
                 "dicobaltate_live", "dicobaltate_ready", "dicobaltate_complete", "dicobaltateLive", "dicobaltateReady", "dicobaltateComplete",
                 "tricobaltate_live", "tricobaltate_ready", "tricobaltate_complete", "tricobaltateLive", "tricobaltateReady", "tricobaltateComplete",
                 "tetracobaltate_live", "tetracobaltate_ready", "tetracobaltate_complete", "tetracobaltateLive", "tetracobaltateReady", "tetracobaltateComplete",
                 "pentacobaltate_live", "pentacobaltate_ready", "pentacobaltate_complete", "pentacobaltateLive", "pentacobaltateReady", "pentacobaltateComplete",
                 "cobalt_live", "cobalt_ready", "cobalt_complete", "cobaltLive", "cobaltReady", "cobaltComplete",
                 "cobaltates_live", "cobaltates_ready", "cobaltates_complete", "cobaltatesLive", "cobaltatesReady", "cobaltatesComplete",
                 "cobaltic_live", "cobaltic_ready", "cobaltic_complete", "cobalticLive", "cobalticReady", "cobalticComplete",
                 "cobaltous_live", "cobaltous_ready", "cobaltous_complete", "cobaltousLive", "cobaltousReady", "cobaltousComplete",
                 "cobaltide_live", "cobaltide_ready", "cobaltide_complete", "cobaltideLive", "cobaltideReady", "cobaltideComplete",
                 "nickelate_live", "nickelate_ready", "nickelate_complete", "nickelateLive", "nickelateReady", "nickelateComplete",
                 "hydronickelate_live", "hydronickelate_ready", "hydronickelate_complete", "hydronickelateLive", "hydronickelateReady", "hydronickelateComplete",
                 "dinickelate_live", "dinickelate_ready", "dinickelate_complete", "dinickelateLive", "dinickelateReady", "dinickelateComplete",
                 "trinickelate_live", "trinickelate_ready", "trinickelate_complete", "trinickelateLive", "trinickelateReady", "trinickelateComplete",
                 "tetranickelate_live", "tetranickelate_ready", "tetranickelate_complete", "tetranickelateLive", "tetranickelateReady", "tetranickelateComplete",
                 "pentanickelate_live", "pentanickelate_ready", "pentanickelate_complete", "pentanickelateLive", "pentanickelateReady", "pentanickelateComplete",
                 "bunsenite_live", "bunsenite_ready", "bunsenite_complete", "bunseniteLive", "bunseniteReady", "bunseniteComplete",
                 "nickelates_live", "nickelates_ready", "nickelates_complete", "nickelatesLive", "nickelatesReady", "nickelatesComplete",
                 "nickelic_live", "nickelic_ready", "nickelic_complete", "nickelicLive", "nickelicReady", "nickelicComplete",
                 "nickelous_live", "nickelous_ready", "nickelous_complete", "nickelousLive", "nickelousReady", "nickelousComplete",
                 "nickelide_live", "nickelide_ready", "nickelide_complete", "nickelideLive", "nickelideReady", "nickelideComplete",
                 "hafnate_live", "hafnate_ready", "hafnate_complete", "hafnateLive", "hafnateReady", "hafnateComplete",
                 "hydrohafnate_live", "hydrohafnate_ready", "hydrohafnate_complete", "hydrohafnateLive", "hydrohafnateReady", "hydrohafnateComplete",
                 "dihafnate_live", "dihafnate_ready", "dihafnate_complete", "dihafnateLive", "dihafnateReady", "dihafnateComplete",
                 "trihafnate_live", "trihafnate_ready", "trihafnate_complete", "trihafnateLive", "trihafnateReady", "trihafnateComplete",
                 "tetrahafnate_live", "tetrahafnate_ready", "tetrahafnate_complete", "tetrahafnateLive", "tetrahafnateReady", "tetrahafnateComplete",
                 "pentahafnate_live", "pentahafnate_ready", "pentahafnate_complete", "pentahafnateLive", "pentahafnateReady", "pentahafnateComplete",
                 "hafnon_live", "hafnon_ready", "hafnon_complete", "hafnonLive", "hafnonReady", "hafnonComplete",
                 "hafnates_live", "hafnates_ready", "hafnates_complete", "hafnatesLive", "hafnatesReady", "hafnatesComplete",
                 "hafnic_live", "hafnic_ready", "hafnic_complete", "hafnicLive", "hafnicReady", "hafnicComplete",
                 "hafnous_live", "hafnous_ready", "hafnous_complete", "hafnousLive", "hafnousReady", "hafnousComplete",
                 "hafnide_live", "hafnide_ready", "hafnide_complete", "hafnideLive", "hafnideReady", "hafnideComplete",
                 "rhenate_live", "rhenate_ready", "rhenate_complete", "rhenateLive", "rhenateReady", "rhenateComplete",
                 "hydrorhenate_live", "hydrorhenate_ready", "hydrorhenate_complete", "hydrorhenateLive", "hydrorhenateReady", "hydrorhenateComplete",
                 "dirhenate_live", "dirhenate_ready", "dirhenate_complete", "dirhenateLive", "dirhenateReady", "dirhenateComplete",
                 "trirhenate_live", "trirhenate_ready", "trirhenate_complete", "trirhenateLive", "trirhenateReady", "trirhenateComplete",
                 "tetrarhenate_live", "tetrarhenate_ready", "tetrarhenate_complete", "tetrarhenateLive", "tetrarhenateReady", "tetrarhenateComplete",
                 "pentarhenate_live", "pentarhenate_ready", "pentarhenate_complete", "pentarhenateLive", "pentarhenateReady", "pentarhenateComplete",
                 "perrhenate_live", "perrhenate_ready", "perrhenate_complete", "perrhenateLive", "perrhenateReady", "perrhenateComplete",
                 "rheniite_live", "rheniite_ready", "rheniite_complete", "rheniiteLive", "rheniiteReady", "rheniiteComplete",
                 "rhenates_live", "rhenates_ready", "rhenates_complete", "rhenatesLive", "rhenatesReady", "rhenatesComplete",
                 "rhenic_live", "rhenic_ready", "rhenic_complete", "rhenicLive", "rhenicReady", "rhenicComplete",
                 "rhenous_live", "rhenous_ready", "rhenous_complete", "rhenousLive", "rhenousReady", "rhenousComplete",
                 "rhenide_live", "rhenide_ready", "rhenide_complete", "rhenideLive", "rhenideReady", "rhenideComplete",
                 "osmate_live", "osmate_ready", "osmate_complete", "osmateLive", "osmateReady", "osmateComplete",
                 "hydroosmate_live", "hydroosmate_ready", "hydroosmate_complete", "hydroosmateLive", "hydroosmateReady", "hydroosmateComplete",
                 "diosmate_live", "diosmate_ready", "diosmate_complete", "diosmateLive", "diosmateReady", "diosmateComplete",
                 "triosmate_live", "triosmate_ready", "triosmate_complete", "triosmateLive", "triosmateReady", "triosmateComplete",
                 "tetraosmate_live", "tetraosmate_ready", "tetraosmate_complete", "tetraosmateLive", "tetraosmateReady", "tetraosmateComplete",
                 "pentaosmate_live", "pentaosmate_ready", "pentaosmate_complete", "pentaosmateLive", "pentaosmateReady", "pentaosmateComplete",
                 "perosmate_live", "perosmate_ready", "perosmate_complete", "perosmateLive", "perosmateReady", "perosmateComplete",
                 "erlichmanite_live", "erlichmanite_ready", "erlichmanite_complete", "erlichmaniteLive", "erlichmaniteReady", "erlichmaniteComplete",
                 "osmates_live", "osmates_ready", "osmates_complete", "osmatesLive", "osmatesReady", "osmatesComplete",
                 "osmic_live", "osmic_ready", "osmic_complete", "osmicLive", "osmicReady", "osmicComplete",
                 "osmous_live", "osmous_ready", "osmous_complete", "osmousLive", "osmousReady", "osmousComplete",
                 "osmide_live", "osmide_ready", "osmide_complete", "osmideLive", "osmideReady", "osmideComplete",
                 "iridate_live", "iridate_ready", "iridate_complete", "iridateLive", "iridateReady", "iridateComplete",
                 "hydroiridate_live", "hydroiridate_ready", "hydroiridate_complete", "hydroiridateLive", "hydroiridateReady", "hydroiridateComplete",
                 "diiridate_live", "diiridate_ready", "diiridate_complete", "diiridateLive", "diiridateReady", "diiridateComplete",
                 "triiridate_live", "triiridate_ready", "triiridate_complete", "triiridateLive", "triiridateReady", "triiridateComplete",
                 "tetrairidate_live", "tetrairidate_ready", "tetrairidate_complete", "tetrairidateLive", "tetrairidateReady", "tetrairidateComplete",
                 "pentairidate_live", "pentairidate_ready", "pentairidate_complete", "pentairidateLive", "pentairidateReady", "pentairidateComplete",
                 "periridate_live", "periridate_ready", "periridate_complete", "periridateLive", "periridateReady", "periridateComplete",
                 "irarsite_live", "irarsite_ready", "irarsite_complete", "irarsiteLive", "irarsiteReady", "irarsiteComplete",
                 "iridates_live", "iridates_ready", "iridates_complete", "iridatesLive", "iridatesReady", "iridatesComplete",
                 "iridic_live", "iridic_ready", "iridic_complete", "iridicLive", "iridicReady", "iridicComplete",
                 "iridous_live", "iridous_ready", "iridous_complete", "iridousLive", "iridousReady", "iridousComplete",
                 "iridide_live", "iridide_ready", "iridide_complete", "iridideLive", "iridideReady", "iridideComplete",
                 "platinate_live", "platinate_ready", "platinate_complete", "platinateLive", "platinateReady", "platinateComplete",
                 "hydroplatinate_live", "hydroplatinate_ready", "hydroplatinate_complete", "hydroplatinateLive", "hydroplatinateReady", "hydroplatinateComplete",
                 "diplatinate_live", "diplatinate_ready", "diplatinate_complete", "diplatinateLive", "diplatinateReady", "diplatinateComplete",
                 "triplatinate_live", "triplatinate_ready", "triplatinate_complete", "triplatinateLive", "triplatinateReady", "triplatinateComplete",
                 "tetraplatinate_live", "tetraplatinate_ready", "tetraplatinate_complete", "tetraplatinateLive", "tetraplatinateReady", "tetraplatinateComplete",
                 "pentaplatinate_live", "pentaplatinate_ready", "pentaplatinate_complete", "pentaplatinateLive", "pentaplatinateReady", "pentaplatinateComplete",
                 "perplatinate_live", "perplatinate_ready", "perplatinate_complete", "perplatinateLive", "perplatinateReady", "perplatinateComplete",
                 "sperrylite_live", "sperrylite_ready", "sperrylite_complete", "sperryliteLive", "sperryliteReady", "sperryliteComplete",
                 "platinates_live", "platinates_ready", "platinates_complete", "platinatesLive", "platinatesReady", "platinatesComplete",
                 "platinic_live", "platinic_ready", "platinic_complete", "platinicLive", "platinicReady", "platinicComplete",
                 "platinous_live", "platinous_ready", "platinous_complete", "platinousLive", "platinousReady", "platinousComplete",
                 "platinide_live", "platinide_ready", "platinide_complete", "platinideLive", "platinideReady", "platinideComplete",
                 "palladate_live", "palladate_ready", "palladate_complete", "palladateLive", "palladateReady", "palladateComplete",
                 "hydropalladate_live", "hydropalladate_ready", "hydropalladate_complete", "hydropalladateLive", "hydropalladateReady", "hydropalladateComplete",
                 "dipalladate_live", "dipalladate_ready", "dipalladate_complete", "dipalladateLive", "dipalladateReady", "dipalladateComplete",
                 "tripalladate_live", "tripalladate_ready", "tripalladate_complete", "tripalladateLive", "tripalladateReady", "tripalladateComplete",
                 "tetrapalladate_live", "tetrapalladate_ready", "tetrapalladate_complete", "tetrapalladateLive", "tetrapalladateReady", "tetrapalladateComplete",
                 "pentapalladate_live", "pentapalladate_ready", "pentapalladate_complete", "pentapalladateLive", "pentapalladateReady", "pentapalladateComplete",
                 "perpalladate_live", "perpalladate_ready", "perpalladate_complete", "perpalladateLive", "perpalladateReady", "perpalladateComplete",
                 "palladinite_live", "palladinite_ready", "palladinite_complete", "palladiniteLive", "palladiniteReady", "palladiniteComplete",
                 "palladates_live", "palladates_ready", "palladates_complete", "palladatesLive", "palladatesReady", "palladatesComplete",
                 "palladic_live", "palladic_ready", "palladic_complete", "palladicLive", "palladicReady", "palladicComplete",
                 "palladous_live", "palladous_ready", "palladous_complete", "palladousLive", "palladousReady", "palladousComplete",
                 "palladide_live", "palladide_ready", "palladide_complete", "palladideLive", "palladideReady", "palladideComplete",
                 "rhodate_live", "rhodate_ready", "rhodate_complete", "rhodateLive", "rhodateReady", "rhodateComplete",
                 "hydrorhodate_live", "hydrorhodate_ready", "hydrorhodate_complete", "hydrorhodateLive", "hydrorhodateReady", "hydrorhodateComplete",
                 "dirhodate_live", "dirhodate_ready", "dirhodate_complete", "dirhodateLive", "dirhodateReady", "dirhodateComplete",
                 "trirhodate_live", "trirhodate_ready", "trirhodate_complete", "trirhodateLive", "trirhodateReady", "trirhodateComplete",
                 "tetrarhodate_live", "tetrarhodate_ready", "tetrarhodate_complete", "tetrarhodateLive", "tetrarhodateReady", "tetrarhodateComplete",
                 "pentarhodate_live", "pentarhodate_ready", "pentarhodate_complete", "pentarhodateLive", "pentarhodateReady", "pentarhodateComplete",
                 "perrhodate_live", "perrhodate_ready", "perrhodate_complete", "perrhodateLive", "perrhodateReady", "perrhodateComplete",
                 "rhodates_live", "rhodates_ready", "rhodates_complete", "rhodatesLive", "rhodatesReady", "rhodatesComplete",
                 "rhodic_live", "rhodic_ready", "rhodic_complete", "rhodicLive", "rhodicReady", "rhodicComplete",
                 "rhodous_live", "rhodous_ready", "rhodous_complete", "rhodousLive", "rhodousReady", "rhodousComplete",
                 "rhodide_live", "rhodide_ready", "rhodide_complete", "rhodideLive", "rhodideReady", "rhodideComplete",
                 "ruthenate_live", "ruthenate_ready", "ruthenate_complete", "ruthenateLive", "ruthenateReady", "ruthenateComplete",
                 "hydroruthenate_live", "hydroruthenate_ready", "hydroruthenate_complete", "hydroruthenateLive", "hydroruthenateReady", "hydroruthenateComplete",
                 "diruthenate_live", "diruthenate_ready", "diruthenate_complete", "diruthenateLive", "diruthenateReady", "diruthenateComplete",
                 "triruthenate_live", "triruthenate_ready", "triruthenate_complete", "triruthenateLive", "triruthenateReady", "triruthenateComplete",
                 "tetraruthenate_live", "tetraruthenate_ready", "tetraruthenate_complete", "tetraruthenateLive", "tetraruthenateReady", "tetraruthenateComplete",
                 "pentaruthenate_live", "pentaruthenate_ready", "pentaruthenate_complete", "pentaruthenateLive", "pentaruthenateReady", "pentaruthenateComplete",
                 "perruthenate_live", "perruthenate_ready", "perruthenate_complete", "perruthenateLive", "perruthenateReady", "perruthenateComplete",
                 "ruthenates_live", "ruthenates_ready", "ruthenates_complete", "ruthenatesLive", "ruthenatesReady", "ruthenatesComplete",
                 "ruthenic_live", "ruthenic_ready", "ruthenic_complete", "ruthenicLive", "ruthenicReady", "ruthenicComplete",
                 "ruthenous_live", "ruthenous_ready", "ruthenous_complete", "ruthenousLive", "ruthenousReady", "ruthenousComplete",
                 "ruthenide_live", "ruthenide_ready", "ruthenide_complete", "ruthenideLive", "ruthenideReady", "ruthenideComplete",
                 "technetate_live", "technetate_ready", "technetate_complete", "technetateLive", "technetateReady", "technetateComplete",
                 "hydrotechnetate_live", "hydrotechnetate_ready", "hydrotechnetate_complete", "hydrotechnetateLive", "hydrotechnetateReady", "hydrotechnetateComplete",
                 "ditechnetate_live", "ditechnetate_ready", "ditechnetate_complete", "ditechnetateLive", "ditechnetateReady", "ditechnetateComplete",
                 "tritechnetate_live", "tritechnetate_ready", "tritechnetate_complete", "tritechnetateLive", "tritechnetateReady", "tritechnetateComplete",
                 "tetratechnetate_live", "tetratechnetate_ready", "tetratechnetate_complete", "tetratechnetateLive", "tetratechnetateReady", "tetratechnetateComplete",
                 "pentatechnetate_live", "pentatechnetate_ready", "pentatechnetate_complete", "pentatechnetateLive", "pentatechnetateReady", "pentatechnetateComplete",
                 "pertechnetate_live", "pertechnetate_ready", "pertechnetate_complete", "pertechnetateLive", "pertechnetateReady", "pertechnetateComplete",
                 "technetates_live", "technetates_ready", "technetates_complete", "technetatesLive", "technetatesReady", "technetatesComplete",
                 "technetic_live", "technetic_ready", "technetic_complete", "techneticLive", "techneticReady", "techneticComplete",
                 "technetous_live", "technetous_ready", "technetous_complete", "technetousLive", "technetousReady", "technetousComplete",
                 "technetide_live", "technetide_ready", "technetide_complete", "technetideLive", "technetideReady", "technetideComplete",
                 "scandate_live", "scandate_ready", "scandate_complete", "scandateLive", "scandateReady", "scandateComplete",
                 "hydroscandate_live", "hydroscandate_ready", "hydroscandate_complete", "hydroscandateLive", "hydroscandateReady", "hydroscandateComplete",
                 "discandate_live", "discandate_ready", "discandate_complete", "discandateLive", "discandateReady", "discandateComplete",
                 "triscandate_live", "triscandate_ready", "triscandate_complete", "triscandateLive", "triscandateReady", "triscandateComplete",
                 "tetrascandate_live", "tetrascandate_ready", "tetrascandate_complete", "tetrascandateLive", "tetrascandateReady", "tetrascandateComplete",
                 "pentascandate_live", "pentascandate_ready", "pentascandate_complete", "pentascandateLive", "pentascandateReady", "pentascandateComplete",
                 "perscandate_live", "perscandate_ready", "perscandate_complete", "perscandateLive", "perscandateReady", "perscandateComplete",
                 "scandates_live", "scandates_ready", "scandates_complete", "scandatesLive", "scandatesReady", "scandatesComplete",
                 "scandic_live", "scandic_ready", "scandic_complete", "scandicLive", "scandicReady", "scandicComplete",
                 "scandous_live", "scandous_ready", "scandous_complete", "scandousLive", "scandousReady", "scandousComplete",
                 "scandide_live", "scandide_ready", "scandide_complete", "scandideLive", "scandideReady", "scandideComplete",
                 "yttriate_live", "yttriate_ready", "yttriate_complete", "yttriateLive", "yttriateReady", "yttriateComplete",
                 "hydroyttriate_live", "hydroyttriate_ready", "hydroyttriate_complete", "hydroyttriateLive", "hydroyttriateReady", "hydroyttriateComplete",
                 "diyttriate_live", "diyttriate_ready", "diyttriate_complete", "diyttriateLive", "diyttriateReady", "diyttriateComplete",
                 "triyttriate_live", "triyttriate_ready", "triyttriate_complete", "triyttriateLive", "triyttriateReady", "triyttriateComplete",
                 "tetrayttriate_live", "tetrayttriate_ready", "tetrayttriate_complete", "tetrayttriateLive", "tetrayttriateReady", "tetrayttriateComplete",
                 "pentayttriate_live", "pentayttriate_ready", "pentayttriate_complete", "pentayttriateLive", "pentayttriateReady", "pentayttriateComplete",
                 "peryttriate_live", "peryttriate_ready", "peryttriate_complete", "peryttriateLive", "peryttriateReady", "peryttriateComplete",
                 "yttriates_live", "yttriates_ready", "yttriates_complete", "yttriatesLive", "yttriatesReady", "yttriatesComplete",
                 "yttriic_live", "yttriic_ready", "yttriic_complete", "yttriicLive", "yttriicReady", "yttriicComplete",
                 "yttrious_live", "yttrious_ready", "yttrious_complete", "yttriousLive", "yttriousReady", "yttriousComplete",
                 "yttriide_live", "yttriide_ready", "yttriide_complete", "yttriideLive", "yttriideReady", "yttriideComplete",
                 "lanthanate_live", "lanthanate_ready", "lanthanate_complete", "lanthanateLive", "lanthanateReady", "lanthanateComplete",
                 "hydrolanthanate_live", "hydrolanthanate_ready", "hydrolanthanate_complete", "hydrolanthanateLive", "hydrolanthanateReady", "hydrolanthanateComplete",
                 "dilanthanate_live", "dilanthanate_ready", "dilanthanate_complete", "dilanthanateLive", "dilanthanateReady", "dilanthanateComplete",
                 "trilanthanate_live", "trilanthanate_ready", "trilanthanate_complete", "trilanthanateLive", "trilanthanateReady", "trilanthanateComplete",
                 "tetralanthanate_live", "tetralanthanate_ready", "tetralanthanate_complete", "tetralanthanateLive", "tetralanthanateReady", "tetralanthanateComplete",
                 "pentalanthanate_live", "pentalanthanate_ready", "pentalanthanate_complete", "pentalanthanateLive", "pentalanthanateReady", "pentalanthanateComplete",
                 "perlanthanate_live", "perlanthanate_ready", "perlanthanate_complete", "perlanthanateLive", "perlanthanateReady", "perlanthanateComplete",
                 "lanthanates_live", "lanthanates_ready", "lanthanates_complete", "lanthanatesLive", "lanthanatesReady", "lanthanatesComplete",
                 "lanthanic_live", "lanthanic_ready", "lanthanic_complete", "lanthanicLive", "lanthanicReady", "lanthanicComplete",
                 "lanthanous_live", "lanthanous_ready", "lanthanous_complete", "lanthanousLive", "lanthanousReady", "lanthanousComplete",
                 "lanthanide_live", "lanthanide_ready", "lanthanide_complete", "lanthanideLive", "lanthanideReady", "lanthanideComplete",
                 "cerate_live", "cerate_ready", "cerate_complete", "cerateLive", "cerateReady", "cerateComplete",
                 "hydrocerate_live", "hydrocerate_ready", "hydrocerate_complete", "hydrocerateLive", "hydrocerateReady", "hydrocerateComplete",
                 "dicerate_live", "dicerate_ready", "dicerate_complete", "dicerateLive", "dicerateReady", "dicerateComplete",
                 "tricerate_live", "tricerate_ready", "tricerate_complete", "tricerateLive", "tricerateReady", "tricerateComplete",
                 "tetracerate_live", "tetracerate_ready", "tetracerate_complete", "tetracerateLive", "tetracerateReady", "tetracerateComplete",
                 "pentacerate_live", "pentacerate_ready", "pentacerate_complete", "pentacerateLive", "pentacerateReady", "pentacerateComplete",
                 "percerate_live", "percerate_ready", "percerate_complete", "percerateLive", "percerateReady", "percerateComplete",
                 "cerates_live", "cerates_ready", "cerates_complete", "ceratesLive", "ceratesReady", "ceratesComplete",
                 "ceric_live", "ceric_ready", "ceric_complete", "cericLive", "cericReady", "cericComplete",
                 "cerous_live", "cerous_ready", "cerous_complete", "cerousLive", "cerousReady", "cerousComplete",
                 "ceride_live", "ceride_ready", "ceride_complete", "cerideLive", "cerideReady", "cerideComplete",
                 "praseodymate_live", "praseodymate_ready", "praseodymate_complete", "praseodymateLive", "praseodymateReady", "praseodymateComplete",
                 "hydropraseodymate_live", "hydropraseodymate_ready", "hydropraseodymate_complete", "hydropraseodymateLive", "hydropraseodymateReady", "hydropraseodymateComplete",
                 "dipraseodymate_live", "dipraseodymate_ready", "dipraseodymate_complete", "dipraseodymateLive", "dipraseodymateReady", "dipraseodymateComplete",
                 "tripraseodymate_live", "tripraseodymate_ready", "tripraseodymate_complete", "tripraseodymateLive", "tripraseodymateReady", "tripraseodymateComplete",
                 "tetrapraseodymate_live", "tetrapraseodymate_ready", "tetrapraseodymate_complete", "tetrapraseodymateLive", "tetrapraseodymateReady", "tetrapraseodymateComplete",
                 "pentapraseodymate_live", "pentapraseodymate_ready", "pentapraseodymate_complete", "pentapraseodymateLive", "pentapraseodymateReady", "pentapraseodymateComplete",
                 "perpraseodymate_live", "perpraseodymate_ready", "perpraseodymate_complete", "perpraseodymateLive", "perpraseodymateReady", "perpraseodymateComplete",
                 "praseodymates_live", "praseodymates_ready", "praseodymates_complete", "praseodymatesLive", "praseodymatesReady", "praseodymatesComplete",
                 "praseodymic_live", "praseodymic_ready", "praseodymic_complete", "praseodymicLive", "praseodymicReady", "praseodymicComplete",
                 "praseodymous_live", "praseodymous_ready", "praseodymous_complete", "praseodymousLive", "praseodymousReady", "praseodymousComplete",
                 "praseodymide_live", "praseodymide_ready", "praseodymide_complete", "praseodymideLive", "praseodymideReady", "praseodymideComplete",
                 "neodymate_live", "neodymate_ready", "neodymate_complete", "neodymateLive", "neodymateReady", "neodymateComplete",
                 "hydroneodymate_live", "hydroneodymate_ready", "hydroneodymate_complete", "hydroneodymateLive", "hydroneodymateReady", "hydroneodymateComplete",
                 "dineodymate_live", "dineodymate_ready", "dineodymate_complete", "dineodymateLive", "dineodymateReady", "dineodymateComplete",
                 "trineodymate_live", "trineodymate_ready", "trineodymate_complete", "trineodymateLive", "trineodymateReady", "trineodymateComplete",
                 "tetraneodymate_live", "tetraneodymate_ready", "tetraneodymate_complete", "tetraneodymateLive", "tetraneodymateReady", "tetraneodymateComplete",
                 "pentaneodymate_live", "pentaneodymate_ready", "pentaneodymate_complete", "pentaneodymateLive", "pentaneodymateReady", "pentaneodymateComplete",
                 "perneodymate_live", "perneodymate_ready", "perneodymate_complete", "perneodymateLive", "perneodymateReady", "perneodymateComplete",
                 "neodymates_live", "neodymates_ready", "neodymates_complete", "neodymatesLive", "neodymatesReady", "neodymatesComplete",
                 "neodymic_live", "neodymic_ready", "neodymic_complete", "neodymicLive", "neodymicReady", "neodymicComplete",
                 "neodymous_live", "neodymous_ready", "neodymous_complete", "neodymousLive", "neodymousReady", "neodymousComplete",
                 "neodymide_live", "neodymide_ready", "neodymide_complete", "neodymideLive", "neodymideReady", "neodymideComplete",
                 "promethate_live", "promethate_ready", "promethate_complete", "promethateLive", "promethateReady", "promethateComplete",
                 "hydropromethate_live", "hydropromethate_ready", "hydropromethate_complete", "hydropromethateLive", "hydropromethateReady", "hydropromethateComplete",
                 "dipromethate_live", "dipromethate_ready", "dipromethate_complete", "dipromethateLive", "dipromethateReady", "dipromethateComplete",
                 "tripromethate_live", "tripromethate_ready", "tripromethate_complete", "tripromethateLive", "tripromethateReady", "tripromethateComplete",
                 "tetrapromethate_live", "tetrapromethate_ready", "tetrapromethate_complete", "tetrapromethateLive", "tetrapromethateReady", "tetrapromethateComplete",
                 "pentapromethate_live", "pentapromethate_ready", "pentapromethate_complete", "pentapromethateLive", "pentapromethateReady", "pentapromethateComplete",
                 "perpromethate_live", "perpromethate_ready", "perpromethate_complete", "perpromethateLive", "perpromethateReady", "perpromethateComplete",
                 "promethates_live", "promethates_ready", "promethates_complete", "promethatesLive", "promethatesReady", "promethatesComplete",
                 "promethic_live", "promethic_ready", "promethic_complete", "promethicLive", "promethicReady", "promethicComplete",
                 "promethous_live", "promethous_ready", "promethous_complete", "promethousLive", "promethousReady", "promethousComplete",
                 "promethide_live", "promethide_ready", "promethide_complete", "promethideLive", "promethideReady", "promethideComplete",
                 "samariate_live", "samariate_ready", "samariate_complete", "samariateLive", "samariateReady", "samariateComplete",
                 "hydrosamariate_live", "hydrosamariate_ready", "hydrosamariate_complete", "hydrosamariateLive", "hydrosamariateReady", "hydrosamariateComplete",
                 "disamariate_live", "disamariate_ready", "disamariate_complete", "disamariateLive", "disamariateReady", "disamariateComplete",
                 "trisamariate_live", "trisamariate_ready", "trisamariate_complete", "trisamariateLive", "trisamariateReady", "trisamariateComplete",
                 "tetrasamariate_live", "tetrasamariate_ready", "tetrasamariate_complete", "tetrasamariateLive", "tetrasamariateReady", "tetrasamariateComplete",
                 "pentasamariate_live", "pentasamariate_ready", "pentasamariate_complete", "pentasamariateLive", "pentasamariateReady", "pentasamariateComplete",
                 "persamariate_live", "persamariate_ready", "persamariate_complete", "persamariateLive", "persamariateReady", "persamariateComplete",
                 "samariates_live", "samariates_ready", "samariates_complete", "samariatesLive", "samariatesReady", "samariatesComplete",
                 "samaric_live", "samaric_ready", "samaric_complete", "samaricLive", "samaricReady", "samaricComplete",
                 "samarous_live", "samarous_ready", "samarous_complete", "samarousLive", "samarousReady", "samarousComplete",
                 "samaride_live", "samaride_ready", "samaride_complete", "samarideLive", "samarideReady", "samarideComplete",
                 "europate_live", "europate_ready", "europate_complete", "europateLive", "europateReady", "europateComplete",
                 "hydroeuropate_live", "hydroeuropate_ready", "hydroeuropate_complete", "hydroeuropateLive", "hydroeuropateReady", "hydroeuropateComplete",
                 "dieuropate_live", "dieuropate_ready", "dieuropate_complete", "dieuropateLive", "dieuropateReady", "dieuropateComplete",
                 "trieuropate_live", "trieuropate_ready", "trieuropate_complete", "trieuropateLive", "trieuropateReady", "trieuropateComplete",
                 "tetraeuropate_live", "tetraeuropate_ready", "tetraeuropate_complete", "tetraeuropateLive", "tetraeuropateReady", "tetraeuropateComplete",
                 "pentaeuropate_live", "pentaeuropate_ready", "pentaeuropate_complete", "pentaeuropateLive", "pentaeuropateReady", "pentaeuropateComplete",
                 "pereuropate_live", "pereuropate_ready", "pereuropate_complete", "pereuropateLive", "pereuropateReady", "pereuropateComplete",
                 "europates_live", "europates_ready", "europates_complete", "europatesLive", "europatesReady", "europatesComplete",
                 "europic_live", "europic_ready", "europic_complete", "europicLive", "europicReady", "europicComplete",
                 "europous_live", "europous_ready", "europous_complete", "europousLive", "europousReady", "europousComplete",
                 "europide_live", "europide_ready", "europide_complete", "europideLive", "europideReady", "europideComplete",
                 "gadolate_live", "gadolate_ready", "gadolate_complete", "gadolateLive", "gadolateReady", "gadolateComplete",
                 "hydrogadolate_live", "hydrogadolate_ready", "hydrogadolate_complete", "hydrogadolateLive", "hydrogadolateReady", "hydrogadolateComplete",
                 "digadolate_live", "digadolate_ready", "digadolate_complete", "digadolateLive", "digadolateReady", "digadolateComplete",
                 "trigadolate_live", "trigadolate_ready", "trigadolate_complete", "trigadolateLive", "trigadolateReady", "trigadolateComplete",
                 "tetragadolate_live", "tetragadolate_ready", "tetragadolate_complete", "tetragadolateLive", "tetragadolateReady", "tetragadolateComplete",
                 "pentagadolate_live", "pentagadolate_ready", "pentagadolate_complete", "pentagadolateLive", "pentagadolateReady", "pentagadolateComplete",
                 "pergadolate_live", "pergadolate_ready", "pergadolate_complete", "pergadolateLive", "pergadolateReady", "pergadolateComplete",
                 "gadolates_live", "gadolates_ready", "gadolates_complete", "gadolatesLive", "gadolatesReady", "gadolatesComplete",
                 "gadolic_live", "gadolic_ready", "gadolic_complete", "gadolicLive", "gadolicReady", "gadolicComplete",
                 "gadolous_live", "gadolous_ready", "gadolous_complete", "gadolousLive", "gadolousReady", "gadolousComplete",
                 "gadolide_live", "gadolide_ready", "gadolide_complete", "gadolideLive", "gadolideReady", "gadolideComplete",
                 "terbate_live", "terbate_ready", "terbate_complete", "terbateLive", "terbateReady", "terbateComplete",
                 "hydroterbate_live", "hydroterbate_ready", "hydroterbate_complete", "hydroterbateLive", "hydroterbateReady", "hydroterbateComplete",
                 "diterbate_live", "diterbate_ready", "diterbate_complete", "diterbateLive", "diterbateReady", "diterbateComplete",
                 "triterbate_live", "triterbate_ready", "triterbate_complete", "triterbateLive", "triterbateReady", "triterbateComplete",
                 "tetraterbate_live", "tetraterbate_ready", "tetraterbate_complete", "tetraterbateLive", "tetraterbateReady", "tetraterbateComplete",
                 "pentaterbate_live", "pentaterbate_ready", "pentaterbate_complete", "pentaterbateLive", "pentaterbateReady", "pentaterbateComplete",
                 "perterbate_live", "perterbate_ready", "perterbate_complete", "perterbateLive", "perterbateReady", "perterbateComplete",
                 "terbates_live", "terbates_ready", "terbates_complete", "terbatesLive", "terbatesReady", "terbatesComplete",
                 "terbic_live", "terbic_ready", "terbic_complete", "terbicLive", "terbicReady", "terbicComplete",
                 "terbous_live", "terbous_ready", "terbous_complete", "terbousLive", "terbousReady", "terbousComplete",
                 "terbide_live", "terbide_ready", "terbide_complete", "terbideLive", "terbideReady", "terbideComplete",
                 "dysprosate_live", "dysprosate_ready", "dysprosate_complete", "dysprosateLive", "dysprosateReady", "dysprosateComplete",
                 "hydrodysprosate_live", "hydrodysprosate_ready", "hydrodysprosate_complete", "hydrodysprosateLive", "hydrodysprosateReady", "hydrodysprosateComplete",
                 "didysprosate_live", "didysprosate_ready", "didysprosate_complete", "didysprosateLive", "didysprosateReady", "didysprosateComplete",
                 "tridysprosate_live", "tridysprosate_ready", "tridysprosate_complete", "tridysprosateLive", "tridysprosateReady", "tridysprosateComplete",
                 "tetradysprosate_live", "tetradysprosate_ready", "tetradysprosate_complete", "tetradysprosateLive", "tetradysprosateReady", "tetradysprosateComplete",
                 "pentadysprosate_live", "pentadysprosate_ready", "pentadysprosate_complete", "pentadysprosateLive", "pentadysprosateReady", "pentadysprosateComplete",
                 "perdysprosate_live", "perdysprosate_ready", "perdysprosate_complete", "perdysprosateLive", "perdysprosateReady", "perdysprosateComplete",
                 "dysprosates_live", "dysprosates_ready", "dysprosates_complete", "dysprosatesLive", "dysprosatesReady", "dysprosatesComplete",
                 "dysprosic_live", "dysprosic_ready", "dysprosic_complete", "dysprosicLive", "dysprosicReady", "dysprosicComplete",
                 "dysprosous_live", "dysprosous_ready", "dysprosous_complete", "dysprosousLive", "dysprosousReady", "dysprosousComplete",
                 "dysproside_live", "dysproside_ready", "dysproside_complete", "dysprosideLive", "dysprosideReady", "dysprosideComplete",
                 "holmate_live", "holmate_ready", "holmate_complete", "holmateLive", "holmateReady", "holmateComplete",
                 "hydroholmate_live", "hydroholmate_ready", "hydroholmate_complete", "hydroholmateLive", "hydroholmateReady", "hydroholmateComplete",
                 "diholmate_live", "diholmate_ready", "diholmate_complete", "diholmateLive", "diholmateReady", "diholmateComplete",
                 "triholmate_live", "triholmate_ready", "triholmate_complete", "triholmateLive", "triholmateReady", "triholmateComplete",
                 "tetraholmate_live", "tetraholmate_ready", "tetraholmate_complete", "tetraholmateLive", "tetraholmateReady", "tetraholmateComplete",
                 "pentaholmate_live", "pentaholmate_ready", "pentaholmate_complete", "pentaholmateLive", "pentaholmateReady", "pentaholmateComplete",
                 "perholmate_live", "perholmate_ready", "perholmate_complete", "perholmateLive", "perholmateReady", "perholmateComplete",
                 "holmates_live", "holmates_ready", "holmates_complete", "holmatesLive", "holmatesReady", "holmatesComplete",
                 "holmic_live", "holmic_ready", "holmic_complete", "holmicLive", "holmicReady", "holmicComplete",
                 "holmous_live", "holmous_ready", "holmous_complete", "holmousLive", "holmousReady", "holmousComplete",
                 "holmide_live", "holmide_ready", "holmide_complete", "holmideLive", "holmideReady", "holmideComplete",
                 "erbate_live", "erbate_ready", "erbate_complete", "erbateLive", "erbateReady", "erbateComplete",
                 "hydroerbate_live", "hydroerbate_ready", "hydroerbate_complete", "hydroerbateLive", "hydroerbateReady", "hydroerbateComplete",
                 "dierbate_live", "dierbate_ready", "dierbate_complete", "dierbateLive", "dierbateReady", "dierbateComplete",
                 "trierbate_live", "trierbate_ready", "trierbate_complete", "trierbateLive", "trierbateReady", "trierbateComplete",
                 "tetraerbate_live", "tetraerbate_ready", "tetraerbate_complete", "tetraerbateLive", "tetraerbateReady", "tetraerbateComplete",
                 "pentaerbate_live", "pentaerbate_ready", "pentaerbate_complete", "pentaerbateLive", "pentaerbateReady", "pentaerbateComplete",
                 "pererbate_live", "pererbate_ready", "pererbate_complete", "pererbateLive", "pererbateReady", "pererbateComplete",
                 "erbates_live", "erbates_ready", "erbates_complete", "erbatesLive", "erbatesReady", "erbatesComplete",
                 "erbic_live", "erbic_ready", "erbic_complete", "erbicLive", "erbicReady", "erbicComplete",
                 "erbous_live", "erbous_ready", "erbous_complete", "erbousLive", "erbousReady", "erbousComplete",
                 "erbide_live", "erbide_ready", "erbide_complete", "erbideLive", "erbideReady", "erbideComplete",
                 "thulate_live", "thulate_ready", "thulate_complete", "thulateLive", "thulateReady", "thulateComplete",
                 "hydrothulate_live", "hydrothulate_ready", "hydrothulate_complete", "hydrothulateLive", "hydrothulateReady", "hydrothulateComplete",
                 "dithulate_live", "dithulate_ready", "dithulate_complete", "dithulateLive", "dithulateReady", "dithulateComplete",
                 "trithulate_live", "trithulate_ready", "trithulate_complete", "trithulateLive", "trithulateReady", "trithulateComplete",
                 "tetrathulate_live", "tetrathulate_ready", "tetrathulate_complete", "tetrathulateLive", "tetrathulateReady", "tetrathulateComplete",
                 "pentathulate_live", "pentathulate_ready", "pentathulate_complete", "pentathulateLive", "pentathulateReady", "pentathulateComplete",
                 "perthulate_live", "perthulate_ready", "perthulate_complete", "perthulateLive", "perthulateReady", "perthulateComplete",
                 "thulates_live", "thulates_ready", "thulates_complete", "thulatesLive", "thulatesReady", "thulatesComplete",
                 "thulic_live", "thulic_ready", "thulic_complete", "thulicLive", "thulicReady", "thulicComplete",
                 "thulous_live", "thulous_ready", "thulous_complete", "thulousLive", "thulousReady", "thulousComplete",
                 "thulide_live", "thulide_ready", "thulide_complete", "thulideLive", "thulideReady", "thulideComplete",
                 "ytterbate_live", "ytterbate_ready", "ytterbate_complete", "ytterbateLive", "ytterbateReady", "ytterbateComplete",
                 "hydroytterbate_live", "hydroytterbate_ready", "hydroytterbate_complete", "hydroytterbateLive", "hydroytterbateReady", "hydroytterbateComplete",
                 "ditytterbate_live", "ditytterbate_ready", "ditytterbate_complete", "ditytterbateLive", "ditytterbateReady", "ditytterbateComplete",
                 "tritytterbate_live", "tritytterbate_ready", "tritytterbate_complete", "tritytterbateLive", "tritytterbateReady", "tritytterbateComplete",
                 "tetraytterbate_live", "tetraytterbate_ready", "tetraytterbate_complete", "tetraytterbateLive", "tetraytterbateReady", "tetraytterbateComplete",
                 "pentaytterbate_live", "pentaytterbate_ready", "pentaytterbate_complete", "pentaytterbateLive", "pentaytterbateReady", "pentaytterbateComplete",
                 "perytterbate_live", "perytterbate_ready", "perytterbate_complete", "perytterbateLive", "perytterbateReady", "perytterbateComplete",
                 "ytterbates_live", "ytterbates_ready", "ytterbates_complete", "ytterbatesLive", "ytterbatesReady", "ytterbatesComplete",
                 "ytterbic_live", "ytterbic_ready", "ytterbic_complete", "ytterbicLive", "ytterbicReady", "ytterbicComplete",
                 "ytterbous_live", "ytterbous_ready", "ytterbous_complete", "ytterbousLive", "ytterbousReady", "ytterbousComplete",
                 "ytterbide_live", "ytterbide_ready", "ytterbide_complete", "ytterbideLive", "ytterbideReady", "ytterbideComplete",
                 "lutetate_live", "lutetate_ready", "lutetate_complete", "lutetateLive", "lutetateReady", "lutetateComplete",
                 "hydrolutetate_live", "hydrolutetate_ready", "hydrolutetate_complete", "hydrolutetateLive", "hydrolutetateReady", "hydrolutetateComplete",
                 "dilutetate_live", "dilutetate_ready", "dilutetate_complete", "dilutetateLive", "dilutetateReady", "dilutetateComplete",
                 "trilutetate_live", "trilutetate_ready", "trilutetate_complete", "trilutetateLive", "trilutetateReady", "trilutetateComplete",
                 "tetralutetate_live", "tetralutetate_ready", "tetralutetate_complete", "tetralutetateLive", "tetralutetateReady", "tetralutetateComplete",
                 "pentalutetate_live", "pentalutetate_ready", "pentalutetate_complete", "pentalutetateLive", "pentalutetateReady", "pentalutetateComplete",
                 "perlutetate_live", "perlutetate_ready", "perlutetate_complete", "perlutetateLive", "perlutetateReady", "perlutetateComplete",
                 "lutetates_live", "lutetates_ready", "lutetates_complete", "lutetatesLive", "lutetatesReady", "lutetatesComplete",
                 "lutetic_live", "lutetic_ready", "lutetic_complete", "luteticLive", "luteticReady", "luteticComplete",
                 "lutetous_live", "lutetous_ready", "lutetous_complete", "lutetousLive", "lutetousReady", "lutetousComplete",
                 "lutetide_live", "lutetide_ready", "lutetide_complete", "lutetideLive", "lutetideReady", "lutetideComplete",
                 "polonate_live", "polonate_ready", "polonate_complete", "polonateLive", "polonateReady", "polonateComplete",
                 "hydropolonate_live", "hydropolonate_ready", "hydropolonate_complete", "hydropolonateLive", "hydropolonateReady", "hydropolonateComplete",
                 "dipolonate_live", "dipolonate_ready", "dipolonate_complete", "dipolonateLive", "dipolonateReady", "dipolonateComplete",
                 "tripolonate_live", "tripolonate_ready", "tripolonate_complete", "tripolonateLive", "tripolonateReady", "tripolonateComplete",
                 "tetrapolonate_live", "tetrapolonate_ready", "tetrapolonate_complete", "tetrapolonateLive", "tetrapolonateReady", "tetrapolonateComplete",
                 "pentapolonate_live", "pentapolonate_ready", "pentapolonate_complete", "pentapolonateLive", "pentapolonateReady", "pentapolonateComplete",
                 "perpolonate_live", "perpolonate_ready", "perpolonate_complete", "perpolonateLive", "perpolonateReady", "perpolonateComplete",
                 "polonates_live", "polonates_ready", "polonates_complete", "polonatesLive", "polonatesReady", "polonatesComplete",
                 "polonic_live", "polonic_ready", "polonic_complete", "polonicLive", "polonicReady", "polonicComplete",
                 "polonous_live", "polonous_ready", "polonous_complete", "polonousLive", "polonousReady", "polonousComplete",
                 "polonide_live", "polonide_ready", "polonide_complete", "polonideLive", "polonideReady", "polonideComplete",
                 "astate_live", "astate_ready", "astate_complete", "astateLive", "astateReady", "astateComplete",
                 "hydroastate_live", "hydroastate_ready", "hydroastate_complete", "hydroastateLive", "hydroastateReady", "hydroastateComplete",
                 "diastate_live", "diastate_ready", "diastate_complete", "diastateLive", "diastateReady", "diastateComplete",
                 "triastate_live", "triastate_ready", "triastate_complete", "triastateLive", "triastateReady", "triastateComplete",
                 "tetraastate_live", "tetraastate_ready", "tetraastate_complete", "tetraastateLive", "tetraastateReady", "tetraastateComplete",
                 "pentaastate_live", "pentaastate_ready", "pentaastate_complete", "pentaastateLive", "pentaastateReady", "pentaastateComplete",
                 "perastate_live", "perastate_ready", "perastate_complete", "perastateLive", "perastateReady", "perastateComplete",
                 "astates_live", "astates_ready", "astates_complete", "astatesLive", "astatesReady", "astatesComplete",
                 "astatic_live", "astatic_ready", "astatic_complete", "astaticLive", "astaticReady", "astaticComplete",
                 "astatous_live", "astatous_ready", "astatous_complete", "astatousLive", "astatousReady", "astatousComplete",
                 "astatide_live", "astatide_ready", "astatide_complete", "astatideLive", "astatideReady", "astatideComplete",
                 "radonate_live", "radonate_ready", "radonate_complete", "radonateLive", "radonateReady", "radonateComplete",
                 "hydroradonate_live", "hydroradonate_ready", "hydroradonate_complete", "hydroradonateLive", "hydroradonateReady", "hydroradonateComplete",
                 "diradonate_live", "diradonate_ready", "diradonate_complete", "diradonateLive", "diradonateReady", "diradonateComplete",
                 "triradonate_live", "triradonate_ready", "triradonate_complete", "triradonateLive", "triradonateReady", "triradonateComplete",
                 "tetraradonate_live", "tetraradonate_ready", "tetraradonate_complete", "tetraradonateLive", "tetraradonateReady", "tetraradonateComplete",
                 "pentaradonate_live", "pentaradonate_ready", "pentaradonate_complete", "pentaradonateLive", "pentaradonateReady", "pentaradonateComplete",
                 "perradonate_live", "perradonate_ready", "perradonate_complete", "perradonateLive", "perradonateReady", "perradonateComplete",
                 "radonates_live", "radonates_ready", "radonates_complete", "radonatesLive", "radonatesReady", "radonatesComplete",
                 "radonic_live", "radonic_ready", "radonic_complete", "radonicLive", "radonicReady", "radonicComplete",
                 "radonous_live", "radonous_ready", "radonous_complete", "radonousLive", "radonousReady", "radonousComplete",
                 "radonide_live", "radonide_ready", "radonide_complete", "radonideLive", "radonideReady", "radonideComplete",
                 "orbitReady", "orbitComplete", "permanent_live", "irreversible_live",
                 "final_state", "steady_state", "quantum_ready", "void_ready",
                 "permanent_ready", "permanentLive", "irreversibleLive", "finalState",
                 "steadyState", "quantumReady", "voidReady", "permanentReady",
                 "claim", "claims", "claims2",
                 "meta", "metadata", "provenance", "status"):
        raw, raised = _safe_getattr(context, attr)
        if raised:
            findings.append(f"bad_input: context.{attr}")
        elif (_is_claimed_key(attr)
              and _claimed_truthy(raw)) or _claimed_live(raw):
            if "gateway_claimed_live_unproven" not in findings:
                findings.append("gateway_claimed_live_unproven")
    return findings


def _gateway_doors(gateway: Any) -> tuple[dict[str, bool], list[str]]:
    doors: dict[str, bool] = {}
    errors: list[str] = []
    for name in GATEWAY_VERDICT_DOORS:
        value, raised = _safe_getattr(gateway, name)
        if raised:
            errors.append(f"bad_input: gateway.{name}")
            doors[name] = False
        elif value is not None and not callable(value):
            errors.append(f"bad_input: gateway.{name}")
            doors[name] = False
        else:
            doors[name] = callable(value)
    return doors, errors


def gateway_attachment(context: Any = None, gateway: Any = None, *,
                       expected_build: str = "",
                       env: Mapping[str, str] | None = None,
                       ) -> dict[str, Any]:
    """Non-running current gateway attachment report.

    Proves which verdict doors are wired and whether the process
    build identity exact-matches ``expected_build`` without
    invoking any door (a send is live traffic, not a check).
    Garbage/secret expected builds and raising properties are
    named ``bad_input`` findings; values are never echoed.
    ``ready`` requires every door, no wiring errors, a configured
    build identity, and an exact match when one is expected.
    No proven exact demand names ``owed`` (ready alone never
    proves the demanded head) and a context claiming
    live/green/ready is ``gateway_claimed_live_unproven``.
    """
    environ = os.environ if env is None else env
    errors: list[str] = []
    source = "explicit" if gateway is not None else "none"
    resolved = gateway
    if resolved is None and context is not None:
        resolved, raised = _safe_getattr(context, "gateway")
        if raised:
            errors.append("bad_input: context.gateway")
            resolved = None
        elif resolved is not None:
            source = "context.gateway"
    if resolved is not None and isinstance(
            resolved, (str, bytes, bytearray, Mapping, list, tuple, set)):
        errors.append("bad_input: gateway")
        resolved = None
        source = "none"
    doors, door_errors = _gateway_doors(resolved) \
        if resolved is not None else (
            {name: False for name in GATEWAY_VERDICT_DOORS}, [])
    errors.extend(door_errors)
    identity = build_identity(context, environ) \
        if context is not None else build_identity(None, environ)
    findings: list[str] = list(errors)
    findings.extend(identity["build_identity_findings"])
    findings.extend(_claimed_live_findings(context))
    if identity["build_identity_status"] == "configured" \
            and not _clean_expected_build(
                str(identity.get("version") or "")):
        # A prefix/package token is a configured label, never
        # exact-head proof: ready must not mint on it.
        findings.append("bad_input: build_identity")
    expected = str(expected_build or "").strip()
    build_match: bool | None = None
    if expected:
        if not _clean_expected_build(expected):
            findings.append("bad_input: expected_build")
            build_match = False
        elif identity["build_identity_status"] != "configured":
            findings.append(
                "build_" + identity["build_identity_status"])
            build_match = False
        elif identity.get("version") != expected:
            findings.append("build_mismatch")
            build_match = False
        else:
            build_match = True
    owed: list[str] = []
    if build_match is not True:
        owed.append("exact_build_sha_demand_owed")
        if identity["build_identity_status"] == "unconfigured":
            owed.append("build_sha_unconfigured_owed")
    missing = sorted(name for name, wired in doors.items()
                     if not wired)
    ready = bool(resolved is not None and not missing
                 and not findings
                 and identity["build_identity_status"] == "configured"
                 and build_match is not False)
    return {
        "ok": ready,
        "verdict": "ready" if ready else "incomplete",
        "gateway_present": resolved is not None,
        "gateway_source": source,
        "doors": doors,
        "doors_wired": sorted(name for name, wired in doors.items()
                               if wired),
        "missing_doors": missing,
        "wiring_errors": errors,
        "findings": findings,
        "build_identity_status": identity["build_identity_status"],
        "build_source": identity["build_source"],
        "build_match": build_match,
        "owed": owed,
        "live_allowed": False,
        "green": False,
        "live_claim": "not_attested_here",
    }


def attach_gateway(context: Any, gateway: Any, *,
                   expected_build: str = "",
                   env: Mapping[str, str] | None = None,
                   ) -> dict[str, Any]:
    """Operator entry: attach a late-paired gateway, exact-build.

    Validates everything before mutating ``context.gateway``:
    garbage/secret gateway, non-callable or raising verdict door,
    and missing/garbage/mismatched/unconfigured expected build
    all refuse ``bad_input``/named findings with no echo and no
    mutation (the previous gateway stays attached).  Partial
    door sets attach and report ``incomplete`` — named, never
    minted ready.  No door is invoked.
    """
    environ = os.environ if env is None else env

    def refused(findings: list[str]) -> dict[str, Any]:
        report = gateway_attachment(
            context, expected_build=expected_build, env=environ)
        report.update({"ok": False, "verdict": "refused",
                       "attached": False, "findings": findings})
        return report

    if context is None:
        return refused(["bad_input: context"])
    if gateway is None or isinstance(
            gateway, (str, bytes, bytearray, Mapping, list, tuple, set)):
        return refused(["bad_input: gateway"])
    expected = str(expected_build or "").strip()
    if not expected or not _clean_expected_build(expected):
        return refused(["bad_input: expected_build"])
    identity = build_identity(context, environ)
    if identity["build_identity_findings"]:
        return refused(list(identity["build_identity_findings"]))
    if identity["build_identity_status"] != "configured":
        return refused(
            ["build_" + identity["build_identity_status"]])
    if identity.get("version") != expected:
        return refused(["build_mismatch"])
    claimed = _claimed_live_findings(context)
    if claimed:
        return refused(claimed)
    _doors, door_errors = _gateway_doors(gateway)
    if door_errors:
        return refused(door_errors)
    previous, raised = _safe_getattr(context, "gateway")
    if raised:
        return refused(["bad_input: context.gateway"])
    try:
        context.gateway = gateway
    except Exception:  # noqa: BLE001 - named, value never echoed
        try:
            context.gateway = previous
        except Exception:  # noqa: BLE001 - best-effort restore
            pass
        return refused(["bad_input: context.gateway"])
    report = gateway_attachment(
        context, expected_build=expected, env=environ)
    report["attached"] = True
    return report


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

    send, raised = _safe_getattr(gateway, "send")
    if raised or not callable(send):
        raise ValueError("bad_input: gateway.send")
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
        if gateway is not None:
            return gateway
        resolved, raised = _safe_getattr(context, "gateway")
        return None if raised else resolved

    def _senders() -> dict[str, Any]:
        resolved = _gateway()
        senders: dict[str, Any] = {}
        send, raised = _safe_getattr(resolved, "send") \
            if resolved is not None else (None, False)
        if resolved is not None and not raised and callable(send):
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
        _attachment = gateway_attachment(
            context, gateway=_gateway(), env=environ)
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
                # presence only, never a live claim.  Raising or
                # non-callable doors are named wiring errors.
                "gateway_verdict_doors": _attachment["doors_wired"],
                "gateway_missing_doors": _attachment["missing_doors"],
                "gateway_ready": _attachment["ok"],
                "gateway_owed": _attachment["owed"],
                "gateway_findings": _attachment["findings"],
                "gateway_wiring_errors": _attachment["wiring_errors"],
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
