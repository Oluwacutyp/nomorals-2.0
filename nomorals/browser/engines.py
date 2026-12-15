"""Browser engines a takeover session can run on.

Devon drives Chromium herself (Playwright launch, stealth on) —
that is the engine that works today, everywhere. Anti-detect
browsers (AdsPower, Dolphin Anty, Octo Browser, Kameleo,
Multilogin, GoLogin) are separate desktop apps: the app owns the
profile and its fingerprint, and automation attaches to it over
CDP. Every one of them follows the same four-step loop — start
the profile via the app's local API, read the CDP endpoint back,
attach, detach/stop — so the takeover layer, which only needs a
CDP endpoint, can drive any of them once the attach path is
wired. The Node frame server attaches to the returned CDP
endpoint exactly as it attaches to Devon's own Chromium (same
``/json/list`` → page target → screencast); only the start/stop
calls and the response-field names differ per vendor.

This module is the selection point AND the driver: the registry
of known engines, their local-API endpoints (env-overridable),
a live ``probe()`` that says whether the engine is actually
drivable on THIS box right now, and the per-vendor
``start_profile`` / ``stop_profile`` / ``set_profile_proxy``
calls plus the vendor-agnostic ``connect_attached`` (Playwright
``connect_over_cdp``). A choice is never faked: an engine whose
app is not running is reported unavailable with the reason, and
a session switch to it is refused honestly instead of
pretending.

Vendor endpoints (verified against vendor docs / official SDK
docs, 2026-12-10; see BROWSER_MINING_NOTES.md for the full
survey with sources):

- AdsPower (#1 — cheapest API entry, $9/mo): local API
  ``http://local.adspower.net:50325`` (``ADSPOWER_LOCAL_BASE``),
  ``Authorization: Bearer <key>`` (``ADSPOWER_API_KEY``, made at
  Automation → API → Generate). ``GET /api/v1/browser/start?
  user_id=ID`` → ``data.ws.puppeteer``; ``GET
  /api/v1/browser/stop?user_id=ID``; proxy re-point ``POST
  /api/v1/user/update`` with ``user_proxy_config`` (port is a
  STRING). CDP port changes on every open — always read fresh.
- Dolphin Anty (#2 — $10/mo, 1,500 RPM): local API
  ``http://localhost:3001/v1.0`` (``DOLPHIN_LOCAL_BASE``; moves
  to the next free port if 3001 is busy). Authenticate once:
  ``POST /v1.0/auth/login-with-token`` with ``{"token":
  API_TOKEN}`` (``DOLPHIN_API_TOKEN``); 401 = not authorised,
  402 = Free plan, automation blocked. Start: ``GET
  /v1.0/browser_profiles/{ID}/start?automation=1`` →
  ``automation.port`` + ``automation.wsEndpoint`` (a path only —
  build ``ws://127.0.0.1:{port}{wsEndpoint}``). Proxy re-point
  has NO verified API call: the proxy is edited in the app
  (tick profile → Change Proxy, paid plans) — the driver says
  so instead of inventing an endpoint.
- Octo Browser (#3 — the user's named pick; API gate €79/mo):
  local API ``http://localhost:58888`` (``OCTO_LOCAL_PORT``);
  ``POST /api/profiles/start`` with ``{"uuid",
  "debug_port": true}`` → ``ws_endpoint`` (falls back to
  ``/api/v1/profiles/start`` — the path drifted between doc
  versions). No token for the local API. Proxy re-point goes
  through the PUBLIC API ``https://app.octobrowser.net/api/v2/
  automation`` (``OCTO_API_TOKEN`` → ``X-Octo-Api-Token``):
  ``POST /proxies`` (type/host/port/title required) → uuid,
  then ``PATCH /profiles/{uuid}`` with ``{"proxy": {"uuid":
  ...}}`` (direct: ``{"proxy": null}``); update stopped
  profiles. Local stop: ``POST /api/profiles/stop``.
- Kameleo (#4 — only free tier with a Local API): ``http://
  localhost:5050`` (``KAMELEO_LOCAL_BASE``). ``POST
  /profiles/{id}/start`` → attach at ``ws://localhost:5050/
  playwright/{id}``. Proxy re-point: ``PUT /profiles/{id}``
  with the ``UpdateProfileRequest`` JSON (``proxy`` =
  ``{"value": ..., "extra": {"host", "port", "id",
  "secret"}}``; direct: ``{"proxy": null}``) — the REST shape
  is inferred from the official SDK's ``update_profile``
  method; verify live, the SDK is the documented path.
  Profile MUST be stopped before a proxy change.
- Multilogin X (#5): launcher ``https://launcher.mlx.yt:45001``
  (``MULTILOGIN_LAUNCHER_URL``; resolves to 127.0.0.1). Sign
  in via the cloud API for a Bearer token (``MULTILOGIN_API_
  TOKEN``, optional on the launcher call). Start: ``GET
  /api/v2/profile/f/{folder}/p/{profile}/start?automation_type=
  playwright&headless_mode=false`` → ``data.port``. Playwright
  works only with Mimic (Chromium) profiles — Stealthfox +
  Playwright is not available. Proxy re-point via the Profile
  Partial Update API was not verified in enough detail to code
  — the driver says so.
- GoLogin (#6): SDK-driven, NO local REST start endpoint
  (first-party Node ``gologin`` / Python ``pygologin`` SDKs:
  ``start()``/``launch()`` → debugger address). The driver
  attempts the Python SDK when installed (``GOLOGIN_API_TOKEN``)
  and refuses honestly when it is not — no local API is
  pretended to exist.

Secrets (API keys/tokens) come from the environment at call
time, never from the repo, and are never logged — error strings
carry the URL + status only, never a header value.

Detach-then-stop discipline (all vendors): disconnect the CDP
session FIRST (Playwright ``close()`` after ``connect_over_cdp``
only disconnects — it does not kill the profile), THEN stop the
profile in the app, in a ``finally``, on every path including
crashes — otherwise profiles stay locked and sessions unsaved.
"""
from __future__ import annotations

import importlib.util
import json
import os
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

