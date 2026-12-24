"""Hub HTTP server: mesh + sync over one stdlib listener.

Thread-per-connection (``ThreadingHTTPServer``), same pattern as the
stream server. Each request is handled against the hub's own
:class:`LocalTransport` / :class:`LocalPeer`, so remote nodes get exactly
the semantics the local path has — the transport interface's documented
contract ("the reference implementation every remote transport must
match") holds by construction, not by reimplementation.

Auth posture mirrors the main API server: a configured token is required
on every route except ``/``, ``/health`` and ``/ready``
(``Authorization: Bearer <token>``); with no token the server refuses to
bind a non-loopback address, failing fast at startup instead of exposing
an unauthenticated mesh to a LAN.

Mined design notes (see ``docs/MINING_INDEX.md``):

* Long-polling (CouchDB ``_changes?feed=longpoll``, Matrix ``/sync``):
  ``POST /mesh/poll`` accepts ``wait`` and ``GET /sync/pull`` accepts
  ``timeout`` — the server holds the request until work arrives or the
  deadline passes, woken early by ``SyncStore`` notifications.
* Health (gRPC health protocol): ``/health`` always answers 200 with
  per-component ``SERVING``/``NOT_SERVING`` status in the body;
  ``/ready`` is the Kubernetes-style readiness probe (200/503).
* Observability (RQ registries, Syncthing ``strelaysrv /status``,
  Prometheus exposition): ``/mesh/stats``, ``/mesh/jobs``,
  ``/mesh/dead``, ``/metrics``.
* Hardening (Syncthing relay rate limits): per-IP token-bucket rate
  limiting with ``429`` + ``Retry-After``; optional TLS via stdlib
  ``ssl`` (no new dependencies); per-connection socket timeout so a hung
  client cannot park a handler thread forever.
"""

from __future__ import annotations

import hmac
import ipaddress
import json
import math
import os
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from ..core.events import Event, global_bus
from ..core.limits import register_cap
from ..core.logging_setup import get_logger
from ..mesh.errors import MeshError, NodeUnknown, TaskNotFound
from ..mesh.transport import LocalTransport
from ..storage.db import Database
from ..sync.engine import LocalPeer
from ..sync.errors import SyncError
from ..sync.store import SyncRecord, SyncStore
from ..version import __version__

__all__ = [
    "HubServer", "serve", "hub_config",
    "MAX_BODY_BYTES", "PULL_MAX_LIMIT",
    "MAX_WAIT_SECONDS", "DEFAULT_RATE_LIMIT",
]

_log = get_logger(__name__)

#: Largest request body the hub will read — a backstop against a runaway
#: or hostile client. Push batches are already size-bounded client-side
#: (512KB); this is an order of magnitude above any legitimate call.
#: Configurable: ``NM_HUB_MAX_BODY_BYTES`` (bytes, ``0`` = unlimited) or
#: the ``max_body_bytes`` argument to :class:`HubServer` / :func:`serve`.
MAX_BODY_BYTES = 8 * 1024 * 1024

#: Upper bound on one /sync/pull page — protects the hub from a client
#: asking for the whole store in one response. Configurable:
#: ``NM_HUB_PULL_MAX_LIMIT`` (``0`` = unlimited) or the
#: ``pull_max_limit`` argument. The default page stays 500.
PULL_MAX_LIMIT = 5000

#: Upper bound on any long-poll wait (mesh poll ``wait``, sync pull
#: ``timeout``, mesh wait ``timeout``). Keeps one slow client from
#: holding a handler thread — and a shutdown — indefinitely.
#: Configurable: ``NM_HUB_MAX_WAIT_SECONDS`` or the ``max_wait``
#: argument (``0`` = wait without a cap — only for a trusted LAN hub).
MAX_WAIT_SECONDS = 60.0


def _env_int(name: str, default: int) -> int:
    """An int env var, or ``default`` when unset/unparseable."""
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        return int(str(raw).strip())
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    """A finite float env var, or ``default`` when unset/unparseable."""
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = float(str(raw).strip())
    except ValueError:
        return default
    return value if math.isfinite(value) else default


def hub_config() -> dict[str, Any]:
    """The hub's effective limits, after env overrides.

    ``0`` means unlimited for ``max_body_bytes`` / ``pull_max_limit``.
    ``max_wait`` is a safety bound, not a functional cap: it defaults
    to 60s and ``0`` means uncapped waiting (trusted LAN only).
    """
    return {
        "max_body_bytes": _env_int("NM_HUB_MAX_BODY_BYTES", MAX_BODY_BYTES),
        "pull_max_limit": _env_int("NM_HUB_PULL_MAX_LIMIT", PULL_MAX_LIMIT),
        "max_wait_seconds": max(0.0, _env_float(
            "NM_HUB_MAX_WAIT_SECONDS", MAX_WAIT_SECONDS)),
    }

#: Default per-IP request budget: 600 requests per 60s window. Generous
#: for long-polling workers (one request per wait cycle), tight enough to
#: blunt a runaway loop. ``0`` disables the limiter (unlimited requests).
#: Registered cap (slice 31): an earlier comment claimed a rate budget
#: is "not a cap" because 0 = disabled — but disabling the limiter *is*
#: the unlimited end of this knob, and the enforcement site was already
#: 0-guarded (``if rate_limit and rate_limit > 0 else None``).
DEFAULT_RATE_LIMIT = register_cap(
    "NM_HUB_RATE_LIMIT", 600, area="hub",
    what="requests allowed per IP per rate window (0 = no rate limiting)",
    protective=True)

# ── caps registry (hard-cap sweep) ─────────────────────────────────────
# The three hub guards above are already env-driven (hub_config() is
# the reader); registering the specs here makes them visible in the
# caps-status view (/core caps, nm core caps). All three are
# protective: they guard the hub against a runaway or hostile client,
# so they keep finite defaults — still settable to 0 = unlimited.
# NM_HUB_RATE_LIMIT is registered at its definition site above.
_HUB_CAP_SPECS: tuple[tuple[str, int | float, str], ...] = (
    ("NM_HUB_MAX_BODY_BYTES", 8 * 1024 * 1024,
     "largest request body the hub will read, bytes"),
    ("NM_HUB_PULL_MAX_LIMIT", 5000, "upper bound on one /sync/pull page"),
    ("NM_HUB_MAX_WAIT_SECONDS", 60.0, "upper bound on a long-poll wait, seconds"),
)

for _key, _default, _what in _HUB_CAP_SPECS:
    from ..core.limits import register_cap as _register_cap

    _register_cap(_key, _default, area="hub", what=_what, protective=True)
del _key, _default, _what, _register_cap
_RATE_WINDOW_SECONDS = 60.0

_DEFAULT_PULL_LIMIT = 500

_LOOPBACK = {"127.0.0.1", "::1", "localhost"}

#: Routes that skip auth (probes + service index).
_AUTH_EXEMPT = {"/", "/health", "/ready"}

#: Routes that skip rate limiting (probes must never 429).
_RATE_EXEMPT = {"/", "/health", "/ready"}

