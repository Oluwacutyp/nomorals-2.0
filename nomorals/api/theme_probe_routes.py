"""Deployment probe endpoint: rotating themes/design (Wave 34).

``POST /probe/themes-design`` — the deployment side of the
themes/design live proof (Neon Empire / Royal Ledger / Lagos Pop
rotating, fonts, cards, buttons render/tap on WhatsApp + Telegram;
checklist ``docs/WAVE34_THEMES_LIVE_PROOF.md``, campaign script
``scripts/probe_themes_design.py``).  Sibling of the wave-31/32
sparks/buttons/start-bot endpoints and held to the same honesty
contract: registering this endpoint proves nothing live, an
unconfigured deployment answers **503** and says what is missing,
and no ack shape here can launder a fake-transport shape pass
into a live claim.

Contract:

* Body ``{"probe": "themes-design", "themes": ["neon", "royal",
  "lagos_pop"], "platforms": ["whatsapp", "telegram"],
  "dark": null, "idempotency_key": "...", "timeout_s": 90}`` —
  themes/platforms default to all three families on both
  platforms; ``dark`` null wears each family's default variant.
  Unknown fields/themes/platforms are 400: this surface can never
  become a general send-anything endpoint, and destinations are
  deployment env only (``theme_probe_runners``), never body input.
* Ack is counts/flags/hashes only (extra runner fields are
  dropped, so a chat id or card body a runner returns cannot ride
  out): ``themes_rendered, platforms_rendered, cells_total/ok,
  fonts/cards/buttons/wcag/rotation_ok, sent, taps_dispatched,
  duplicate_dispatches, renders, routes, today_theme,
  next_change, families_covered, block_repeats, gaps,
  evidence_sha256, fake, live``.
* ``ok`` is computed here, not trusted from the runner: every
  cell checked, every card sent, render ``native`` on every
  requested platform (numbered/text fallback acks ``ok=false`` —
  the fallback working is not buttons working), a tap dispatched
  per cell, zero duplicate dispatches, rotation covering all
  three families with no block repeat — **and** ``live=true,
  fake=false``.  A fake-transport ack is relayed faithfully with
  ``ok=false, error_code=fake_transport_not_live``.
* Auth: never public.  Owner bearer, or the dedicated
  ``LIVE_PROOF_THEMES_BEARER`` installed as scoped principal
  ``probe-themes`` (``social.dm`` + ``social.post``); the handler
  checks the principal name, so another probe's bearer or a
  general social principal is refused 403.
* Exactly-once: ``idempotency_key`` dedupes (bounded cache, 1h
  TTL; a same-key retry replays the verdict instead of re-sending
  cards at Stephanie), one in-flight run (concurrent = 409), and
  a minimum interval between executed runs
  (``NM_PROBE_MIN_INTERVAL_S``, default 5s, 0 disables; deduped
  replays bypass it).
* Honest failures, secret-free: 400 invalid request, 403 wrong
  principal, 409 in flight, 429 too soon, **503 runner not wired
  / unconfigured** (missing env/seam names only, nothing sent),
  502 runner exception or malformed/incoherent ack (exception
  type / field name only, no counts invented, delivery unknown).
  An executed probe whose outcome failed is 200 ``ok=false`` with
  a named ``error_code``; the campaign script re-checks every
  field itself and mints nothing on any of these.

Runner seam: explicit ``runner=`` kwarg, else
``themes_probe`` / ``deployment_themes_probe`` / ``probe_themes``
/ ``design_themes_probe`` on the context or its
``partner_runtime`` / ``runtime`` (resolved per request), else a
runner built from deployment env by
:func:`theme_probe_runners.build_theme_probe_runner`.  Runner
contract: ``runner(request, timeout_s) -> mapping`` with the ack
fields above; raising ``ThemeProbeUnconfigured`` pre-send is the
503 path.  Integrator wiring (one call beside
``register_probe_routes`` in ``api/server``) is deliberately not
done here — this builder owns probe/design files only.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any

from ..core.policy import Capability
from ..designux.identity import THEME_NAMES, THEME_PICK
from ..designux.live_proof import THEME_PROBE_PLATFORMS
from .theme_probe_runners import ThemeProbeUnconfigured, build_theme_probe_runner

__all__ = ["THEME_PROBE_SPEC", "ThemeProbeState",
           "register_theme_probe_routes"]

SCHEMA = "nomorals.probe/v1"
PROBE_NAME = "themes-design"

THEME_PROBE_SPEC: dict[str, Any] = {
    "path": "/probe/themes-design",
    "probe": PROBE_NAME,
    "bearer_env": "LIVE_PROOF_THEMES_BEARER",
    "principal": "probe-themes",
    "capabilities": (Capability.SOCIAL_DM, Capability.SOCIAL_POST),
    "runner_attrs": ("themes_probe", "deployment_themes_probe",
                     "probe_themes", "design_themes_probe"),
    "themes": list(THEME_NAMES),
    "platforms": list(THEME_PROBE_PLATFORMS),
}

_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_HASH_RE = re.compile(r"^[0-9a-f]{64}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_RENDERS = ("native", "numbered", "text", "unknown")
_ROUTES = {
    "whatsapp": ("baileys", "whatsmeow", "cloud"),
    "telegram": ("telegram-bot", "telegram-userbot", "mtproto"),
}
_DEFAULT_TIMEOUT_S = 90.0   # six cards + six human taps
_MAX_TIMEOUT_S = 300.0
_DEDUPE_TTL_S = 3600.0
_DEDUPE_MAX = 128


def _min_interval_s(env: Mapping[str, str]) -> float:
    try:
        return max(0.0, float(env.get("NM_PROBE_MIN_INTERVAL_S", "5")
                              or 0))
    except (TypeError, ValueError):
        return 5.0


class _Malformed(Exception):
    """Runner ack missing/invalid field; field name only."""

    def __init__(self, field: str) -> None:
        super().__init__(field)
        self.field = field


class ThemeProbeState:
    """Dedupe/in-flight/record state; counts and hashes only."""

    def __init__(self, *, clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._wall = wall
        self.lock = threading.Lock()
        self._in_flight = False
        self._last_run: float | None = None
        self._completed: dict[str, tuple[float, int, dict]] = {}
        self.records: list[dict[str, Any]] = []

    def claim(self, dedupe_key: str, min_interval_s: float):
        now = self._clock()
        with self.lock:
            if dedupe_key:
                entry = self._completed.get(dedupe_key)
                if entry is not None:
                    finished, status, ack = entry
                    if now - finished <= _DEDUPE_TTL_S:
                        return "deduped", (status, dict(ack))
                    del self._completed[dedupe_key]
            if self._in_flight:
                return "in_flight", None
            if (min_interval_s > 0 and self._last_run is not None
                    and now - self._last_run < min_interval_s):
                return "too_soon", round(
                    min_interval_s - (now - self._last_run), 3)
            self._in_flight = True
            return "run", None

    def finish(self, dedupe_key: str, status: int, ack: Mapping,
               *, executed: bool) -> None:
        now = self._clock()
        with self.lock:
            self._in_flight = False
            if executed:
                self._last_run = now
                self.records.append({
                    "probe": PROBE_NAME,
                    "checked_at": self._wall(),
                    "status": status,
                    "ok": ack.get("ok") is True,
                    "fake": ack.get("fake") is True,
                    "live": ack.get("live") is True,
                    "error_code": str(ack.get("error_code") or ""),
                    "dedupe_key_sha256": (
                        hashlib.sha256(dedupe_key.encode()).hexdigest()
                        if dedupe_key else ""),
                    "cells_total": ack.get("cells_total"),
                    "cells_ok": ack.get("cells_ok"),
                    "sent": ack.get("sent"),
                    "taps_dispatched": ack.get("taps_dispatched"),
                })
                del self.records[:-64]
            if dedupe_key:
                self._completed[dedupe_key] = (now, status, dict(ack))
                while len(self._completed) > _DEDUPE_MAX:
                    oldest = min(self._completed,
                                 key=lambda k: self._completed[k][0])
                    del self._completed[oldest]

    def abandon(self) -> None:
        with self.lock:
            self._in_flight = False


# ── runner-ack normalisation (whitelist; ok recomputed) ──────────

def _field(result: Any, name: str, default: Any = None) -> Any:
    if isinstance(result, Mapping):
        return result.get(name, default)
    return getattr(result, name, default)


def _req_bool(result: Any, name: str) -> bool:
    value = _field(result, name)
    if not isinstance(value, bool):
        raise _Malformed(name)
    return value


def _req_int(result: Any, name: str) -> int:
    value = _field(result, name)
    if not isinstance(value, int) or isinstance(value, bool) \
            or value < 0:
        raise _Malformed(name)
    return value


def _req_str_list(result: Any, name: str,
                  allowed: tuple[str, ...]) -> list[str]:
    value = _field(result, name)
    if not isinstance(value, (list, tuple)) \
            or any(v not in allowed for v in value) \
            or len(set(value)) != len(value):
        raise _Malformed(name)
    return sorted(value)


def _ack(result: Any, request: Mapping[str, Any],
         latency_ms: float) -> dict[str, Any]:
    themes_req = list(request["themes"])
    platforms_req = list(request["platforms"])
    fake = _req_bool(result, "fake")
    live = _req_bool(result, "live")
    if fake and live:
        raise _Malformed("live")
    themes = _req_str_list(result, "themes_rendered", THEME_NAMES)
    platforms = _req_str_list(result, "platforms_rendered",
                              THEME_PROBE_PLATFORMS)
    cells_total = _req_int(result, "cells_total")
    cells_ok = _req_int(result, "cells_ok")
    sent = _req_int(result, "sent")
    taps = _req_int(result, "taps_dispatched")
    dup = _req_int(result, "duplicate_dispatches")
    block_repeats = _req_int(result, "block_repeats")
    flags = {name: _req_bool(result, name) for name in (
        "fonts_ok", "cards_ok", "buttons_ok", "wcag_ok",
        "rotation_ok")}
    families = _req_str_list(result, "families_covered", THEME_NAMES)
    today = _field(result, "today_theme")
    if today not in THEME_NAMES:
        raise _Malformed("today_theme")
    next_change = _field(result, "next_change")
    if not isinstance(next_change, str) \
            or not _DATE_RE.match(next_change):
        raise _Malformed("next_change")
    evidence = _field(result, "evidence_sha256")
    if not isinstance(evidence, str) or not _HASH_RE.match(evidence):
        raise _Malformed("evidence_sha256")
    renders_raw = _field(result, "renders") or {}
    routes_raw = _field(result, "routes") or {}
    if not isinstance(renders_raw, Mapping) \
            or not isinstance(routes_raw, Mapping):
        raise _Malformed("renders")
    renders: dict[str, str] = {}
    routes: dict[str, str] = {}
    for platform in platforms_req:
        render = renders_raw.get(platform, "unknown" if live
                                 else "fake")
        if live and render not in _RENDERS:
            raise _Malformed("renders")
        renders[platform] = render if live else "fake"
        route = str(routes_raw.get(platform) or "")
        # Only a recognised route for that platform rides out.
        routes[platform] = route if route in _ROUTES[platform] else ""
    gaps_raw = _field(result, "gaps") or []
    gaps = [str(g)[:160] for g in gaps_raw
            if isinstance(g, str)][:8] \
        if isinstance(gaps_raw, (list, tuple)) else []
    expected_cells = len(themes_req) * len(platforms_req)
    if cells_total != expected_cells or cells_ok > cells_total \
            or sent > cells_total or taps > sent:
        raise _Malformed("cells_total")
    if themes != sorted(themes_req) \
            or platforms != sorted(platforms_req):
        raise _Malformed("themes_rendered")
    native = all(renders[p] == "native" for p in platforms_req)
    route_known = all(routes[p] for p in platforms_req)
    ok = bool(live and not fake and cells_ok == cells_total
              and all(flags.values()) and sent == cells_total
              and taps == cells_total and dup == 0 and native
              and route_known and block_repeats == 0
              and set(families) >= set(THEME_NAMES))
    ack: dict[str, Any] = {
        "ok": ok, "probe": PROBE_NAME, "schema": SCHEMA,
        "fake": fake, "live": live, "status": THEME_PICK,
        "pick": "rotate",
        "themes_rendered": themes,
        "platforms_rendered": platforms,
        "cells_total": cells_total, "cells_ok": cells_ok,
        **flags,
        "sent": sent, "taps_dispatched": taps,
        "duplicate_dispatches": dup,
        "renders": renders, "routes": routes,
        "today_theme": today, "next_change": next_change,
        "families_covered": families,
        "block_repeats": block_repeats,
        "gaps": gaps, "evidence_sha256": evidence,
        "deduped": False,
        "latency_ms": round(latency_ms, 1),
    }
    if not ok:
        ack["error_code"] = (
            "fake_transport_not_live" if fake or not live else
            "cells_not_ok" if cells_ok != cells_total else
            "checks_failed" if not all(flags.values()) else
            "not_sent" if sent != cells_total else
            "render_not_native" if not native else
            "route_unknown" if not route_known else
            "tap_not_received" if taps != cells_total else
            "duplicate_dispatches" if dup else
            "rotation_incomplete")
    return ack


def _failure(error_code: str, detail: str,
             **extra: Any) -> dict[str, Any]:
    return {"ok": False, "probe": PROBE_NAME, "schema": SCHEMA,
            "error_code": error_code, "error": detail,
            "deduped": False, **extra}


# ── auth + registration ──────────────────────────────────────────

def _install_bearer(server: Any, env: Mapping[str, str]) -> bool:
    """Install LIVE_PROOF_THEMES_BEARER as scoped principal
    ``probe-themes``.  Returns configured-ness (boolean only).
    Merges with an existing probe-* principal on the same value
    (reuse explicit in the name); never hijacks an operator
    principal — the handler's name check refuses it instead."""
    from ..core.policy import CapabilitySet
    from .server import Principal

    token = str(env.get(THEME_PROBE_SPEC["bearer_env"], "")
                or "").strip()
    if not token:
        return False
    owner_token = str(getattr(server, "token", "") or "")
    if owner_token and hmac.compare_digest(token, owner_token):
        return True
    principals = getattr(server, "principals", None)
    if not isinstance(principals, dict):
        return True
    grant = CapabilitySet.of(*THEME_PROBE_SPEC["capabilities"])
    existing = principals.get(token)
    if existing is None:
        principals[token] = Principal(
            name=THEME_PROBE_SPEC["principal"], grant=grant)
    elif all(part.startswith("probe-")
             for part in existing.name.split("+")):
        names = existing.name.split("+")
        if THEME_PROBE_SPEC["principal"] not in names:
            existing.name = "+".join(
                sorted([*names, THEME_PROBE_SPEC["principal"]]))
        existing.grant = existing.grant.union(grant)
    return True