#: The engine Devon drives herself. Always the default.
ENGINE_CHROMIUM = "chromium"
#: Devon's OWN browser (built here, not a vendor app): her profiles,
#: fingerprints and sessions, on her own service + estate. See
#: :mod:`nomorals.browser.devon_browser`.
ENGINE_DEVON = "devon"
#: External anti-detect apps (local API + CDP attach), ranked by
#: the 2026-12-10 survey (AdsPower #1, Dolphin #2, Octo #3,
#: Kameleo #4, Multilogin #5, GoLogin #6 — see module docstring).
ENGINE_ADSPOWER = "adspower"
ENGINE_DOLPHIN = "dolphin"
ENGINE_OCTO = "octo"
ENGINE_KAMELEO = "kameleo"
ENGINE_MULTILOGIN = "multilogin"
ENGINE_GOLOGIN = "gologin"

#: The engines a session may name, in display order.
ENGINE_NAMES = (ENGINE_CHROMIUM, ENGINE_DEVON, ENGINE_ADSPOWER,
                ENGINE_DOLPHIN, ENGINE_OCTO, ENGINE_KAMELEO,
                ENGINE_MULTILOGIN, ENGINE_GOLOGIN)

#: Which engines the takeover can drive end to end here.
#: "builtin" (Devon launches it) | "external" (app owns it,
#: local API + CDP) | "sdk" (no local REST API — vendor SDK).
ENGINE_KINDS = ("builtin", "external", "sdk")


class EngineError(RuntimeError):
    """An engine could not do what was asked (app not running,
    plan blocked, profile unknown, re-point unsupported). The
    message is written for the owner: what is missing and what
    to do about it."""


@dataclass(frozen=True)
class EngineInfo:
    """One selectable browser engine."""

    name: str
    display: str
    kind: str  # "builtin" | "external" | "sdk"
    api_base: str  # local API base URL ("" for builtin/sdk)
    notes: str
    profile_hint: str = ""  # where the profile id comes from
    proxy_repoint: str = "api"  # "api" | "manual" | "sdk"


@dataclass
class EngineProfile:
    """A started vendor profile, ready to attach to."""

    engine: str
    profile_id: str
    ws_url: str  # browser-level CDP websocket URL
    http_base: str  # CDP HTTP base (http://host:port) for /json/list
    raw: dict[str, Any] | None = None