#: Human-readable route index served at ``GET /``.
#:
#: Content-Security-Policy for every response (MWG legacy-scan audit,
#: 2026-11-14 — the hub set none before this). The hub serves JSON
#: only, so the policy allows nothing at all: no scripts, no styles,
#: no framing. Applied in :meth:`HubServer._send`, the one send point.
CSP = "default-src 'none'; frame-ancestors 'none'"
ROUTE_INDEX = (
    "GET  /",
    "GET  /health",
    "GET  /ready",
    "GET  /metrics",
    "POST /mesh/register",
    "POST /mesh/heartbeat",
    "POST /mesh/deregister",
    "GET  /mesh/nodes",
    "POST /mesh/dispatch",
    "POST /mesh/dispatch-many",
    "POST /mesh/poll",
    "POST /mesh/complete",
    "POST /mesh/fail",
    "POST /mesh/cancel",
    "POST /mesh/progress",
    "GET  /mesh/job",
    "GET  /mesh/jobs",
    "GET  /mesh/dead",
    "POST /mesh/retry-dead",
    "POST /mesh/reclaim",
    "POST /mesh/reap-expired",
    "GET  /mesh/stats",
    "GET  /mesh/wait",
    "POST /mesh/shard/accept",
    "POST /mesh/shard/replica",
    "POST /mesh/shard/membership",
    "POST /mesh/shard/handoff",
    "POST /mesh/shard/mark-handed-off",
    "POST /mesh/shard/promote",
    "GET  /mesh/shard/state",
    "GET  /mesh/shard/membership",
    "GET  /mesh/shard/ownership",
    "GET  /mesh/shard/get",
    "GET  /mesh/shard/snapshot",
    "GET  /mesh/shard/health",
    "POST /sync/push",
    "GET  /sync/pull",
)


def _is_loopback(host: str) -> bool:
    # Wave 22: startswith("127.") accepted "127.evil.example"
    # as loopback, allowing a tokenless hub bind to a public
    # name. Parse the address; only real loopback IPs (and the
    # literal localhost) count.
    name = str(host or "").strip().lower().strip("[]")
    if name == "localhost":
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:
        return False


class _Raw:
    """A non-JSON response body (e.g. Prometheus text)."""

    def __init__(self, content_type: str, body: bytes) -> None:
        self.content_type = content_type
        self.body = body