def _runner_from_context(context: Any) -> Callable | None:
    for holder in (context, getattr(context, "partner_runtime", None),
                   getattr(context, "runtime", None)):
        if holder is None:
            continue
        for attr in THEME_PROBE_SPEC["runner_attrs"]:
            runner = getattr(holder, attr, None)
            if callable(runner):
                return runner
    return None


def register_theme_probe_routes(
        server: Any, context: Any, *,
        runner: Callable[..., Any] | None = None,
        env: Mapping[str, str] | None = None,
        state: ThemeProbeState | None = None) -> Any:
    """Register ``POST /probe/themes-design`` (idempotent).

    Runner resolution per request: explicit ``runner=`` > context
    attrs > env-built deployment runner.  No runner at all (or a
    runner raising :class:`ThemeProbeUnconfigured` pre-send) is an
    honest 503 naming the missing env/seams.  Wiring booleans +
    env names land on ``server.theme_probe_wiring``; state on
    ``server.theme_probe_state``.
    """
    from .server import _require_capability

    environ = os.environ if env is None else env
    if getattr(server, "_theme_probe_registered", False):
        if state is not None:
            server.theme_probe_state = state
        if runner is not None:
            server._theme_probe_explicit = runner
        server._theme_probe_env = environ
        server.theme_probe_wiring["bearer_env_configured"] = \
            _install_bearer(server, environ)
        return server.theme_probe_state

    probe_state = state if state is not None else ThemeProbeState()
    server.theme_probe_state = probe_state
    server._theme_probe_explicit = runner
    server._theme_probe_registered = True
    server._theme_probe_env = environ
    bearer_configured = _install_bearer(server, environ)
    _env_runner, env_wiring = build_theme_probe_runner(context, environ)
    server.theme_probe_wiring = {
        **env_wiring,
        "bearer_env_configured": bearer_configured,
        "runner_wired_at_registration": bool(
            runner is not None
            or _runner_from_context(context) is not None
            or _env_runner is not None),
    }

    def _resolve_runner() -> Callable | None:
        if server._theme_probe_explicit is not None:
            return server._theme_probe_explicit
        from_context = _runner_from_context(context)
        if from_context is not None:
            return from_context
        built, _wiring = build_theme_probe_runner(
            context, server._theme_probe_env)
        return built

    @server.route(
        "POST", THEME_PROBE_SPEC["path"],
        description="Rotating themes/design deployment probe "
                    "(owner or LIVE_PROOF_THEMES_BEARER): sends one "
                    "themed card per Neon/Royal/Lagos Pop x "
                    "WhatsApp/Telegram cell via the injected "
                    "runner, waits for the tap on each, acks "
                    "counts/flags/hashes only; fake-transport and "
                    "numbered-fallback acks are ok=false. 503 "
                    "when unconfigured, naming the missing env.")
    def probe_themes_design(body: dict[str, Any],
                            query: dict[str, str]) -> Any:
        principal = server._current_principal()  # noqa: SLF001
        for capability in THEME_PROBE_SPEC["capabilities"]:
            _require_capability(principal, capability)
        names = str(getattr(principal, "name", "") or "").split("+")
        if "owner" not in names \
                and THEME_PROBE_SPEC["principal"] not in names:
            return 403, _failure(
                "probe_principal_required",
                "this probe accepts only the owner bearer or its "
                "dedicated LIVE_PROOF_THEMES_BEARER bearer; "
                "nothing was sent")
        allowed = {"probe", "themes", "platforms", "dark",
                   "idempotency_key", "timeout_s"}
        if not isinstance(body, dict) \
                or body.get("probe") != PROBE_NAME:
            return 400, _failure(
                "invalid_probe_request",
                f"body must be an object with probe={PROBE_NAME!r}; "
                "nothing was sent")
        unknown = sorted(str(k)[:64] for k in set(body) - allowed)
        if unknown:
            return 400, _failure(
                "invalid_probe_request",
                "unknown field(s) " + ", ".join(unknown[:8])
                + "; destinations come from deployment env, never "
                  "the body; nothing was sent")

        def _names(field: str, options: tuple[str, ...],
                   default: tuple[str, ...]):
            value = body.get(field, list(default))
            if not isinstance(value, list) or not value \
                    or len(set(value)) != len(value) \
                    or any(v not in options for v in value):
                return None
            return tuple(value)

        themes = _names("themes", THEME_NAMES, THEME_NAMES)
        platforms = _names("platforms", THEME_PROBE_PLATFORMS,
                           THEME_PROBE_PLATFORMS)
        if themes is None or platforms is None:
            return 400, _failure(
                "invalid_probe_request",
                f"themes must be drawn from {list(THEME_NAMES)} and "
                f"platforms from {list(THEME_PROBE_PLATFORMS)}, "
                "without repeats; nothing was sent")
        dark = body.get("dark")
        if dark is not None and not isinstance(dark, bool):
            return 400, _failure(
                "invalid_probe_request",
                "dark must be true, false, or null; nothing was sent")
        key = body.get("idempotency_key", "")
        if not isinstance(key, str) \
                or (key and not _TOKEN_RE.match(key)):
            return 400, _failure(
                "invalid_probe_request",
                "idempotency_key must be a short token; "
                "nothing was sent")
        raw_timeout = body.get("timeout_s", _DEFAULT_TIMEOUT_S)
        if isinstance(raw_timeout, bool) or not isinstance(
                raw_timeout, (int, float)):
            return 400, _failure(
                "invalid_probe_request",
                "timeout_s must be a number; nothing was sent")
        timeout_s = min(max(float(raw_timeout), 1.0), _MAX_TIMEOUT_S)
        request = {"themes": themes, "platforms": platforms,
                   "dark": dark}

        active_runner = _resolve_runner()
        if active_runner is None:
            _built, wiring = build_theme_probe_runner(
                context, server._theme_probe_env)
            return 503, _failure(
                "runner_not_wired",
                "themes/design probe is not configured in this "
                "deployment yet; nothing was sent and no "
                "round-trip is claimed",
                missing=wiring["missing_env"])
        verdict, extra = server.theme_probe_state.claim(
            key, _min_interval_s(server._theme_probe_env))
        if verdict == "deduped":
            status, cached = extra
            replay = dict(cached)
            replay["deduped"] = True
            return status, replay
        if verdict == "in_flight":
            return 409, _failure(
                "probe_in_flight",
                "this probe is already running; retry after it "
                "completes (an idempotency key replays its verdict "
                "instead of resending)")
        if verdict == "too_soon":
            return 429, _failure(
                "probe_too_soon",
                "minimum interval between probe runs has not "
                "elapsed; nothing was sent", retry_after_s=extra)

        started = time.monotonic()
        try:
            result = active_runner(request, timeout_s)
        except ThemeProbeUnconfigured as exc:
            # Pre-send refusal: not executed, not cached, so fixing
            # the config and retrying the same key runs for real.
            server.theme_probe_state.finish(
                "", 503, {}, executed=False)
            return 503, _failure(
                "probe_unconfigured",
                "themes/design probe is configured incompletely; "
                "nothing was sent and no round-trip is claimed",
                missing=[str(m)[:160] for m in exc.missing][:12])
        except Exception as exc:  # noqa: BLE001 - type only, no leak
            ack = _failure(
                "runner_error",
                f"probe runner raised {type(exc).__name__}; "
                "delivery unknown, no counts claimed",
                delivery_unknown=True,
                latency_ms=round((time.monotonic() - started) * 1000, 1))
            server.theme_probe_state.finish(
                key, 502, ack, executed=True)
            return 502, ack
        except BaseException:
            server.theme_probe_state.abandon()
            raise
        try:
            ack = _ack(result, request,
                       (time.monotonic() - started) * 1000)
        except _Malformed as exc:
            ack = _failure(
                "malformed_runner_ack",
                f"probe runner ack field {exc.field!r} is missing, "
                "mistyped, or incoherent; delivery unknown, no "
                "counts claimed",
                delivery_unknown=True,
                latency_ms=round((time.monotonic() - started) * 1000, 1))
            server.theme_probe_state.finish(
                key, 502, ack, executed=True)
            return 502, ack
        server.theme_probe_state.finish(key, 200, ack, executed=True)
        return 200, ack

    return server