def _env_port(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


def _env_base(name: str, default: str) -> str:
    return (os.environ.get(name, "") or default).rstrip("/")


def engine_registry() -> dict[str, EngineInfo]:
    """The known engines, with env-overridable API endpoints."""
    octo_port = _env_port("OCTO_LOCAL_PORT", 58888)
    mlx_base = _env_base("MULTILOGIN_LAUNCHER_URL",
                         "https://launcher.mlx.yt:45001")
    return {
        ENGINE_CHROMIUM: EngineInfo(
            name=ENGINE_CHROMIUM, display="Chromium (Playwright)",
            kind="builtin", api_base="",
            notes="Devon launches headless Chromium herself, stealth on.",
            profile_hint="no profile — Devon launches it herself."),
        ENGINE_DEVON: EngineInfo(
            name=ENGINE_DEVON, display="Devon's browser",
            kind="builtin", api_base="",
            notes="Devon's OWN anti-detect browser, built here: her "
                  "profiles, fingerprints, proxies and sessions on "
                  "her own service + estate — never the user's. "
                  "See nomorals/browser/devon_browser.py.",
            profile_hint="Devon profile name — /browser devon "
                         "profiles lists hers."),
        ENGINE_ADSPOWER: EngineInfo(
            name=ENGINE_ADSPOWER, display="AdsPower",
            kind="external",
            api_base=_env_base("ADSPOWER_LOCAL_BASE",
                               "http://local.adspower.net:50325"),
            notes="Needs the AdsPower desktop app running + a paid "
                  "plan (API from Professional $9/mo) + ADSPOWER_API_KEY.",
            profile_hint="profile user_id — the internal ID from "
                         "the profile list / user/create.",
            proxy_repoint="api"),
        ENGINE_DOLPHIN: EngineInfo(
            name=ENGINE_DOLPHIN, display="Dolphin Anty",
            kind="external",
            api_base=_env_base("DOLPHIN_LOCAL_BASE",
                               "http://localhost:3001"),
            notes="Needs the Dolphin desktop app running + a paid "
                  "plan (API from Starter $10/mo) + DOLPHIN_API_TOKEN.",
            profile_hint="numeric profile ID from the profile list.",
            proxy_repoint="manual"),
        ENGINE_OCTO: EngineInfo(
            name=ENGINE_OCTO, display="Octo Browser",
            kind="external",
            api_base=f"http://localhost:{octo_port}",
            notes="Needs the Octo desktop app running + a plan with "
                  "API access (Base €79/mo) — local API needs no "
                  "token; proxy changes need OCTO_API_TOKEN.",
            profile_hint="profile UUID — the profile table / "
                         "History and Restore / Get Profiles.",
            proxy_repoint="api"),
        ENGINE_KAMELEO: EngineInfo(
            name=ENGINE_KAMELEO, display="Kameleo",
            kind="external",
            api_base=_env_base("KAMELEO_LOCAL_BASE",
                               "http://localhost:5050"),
            notes="Needs the Kameleo Engine running. Free tier "
                  "includes the Local API (2 concurrent browsers, "
                  "300 min/mo pooled) — the zero-cost dev backend.",
            profile_hint="profile ID from the create-profile call.",
            proxy_repoint="api"),
        ENGINE_MULTILOGIN: EngineInfo(
            name=ENGINE_MULTILOGIN, display="Multilogin X",
            kind="external", api_base=mlx_base,
            notes="Needs the Multilogin launcher agent running and "
                  "a paid plan (API from Pro 10 $11/mo). Playwright "
                  "works only with Mimic (Chromium) profiles.",
            profile_hint="folder/profile — folder_id + profile_id "
                         "from the app / Postman (or a bare profile "
                         "id + MULTILOGIN_FOLDER_ID).",
            proxy_repoint="manual"),
        ENGINE_GOLOGIN: EngineInfo(
            name=ENGINE_GOLOGIN, display="GoLogin",
            kind="sdk", api_base="",
            notes="No local REST API — start goes through the "
                  "first-party Python SDK (`pygologin`) + "
                  "GOLOGIN_API_TOKEN; without the SDK installed the "
                  "start is refused honestly. The API gate ($9 vs "
                  "$39/mo) is unresolved — verify in the app first.",
            profile_hint="profile ID (for the SDK).",
            proxy_repoint="sdk"),
    }


def _tcp_reachable(host: str, port: int, timeout_s: float = 1.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout_s):
            return True
    except OSError:
        return False


def probe_engine(name: str, *, timeout_s: float = 1.5) -> tuple[bool, str]:
    """Is ``name`` drivable on this box right now?

    Returns ``(available, reason)``. Chromium is available when
    Playwright + a Chromium build are importable/present; an
    external engine is available when its local API port answers
    a TCP connect (the app is running). Availability is a
    statement about this box at this moment — never a guess, and
    never cached across calls.
    """
    registry = engine_registry()
    info = registry.get((name or "").strip().lower())
    if info is None:
        return False, (f"unknown browser {name!r} — known: "
                       f"{', '.join(ENGINE_NAMES)}")
    if info.kind == "builtin":
        # Package importable is NOT Chromium present: check the
        # build on disk too (provision.playwright_usable), or the
        # first launch fails after this probe said ✅.
        from .provision import (chromium_present,
                                playwright_package_present)
        if not playwright_package_present():
            return False, ("Chromium is not drivable here — the "
                           "'playwright' package is missing "
                           "(pip install playwright && playwright "
                           "install chromium)")
        if not chromium_present():
            return False, ("playwright package present but no "
                           "Chromium build downloaded — run: "
                           "playwright install chromium")
        return True, "Playwright + Chromium present"
    if info.kind == "sdk":
        return False, (f"{info.display} has no local REST API — "
                       f"start needs the vendor SDK. {info.notes}")
    # External: the app must be listening on its local API port.
    try:
        parsed = urllib.parse.urlparse(info.api_base)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 80
    except Exception:  # noqa: BLE001 - probe never raises
        return False, f"{info.display} has an unparsable API base"
    # AdsPower/Multilogin use public-looking hostnames that are
    # supposed to resolve to the LOCAL agent (local.adspower.net,
    # launcher.mlx.yt). A TCP connect to a public IP proves only
    # that some remote host answered — not that the app runs here.
    # Available means: resolves to loopback AND the port answers.
    import ipaddress
    import socket as _socket
    try:
        resolved = {row[4][0] for row in
                    _socket.getaddrinfo(host, port, proto=_socket.IPPROTO_TCP)}
    except OSError:
        resolved = set()
    loopback = bool(resolved) and all(
        ipaddress.ip_address(ip).is_loopback for ip in resolved)
    if resolved and not loopback:
        return False, (f"{info.display} is not running on this box "
                       f"({host} resolves to {sorted(resolved)[0]}, "
                       f"not loopback — the local agent is absent) — "
                       f"start the app first. {info.notes}")
    if _tcp_reachable(host, port, timeout_s=timeout_s):
        return True, f"{info.display} local API is listening at {info.api_base}"
    return False, (f"{info.display} is not running on this box "
                   f"(nothing listens at {info.api_base}) — start "
                   f"the app first. {info.notes}")


def describe_engines() -> str:
    """Human list of selectable browsers with live availability."""
    lines = ["browsers a session can run on:"]
    for name in ENGINE_NAMES:
        info = engine_registry()[name]
        available, reason = probe_engine(name)
        mark = "✅" if available else "❌"
        lines.append(f"  {mark} {name} — {info.display}: {reason}")
    return "\n".join(lines)


# -- vendor HTTP ------------------------------------------------------------
# Stdlib urllib only. Error strings carry the URL + status, never
# a header value (headers carry API keys/tokens).

def _api_json(method: str, url: str, *,
              headers: dict[str, str] | None = None,
              json_body: dict[str, Any] | None = None,
              timeout_s: float = 10.0) -> dict[str, Any]:
    """One vendor-API call. Returns the parsed JSON object.

    Raises :class:`EngineError` on transport failure, non-2xx
    status, or a non-JSON / non-object response — the message
    names the URL + status so the owner can tell "app not
    running" from "plan blocked" from "bad profile id".
    """
    data: bytes | None = None
    hdrs = dict(headers or {})
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, method=method,
                                 headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")[:300]
        except Exception:  # noqa: BLE001 - detail is best-effort
            pass
        raise EngineError(
            f"{method} {url} -> HTTP {exc.code}"
            + (f": {detail}" if detail else "")) from exc
    except OSError as exc:
        raise EngineError(
            f"{method} {url} failed: {exc} — is the app running "
            "on this box?") from exc
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise EngineError(
            f"{method} {url} -> non-JSON response") from exc
    if not isinstance(parsed, dict):
        raise EngineError(f"{method} {url} -> unexpected response")
    return parsed


def http_base_from_ws(ws_url: str) -> str:
    """CDP HTTP base (``http://host:port``) from a browser-level
    ``ws://host:port/devtools/browser/...`` URL."""
    parsed = urllib.parse.urlparse((ws_url or "").strip())
    scheme = "https" if parsed.scheme == "wss" else "http"
    host = parsed.hostname or "127.0.0.1"
    port = f":{parsed.port}" if parsed.port else ""
    return f"{scheme}://{host}{port}"


def parse_proxy_url(proxy_url: str) -> dict[str, Any] | None:
    """Split a proxy URL into vendor-payload fields.

    Returns ``None`` for direct ("" / "direct"). Otherwise
    ``{"type", "host", "port", "username", "password"}`` —
    ``type`` is ``http`` / ``https`` / ``socks5`` / ``socks4``
    (``socks`` normalises to ``socks5``). Raises EngineError on
    a URL with no host/port.
    """
    raw = (proxy_url or "").strip()
    if not raw or raw.lower() in ("direct", "none", "off"):
        return None
    if "://" not in raw:
        raw = "http://" + raw
    parsed = urllib.parse.urlparse(raw)
    scheme = (parsed.scheme or "http").lower()
    if scheme == "socks":
        scheme = "socks5"
    host = parsed.hostname or ""
    port = parsed.port or 0
    if not host or not port:
        raise EngineError(
            f"bad proxy URL {proxy_url!r} — need host:port")
    return {
        "type": scheme,
        "host": host,
        "port": port,
        "username": urllib.parse.unquote(parsed.username or ""),
        "password": urllib.parse.unquote(parsed.password or ""),
    }


# -- start / stop -------------------------------------------------------------

def _adspower_key() -> str:
    key = (os.environ.get("ADSPOWER_API_KEY", "") or "").strip()
    if not key:
        raise EngineError(
            "AdsPower needs ADSPOWER_API_KEY — generate it at "
            "AdsPower → Automation → API → Generate, then set it "
            "in .env / the environment and retry.")
    return key


def _dolphin_token() -> str:
    token = (os.environ.get("DOLPHIN_API_TOKEN", "") or "").strip()
    if not token:
        raise EngineError(
            "Dolphin needs DOLPHIN_API_TOKEN — create it on the "
            "Dolphin site (API in the left menu), then set it in "
            ".env / the environment and retry.")
    return token


def _octo_token() -> str:
    token = (os.environ.get("OCTO_API_TOKEN", "") or "").strip()
    if not token:
        raise EngineError(
            "Octo proxy changes need OCTO_API_TOKEN — Settings → "
            "API tokens in the Octo app (Base plan and up). The "
            "local start/stop API needs no token.")
    return token


#: Dolphin local-API bases already authed in this process
#: (login-with-token is once per app run, not once per start).
_DOLPHIN_AUTHED: set[str] = set()


def _dolphin_login(base: str, *, timeout_s: float = 10.0) -> None:
    if base in _DOLPHIN_AUTHED:
        return
    token = _dolphin_token()
    try:
        _api_json("POST", f"{base}/v1.0/auth/login-with-token",
                  json_body={"token": token}, timeout_s=timeout_s)
    except EngineError as exc:
        msg = str(exc)
        if "HTTP 401" in msg:
            raise EngineError(
                "Dolphin login-with-token rejected (401) — the "
                "DOLPHIN_API_TOKEN is wrong or expired; regenerate "
                "it on the Dolphin site.") from exc
        if "HTTP 402" in msg:
            raise EngineError(
                "Dolphin refused (402) — the Free plan has no API "
                "access; automation needs Starter ($10/mo).") from exc
        raise
    _DOLPHIN_AUTHED.add(base)


def _octo_local(base: str, path: str, body: dict[str, Any], *,
                timeout_s: float = 10.0) -> dict[str, Any]:
    """Octo local API call with the /api → /api/v1 path fallback
    (the path drifted between doc versions)."""
    try:
        return _api_json("POST", f"{base}{path}", json_body=body,
                         timeout_s=timeout_s)
    except EngineError as exc:
        if "HTTP 404" not in str(exc):
            raise
        alt = path.replace("/api/", "/api/v1/", 1)
        return _api_json("POST", f"{base}{alt}", json_body=body,
                         timeout_s=timeout_s)


def start_profile(engine: str, profile_ref: str, *,
                  timeout_s: float = 30.0) -> EngineProfile:
    """Start a vendor profile and return its CDP endpoint.

    ``profile_ref`` is the vendor's profile id (Octo UUID,
    AdsPower user_id, Dolphin numeric id, Kameleo id,
    Multilogin ``folder/profile``). The profile must exist in
    the app already — this starts it, it never creates one.
    Raises :class:`EngineError` with an actionable message.
    """
    name = (engine or "").strip().lower()
    ref = (profile_ref or "").strip()
    info = engine_registry().get(name)
    if info is None:
        raise EngineError(
            f"unknown browser {engine!r} — known: "
            f"{', '.join(ENGINE_NAMES)}")
    if info.kind == "builtin":
        if name == ENGINE_DEVON:
            raise EngineError(
                "Devon's browser profiles start through DevonBrowser "
                "(nomorals/browser/devon_browser.py), not a vendor "
                "start — /browser devon start opens one, or "
                "/browser start ... browser devon profile <name>.")
        raise EngineError(
            "chromium is Devon's own browser — it starts through "
            "the browser service, not a vendor profile.")
    if info.kind == "sdk":
        if name == ENGINE_GOLOGIN:
            return _gologin_start(ref, timeout_s=timeout_s)
        raise EngineError(
            f"{info.display} has no local REST API — start needs "
            f"the vendor SDK. {info.notes}")
    if not ref:
        raise EngineError(
            f"{info.display} needs a profile id ({info.profile_hint})")
    base = info.api_base

    if name == ENGINE_ADSPOWER:
        key = _adspower_key()
        resp = _api_json(
            "GET", f"{base}/api/v1/browser/start?user_id="
                   + urllib.parse.quote(ref),
            headers={"Authorization": f"Bearer {key}"},
            timeout_s=timeout_s)
        if resp.get("code") != 0:
            raise EngineError(
                "AdsPower start failed: "
                f"{resp.get('msg') or resp}")
        data = resp.get("data") or {}
        ws = str((data.get("ws") or {}).get("puppeteer") or "")
        if not ws:
            raise EngineError(
                "AdsPower started the profile but returned no "
                "CDP endpoint (data.ws.puppeteer missing).")
        return EngineProfile(name, ref, ws, http_base_from_ws(ws),
                             raw=resp)

    if name == ENGINE_DOLPHIN:
        _dolphin_login(base, timeout_s=timeout_s)
        try:
            resp = _api_json(
                "GET", f"{base}/v1.0/browser_profiles/"
                       f"{urllib.parse.quote(ref)}/start?automation=1",
                timeout_s=timeout_s)
        except EngineError as exc:
            # The app may have restarted since this process last
            # authed — drop the cached login and retry once.
            if "HTTP 401" in str(exc) and base in _DOLPHIN_AUTHED:
                _DOLPHIN_AUTHED.discard(base)
                _dolphin_login(base, timeout_s=timeout_s)
                resp = _api_json(
                    "GET", f"{base}/v1.0/browser_profiles/"
                           f"{urllib.parse.quote(ref)}/start"
                           "?automation=1",
                    timeout_s=timeout_s)
            else:
                raise
        auto = resp.get("automation") or {}
        if not auto and isinstance(resp.get("data"), dict):
            auto = resp["data"].get("automation") or {}
        port = auto.get("port")
        ws_path = str(auto.get("wsEndpoint") or "")
        if not port or not ws_path:
            raise EngineError(
                "Dolphin started the profile but returned no CDP "
                f"endpoint (automation.port/wsEndpoint missing: "
                f"{resp}).")
        ws = f"ws://127.0.0.1:{port}{ws_path}"
        return EngineProfile(name, ref, ws, http_base_from_ws(ws),
                             raw=resp)

    if name == ENGINE_OCTO:
        resp = _octo_local(base, "/api/profiles/start",
                           {"uuid": ref, "debug_port": True},
                           timeout_s=timeout_s)
        ws = str(resp.get("ws_endpoint") or "")
        if not ws:
            # No endpoint: interpret the error shape
            # ({"code": "profiles.proxy_error", ...}).
            code = resp.get("code")
            if isinstance(code, str) and code:
                if code == "profiles.proxy_error":
                    raise EngineError(
                        "Octo refused to start: the profile's proxy "
                        "failed (profiles.proxy_error) — check the "
                        "proxy in the Octo app, then retry.")
                raise EngineError(
                    f"Octo start failed: {code}: "
                    f"{resp.get('error') or resp.get('message') or ''}")
            raise EngineError(
                "Octo started the profile but returned no "
                "ws_endpoint.")
        return EngineProfile(name, ref, ws, http_base_from_ws(ws),
                             raw=resp)

    if name == ENGINE_KAMELEO:
        resp = _api_json(
            "POST", f"{base}/profiles/{urllib.parse.quote(ref)}/start",
            json_body={}, timeout_s=timeout_s)
        ws = ""
        for key in ("wsUrl", "webSocketUrl", "wsEndpoint"):
            if resp.get(key):
                ws = str(resp[key])
                break
        if not ws:
            # The Kameleo Local API serves the attach endpoint
            # per profile (documented in the PyPI/GitHub README).
            parsed = urllib.parse.urlparse(base)
            host = parsed.hostname or "localhost"
            port = parsed.port or 5050
            ws = f"ws://{host}:{port}/playwright/{ref}"
        return EngineProfile(name, ref, ws, http_base_from_ws(ws),
                             raw=resp)

    if name == ENGINE_MULTILOGIN:
        folder, profile = _multilogin_ids(ref)
        headers: dict[str, str] = {}
        token = (os.environ.get("MULTILOGIN_API_TOKEN", "")
                 or "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        resp = _api_json(
            "GET", f"{base}/api/v2/profile/f/"
                   f"{urllib.parse.quote(folder)}/p/"
                   f"{urllib.parse.quote(profile)}/start"
                   "?automation_type=playwright&headless_mode=false",
            headers=headers, timeout_s=timeout_s)
        data = resp.get("data") or {}
        port = data.get("port")
        if not port:
            raise EngineError(
                "Multilogin started the profile but returned no "
                f"CDP port (data.port missing: {resp}).")
        http_base = f"http://127.0.0.1:{port}"
        return EngineProfile(name, f"{folder}/{profile}",
                             f"ws://127.0.0.1:{port}", http_base,
                             raw=resp)

    raise EngineError(f"no start driver for {name!r}")


def _multilogin_ids(ref: str) -> tuple[str, str]:
    """``folder/profile`` (or ``folder:profile``) → (folder,
    profile). A bare profile id reads the folder from
    MULTILOGIN_FOLDER_ID."""
    for sep in ("/", ":"):
        if sep in ref:
            folder, profile = ref.split(sep, 1)
            if folder.strip() and profile.strip():
                return folder.strip(), profile.strip()
    folder = (os.environ.get("MULTILOGIN_FOLDER_ID", "")
              or "").strip()
    if not folder:
        raise EngineError(
            "Multilogin needs folder/profile — pass the profile "
            "as folder/profile, or set MULTILOGIN_FOLDER_ID.")
    return folder, ref


def stop_profile(engine: str, profile_ref: str, *,
                 timeout_s: float = 10.0) -> bool:
    """Stop a started profile (saves its state in the app).

    Best-effort: returns False instead of raising — a stop
    that fails must never mask the error that caused it. The
    caller still disconnects first (see module docstring).
    """
    name = (engine or "").strip().lower()
    ref = (profile_ref or "").strip()
    info = engine_registry().get(name)
    if info is None or info.kind != "external" or not ref:
        return False
    base = info.api_base
    try:
        if name == ENGINE_ADSPOWER:
            key = _adspower_key()
            _api_json("GET", f"{base}/api/v1/browser/stop?user_id="
                      + urllib.parse.quote(ref),
                      headers={"Authorization": f"Bearer {key}"},
                      timeout_s=timeout_s)
        elif name == ENGINE_DOLPHIN:
            _dolphin_login(base, timeout_s=timeout_s)
            _api_json("GET", f"{base}/v1.0/browser_profiles/"
                      f"{urllib.parse.quote(ref)}/stop",
                      timeout_s=timeout_s)
        elif name == ENGINE_OCTO:
            _octo_local(base, "/api/profiles/stop", {"uuid": ref},
                        timeout_s=timeout_s)
        elif name == ENGINE_KAMELEO:
            _api_json("POST", f"{base}/profiles/"
                      f"{urllib.parse.quote(ref)}/stop",
                      json_body={}, timeout_s=timeout_s)
        elif name == ENGINE_MULTILOGIN:
            folder, profile = _multilogin_ids(ref)
            headers: dict[str, str] = {}
            token = (os.environ.get("MULTILOGIN_API_TOKEN", "")
                     or "").strip()
            if token:
                headers["Authorization"] = f"Bearer {token}"
            _api_json("GET", f"{base}/api/v2/profile/f/"
                      f"{urllib.parse.quote(folder)}/p/"
                      f"{urllib.parse.quote(profile)}/stop",
                      headers=headers, timeout_s=timeout_s)
        else:
            return False
    except Exception as exc:  # noqa: BLE001 - stop never raises
        _log.debug("stop_profile %s %s failed: %s", name, ref, exc)
        return False
    return True


# -- GoLogin SDK start --------------------------------------------------------
# GoLogin has NO local REST API: the only start path is the
# first-party SDK. This attempts it when installed and refuses
# honestly when it is not — never a pretended local endpoint.

def _gologin_token() -> str:
    token = (os.environ.get("GOLOGIN_API_TOKEN", "") or "").strip()
    if not token:
        raise EngineError(
            "GoLogin needs GOLOGIN_API_TOKEN — create it in the "
            "GoLogin app / site, set it in .env / the environment, "
            "and retry.")
    return token


def _gologin_start(profile_ref: str, *,
                   timeout_s: float = 30.0) -> EngineProfile:
    """Start a GoLogin profile through the ``pygologin`` SDK.

    ``GoLogin({"token", "profile_id"}).start()`` returns the
    debugger address (``127.0.0.1:<port>``); the browser-level
    WebSocket URL is read back from ``/json/version`` on it, so
    the attach never guesses a target id. Any deviation (SDK
    missing, token rejected, no debugger answering) raises an
    EngineError naming it.
    """
    try:
        from pygologin import GoLogin  # type: ignore[import-not-found]
    except ImportError as exc:
        raise EngineError(
            "GoLogin has no local REST API — start needs the "
            "first-party Python SDK (`pip install pygologin`) + "
            "GOLOGIN_API_TOKEN. Install the SDK, set the token, "
            "and retry.") from exc
    token = _gologin_token()
    try:
        client = GoLogin({"token": token, "profile_id": profile_ref})
        address = client.start()
    except Exception as exc:
        raise EngineError(
            f"GoLogin SDK start failed for profile "
            f"{profile_ref!r}: {exc}") from exc
    address = str(address or "").strip()
    if "://" in address:
        address = address.split("://", 1)[1].strip()
    if not address:
        raise EngineError(
            "GoLogin SDK started the profile but returned no "
            "debugger address.")
    http_base = f"http://{address}"
    try:
        with urllib.request.urlopen(
                http_base + "/json/version",
                timeout=min(10.0, timeout_s)) as resp:
            version = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        raise EngineError(
            f"GoLogin started profile {profile_ref!r} but its "
            f"debugger did not answer at {http_base}: {exc}") from exc
    ws = str((version or {}).get("webSocketDebuggerUrl") or "")
    if not ws:
        raise EngineError(
            "GoLogin started the profile but /json/version "
            "returned no webSocketDebuggerUrl.")
    return EngineProfile(ENGINE_GOLOGIN, profile_ref, ws, http_base,
                         raw={"debugger_address": address})


# -- profile creation / listing (Devon's vendor profiles) --------------------
# Only AdsPower's create + list calls were verified well enough to
# code (2026-12-10: POST /api/v1/user/create with name/group_id/
# fingerprint_config, {"code": 0, "data": {"id"}}; GET
# /api/v1/user/list). Every other vendor raises EngineError with
# the exact manual steps (create a profile named devon-* in the
# app, then claim it) instead of an invented payload. Dolphin's
# creation is a CLOUD-API flow (fingerprint fetch first); Octo /
# Kameleo / Multilogin create payloads were not verified; GoLogin
# creation goes through the SDK/cloud, not a local call.

def create_profile(engine: str, name: str, *,
                   proxy_url: str = "",
                   timeout_s: float = 15.0) -> str:
    """Create a vendor profile for Devon. Returns the vendor
    profile id. Raises :class:`EngineError` when the engine has
    no verified create call — with the manual steps, never a
    faked success."""
    vendor = (engine or "").strip().lower()
    profile_name = (name or "").strip()
    info = engine_registry().get(vendor)
    if info is None:
        raise EngineError(
            f"unknown browser {engine!r} — known: "
            f"{', '.join(ENGINE_NAMES)}")
    if info.kind == "builtin":
        if vendor == ENGINE_DEVON:
            raise EngineError(
                "Devon's browser profiles are created in her store "
                "(/browser devon profile create), not through a "
                "vendor API.")
        raise EngineError(
            "chromium has no vendor profiles to create — Devon "
            "launches it herself.")
    if info.kind == "sdk":
        raise EngineError(
            "GoLogin profile creation goes through the SDK / cloud "
            "API, not a local call — create a profile named "
            "devon-* in the GoLogin app, then claim it: /browser "
            "devon profile claim gologin <id>.")
    if not profile_name:
        raise EngineError("create needs a profile name")
    base = info.api_base

    if vendor == ENGINE_ADSPOWER:
        key = _adspower_key()
        body: dict[str, Any] = {
            "name": profile_name,
            "group_id": "0",
            "fingerprint_config": {
                "automatic_timezone": "1",
                "language": ["en-US", "en"],
            },
        }
        parsed = parse_proxy_url(proxy_url)
        if parsed is not None:
            body["user_proxy_config"] = {
                "proxy_soft": "other",
                "proxy_type": parsed["type"],
                "proxy_host": parsed["host"],
                # AdsPower wants the port as a STRING.
                "proxy_port": str(parsed["port"]),
                "proxy_user": parsed["username"],
                "proxy_password": parsed["password"],
            }
        resp = _api_json(
            "POST", f"{base}/api/v1/user/create",
            headers={"Authorization": f"Bearer {key}"},
            json_body=body, timeout_s=timeout_s)
        if resp.get("code") != 0:
            raise EngineError(
                "AdsPower create failed: "
                f"{resp.get('msg') or resp}")
        profile_id = str((resp.get("data") or {}).get("id") or "")
        if not profile_id:
            raise EngineError(
                "AdsPower created the profile but returned no id "
                f"({resp}).")
        return profile_id

    if vendor == ENGINE_DOLPHIN:
        raise EngineError(
            "Dolphin profiles are created through the CLOUD API "
            "(https://dolphin-anty-api.com/browser_profiles) with "
            "a full fingerprint payload fetched from the cloud "
            "fingerprint endpoints first — that multi-step flow "
            "was not verified well enough to code. Create a "
            "profile named devon-* in the Dolphin app (or via the "
            "cloud API), then claim it: /browser devon profile "
            "claim dolphin <id>.")
    if vendor == ENGINE_OCTO:
        raise EngineError(
            "Octo profiles are created through the public API "
            "(app.octobrowser.net/api/v2) — the create payload was "
            "not verified well enough to code. Create a profile "
            "named devon-* in the Octo app, then claim it: "
            "/browser devon profile claim octo <uuid>.")
    if vendor == ENGINE_KAMELEO:
        raise EngineError(
            "Kameleo profile creation through the Local API was "
            "not verified well enough to code. Create a profile "
            "named devon-* in the Kameleo app, then claim it: "
            "/browser devon profile claim kameleo <id>.")
    if vendor == ENGINE_MULTILOGIN:
        raise EngineError(
            "Multilogin profile creation through the launcher API "
            "was not verified well enough to code. Create a "
            "profile named devon-* in the Multilogin app, then "
            "claim it: /browser devon profile claim multilogin "
            "<folder/profile>.")
    raise EngineError(f"no profile-create driver for {vendor!r}")


def list_profiles(engine: str, *,
                  timeout_s: float = 10.0) -> list[dict[str, Any]]:
    """List a vendor app's profiles as ``[{"id", "name"}]``.

    Only AdsPower's list call is verified (GET
    ``/api/v1/user/list``); the rest raise the honest gap — the
    app's own profile list is the source of truth there.
    """
    vendor = (engine or "").strip().lower()
    info = engine_registry().get(vendor)
    if info is None:
        raise EngineError(
            f"unknown browser {engine!r} — known: "
            f"{', '.join(ENGINE_NAMES)}")
    if info.kind != "external":
        if vendor == ENGINE_DEVON:
            raise EngineError(
                "Devon's browser profiles are listed from her store "
                "(/browser devon profiles), not a vendor API.")
        raise EngineError(
            "chromium has no vendor profiles to list.")
    base = info.api_base
    if vendor == ENGINE_ADSPOWER:
        key = _adspower_key()
        resp = _api_json(
            "GET", f"{base}/api/v1/user/list?page=1&page_size=100",
            headers={"Authorization": f"Bearer {key}"},
            timeout_s=timeout_s)
        if resp.get("code") != 0:
            raise EngineError(
                "AdsPower list failed: "
                f"{resp.get('msg') or resp}")
        data = resp.get("data") or {}
        rows = []
        if isinstance(data, dict):
            rows = data.get("list") or []
        elif isinstance(data, list):
            rows = data
        out = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            pid = str(row.get("id") or "")
            if pid:
                out.append({"id": pid,
                            "name": str(row.get("name") or "")})
        return out
    raise EngineError(
        f"{info.display} has no verified profile-list call — see "
        "the profiles in the app itself, and claim Devon's with "
        f"/browser devon profile claim {vendor} <id>.")


# -- proxy re-point -----------------------------------------------------------
# A proxy switch on a vendor profile is stop → re-point the
# STORED proxy via the vendor API → start. Only vendors with a
# verified re-point call are implemented; the rest raise an
# EngineError with the exact manual steps instead of inventing
# an endpoint. The profile MUST be stopped when this runs.

def set_profile_proxy(engine: str, profile_ref: str,
                      proxy_url: str, *,
                      timeout_s: float = 15.0) -> str:
    """Re-point a STOPPED profile at ``proxy_url`` ("" = direct).

    Returns a human note of what changed. Raises EngineError
    when the vendor has no verified re-point call (with the
    manual steps) or when the call itself fails.
    """
    name = (engine or "").strip().lower()
    ref = (profile_ref or "").strip()
    info = engine_registry().get(name)
    if info is None:
        raise EngineError(f"unknown browser {engine!r}")
    if info.kind != "external":
        raise EngineError(
            f"{info.display} profiles are not re-pointed here.")
    if not ref:
        raise EngineError(f"{info.display} needs a profile id.")
    parsed = parse_proxy_url(proxy_url)
    base = info.api_base

    if name == ENGINE_ADSPOWER:
        key = _adspower_key()
        if parsed is None:
            cfg: dict[str, Any] = {"proxy_soft": "noproxy"}
        else:
            cfg = {
                "proxy_soft": "other",
                "proxy_type": parsed["type"],
                "proxy_host": parsed["host"],
                # AdsPower wants the port as a STRING.
                "proxy_port": str(parsed["port"]),
                "proxy_user": parsed["username"],
                "proxy_password": parsed["password"],
            }
        resp = _api_json("POST", f"{base}/api/v1/user/update",
                         headers={"Authorization": f"Bearer {key}"},
                         json_body={"user_id": ref,
                                    "user_proxy_config": cfg},
                         timeout_s=timeout_s)
        if resp.get("code") != 0:
            raise EngineError(
                "AdsPower proxy update failed: "
                f"{resp.get('msg') or resp}")
        return ("AdsPower profile proxy set to "
                + (_mask_proxy_url(proxy_url) if parsed else "direct"))

    if name == ENGINE_OCTO:
        token = _octo_token()
        cloud = _env_base("OCTO_API_BASE",
                          "https://app.octobrowser.net/api/v2/automation")
        hdrs = {"X-Octo-Api-Token": token}
        if parsed is None:
            _api_json("PATCH", f"{cloud}/profiles/{ref}",
                      headers=hdrs, json_body={"proxy": None},
                      timeout_s=timeout_s)
            return "Octo profile proxy set to direct"
        title = (f"takeover-{parsed['host']}-{parsed['port']}")
        created = _api_json(
            "POST", f"{cloud}/proxies", headers=hdrs,
            json_body={
                "type": parsed["type"],
                "host": parsed["host"],
                "port": parsed["port"],
                "title": title,
                **({"login": parsed["username"]}
                   if parsed["username"] else {}),
                **({"password": parsed["password"]}
                   if parsed["password"] else {}),
            }, timeout_s=timeout_s)
        proxy_uuid = str((created.get("data") or created).get("uuid")
                         or created.get("uuid") or "")
        if not proxy_uuid:
            raise EngineError(
                "Octo created the proxy but returned no uuid "
                f"({created}).")
        _api_json("PATCH", f"{cloud}/profiles/{ref}",
                  headers=hdrs,
                  json_body={"proxy": {"uuid": proxy_uuid}},
                  timeout_s=timeout_s)
        return ("Octo profile proxy set to "
                + _mask_proxy_url(proxy_url)
                + " (saved as a Proxy Manager entry — each switch "
                  "saves one; temporary proxies are the live "
                  "alternative to verify)")

    if name == ENGINE_KAMELEO:
        # REST shape from the official SDK's update_profile
        # (UpdateProfileRequest) — verify live; the SDK is the
        # documented path. Port is a NUMBER here (unlike AdsPower).
        if parsed is None:
            body: dict[str, Any] = {"proxy": None}
        else:
            body = {"proxy": {
                "value": parsed["type"],
                "extra": {
                    "host": parsed["host"],
                    "port": parsed["port"],
                    "id": parsed["username"],
                    "secret": parsed["password"],
                }}}
        _api_json("PUT", f"{base}/profiles/"
                  f"{urllib.parse.quote(ref)}",
                  json_body=body, timeout_s=timeout_s)
        return ("Kameleo profile proxy set to "
                + (_mask_proxy_url(proxy_url) if parsed else "direct"))

    if name == ENGINE_DOLPHIN:
        raise EngineError(
            "Dolphin has no verified API to re-point a profile's "
            "proxy — change it in the Dolphin app: tick the "
            "profile → Change Proxy (paid plans), or edit the "
            "Proxy column. Then start/switch again; the session "
            "stays on its current proxy until then.")
    if name == ENGINE_MULTILOGIN:
        raise EngineError(
            "Multilogin proxy re-point goes through the Profile "
            "Partial Update API (proxy is a custom param) — the "
            "exact call was not verified well enough to code. "
            "Re-point the profile in the Multilogin app (or via "
            "the Postman-documented partial update), then "
            "start/switch again.")
    raise EngineError(f"no proxy re-point driver for {name!r}")


def _mask_proxy_url(proxy_url: str) -> str:
    """``scheme://host:port`` — auth stripped for display/logs."""
    try:
        parsed = urllib.parse.urlparse(proxy_url)
        host = parsed.hostname or ""
        port = f":{parsed.port}" if parsed.port else ""
        return f"{parsed.scheme or 'http'}://{host}{port}"
    except Exception:  # noqa: BLE001 - display never raises
        return "proxy"


# -- vendor-agnostic attach ---------------------------------------------------
# The takeover only needs a CDP endpoint. Playwright is passed in
# by the caller (this module stays stdlib-only at import time).

def connect_attached(playwright: Any, http_base: str, *,
                     timeout_s: float = 30.0) -> Any:
    """Attach Playwright to a running browser over CDP.

    ``http_base`` is the browser's CDP HTTP base
    (``http://127.0.0.1:<port>``) — from a vendor start response
    or a ``--remote-debugging-port`` launch. Returns the
    Playwright Browser. Closing it after ``connect_over_cdp``
    only disconnects — it never kills the remote browser (that
    is the vendor app's ``stop_profile`` job).
    """
    if playwright is None:
        raise EngineError(
            "Playwright is not available here — cannot attach "
            "to the browser.")
    try:
        return playwright.chromium.connect_over_cdp(
            http_base, timeout=timeout_s * 1000)
    except Exception as exc:  # noqa: BLE001 - attach errors are data
        raise EngineError(
            f"could not attach to the browser at {http_base}: "
            f"{exc}") from exc


def open_attached_page(browser: Any, url: str, *,
                       timeout_s: float = 30.0) -> Any:
    """The page to drive on an attached browser: the first open
    page, or a fresh one; navigated to ``url`` when given."""
    page = None
    try:
        contexts = browser.contexts or []
        for ctx in contexts:
            pages = ctx.pages or []
            if pages:
                page = pages[0]
                break
    except Exception:  # noqa: BLE001 - attach reads are data
        page = None
    if page is None:
        page = browser.new_page()
    if (url or "").strip():
        page.goto(url, wait_until="domcontentloaded",
                  timeout=timeout_s * 1000)
    return page


# -- takeover tab adapter for an attached vendor browser ----------------------
# Duck-typed to the takeover tab protocol (see
# browser/takeover.py TakeoverTabAdapter). The Node frame server
# does the driving over CDP; this adapter only has to answer
# the verdict's two live questions — the tab URL and the CDP
# endpoint — plus the legacy protocol surface. The URL is read
# live from the browser's /json/list (plain HTTP, no Playwright,
# thread-safe), so it stays right as the owner navigates.

class ExternalTabAdapter:
    """A vendor-attached browser as a takeover tab.

    ``http_base`` is the browser's CDP HTTP base. ``url`` is
    the start URL (the live URL is re-read from /json/list on
    every access). Input methods raise — an attached vendor
    browser is driven through the Node live view, never through
    the legacy Python page.
    """

    def __init__(self, http_base: str, url: str = "", *,
                 engine: str = "", profile_id: str = "") -> None:
        self._http_base = (http_base or "").rstrip("/")
        self._url = (url or "").strip()
        self.engine = engine
        self.profile_id = profile_id
        self._target_id: str | None = None
        self.tab_id = f"external-{engine}-{profile_id}"

    @property
    def cdp_http_url(self) -> str:
        return self._http_base

    def _live_target(self) -> dict[str, Any] | None:
        if not self._http_base:
            return None
        try:
            req = urllib.request.Request(
                self._http_base + "/json/list", method="GET")
            with urllib.request.urlopen(req, timeout=2) as resp:
                targets = json.loads(resp.read().decode("utf-8"))
        except Exception:  # noqa: BLE001 - target reads are data
            return None
        if not isinstance(targets, list):
            return None
        pages = [t for t in targets
                 if isinstance(t, dict) and t.get("type") == "page"]
        if not pages:
            return None
        if self._target_id:
            for target in pages:
                if target.get("id") == self._target_id:
                    return target
        target = pages[0]
        self._target_id = str(target.get("id") or "")
        return target

    @property
    def url(self) -> str:
        target = self._live_target()
        if target and target.get("url"):
            return str(target["url"])
        return self._url

    @property
    def title(self) -> str:
        target = self._live_target()
        if target and target.get("title"):
            return str(target["title"])
        return ""

    def html(self) -> str:
        # Slice 17: this used to return "" — the one silent read on a
        # class whose every other method raises an honest EngineError.
        # "" reads as "empty page" to solvers, which could claim a wall
        # cleared from an unread page; docs_for_tab_checked already
        # treats a raise as unreadable, so raising is the safe shape.
        raise EngineError(
            "an attached vendor browser is driven through the "
            "Node live view — use its live view to read the page.")

    def reload(self) -> None:
        raise EngineError(
            "an attached vendor browser is driven through the "
            "Node live view — use its reload button there.")

    def screenshot_png(self) -> bytes:
        raise EngineError(
            "an attached vendor browser is driven through the "
            "Node live view — use its screenshot button there.")

    def click_norm(self, x: float, y: float) -> None:
        raise EngineError(
            "an attached vendor browser is driven through the "
            "Node live view.")

    def type_text(self, text: str) -> None:
        raise EngineError(
            "an attached vendor browser is driven through the "
            "Node live view.")

    def press_key(self, key: str) -> None:
        raise EngineError(
            "an attached vendor browser is driven through the "
            "Node live view.")

    def scroll_norm(self, dx: float, dy: float) -> None:
        raise EngineError(
            "an attached vendor browser is driven through the "
            "Node live view.")

    def close(self) -> None:
        """Nothing to close here — the CDP session is owned by
        the Node frame server and the profile by the vendor app.
        Disconnect + stop happen in the runtime's switch/close
        path (``stop_profile``)."""
        return None