class _HttpError(Exception):
    """A route-level failure with an HTTP status and machine code."""

    def __init__(self, status: int, code: str, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail


class _RateLimited(Exception):
    """Internal signal: the per-IP bucket is empty."""

    def __init__(self, retry_after: float) -> None:
        super().__init__("rate limited")
        self.retry_after = retry_after


class _RateLimiter:
    """Per-key token bucket (GCRA spirit, stdlib only).

    ``capacity`` requests refill over ``window`` seconds. Thread-safe;
    the bucket map is pruned when it grows past 10k keys so a scan of
    spoofed IPs cannot grow memory without bound.
    """

    def __init__(self, capacity: int, window: float) -> None:
        self.capacity = float(capacity)
        self.window = float(window)
        self._refill = self.capacity / self.window if self.window > 0 else 0.0
        self._buckets: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> tuple[bool, float]:
        """Return ``(allowed, retry_after_seconds)``."""
        now = time.monotonic()
        with self._lock:
            tokens, last = self._buckets.get(key, [self.capacity, now])
            tokens = min(self.capacity, tokens + (now - last) * self._refill)
            if tokens >= 1.0:
                self._buckets[key] = [tokens - 1.0, now]
                if len(self._buckets) > 10_000:
                    # Prune on the allowed path too: a scan of distinct
                    # IPs that never hits the limit must not grow the
                    # bucket map without bound.
                    self._buckets = {
                        k: v for k, v in self._buckets.items()
                        if now - v[1] < self.window * 2
                    }
                return True, 0.0
            retry_after = ((1.0 - tokens) / self._refill
                           if self._refill > 0 else self.window)
            self._buckets[key] = [tokens, now]
            if len(self._buckets) > 10_000:
                self._buckets = {
                    k: v for k, v in self._buckets.items()
                    if now - v[1] < self.window * 2
                }
            return False, max(0.0, retry_after)


def _q(query: dict[str, list[str]], name: str, default: str = "") -> str:
    vals = query.get(name)
    return vals[0] if vals else default


def _qint(query: dict[str, list[str]], name: str, default: int,
          lo: int | None = None, hi: int | None = None) -> int:
    raw = _q(query, name, "")
    if raw == "":
        return default
    try:
        value = int(raw)
    except ValueError:
        raise _HttpError(400, "bad_request",
                         f"bad {name}: {raw!r}") from None
    if lo is not None:
        value = max(lo, value)
    if hi is not None:
        value = min(hi, value)
    return value


def _qfloat(query: dict[str, list[str]], name: str, default: float) -> float:
    raw = _q(query, name, "")
    if raw == "":
        return default
    try:
        value = float(raw)
    except ValueError:
        raise _HttpError(400, "bad_request",
                         f"bad {name}: {raw!r}") from None
    if not math.isfinite(value):
        raise _HttpError(400, "bad_request",
                         f"bad {name}: {raw!r} (not finite)")
    return value


def _body_float(body: dict[str, Any], name: str,
                default: float = 0.0) -> float:
    """Finite float body field; bool/NaN/inf/junk fail as 400."""
    raw = body.get(name)
    if raw in (None, ""):
        return default
    if isinstance(raw, bool):
        raise _HttpError(400, "bad_request", f"bad {name}: {raw!r}")
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise _HttpError(400, "bad_request",
                         f"bad {name}: {raw!r}") from None
    if not math.isfinite(value):
        raise _HttpError(400, "bad_request",
                         f"bad {name}: {raw!r} (not finite)")
    return value


def _body_int(body: dict[str, Any], name: str,
              default: int = 0) -> int:
    """Integer body field; bool/float-drift/junk fail as 400."""
    raw = body.get(name)
    if raw in (None, ""):
        return default
    if isinstance(raw, bool):
        raise _HttpError(400, "bad_request", f"bad {name}: {raw!r}")
    try:
        if isinstance(raw, float) and not raw.is_integer():
            raise ValueError
        return int(raw)
    except (TypeError, ValueError):
        raise _HttpError(400, "bad_request",
                         f"bad {name}: {raw!r}") from None


def _body_str_list(body: dict[str, Any], name: str) -> list[str]:
    """List-of-strings body field. A bare string is a 400, never
    silently iterated character-by-character into capabilities."""
    raw = body.get(name)
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(
            isinstance(v, str) for v in raw):
        raise _HttpError(400, "bad_request",
                         f"{name} must be a list of strings")
    return list(raw)


def _emit(topic: str, data: dict[str, Any]) -> None:
    """Publish a telemetry event. Best-effort: a broken bus or subscriber
    must never break the hub (fail-open telemetry, fail-closed function)."""
    try:
        global_bus.publish(Event(topic=topic, data=data, source=__name__))
    except Exception:  # noqa: BLE001 - telemetry is fail-open
        _log.debug("event %s failed", topic, exc_info=True)


class HubServer:
    """Serve mesh + sync endpoints for remote devices.

    ``db`` is the hub's own database (mesh tables + sync records live in
    it). ``device_id`` names the hub's sync store — the hub is a sync peer
    like any device, so records it relays fan out with its own seq space.

    Optional hardening (all stdlib, all optional):

    * ``certfile``/``keyfile`` — serve HTTPS (TLS 1.2+). May also come
      from ``NM_HUB_CERT``/``NM_HUB_KEY``.
    * ``rate_limit`` — per-IP requests per 60s window (``0`` disables).
      ``NM_HUB_RATE_LIMIT`` overrides the default.
    * ``cors_origins`` — tuple of allowed ``Origin`` values (``"*"`` for
      any); enables CORS headers + ``OPTIONS`` preflight. Off by default.
      ``NM_HUB_CORS_ORIGINS`` (comma-separated) overrides.
    * ``request_timeout`` — per-connection socket timeout, seconds.
    * ``max_wait`` — cap for long-poll ``wait``/``timeout`` params.
    * ``max_body_bytes`` — largest request body accepted (``0`` =
      unlimited). ``NM_HUB_MAX_BODY_BYTES`` overrides the default.
    * ``pull_max_limit`` — upper bound on one /sync/pull page (``0`` =
      unlimited). ``NM_HUB_PULL_MAX_LIMIT`` overrides the default.
    * ``shard_box`` — the :class:`~nomorals.mesh.shard.ShardBox` the
      ``/mesh/shard/*`` wire endpoints serve (cross-machine shard
      forwarding).  Unset: a box is created lazily on first shard
      call, named ``shard_node_id`` / ``NM_HUB_SHARD_NODE`` /
      ``device_id``, stored beside the hub DB (``<db>.shard.db``,
      ``NM_HUB_SHARD_DB`` overrides; in-memory hub → in-memory box).
      ``NM_HUB_SHARD=0`` disables the shard endpoints honestly
      (503 ``shard_disabled``), never a silent 404.
    * ``shard_peers`` — peer hubs for production shard composition
      (``node=url,...`` / mapping / JSON; unset: discovered from
      ``NM_MESH_SHARD_PEERS`` / the durable registry under
      ``$NM_HOME`` / an ``NM_HUB_URL`` candidate).  When peers are
      configured, ``start()`` boot-attaches this hub's shard box
      to them (parallel probe, heartbeat gossip, outbox recovery)
      via :mod:`nomorals.mesh.composition`; a dead peer is
      reported in status, never boot-blocking.  No peers: the
      lazy behaviour above, zero cost.  ``shard_sender`` injects
      the wire sender (tests: in-process fakes, no sockets).

    Plain-argument config wins; when an argument is left at its default
    the matching ``NM_HUB_*`` env var (``TOKEN``, ``HOST``, ``PORT``,
    ``CERT``, ``KEY``, ``RATE_LIMIT``, ``CORS_ORIGINS``) fills it in.
    """

    def __init__(
        self,
        db: Database,
        *,
        host: str = "127.0.0.1",
        port: int = 8861,
        token: str = "",
        device_id: str = "hub",
        certfile: str | None = None,
        keyfile: str | None = None,
        rate_limit: int | None = None,
        rate_window: float = _RATE_WINDOW_SECONDS,
        cors_origins: tuple[str, ...] | None = None,
        request_timeout: float = 30.0,
        max_wait: float = MAX_WAIT_SECONDS,
        max_body_bytes: int | None = None,
        pull_max_limit: int | None = None,
        shard_box: Any = None,
        shard_node_id: str = "",
        shard_db_path: str = "",
        shard_peers: Any = None,
        shard_sender: Any = None,
        shard_home: Any = None,
    ) -> None:
        if db is None:
            raise ValueError("db is required")
        if host == "127.0.0.1":
            host = os.environ.get("NM_HUB_HOST") or host
        if port == 8861:
            port = _env_int("NM_HUB_PORT", port)
        if isinstance(port, bool) or not (0 <= int(port) <= 65535):
            raise ValueError(f"hub port out of range: {port!r}")
        port = int(port)
        if not str(host or "").strip():
            raise ValueError("hub host must be non-empty")
        if not math.isfinite(float(request_timeout)) \
                or float(request_timeout) <= 0:
            raise ValueError("request_timeout must be positive")
        if not math.isfinite(float(rate_window)) or float(rate_window) <= 0:
            raise ValueError("rate_window must be positive")
        if not math.isfinite(float(max_wait)) or float(max_wait) < 0:
            raise ValueError("max_wait must be >= 0 (0 = uncapped)")
        token = token or os.environ.get("NM_HUB_TOKEN") or ""
        if certfile is None:
            certfile = os.environ.get("NM_HUB_CERT") or None
        if keyfile is None:
            keyfile = os.environ.get("NM_HUB_KEY") or None
        if (certfile is None) != (keyfile is None):
            raise ValueError(
                "certfile and keyfile must be given together "
                "(NM_HUB_CERT / NM_HUB_KEY)")
        if rate_limit is None:
            rate_limit = _env_int("NM_HUB_RATE_LIMIT", DEFAULT_RATE_LIMIT)
        if cors_origins is None:
            raw = os.environ.get("NM_HUB_CORS_ORIGINS") or ""
            cors_origins = tuple(
                o.strip() for o in raw.split(",") if o.strip())
        if not token and not _is_loopback(host):
            raise ValueError(
                f"refusing to bind hub to non-loopback {host!r} without a "
                "token — set NM_HUB_TOKEN (or hub.token) first")
        self.db = db
        self.host = host
        self.port = port
        self.token = token
        self.certfile = certfile
        self.keyfile = keyfile
        self.request_timeout = float(request_timeout)
        self.max_wait = max(0.0, float(max_wait))
        # Limits: explicit argument wins, else NM_HUB_* env, else the
        # module default. 0 = unlimited for both.
        if max_body_bytes is None:
            max_body_bytes = _env_int("NM_HUB_MAX_BODY_BYTES",
                                      MAX_BODY_BYTES)
        if pull_max_limit is None:
            pull_max_limit = _env_int("NM_HUB_PULL_MAX_LIMIT",
                                      PULL_MAX_LIMIT)
        self.max_body_bytes = max(0, int(max_body_bytes))
        self.pull_max_limit = max(0, int(pull_max_limit))
        self.cors_origins = tuple(cors_origins)
        self._limiter = (_RateLimiter(rate_limit, rate_window)
                         if rate_limit and rate_limit > 0 else None)
        self.transport = LocalTransport(db)
        self.sync_peer = LocalPeer(SyncStore(db, device_id=device_id))
        # Shard wire endpoints (lazy: no box/lane threads until the
        # first /mesh/shard/* call, so constructing a hub stays cheap).
        self._shard_box = shard_box
        self._shard_service: Any = None
        self._shard_lock = threading.Lock()
        self.shard_node_id = (
            shard_node_id or os.environ.get("NM_HUB_SHARD_NODE")
            or (shard_box.node_id if shard_box is not None else "")
            or device_id)
        self._shard_db_path = (
            shard_db_path or os.environ.get("NM_HUB_SHARD_DB") or "")
        self.shard_enabled = (
            os.environ.get("NM_HUB_SHARD", "1").strip().lower()
            not in ("0", "false", "no", "off"))
        self._shard_peers = shard_peers
        self._shard_sender = shard_sender
        self._shard_home = shard_home
        self._shard_composition: Any = None
        self._shard_attach_error = ""
        self._started_at = time.time()
        self._metrics_lock = threading.Lock()
        self._req_total: dict[tuple[str, str], int] = {}
        self._req_latency: dict[str, list[float]] = {}
        self._scrape_errors: dict[str, int] = {}
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    # ── derived ──────────────────────────────────────────────────────────

    @property
    def tls(self) -> bool:
        return self.certfile is not None

    @property
    def url(self) -> str:
        scheme = "https" if self.tls else "http"
        return f"{scheme}://{self.host}:{self.port}"

    @property
    def uptime_seconds(self) -> float:
        return time.time() - self._started_at

    def status_dict(self) -> dict[str, Any]:
        """Plain status for tools/CLI: address, liveness, limits."""
        return {
            "running": self._server is not None,
            "url": self.url,
            "host": self.host,
            "port": self.port,
            "tls": self.tls,
            "uptime_seconds": round(self.uptime_seconds, 1),
            "max_body_bytes": self.max_body_bytes,
            "max_body_bytes_unlimited": self.max_body_bytes == 0,
            "pull_max_limit": self.pull_max_limit,
            "pull_max_limit_unlimited": self.pull_max_limit == 0,
            "max_wait_seconds": self.max_wait,
            "device_id": getattr(self.sync_peer, "device_id", None)
            if hasattr(self, "sync_peer") else None,
            "shard": {
                "enabled": self.shard_enabled,
                "node_id": self.shard_node_id,
                "serving": self._shard_service is not None,
                "attached": self._shard_composition is not None,
                "peers": (self._shard_composition.peers
                          if self._shard_composition else {}),
                "probe": (self._shard_composition.report.get(
                    "probe", []) if self._shard_composition
                    else []),
                "attach_error": self._shard_attach_error,
                "routes": [r for r in ROUTE_INDEX
                           if "/mesh/shard/" in r],
            },
        }

    @property
    def shard_service(self) -> Any:
        """The hub's shard wire service, created on first use."""
        if self._shard_service is None:
            with self._shard_lock:
                if self._shard_service is None:
                    from ..mesh.shard import ShardBox, shard_sizing
                    from ..mesh.shard_wire import HubShardService
                    box = self._shard_box
                    if box is None:
                        db_path = self._shard_db_path
                        if not db_path:
                            hub_path = getattr(self.db, "path", None)
                            db_path = (f"{hub_path}.shard.db"
                                       if hub_path else ":memory:")
                        box = ShardBox(self.shard_node_id,
                                       db_path=db_path)
                        self._shard_box = box
                    width = max(2, min(8, shard_sizing()["workers"]))
                    self._shard_service = HubShardService(
                        box, workers=width)
        return self._shard_service

    @property
    def shard_box(self) -> Any:
        """The box behind the shard endpoints (creates it lazily)."""
        return self.shard_service.box

    @property
    def shard_composition(self) -> Any:
        """The boot-attached shard composition, or None."""
        return self._shard_composition

    def _boot_attach_shard(self) -> None:
        """Attach this hub's shard box to its peers at start().

        Only when peers are actually configured (explicit /
        ``NM_MESH_SHARD_PEERS`` / durable registry / ``NM_HUB_URL``
        candidate); otherwise the lazy shard service stays lazy
        and boot pays nothing.  Fail-open: an attach failure is
        recorded in status and the hub still serves mesh/sync —
        recovery is ``nm mesh shard attach``, not a dead hub.
        """
        if not self.shard_enabled or self._shard_composition:
            return
        try:
            from ..mesh.composition import attach_shard, discover_peers
            discovery = discover_peers(self._shard_peers,
                                       home=self._shard_home)
            if not discovery["peers"] and not discovery["candidates"]:
                return
            self._shard_composition = attach_shard(
                box=self.shard_box, peers=self._shard_peers,
                home=self._shard_home, token=self.token,
                sender=self._shard_sender)
            self._shard_attach_error = ""
            _log.info("hub shard boot-attached: node=%s peers=%s",
                      self.shard_node_id,
                      sorted(self._shard_composition.peers))
        except Exception as exc:  # noqa: BLE001 - fail-open boot
            self._shard_attach_error = f"{type(exc).__name__}: {exc}"
            _log.warning("hub shard boot-attach failed: %s", exc)

    def _cap_wait(self, wait: float) -> float:
        """Clamp a long-poll wait. ``max_wait == 0`` is owner-uncapped
        (documented), NOT zero wait — the old ``min(wait, 0)`` silently
        disabled every long-poll on an uncapped hub."""
        wait = max(0.0, float(wait))
        return wait if self.max_wait == 0 else min(wait, self.max_wait)

    # ── auth / limits ────────────────────────────────────────────────────

    def _authorized(self, handler: BaseHTTPRequestHandler) -> bool:
        if not self.token:
            return True  # loopback-only binding enforced at construction
        presented = handler.headers.get("Authorization", "")
        if presented[:7].lower() != "bearer ":
            return False
        return hmac.compare_digest(presented[7:].strip(), self.token)

    def _cors_allowed(self, origin: str) -> bool:
        return any(o == "*" or o == origin for o in self.cors_origins)

    def _preflight_headers(self) -> dict[str, str]:
        allow = "*" if "*" in self.cors_origins else ", ".join(
            self.cors_origins)
        return {
            "Access-Control-Allow-Origin": allow,
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
            "Access-Control-Allow-Headers": "Authorization, Content-Type",
            "Access-Control-Max-Age": "86400",
        }

    # ── request handling ─────────────────────────────────────────────────

    def _read_json(self, handler: BaseHTTPRequestHandler) -> dict[str, Any]:
        try:
            length = int(handler.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if self.max_body_bytes and length > self.max_body_bytes:
            raise _HttpError(413, "body_too_large",
                             f"request body {length} bytes exceeds "
                             f"{self.max_body_bytes} byte limit")
        raw = handler.rfile.read(max(length, 0)) if length else b""
        if not raw:
            return {}
        try:
            doc = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise _HttpError(400, "bad_json", f"invalid JSON body: {exc}")
        if not isinstance(doc, dict):
            raise _HttpError(400, "bad_json", "JSON body must be an object")
        return doc

    def _dispatch(self, handler: BaseHTTPRequestHandler,
                  method: str, path: str,
                  query: dict[str, list[str]]
                  ) -> tuple[int, str, bytes, dict[str, str]]:
        """Run one request. Returns (status, content_type, body, headers)."""
        remote = handler.client_address[0] if handler.client_address else "?"
        if method == "OPTIONS":
            if not self.cors_origins:
                raise _HttpError(404, "not_found",
                                 f"no route {method} {path}")
            return 204, "text/plain; charset=utf-8", b"", \
                self._preflight_headers()
        if path not in _RATE_EXEMPT and self._limiter is not None:
            allowed, retry_after = self._limiter.check(remote)
            if not allowed:
                _log.warning("hub rate-limited %s on %s %s", remote,
                             method, path)
                raise _RateLimited(retry_after)
        if path not in _AUTH_EXEMPT and not self._authorized(handler):
            _log.warning("hub unauthorized %s %s from %s", method, path,
                         remote)
            _emit("hub.auth_failed", {"path": path, "remote": remote})
            raise _HttpError(401, "unauthorized",
                             "missing or invalid bearer token")
        body = self._read_json(handler) if method == "POST" else {}
        result = self._route(handler, method, path, query, body)
        if isinstance(result, _Raw):
            return 200, result.content_type, result.body, {}
        raw = json.dumps(result, default=str).encode("utf-8")
        return 200, "application/json; charset=utf-8", raw, {}

    def _send(self, handler: BaseHTTPRequestHandler, status: int,
              content_type: str, raw: bytes,
              extra: dict[str, str]) -> None:
        handler.send_response(status)
        handler.send_header("Content-Type", content_type)
        handler.send_header("Content-Length", str(len(raw)))
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("Content-Security-Policy", CSP)
        handler.send_header("X-Content-Type-Options", "nosniff")
        handler.send_header("Referrer-Policy", "no-referrer")
        handler.send_header("X-Frame-Options", "DENY")
        for key, value in extra.items():
            handler.send_header(key, value)
        origin = handler.headers.get("Origin")
        if self.cors_origins and origin and self._cors_allowed(origin):
            handler.send_header("Access-Control-Allow-Origin", origin)
            handler.send_header("Vary", "Origin")
        handler.end_headers()
        if raw:
            handler.wfile.write(raw)

    _KNOWN_ROUTES = frozenset(
        route.split(None, 1)[1] for route in ROUTE_INDEX)

    def _record(self, path: str, status: int,
                elapsed_ms: float | None = None) -> None:
        # Label cardinality is bounded: unknown paths (scans, typos)
        # aggregate under /other instead of growing the metrics map
        # (and the Prometheus exposition) without bound.
        route = path if path in self._KNOWN_ROUTES else "/other"
        bucket = f"{status // 100}xx"
        with self._metrics_lock:
            key = (route, bucket)
            self._req_total[key] = self._req_total.get(key, 0) + 1
            if elapsed_ms is not None:
                row = self._req_latency.setdefault(route, [0, 0.0, 0.0])
                row[0] += 1
                row[1] += float(elapsed_ms)
                row[2] = max(row[2], float(elapsed_ms))

    _LEARN_ROUTES = frozenset({
        "/mesh/register", "/mesh/dispatch", "/mesh/dispatch-many",
        "/mesh/complete", "/mesh/fail", "/mesh/cancel",
        "/mesh/retry-dead", "/sync/push"})

    def _learn(self, path: str, status: int,
               elapsed_ms: float) -> None:
        """Department-learning wiring, true labels, fail-open.

        Mutating successes teach success; 5xx teaches errored;
        401/429 teach denied (access path — never hub incompetence,
        never success). Probes/polls/reads do not flood the journal.
        """
        try:
            from .department import record_outcome

            if status >= 500:
                record_outcome(f"route:{path}", False,
                               detail=f"HTTP {status}", status="errored",
                               latency_ms=elapsed_ms)
            elif status in (401, 429):
                record_outcome(f"route:{path}", False,
                               detail=f"HTTP {status} (access path)",
                               status="denied", latency_ms=elapsed_ms)
            elif path in self._LEARN_ROUTES and status < 300:
                record_outcome(f"route:{path}", True,
                               latency_ms=elapsed_ms)
        except Exception:  # noqa: BLE001 — learning never breaks serving
            _log.debug("hub learning record failed", exc_info=True)

    def _note_scrape_error(self, source: str) -> None:
        """Count a failed metrics source (tail-74 follow-up feature):
        a stats failure leaves its series absent from the exposition,
        byte-identical to a healthy idle mesh — this counter is the
        scrape-visible trace that it happened."""
        with self._metrics_lock:
            self._scrape_errors[source] = (
                self._scrape_errors.get(source, 0) + 1)

    # ── routes ───────────────────────────────────────────────────────────

    def _route(self, handler: BaseHTTPRequestHandler,
               method: str, path: str,
               query: dict[str, list[str]], body: dict[str, Any]) -> Any:
        # ── service / ops ──
        # Auth-exempt probe paths answer minimally to
        # unauthenticated callers when a token is configured
        # (wave 22): version, node ids, peers and counts are
        # deployment facts, like the API's static /live. Full
        # payloads require auth (or a tokenless loopback hub).
        unauthenticated = bool(self.token) \
            and not self._authorized(handler)
        if method == "GET" and path == "/":
            if unauthenticated:
                return {"ok": True, "service": "nomorals-hub"}
            return {"ok": True, "service": "nomorals-hub",
                    "version": __version__, "url": self.url,
                    "tls": self.tls, "routes": list(ROUTE_INDEX)}
        if method == "GET" and path == "/health":
            health = self._health()
            if unauthenticated:
                return {"ok": bool(health.get("ok"))}
            return health
        if method == "GET" and path == "/ready":
            ready = self._ready()
            if unauthenticated:
                return {"ready": True}
            return ready
        if method == "GET" and path == "/metrics":
            return self._metrics_text()

        # ── mesh: nodes ──
        if method == "POST" and path == "/mesh/register":
            labels = body.get("labels")
            node = self.transport.nodes.register(
                str(body.get("name") or ""),
                platform=str(body.get("platform") or ""),
                capabilities=_body_str_list(body, "capabilities"),
                node_id=body.get("node_id"),
                labels=({str(k): str(v) for k, v in labels.items()}
                        if isinstance(labels, dict) else None),
            )
            return {"ok": True, "node": node.to_dict()}
        if method == "POST" and path == "/mesh/heartbeat":
            node_id = str(body.get("node_id") or "")
            info = body.get("info")
            self.transport.heartbeat(
                node_id,
                info=dict(info) if isinstance(info, dict) else None,
            )
            return {"ok": True}
        if method == "POST" and path == "/mesh/deregister":
            node_id = str(body.get("node_id") or "")
            if not node_id:
                raise _HttpError(400, "bad_request",
                                 "node_id is required")
            self.transport.deregister(node_id)
            return {"ok": True}
        if method == "GET" and path == "/mesh/nodes":
            if _q(query, "all") in ("1", "true", "yes"):
                nodes = self.transport.nodes.list_all()
            else:
                nodes = self.transport.active_nodes()
            return {"ok": True, "nodes": [
                n.to_dict() for n in nodes]}

        # ── mesh: tasks ──
        if method == "POST" and path == "/mesh/dispatch":
            return {"ok": True, "job_id": self._dispatch_one(body)}
        if method == "POST" and path == "/mesh/dispatch-many":
            return {"ok": True, "job_ids": self._dispatch_many(body)}
        if method == "POST" and path == "/mesh/poll":
            wait = self._cap_wait(_body_float(body, "wait", 0.0))
            tasks = self.transport.poll(
                str(body.get("node_id") or ""),
                batch=max(1, _body_int(body, "batch", 5)),
                wait=wait,
            )
            return {"ok": True, "waited": wait > 0,
                    "tasks": [t.to_dict() for t in tasks]}
        if method == "POST" and path == "/mesh/complete":
            self.transport.complete(str(body.get("job_id") or ""),
                                    result=body.get("result"))
            return {"ok": True}
        if method == "POST" and path == "/mesh/fail":
            self.transport.fail(str(body.get("job_id") or ""),
                                error=str(body.get("error") or ""),
                                retry=bool(body.get("retry", True)))
            return {"ok": True}
        if method == "POST" and path == "/mesh/cancel":
            job_id = str(body.get("job_id") or "")
            cancelled = self.transport.cancel(job_id)
            return {"ok": True, "cancelled": bool(cancelled)}
        if method == "POST" and path == "/mesh/progress":
            job_id = str(body.get("job_id") or "")
            node_id = str(body.get("node_id") or "")
            detail = body.get("detail") or {}
            if not isinstance(detail, dict):
                raise _HttpError(400, "bad_request",
                                 "progress detail must be an object")
            alive = self.transport.tasks.heartbeat(job_id, node_id,
                                                   detail=dict(detail))
            return {"ok": True, "lease_alive": bool(alive)}
        if method == "GET" and path == "/mesh/job":
            return {"ok": True, "job": self._job_detail(
                _q(query, "job_id"))}
        if method == "GET" and path == "/mesh/jobs":
            node_id = _q(query, "node") or None
            limit = _qint(query, "limit", 50, lo=1, hi=500)
            jobs = self.transport.tasks.list_live(node_id=node_id,
                                                  limit=limit)
            return {"ok": True, "jobs": [t.to_dict() for t in jobs]}
        if method == "GET" and path == "/mesh/dead":
            limit = _qint(query, "limit", 100, lo=1, hi=500)
            dead = self.transport.tasks.dead(limit=limit)
            return {"ok": True, "jobs": [t.to_dict() for t in dead]}
        if method == "POST" and path == "/mesh/retry-dead":
            job_id = str(body.get("job_id") or "")
            delay = max(0.0, _body_float(body, "delay", 0.0))
            replayed = self.transport.tasks.retry_dead(job_id, delay=delay)
            return {"ok": True, "replayed": bool(replayed)}
        if method == "POST" and path == "/mesh/reclaim":
            n = self.transport.tasks.reclaim()
            return {"ok": True, "reclaimed": int(n)}
        if method == "POST" and path == "/mesh/reap-expired":
            n = self.transport.tasks.reap_expired()
            return {"ok": True, "reaped": int(n)}
        if method == "GET" and path == "/mesh/stats":
            return {"ok": True, "stats": self.transport.stats()}
        if method == "GET" and path == "/mesh/wait":
            return self._wait_for_job(query)

        # ── mesh: shard wire (cross-machine forwarding) ──
        if path.startswith("/mesh/shard/"):
            if not self.shard_enabled:
                raise _HttpError(
                    503, "shard_disabled",
                    "shard endpoints disabled (NM_HUB_SHARD=0)")
            status, data = self.shard_service.handle(
                method, path, query, body)
            if status >= 400:
                raise _HttpError(
                    status, str(data.get("code") or "shard_error"),
                    str(data.get("detail") or data))
            return data

        # ── sync ──
        if method == "POST" and path == "/sync/push":
            return self._sync_push(body)
        if method == "GET" and path == "/sync/pull":
            return self._sync_pull(query)

        raise _HttpError(404, "not_found", f"no route {method} {path}")

    # ── mesh helpers ─────────────────────────────────────────────────────

    def _dispatch_opts(self, body: dict[str, Any]) -> dict[str, Any]:
        payload = body.get("payload") or {}
        if not isinstance(payload, dict):
            raise _HttpError(400, "bad_request",
                             "dispatch payload must be an object")
        caps = _body_str_list(body, "target_capabilities")
        labels = body.get("target_labels")
        expire_after = body.get("expire_after")
        return {
            "task_type": str(body.get("task_type") or ""),
            "payload": payload,
            "origin_node": str(body.get("origin_node") or ""),
            "target_node": body.get("target_node"),
            "priority": _body_int(body, "priority", 0),
            "dedupe_key": (str(body["dedupe_key"])
                           if body.get("dedupe_key") else None),
            "delay": max(0.0, _body_float(body, "delay", 0.0)),
            "max_attempts": max(1, _body_int(body, "max_attempts", 5)),
            "expire_after": (_body_float(body, "expire_after", 0.0)
                             if expire_after not in (None, "") else None),
            "target_capabilities": caps or None,
            "target_labels": ({str(k): str(v) for k, v in labels.items()}
                              if isinstance(labels, dict) and labels
                              else None),
        }

    def _dispatch_one(self, body: dict[str, Any]) -> str:
        opts = self._dispatch_opts(body)
        return self.transport.tasks.dispatch(
            opts.pop("task_type"), opts.pop("payload"), **opts)

    def _dispatch_many(self, body: dict[str, Any]) -> list[str]:
        payloads = body.get("payloads") or []
        if (not isinstance(payloads, list) or not payloads
                or not all(isinstance(p, dict) for p in payloads)):
            raise _HttpError(400, "bad_request",
                             "payloads must be a non-empty list of objects")
        opts = self._dispatch_opts({**body, "payload": {}})
        opts.pop("dedupe_key", None)  # one key can't dedupe a fan-out
        opts.pop("payload", None)  # placeholder only; payloads carry the data
        task_type = opts.pop("task_type")
        return self.transport.tasks.dispatch_many(task_type, payloads,
                                                  **opts)

    def _job_detail(self, job_id: str) -> dict[str, Any]:
        if not job_id:
            raise _HttpError(400, "bad_request", "job_id is required")
        tasks = self.transport.tasks
        job = tasks.queue.get(job_id)
        if job is None:
            raise _HttpError(404, "job_not_found",
                             f"no task with job id {job_id!r}")
        detail = type(tasks)._to_task(job).to_dict()
        detail["progress"] = tasks.progress(job_id)
        try:
            detail["result"] = tasks.result(job_id)
        except TaskNotFound:
            detail["result"] = None
        return detail

    def _wait_for_job(self, query: dict[str, list[str]]) -> dict[str, Any]:
        job_id = _q(query, "job_id")
        if not job_id:
            raise _HttpError(400, "bad_request", "job_id is required")
        timeout = self._cap_wait(_qfloat(query, "timeout", 30.0))
        try:
            result = self.transport.tasks.wait_for_result(
                job_id, timeout=timeout)
        except TaskNotFound:
            raise _HttpError(404, "job_not_found",
                             f"no task with job id {job_id!r}") from None
        except TimeoutError:
            return {"ok": True, "ready": False}
        except MeshError as exc:
            # Terminal but unsuccessful: died or cancelled.
            return {"ok": True, "ready": True, "terminal": True,
                    "error": str(exc)}
        return {"ok": True, "ready": True, "terminal": True,
                "result": result}

    # ── sync helpers ─────────────────────────────────────────────────────

    def _sync_push(self, body: dict[str, Any]) -> dict[str, Any]:
        records = body.get("records") or []
        if not isinstance(records, list):
            raise _HttpError(400, "bad_request",
                             "sync records must be a list")
        # CouchDB _bulk_docs style: per-record results, never one
        # all-or-nothing verdict for a batch with a single bad row.
        valid: list[SyncRecord] = []
        results: list[dict[str, Any]] = []
        for index, doc in enumerate(records):
            if not isinstance(doc, dict):
                results.append({"index": index, "id": None, "ok": False,
                                "error": "record must be an object"})
                continue
            try:
                rec = SyncRecord.from_dict(doc)
            except Exception as exc:  # noqa: BLE001 - per-record report
                results.append({"index": index, "id": doc.get("key"),
                                "ok": False,
                                "error": f"bad_record: {exc}"})
                continue
            valid.append(rec)
            results.append({"index": index, "id": rec.key, "ok": True})
        applied = self.sync_peer.push_records(valid)
        return {"ok": True, "applied": int(applied), "results": results}

    def _sync_pull(self, query: dict[str, list[str]]) -> dict[str, Any]:
        limit = self._pull_limit(query, hi=self.pull_max_limit)
        store = self.sync_peer.store
        timeout = self._cap_wait(_qfloat(query, "timeout", 0.0))
        if "since_seq" in query:
            seq = _qint(query, "since_seq", 0)
            recs = self._pull_wait_seq(store, seq, limit, timeout)
            last = recs[-1].seq if recs else seq
            return {"ok": True,
                    "records": [r.to_dict() for r in recs],
                    "last_seq": store.max_seq(),
                    "pending": store.count_since_seq(last)}
        if "since_ts" in query:
            since = _qfloat(query, "since_ts", 0.0)
            all_recs = store.list_changed_since(since)
            page = all_recs[:limit]
            return {"ok": True,
                    "records": [r.to_dict() for r in page],
                    "last_seq": store.max_seq(),
                    "pending": max(0, len(all_recs) - len(page))}
        raise _HttpError(400, "bad_request",
                         "sync pull needs since_seq or since_ts")

    def _pull_wait_seq(self, store: SyncStore, seq: int, limit: int,
                       timeout: float) -> list[SyncRecord]:
        """Seq-cursor pull, long-polling when ``timeout`` > 0.

        Matrix ``/sync`` / CouchDB ``longpoll`` semantics: hold the
        request open until a record lands or the deadline passes. The
        store's subscriber list wakes sleepers the moment a push is
        applied — no blind re-polling.
        """
        if timeout <= 0:
            return store.list_since_seq(seq, limit=limit)
        arrived = threading.Event()

        def _wake(rec: SyncRecord) -> None:
            arrived.set()

        # Subscribe BEFORE the first read: a notify that lands between
        # read and wait sets the event, so we never sleep through data.
        store.subscribe(_wake)
        try:
            recs = store.list_since_seq(seq, limit=limit)
            if not recs:
                arrived.wait(timeout)
                recs = store.list_since_seq(seq, limit=limit)
        finally:
            store.unsubscribe(_wake)
        return recs

    @staticmethod
    def _pull_limit(query: dict[str, list[str]], *,
                    hi: int) -> int:
        if hi and hi > 0:
            return _qint(query, "limit", _DEFAULT_PULL_LIMIT,
                         lo=1, hi=hi)
        # hi == 0 means unlimited: no upper clamp, floor at 1.
        return _qint(query, "limit", _DEFAULT_PULL_LIMIT, lo=1, hi=None)

    # ── ops helpers ──────────────────────────────────────────────────────

    def _component_status(self) -> dict[str, dict[str, Any]]:
        """gRPC-health-style per-component checks (SERVING/NOT_SERVING)."""
        comps: dict[str, dict[str, Any]] = {}
        try:
            latency_ms = self.transport.ping() * 1000.0
            comps["mesh"] = {"status": "SERVING",
                             "latency_ms": round(latency_ms, 2)}
        except Exception as exc:  # noqa: BLE001 - health must not raise
            comps["mesh"] = {"status": "NOT_SERVING", "error": str(exc)}
        try:
            alive = bool(self.sync_peer.ping())
            comps["sync"] = {"status": "SERVING" if alive else "NOT_SERVING"}
        except Exception as exc:  # noqa: BLE001 - health must not raise
            comps["sync"] = {"status": "NOT_SERVING", "error": str(exc)}
        # Shard wire: lazy service, so "ready" is the truthful state
        # before the first shard call; disabled is reported, and
        # does not fail readiness for mesh/sync-only hubs.
        comps["shard"] = {
            "status": "SERVING" if self.shard_enabled else "DISABLED",
            "node_id": self.shard_node_id,
            "serving": self._shard_service is not None,
            "attached": self._shard_composition is not None,
            "peers": (sorted(self._shard_composition.peers)
                      if self._shard_composition else []),
        }
        return comps

    def _health(self) -> dict[str, Any]:
        components = self._component_status()
        ok = all(c["status"] in ("SERVING", "DISABLED")
                 for c in components.values())
        try:
            totals = self.transport.stats().get("totals", {})
        except Exception:  # noqa: BLE001 - health must not raise
            totals = {}
        try:
            nodes_active = len(self.transport.active_nodes())
        except Exception:  # noqa: BLE001 - health must not raise
            nodes_active = -1
        try:
            head_seq = self.sync_peer.store.max_seq()
        except Exception:  # noqa: BLE001 - health must not raise
            head_seq = -1
        return {
            "ok": ok,
            "version": __version__,
            "ts": time.time(),
            "uptime_seconds": round(self.uptime_seconds, 1),
            "tls": self.tls,
            "components": components,
            "nodes_active": nodes_active,
            "mesh_tasks": totals,
            "sync_head_seq": head_seq,
        }

    def _ready(self) -> dict[str, Any]:
        components = self._component_status()
        failing = [name for name, comp in components.items()
                   if comp["status"] not in ("SERVING", "DISABLED")]
        if failing:
            raise _HttpError(503, "not_ready",
                             "failing components: " + ", ".join(failing))
        return {"ready": True, "components": components}

    def _metrics_text(self) -> _Raw:
        """Prometheus text exposition (``text/plain; version=0.0.4``)."""
        lines = [
            "# HELP nomorals_hub_requests_total HTTP requests served.",
            "# TYPE nomorals_hub_requests_total counter",
        ]
        with self._metrics_lock:
            items = sorted(self._req_total.items())
        def _esc(value: str) -> str:
            return (value.replace("\\", "\\\\")
                    .replace('"', '\\"').replace("\n", "\\n"))

        for (route, status), count in items:
            lines.append(
                f'nomorals_hub_requests_total{{route="{_esc(route)}",'
                f'status="{_esc(status)}"}} {count}')
        lines += [
            "# HELP nomorals_hub_request_latency_ms_mean Mean request "
            "latency by route.",
            "# TYPE nomorals_hub_request_latency_ms_mean gauge",
        ]
        with self._metrics_lock:
            latency_items = sorted(self._req_latency.items())
        for route, (count, total_ms, _max_ms) in latency_items:
            lines.append(
                f'nomorals_hub_request_latency_ms_mean'
                f'{{route="{_esc(route)}"}} {total_ms / max(count, 1):.3f}')
        lines += [
            "# HELP nomorals_hub_uptime_seconds Hub uptime.",
            "# TYPE nomorals_hub_uptime_seconds gauge",
            f"nomorals_hub_uptime_seconds {self.uptime_seconds:.1f}",
            "# HELP nomorals_hub_nodes_active Freshly-heartbeating nodes.",
            "# TYPE nomorals_hub_nodes_active gauge",
        ]
        try:
            lines.append(
                f"nomorals_hub_nodes_active "
                f"{len(self.transport.active_nodes())}")
        except Exception:  # noqa: BLE001 - metrics must not raise
            lines.append("nomorals_hub_nodes_active -1")
        lines += [
            "# HELP nomorals_hub_mesh_tasks Mesh tasks by status.",
            "# TYPE nomorals_hub_mesh_tasks gauge",
        ]
        try:
            totals = self.transport.stats().get("totals", {})
            for status, count in sorted(totals.items()):
                lines.append(
                    f'nomorals_hub_mesh_tasks{{status="{status}"}} {count}')
        except Exception:  # noqa: BLE001 - metrics must not raise
            self._note_scrape_error("mesh_tasks")
        lines += [
            "# HELP nomorals_hub_sync_head_seq Sync store head sequence.",
            "# TYPE nomorals_hub_sync_head_seq gauge",
        ]
        try:
            lines.append(
                f"nomorals_hub_sync_head_seq {self.sync_peer.store.max_seq()}")
        except Exception:  # noqa: BLE001 - metrics must not raise
            self._note_scrape_error("sync_head_seq")
        # Scrape-error series LAST: it must reflect failures from
        # THIS exposition pass as well as earlier ones.
        lines += [
            "# HELP nomorals_hub_scrape_errors_total Metrics source "
            "failures during exposition.",
            "# TYPE nomorals_hub_scrape_errors_total counter",
        ]
        with self._metrics_lock:
            scrape_items = sorted(self._scrape_errors.items())
        for source, count in scrape_items:
            lines.append(
                f'nomorals_hub_scrape_errors_total{{source="{source}"}} '
                f'{count}')
        text = "\n".join(lines) + "\n"
        return _Raw("text/plain; version=0.0.4; charset=utf-8",
                    text.encode("utf-8"))

    # ── lifecycle ────────────────────────────────────────────────────────

    def start(self, background: bool = True) -> None:
        if self._server is not None:
            raise RuntimeError("hub server already started")
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            server_version = f"NoMoralsHub/{__version__}"

            def log_message(self, fmt: str, *args: Any) -> None:
                _log.debug("hub %s - %s", self.address_string(), fmt % args)

            def _handle(self, method: str) -> None:
                started = time.monotonic()
                parsed = urlparse(self.path)
                path = parsed.path
                query = parse_qs(parsed.query)
                status, content_type, raw, extra = (
                    500, "application/json; charset=utf-8", b"{}", {})
                try:
                    (status, content_type, raw,
                     extra) = server._dispatch(
                         self, "GET" if method == "HEAD" else method,
                         path, query)
                except _HttpError as exc:
                    status = exc.status
                    raw = json.dumps({
                        "ok": False, "code": exc.code, "error": exc.code,
                        "detail": exc.detail}).encode("utf-8")
                except _RateLimited as exc:
                    status = 429
                    extra = {"Retry-After": str(max(
                        1, int(math.ceil(exc.retry_after))))}
                    raw = json.dumps({
                        "ok": False, "code": "rate_limited",
                        "error": "rate_limited",
                        "detail": "too many requests; slow down"}).encode(
                            "utf-8")
                except NodeUnknown as exc:
                    status = 404
                    raw = json.dumps({
                        "ok": False, "code": "node_unknown",
                        "error": "node_unknown",
                        "detail": str(exc)}).encode("utf-8")
                except TaskNotFound as exc:
                    status = 404
                    raw = json.dumps({
                        "ok": False, "code": "job_not_found",
                        "error": "job_not_found",
                        "detail": str(exc)}).encode("utf-8")
                except ValueError as exc:
                    status = 400
                    raw = json.dumps({
                        "ok": False, "code": "bad_request",
                        "error": "bad_request",
                        "detail": str(exc)}).encode("utf-8")
                except (MeshError, SyncError) as exc:
                    _log.exception("hub route %s %s failed", method, path)
                    status = 500
                    raw = json.dumps({
                        "ok": False, "code": "hub_error",
                        "error": "hub_error",
                        "detail": str(exc)}).encode("utf-8")
                except Exception as exc:  # noqa: BLE001 - hub must stay up
                    _log.exception("hub route %s %s failed", method, path)
                    status = 500
                    raw = json.dumps({
                        "ok": False, "code": "internal",
                        "error": "internal",
                        "detail": str(exc)}).encode("utf-8")
                try:
                    server._send(self, status, content_type,
                                 b"" if method == "HEAD" else raw, extra)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    # A client that hung up mid-response is not a hub
                    # failure and must not kill the handler thread
                    # noisily or skip metrics/learning.
                    _log.debug("hub client disconnected on %s %s",
                               method, path)
                elapsed_ms = (time.monotonic() - started) * 1000.0
                server._record(path, status, elapsed_ms)
                server._learn(path, status, elapsed_ms)
                _log.debug("hub %s %s -> %d (%.1f ms)", method, path,
                           status, elapsed_ms)

            def do_GET(self) -> None:  # noqa: N802
                self._handle("GET")

            def do_POST(self) -> None:  # noqa: N802
                self._handle("POST")

            def do_OPTIONS(self) -> None:  # noqa: N802
                self._handle("OPTIONS")

            def do_HEAD(self) -> None:  # noqa: N802
                self._handle("HEAD")

        Handler.timeout = self.request_timeout
        self._started_at = time.time()
        self._server = ThreadingHTTPServer((self.host, self.port), Handler)
        # Handler threads must never block interpreter shutdown; a
        # bounded long-poll (max_wait) is the worst case a stop() waits out.
        self._server.daemon_threads = True
        if self.certfile:
            try:
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                if hasattr(ssl, "TLSVersion"):
                    context.minimum_version = ssl.TLSVersion.TLSv1_2
                context.load_cert_chain(self.certfile, self.keyfile)
                self._server.socket = context.wrap_socket(
                    self._server.socket, server_side=True)
            except BaseException:
                # A bad cert must not leak the bound socket or leave
                # the server half-started and un-retryable.
                self._server.server_close()
                self._server = None
                raise
        self.port = self._server.server_address[1]  # port=0 → real port
        self._boot_attach_shard()
        _emit("hub.started", {"host": self.host, "port": self.port,
                              "url": self.url, "tls": self.tls})
        if background:
            self._thread = threading.Thread(
                target=self._server.serve_forever,
                name="hub-server",
                daemon=True,
            )
            self._thread.start()
            _log.info("hub server on %s:%d (background)", self.host, self.port)
        else:
            _log.info("hub server on %s:%d (foreground)", self.host, self.port)
            self._server.serve_forever()

    def stop(self) -> None:
        was_running = self._server is not None or self._thread is not None
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
        if self._shard_composition is not None:
            # Leave + gossip; the box is hub-owned (a restart
            # re-serves it), so composition must not close it.
            try:
                self._shard_composition.close(close_box=False)
            except Exception:  # noqa: BLE001 — stop must finish
                _log.warning("hub shard composition close failed",
                             exc_info=True)
            self._shard_composition = None
        if self._shard_service is not None:
            try:
                self._shard_service.close()
            except Exception:  # noqa: BLE001 — stop must finish
                _log.warning("hub shard service close failed",
                             exc_info=True)
            self._shard_service = None
        if was_running:
            _emit("hub.stopped", {"host": self.host, "port": self.port,
                                  "url": self.url})


def serve(
    db: Database,
    *,
    host: str = "127.0.0.1",
    port: int = 8861,
    token: str = "",
    device_id: str = "hub",
    certfile: str | None = None,
    keyfile: str | None = None,
    rate_limit: int | None = None,
    rate_window: float = 60.0,
    cors_origins: tuple[str, ...] | None = None,
    request_timeout: float = 30.0,
    max_wait: float = MAX_WAIT_SECONDS,
    max_body_bytes: int | None = None,
    pull_max_limit: int | None = None,
    shard_box: Any = None,
    shard_node_id: str = "",
    shard_db_path: str = "",
    shard_peers: Any = None,
    shard_sender: Any = None,
    shard_home: Any = None,
    background: bool = True,
) -> HubServer:
    """Start the hub server. Returns the server instance.

    Extra keyword arguments (``certfile``, ``keyfile``, ``rate_limit``,
    ``rate_window``, ``cors_origins``, ``request_timeout``, ``max_wait``,
    ``max_body_bytes``, ``pull_max_limit``, ``shard_box``,
    ``shard_node_id``, ``shard_db_path``)
    are passed to :class:`HubServer`; unset values fall back to
    ``NM_HUB_*`` env vars.
    """
    server = HubServer(db, host=host, port=port, token=token,
                       device_id=device_id, certfile=certfile,
                       keyfile=keyfile, rate_limit=rate_limit,
                       rate_window=rate_window,
                       cors_origins=cors_origins,
                       request_timeout=request_timeout, max_wait=max_wait,
                       max_body_bytes=max_body_bytes,
                       pull_max_limit=pull_max_limit,
                       shard_box=shard_box,
                       shard_node_id=shard_node_id,
                       shard_db_path=shard_db_path,
                       shard_peers=shard_peers,
                       shard_sender=shard_sender,
                       shard_home=shard_home)
    server.start(background=background)
    return server
