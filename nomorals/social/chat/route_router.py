"""Multi-route router: capability-best route, honest failover, exactly once.

Devon is not bound to one connection route per platform (Stephanie,
wave 18). Telegram can be reached over the Bot API, MTProto as the
bot, and MTProto as the user account — each with different powers
(buttons/ephemeral vs participant reads/poll votes). WhatsApp can be
reached over the Go/whatsmeow bridge, the Node/Baileys bridge, and —
where it fits — the official WhatsApp Cloud API (templates and the
24h window, but no groups, no status, no self-chat). A send picks the
best route for the job instead of inheriting whichever adapter
happened to be wired first.

The router's laws:

* **Capability-best.** A route that cannot do the job (no buttons, no
  participant read, no group) is not a candidate, however healthy.
  Among capable routes: owner preference first (sovereignty — a
  preferred route is used while it is up), then health, then cost,
  then latency. :meth:`RouteRouter.explain` names why every other
  route lost, so "why did this go out over Baileys" is answerable.
* **Failover only on actual failure.** A success is final — no
  speculative second send. A definitive non-retryable refusal (chat
  gone, permission denied) is final too: another route would fail
  the same way or, worse, succeed somewhere the first refusal was
  protecting. Only a retryable failure (transport down, 5xx,
  rate-limit with another route available) moves to the next route.
* **Ambiguity never duplicates.** A failure where delivery is
  unknown (timeout after the bytes may have landed) stops the
  failover chain and parks the dedupe key as *uncertain*: exactly
  once beats at-least-once for a message a human will read twice.
  Reconciliation (read-back / receipt check) releases the key.
* **Exactly-once dedupe seam.** Every send carries a dedupe key
  claimed in a ledger before the first attempt. A completed key
  returns its stored result without touching a route; an in-flight
  or uncertain key refuses a second sender. The in-memory ledger
  ships here; a durable ledger implements the same three verbs.

Wave 19: :class:`SqliteDedupeLedger` is the durable option — the
same claim verbs over an on-disk SQLite store, so exactly-once
survives a process restart (a completed key still dedupes, a key
left in-flight by a crash parks *uncertain* instead of resending).

Pure machinery: routes are descriptors, senders are injected
callables, health/latency are fed back from real attempts. Adapters
register their routes and execute the chosen one; this module owns
the decision, never the socket.
"""

from __future__ import annotations

import json
import uuid
import sqlite3
import threading
import time
from pathlib import Path
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Iterable, Mapping, Protocol

__all__ = [
    "Route",
    "RouteHealth",
    "RouteRequest",
    "SendOutcome",
    "Attempt",
    "RouteResult",
    "NoRouteError",
    "DuplicateDeliveryError",
    "DedupeLedger",
    "InMemoryDedupeLedger",
    "SqliteDedupeLedger",
    "durable_ledger",
    "RouteRouter",
    "default_routes",
    # wave 20: chunked + live-card send path (parity remedies)
    "ChunkedResult",
    "CardResult",
]


class RouteHealth(str, Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"    # up, but erroring/slow — usable, ranked last
    DOWN = "down"            # not a candidate until it recovers
    UNKNOWN = "unknown"      # never probed — usable, ranked below healthy


_HEALTH_RANK = {RouteHealth.HEALTHY: 0, RouteHealth.UNKNOWN: 1,
                RouteHealth.DEGRADED: 2, RouteHealth.DOWN: 3}


@dataclass(frozen=True)
class Route:
    """One connection route to a platform, as a descriptor.

    ``available=False`` records a route that exists in the design but
    is not provisioned (official WhatsApp Cloud today): it appears in
    explanations with its remedy, and is never picked.
    """

    id: str
    platform: str            # telegram | whatsapp | discord | web | cli
    transport: str           # bot-api | mtproto-bot | mtproto-userbot |
                             # whatsmeow | baileys | wa-cloud | gateway…
    capabilities: frozenset[str]
    available: bool = True
    cost_per_message: float = 0.0   # relative units; Cloud/SMS > 0
    base_latency_ms: float = 250.0  # prior until EWMA evidence lands
    chat_kinds: frozenset[str] = frozenset({"dm", "group", "channel"})
    notes: str = ""

    def missing(self, required: Iterable[str]) -> frozenset[str]:
        return frozenset(required) - self.capabilities


def _caps(*caps: str) -> frozenset[str]:
    return frozenset(caps)


def default_routes() -> tuple[Route, ...]:
    """The declared route table (descriptor rule: one row per route).

    Capability claims are grounded in the shipped adapters/bridges:
    Bot API buttons+edit+ephemeral; MTProto participant reads and
    poll votes the Bot API cannot do; a user account renders no
    native keyboards; both WhatsApp bridges render interactive/list
    buttons and edit own messages inside the window; Cloud API is
    template/24h-window business messaging with no groups/status/
    self-chat, and is not provisioned yet.
    """
    tg_bot = _caps("text", "buttons", "edit", "media", "file",
                   "voice_note", "reactions", "polls", "group_admin",
                   "typing", "ephemeral", "callbacks")
    return (
        Route(
            id="tg-bot-api-personal", platform="telegram",
            transport="bot-api", capabilities=tg_bot,
            base_latency_ms=200.0,
            notes="owner-only personal bot (Bot API HTTPS)"),
        Route(
            id="tg-bot-api-public", platform="telegram",
            transport="bot-api", capabilities=tg_bot,
            base_latency_ms=200.0,
            notes="gated public bot (Bot API HTTPS)"),
        Route(
            id="tg-mtproto-bot", platform="telegram",
            transport="mtproto-bot",
            capabilities=tg_bot | _caps("participants", "history",
                                        "stories"),
            base_latency_ms=300.0,
            notes="bot token over MTProto: Bot API powers plus "
                  "participant/history reads"),
        Route(
            id="tg-mtproto-userbot", platform="telegram",
            transport="mtproto-userbot",
            # No buttons/ephemeral/callbacks: user-account keyboards
            # render as nothing in official clients.
            capabilities=_caps("text", "edit", "media", "file",
                               "voice_note", "reactions", "polls",
                               "poll_vote", "group_admin", "typing",
                               "participants", "history", "stories",
                               "saved_messages"),
            base_latency_ms=300.0,
            notes="own account over MTProto (Telethon): the only "
                  "route that reads full participant lists, votes "
                  "in polls, and posts as the owner"),
        Route(
            id="wa-whatsmeow", platform="whatsapp",
            transport="whatsmeow",
            capabilities=_caps("text", "buttons", "edit", "media",
                               "file", "voice_note", "reactions",
                               "polls", "group_admin", "typing",
                               "status_post", "participants",
                               "read_receipts"),
            base_latency_ms=350.0,
            notes="Go bridge (whatsmeow), default engine; group "
                  "status text posts ride this route"),
        Route(
            id="wa-baileys", platform="whatsapp",
            transport="baileys",
            capabilities=_caps("text", "buttons", "edit", "media",
                               "file", "voice_note", "reactions",
                               "polls", "group_admin", "typing",
                               "status_post", "participants",
                               "read_receipts", "catalog"),
            base_latency_ms=450.0,
            notes="Node bridge (Baileys); Business catalog writes "
                  "ride this engine, pacing guard applies"),
        Route(
            id="wa-cloud", platform="whatsapp",
            transport="wa-cloud",
            capabilities=_caps("text", "buttons", "media", "file",
                               "templates", "read_receipts"),
            available=False, cost_per_message=1.0,
            base_latency_ms=500.0,
            chat_kinds=frozenset({"dm"}),
            notes="official WhatsApp Cloud API: fits stranger/"
                  "business DMs (templates, 24h window); cannot do "
                  "groups, status, or the self-chat. Not "
                  "provisioned — remedy: register a Cloud number "
                  "and flip available"),
        Route(
            id="discord-gateway", platform="discord",
            transport="gateway",
            capabilities=_caps("text", "buttons", "edit", "media",
                               "file", "reactions", "group_admin",
                               "typing", "callbacks"),
            base_latency_ms=250.0,
            notes="DiscordAdapter gateway + interactions"),
        Route(
            id="web-console", platform="web", transport="http",
            capabilities=_caps("text", "media", "file"),
            base_latency_ms=50.0, chat_kinds=frozenset({"dm"}),
            notes="authorized web console"),
        Route(
            id="cli-local", platform="cli", transport="stdio",
            capabilities=_caps("text", "file"),
            base_latency_ms=5.0, chat_kinds=frozenset({"dm"}),
            notes="local console; media prints as a path line"),
        # Wave 22: SMS + webhook adapters existed with no route
        # rows, so multi-route selection could not see (or
        # honestly refuse) them. SMS is off by default and billed
        # per segment: not provisioned until the owner opts in
        # with a Twilio number, DM-only, text-only.
        Route(
            id="sms-twilio", platform="sms", transport="twilio",
            capabilities=_caps("text"),
            available=False, cost_per_message=1.0,
            base_latency_ms=800.0, chat_kinds=frozenset({"dm"}),
            notes="SMS fallback (Twilio): restricted command set, "
                  "160-char segments, no media/buttons/edit. Not "
                  "provisioned — remedy: NM_CHAT_SMS_ENABLED=1 + "
                  "a configured from-number, then flip available"),
        Route(
            id="webhook-http", platform="webhook",
            transport="http",
            capabilities=_caps("text"),
            base_latency_ms=100.0,
            chat_kinds=frozenset({"dm", "group"}),
            notes="inbound JSON webhook; replies via reply_url "
                  "or captured parts, no buttons/edit/media"),
    )


@dataclass(frozen=True)
class RouteRequest:
    platform: str
    capabilities: frozenset[str] = frozenset({"text"})
    chat_kind: str = "dm"
    #: Per-request owner preference (route ids, best first). Overrides
    #: the router's standing preference for the platform.
    prefer: tuple[str, ...] = ()


@dataclass(frozen=True)
class SendOutcome:
    """What one route attempt did, as reported by the sender.

    ``retryable`` marks a failure another route could plausibly
    survive (transport/5xx/rate-limit). ``delivery_unknown`` marks
    the ambiguous class (timeout/reset after possible delivery):
    failover is forbidden until reconciliation.
    """

    ok: bool
    message_id: str = ""
    error: str = ""
    retryable: bool = False
    delivery_unknown: bool = False


@dataclass(frozen=True)
class Attempt:
    route_id: str
    outcome: SendOutcome
    latency_ms: float


@dataclass(frozen=True)
class RouteResult:
    ok: bool
    route_id: str = ""           # route that delivered ("" if none)
    message_id: str = ""
    attempts: tuple[Attempt, ...] = ()
    deduped: bool = False        # returned from the ledger, not sent
    uncertain: bool = False      # delivery unknown; key parked
    error: str = ""


@dataclass(frozen=True)
class ChunkedResult:
    """Outcome of a multi-part (lossless-chunked) send.

    ``ok`` only when every part landed. Parts land strictly in
    order: a failed/uncertain part stops the chain (later parts are
    never sent past a hole), and each part carries its own dedupe
    key, so a retry of the whole chunked send resumes after the
    parts that already landed instead of duplicating them.
    """

    ok: bool
    parts: tuple[RouteResult, ...] = ()
    total: int = 0
    uncertain: bool = False
    error: str = ""

    @property
    def delivered_parts(self) -> int:
        return sum(1 for p in self.parts if p.ok)

    @property
    def deduped_parts(self) -> int:
        return sum(1 for p in self.parts if p.deduped)


@dataclass(frozen=True)
class CardResult:
    """Outcome of publishing/updating a live card.

    ``edited`` is True only when the previous message was edited in
    place on a route that supports edits; otherwise a fresh card was
    sent (``edited=False``, new ``message_id``) — never a silent
    pretend-edit on a route that cannot edit.
    """

    result: RouteResult
    edited: bool = False

    @property
    def ok(self) -> bool:
        return self.result.ok

    @property
    def route_id(self) -> str:
        return self.result.route_id

    @property
    def message_id(self) -> str:
        return self.result.message_id


class NoRouteError(RuntimeError):
    """No capable, available, up route — with per-route reasons."""


class DuplicateDeliveryError(RuntimeError):
    """Dedupe key already in flight or parked uncertain."""


# ── dedupe ledger seam ───────────────────────────────────────────────


class DedupeLedger(Protocol):
    """Exactly-once claim store. Three verbs, any backend.

    ``claim`` returns ``"claimed"`` (caller owns the send),
    ``"done"`` (a stored result exists — read it with ``result``),
    ``"in_flight"`` or ``"uncertain"`` (another send owns / may have
    delivered; do not send). ``complete`` stores the final result;
    ``release`` frees a definitively-failed key for a later retry;
    ``park_uncertain`` holds a possibly-delivered key until
    reconciliation calls ``release`` or ``complete``.
    """

    def claim(self, key: str) -> str: ...
    def state(self, key: str) -> str: ...
    def result(self, key: str) -> RouteResult | None: ...
    def complete(self, key: str, result: RouteResult) -> None: ...
    def release(self, key: str) -> None: ...
    def park_uncertain(self, key: str, result: RouteResult) -> None: ...


class InMemoryDedupeLedger:
    """Thread-safe in-process ledger with TTL on completed keys."""

    def __init__(self, *, ttl_s: float = 3600.0,
                 lease_s: float = 300.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._ttl = ttl_s
        self._lease = lease_s
        self._clock = clock
        self._lock = threading.Lock()
        self._state: dict[str, tuple[str, RouteResult | None, float]] = {}

    def _prune(self, now: float) -> None:
        # ttl_s <= 0 means done keys never expire (the pending-
        # store convention); expiring them instantly would
        # silently disable dedupe.
        if self._ttl <= 0:
            return
        expired = [k for k, (state, _, ts) in self._state.items()
                   if state == "done" and now - ts > self._ttl]
        for key in expired:
            del self._state[key]

    def claim(self, key: str) -> str:
        with self._lock:
            now = self._clock()
            self._prune(now)
            entry = self._state.get(key)
            if entry is None:
                self._state[key] = ("in_flight", None, now)
                return "claimed"
            if entry[0] == "in_flight" and self._lease \
                    and now - entry[2] > self._lease:
                # Sender died mid-send (parity with the SQLite
                # ledger): delivery unknown, park uncertain —
                # never reclaim for a duplicate, never wedge
                # in_flight forever.
                self._state[key] = ("uncertain", entry[1], now)
                return "uncertain"
            return entry[0]

    def state(self, key: str) -> str:
        with self._lock:
            entry = self._state.get(key)
            return entry[0] if entry else ""

    def result(self, key: str) -> RouteResult | None:
        with self._lock:
            entry = self._state.get(key)
            return entry[1] if entry else None

    def complete(self, key: str, result: RouteResult) -> None:
        with self._lock:
            self._state[key] = ("done", result, self._clock())

    def release(self, key: str) -> None:
        with self._lock:
            self._state.pop(key, None)

    def park_uncertain(self, key: str, result: RouteResult) -> None:
        with self._lock:
            self._state[key] = ("uncertain", result, self._clock())



def _result_to_json(result: RouteResult) -> str:
    return json.dumps({
        "ok": result.ok, "route_id": result.route_id,
        "message_id": result.message_id, "deduped": result.deduped,
        "uncertain": result.uncertain, "error": result.error,
        "attempts": [{
            "route_id": a.route_id, "latency_ms": a.latency_ms,
            "outcome": {
                "ok": a.outcome.ok, "message_id": a.outcome.message_id,
                "error": a.outcome.error,
                "retryable": a.outcome.retryable,
                "delivery_unknown": a.outcome.delivery_unknown}}
            for a in result.attempts]})


def _result_from_json(raw: str | None) -> RouteResult | None:
    if not raw:
        return None
    try:
        data = json.loads(raw)
        return RouteResult(
            ok=bool(data["ok"]), route_id=str(data.get("route_id") or ""),
            message_id=str(data.get("message_id") or ""),
            attempts=tuple(Attempt(
                route_id=str(a["route_id"]),
                outcome=SendOutcome(**a["outcome"]),
                latency_ms=float(a.get("latency_ms") or 0.0))
                for a in data.get("attempts") or ()),
            deduped=bool(data.get("deduped")),
            uncertain=bool(data.get("uncertain")),
            error=str(data.get("error") or ""))
    except (ValueError, KeyError, TypeError):
        return None


class SqliteDedupeLedger:
    """Durable exactly-once ledger (stdlib SQLite, WAL).

    Same verbs as :class:`InMemoryDedupeLedger`, but claims survive
    a restart: a ``done`` key still returns its stored result, an
    ``uncertain`` key still refuses a resend, and an ``in_flight``
    key whose lease expired (the sender crashed mid-send, delivery
    unknown) is parked ``uncertain`` on next claim — never silently
    reclaimed for a duplicate send. ``done`` keys expire after
    ``ttl_s``; ``uncertain`` keys never auto-expire (reconciliation
    is owed, not a timer). Claims run under ``BEGIN IMMEDIATE`` so
    two processes cannot both claim one key.

    ``clock`` is wall time (``time.time``) because leases must mean
    the same thing across processes and restarts.
    """

    def __init__(self, path: str | Path, *, ttl_s: float = 3600.0,
                 lease_s: float = 300.0,
                 clock: Callable[[], float] = time.time) -> None:
        self._path = Path(path)
        if str(path) != ":memory:":
            self._path.parent.mkdir(parents=True, exist_ok=True)
        self._ttl = float(ttl_s)
        self._lease = float(lease_s)
        self._clock = clock
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(
            str(path), check_same_thread=False, timeout=10.0)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA busy_timeout=10000")
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS route_dedupe ("
            " key TEXT PRIMARY KEY, state TEXT NOT NULL,"
            " result_json TEXT, updated_at REAL NOT NULL)")
        self._conn.commit()

    def claim(self, key: str) -> str:
        now = self._clock()
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("BEGIN IMMEDIATE")
            try:
                if self._ttl > 0:
                    cur.execute(
                        "DELETE FROM route_dedupe WHERE state='done'"
                        " AND ? - updated_at > ?", (now, self._ttl))
                row = cur.execute(
                    "SELECT state, updated_at FROM route_dedupe"
                    " WHERE key=?", (key,)).fetchone()
                if row is None:
                    cur.execute(
                        "INSERT INTO route_dedupe VALUES"
                        " (?, 'in_flight', NULL, ?)", (key, now))
                    self._conn.commit()
                    return "claimed"
                state, updated_at = row
                if state == "in_flight" and self._lease \
                        and now - float(updated_at) > self._lease:
                    # Sender died mid-send: delivery unknown.
                    cur.execute(
                        "UPDATE route_dedupe SET state='uncertain',"
                        " updated_at=? WHERE key=?", (now, key))
                    self._conn.commit()
                    return "uncertain"
                self._conn.commit()
                return str(state)
            except Exception:
                self._conn.rollback()
                raise

    def state(self, key: str) -> str:
        with self._lock:
            row = self._conn.execute(
                "SELECT state FROM route_dedupe WHERE key=?",
                (key,)).fetchone()
        return str(row[0]) if row else ""

    def result(self, key: str) -> RouteResult | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT result_json FROM route_dedupe WHERE key=?",
                (key,)).fetchone()
        return _result_from_json(row[0]) if row else None

    def _store(self, key: str, state: str,
               result: RouteResult) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO route_dedupe VALUES (?, ?, ?, ?)"
                " ON CONFLICT(key) DO UPDATE SET state=excluded.state,"
                " result_json=excluded.result_json,"
                " updated_at=excluded.updated_at",
                (key, state, _result_to_json(result), self._clock()))
            self._conn.commit()

    def complete(self, key: str, result: RouteResult) -> None:
        self._store(key, "done", result)

    def park_uncertain(self, key: str, result: RouteResult) -> None:
        self._store(key, "uncertain", result)

    def release(self, key: str) -> None:
        with self._lock:
            self._conn.execute(
                "DELETE FROM route_dedupe WHERE key=?", (key,))
            self._conn.commit()

    def snapshot(self) -> dict[str, int]:
        """Key counts by state (keys themselves never leave here)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT state, COUNT(*) FROM route_dedupe"
                " GROUP BY state").fetchall()
        return {str(state): int(n) for state, n in rows}

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> "SqliteDedupeLedger":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


def durable_ledger(path: str | Path, **kwargs: Any) -> SqliteDedupeLedger:
    """The durable dedupe option, named for integrator call sites."""
    return SqliteDedupeLedger(path, **kwargs)



# ── router ───────────────────────────────────────────────────────────


@dataclass
class _RouteState:
    health: RouteHealth = RouteHealth.UNKNOWN
    ewma_latency_ms: float | None = None
    consecutive_failures: int = 0
    successes: int = 0
    failures: int = 0
    last_error: str = ""
    cooldown_until: float = 0.0


class RouteRouter:
    """Capability-best route selection + failover execution.

    ``clock`` is injectable for tests. ``failure_threshold``
    consecutive retryable failures trip a route's cooldown
    (circuit breaker); after ``cooldown_s`` it is eligible again and
    one more failure re-trips it.
    """

    def __init__(
        self,
        routes: Iterable[Route] | None = None,
        *,
        ledger: DedupeLedger | None = None,
        dedupe_db_path: str | Path | None = None,
        clock: Callable[[], float] = time.monotonic,
        failure_threshold: int = 3,
        cooldown_s: float = 60.0,
    ) -> None:
        self._lock = threading.Lock()
        self._routes: dict[str, Route] = {}
        self._state: dict[str, _RouteState] = {}
        self._clock = clock
        self._failure_threshold = max(1, failure_threshold)
        self._cooldown_s = cooldown_s
        self._owner_preference: dict[str, tuple[str, ...]] = {}
        self._transports: dict[str, Callable] = {}
        for route in (routes if routes is not None else default_routes()):
            self.register(route)
        if ledger is not None and dedupe_db_path is not None:
            raise ValueError(
                "pass ledger= or dedupe_db_path=, not both")
        self._ledger: DedupeLedger = ledger or (
            SqliteDedupeLedger(dedupe_db_path)
            if dedupe_db_path is not None
            else InMemoryDedupeLedger(clock=clock))

    # -- registry -----------------------------------------------------

    def register(self, route: Route) -> None:
        with self._lock:
            self._routes[route.id] = route
            self._state.setdefault(route.id, _RouteState())

    def routes(self, platform: str | None = None) -> tuple[Route, ...]:
        with self._lock:
            all_routes = tuple(self._routes.values())
        if platform is None:
            return all_routes
        return tuple(r for r in all_routes if r.platform == platform)

    def set_owner_preference(self, platform: str,
                             route_ids: Iterable[str]) -> None:
        """Standing owner preference for a platform (best first)."""
        with self._lock:
            self._owner_preference[platform] = tuple(route_ids)

    def health(self, route_id: str) -> RouteHealth:
        with self._lock:
            return self._effective_health(route_id)

    def _effective_health(self, route_id: str) -> RouteHealth:
        state = self._state[route_id]
        if state.cooldown_until > self._clock():
            return RouteHealth.DOWN
        if state.cooldown_until and state.health is RouteHealth.DOWN:
            # Cooldown expired: half-open probation. Eligible again,
            # ranked as degraded until a success proves recovery;
            # one more failure re-trips the breaker in _record.
            return RouteHealth.DEGRADED
        return state.health

    def mark_health(self, route_id: str, health: RouteHealth,
                    *, error: str = "") -> None:
        """External health feed (adapter liveness, bridge probe)."""
        with self._lock:
            state = self._state[route_id]
            state.health = health
            if error:
                state.last_error = error
            if health is RouteHealth.HEALTHY:
                state.consecutive_failures = 0
                state.cooldown_until = 0.0

    # -- selection ------------------------------------------------------

    def _rejection(self, route: Route,
                   request: RouteRequest) -> str | None:
        if route.platform != request.platform:
            return f"platform {route.platform}, not {request.platform}"
        if not route.available:
            return f"not provisioned ({route.notes})"
        if request.chat_kind not in route.chat_kinds:
            return (f"cannot serve {request.chat_kind} chats "
                    f"(serves {sorted(route.chat_kinds)})")
        missing = route.missing(request.capabilities)
        if missing:
            return f"missing capabilities {sorted(missing)}"
        if self._effective_health(route.id) is RouteHealth.DOWN:
            state = self._state[route.id]
            return (f"down/cooldown"
                    + (f": {state.last_error}" if state.last_error
                       else ""))
        return None

    def candidates(self, request: RouteRequest) -> tuple[Route, ...]:
        """Capable, available, up routes in the order they'd be tried."""
        with self._lock:
            preference = request.prefer or self._owner_preference.get(
                request.platform, ())
            pref_index = {rid: i for i, rid in enumerate(preference)}

            def sort_key(route: Route) -> tuple:
                state = self._state[route.id]
                latency = (state.ewma_latency_ms
                           if state.ewma_latency_ms is not None
                           else route.base_latency_ms)
                return (
                    pref_index.get(route.id, len(preference) + 1),
                    _HEALTH_RANK[self._effective_health(route.id)],
                    route.cost_per_message,
                    latency,
                    route.id,
                )

            eligible = [r for r in self._routes.values()
                        if self._rejection(r, request) is None]
            return tuple(sorted(eligible, key=sort_key))

    def pick(self, request: RouteRequest) -> Route:
        """The single best route, or NoRouteError naming every loss."""
        ranked = self.candidates(request)
        if ranked:
            return ranked[0]
        raise NoRouteError(self._no_route_message(request))

    def _no_route_message(self, request: RouteRequest) -> str:
        with self._lock:
            reasons = [
                f"{r.id}: {self._rejection(r, request)}"
                for r in self._routes.values()
                if r.platform == request.platform
            ]
        return (
            f"no route for {request.platform}/{request.chat_kind} "
            f"needing {sorted(request.capabilities)} — "
            + ("; ".join(reasons) or "no routes registered"))

    def explain(self, request: RouteRequest) -> dict[str, Any]:
        """Ranked candidates + per-route rejection reasons."""
        ranked = self.candidates(request)
        ranked_ids = [r.id for r in ranked]
        with self._lock:
            rejected = {
                r.id: self._rejection(r, request)
                for r in self._routes.values()
                if r.platform == request.platform
                and r.id not in ranked_ids
            }
        return {"request": {
                    "platform": request.platform,
                    "chat_kind": request.chat_kind,
                    "capabilities": sorted(request.capabilities)},
                "ranked": ranked_ids,
                "rejected": {k: v for k, v in rejected.items() if v}}

    # -- execution --------------------------------------------------------

    def _record(self, route_id: str, outcome: SendOutcome,
                latency_ms: float) -> None:
        with self._lock:
            state = self._state[route_id]
            if state.ewma_latency_ms is None:
                state.ewma_latency_ms = latency_ms
            else:
                state.ewma_latency_ms = (
                    0.7 * state.ewma_latency_ms + 0.3 * latency_ms)
            if outcome.ok:
                state.successes += 1
                state.consecutive_failures = 0
                state.health = RouteHealth.HEALTHY
                state.cooldown_until = 0.0
            else:
                state.failures += 1
                state.last_error = outcome.error
                if outcome.retryable or outcome.delivery_unknown:
                    state.consecutive_failures += 1
                    if state.consecutive_failures >= \
                            self._failure_threshold:
                        state.cooldown_until = (
                            self._clock() + self._cooldown_s)
                        state.health = RouteHealth.DOWN
                    else:
                        state.health = RouteHealth.DEGRADED
                # A definitive refusal (chat gone, permission
                # denied) is about THAT tenant/chat, not the
                # route: degrading route health for it punishes
                # every other tenant's routing (wave 22).

    def send(
        self,
        request: RouteRequest,
        sender: Callable[[Route], SendOutcome],
        *,
        dedupe_key: str,
    ) -> RouteResult:
        """Send via the best route; fail over only on actual failure.

        ``sender(route)`` performs the real send on that route and
        reports a :class:`SendOutcome`; raising is treated as a
        retryable transport failure unless the exception carries
        ``delivery_unknown=True`` / ``retryable=False`` attributes.
        ``dedupe_key`` is mandatory: exactly-once is not opt-in.
        """
        if not dedupe_key:
            raise ValueError("dedupe_key is required (exactly-once)")
        claim = self._ledger.claim(dedupe_key)
        if claim == "done":
            stored = self._ledger.result(dedupe_key)
            if stored is not None:
                return RouteResult(
                    ok=stored.ok, route_id=stored.route_id,
                    message_id=stored.message_id,
                    attempts=stored.attempts, deduped=True,
                    error=stored.error)
            # Wave 22: a done key whose stored result is unreadable
            # still PROVES a delivery happened. Sending fresh
            # duplicates it. Park uncertain for reconciliation.
            self._ledger.park_uncertain(
                dedupe_key, RouteResult(
                    ok=False, uncertain=True,
                    error="done key with unreadable stored result"))
            raise DuplicateDeliveryError(
                f"dedupe key {dedupe_key!r} is done but its stored "
                "result is unreadable: refusing a second send "
                "(reconcile, never duplicate)")
        if claim in ("in_flight", "uncertain"):
            raise DuplicateDeliveryError(
                f"dedupe key {dedupe_key!r} is {claim}: refusing a "
                "second send (reconcile or wait, never duplicate)")

        attempts: list[Attempt] = []
        try:
            ranked = self.candidates(request)
        except Exception:
            self._ledger.release(dedupe_key)
            raise
        if not ranked:
            self._ledger.release(dedupe_key)
            raise NoRouteError(self._no_route_message(request))

        for route in ranked:
            started = self._clock()
            try:
                outcome = sender(route)
            except Exception as exc:  # noqa: BLE001 - classified below
                outcome = SendOutcome(
                    ok=False,
                    error=f"{type(exc).__name__}: {exc}",
                    retryable=bool(getattr(exc, "retryable", True)),
                    delivery_unknown=bool(
                        getattr(exc, "delivery_unknown", False)))
            latency_ms = max(0.0, (self._clock() - started) * 1000.0)
            attempts.append(Attempt(route.id, outcome, latency_ms))
            self._record(route.id, outcome, latency_ms)
            if outcome.ok:
                result = RouteResult(
                    ok=True, route_id=route.id,
                    message_id=outcome.message_id,
                    attempts=tuple(attempts))
                self._ledger.complete(dedupe_key, result)
                return result
            if outcome.delivery_unknown:
                result = RouteResult(
                    ok=False, route_id=route.id,
                    attempts=tuple(attempts), uncertain=True,
                    error=(f"delivery unknown via {route.id}: "
                           f"{outcome.error} — failover withheld "
                           "until reconciliation"))
                self._ledger.park_uncertain(dedupe_key, result)
                return result
            if not outcome.retryable:
                result = RouteResult(
                    ok=False, route_id=route.id,
                    attempts=tuple(attempts),
                    error=(f"definitive refusal via {route.id}: "
                           f"{outcome.error} — no failover"))
                # Definitive: nothing delivered anywhere; a corrected
                # retry under the same key may proceed later.
                self._ledger.release(dedupe_key)
                return result
            # Retryable actual failure: the only failover trigger.
            continue

        result = RouteResult(
            ok=False, attempts=tuple(attempts),
            error="all capable routes failed (retryable): "
                  + "; ".join(f"{a.route_id}: {a.outcome.error}"
                              for a in attempts))
        self._ledger.release(dedupe_key)
        return result

    def reconcile(self, dedupe_key: str, *, delivered: bool,
                  message_id: str = "") -> RouteResult | None:
        """Resolve a parked-uncertain key after a read-back check.

        ``delivered=True`` completes the key (no resend ever);
        ``False`` releases it so a fresh send may proceed.
        """
        # Wave 22: only an uncertain (or lease-expired in-flight)
        # key may be reconciled. Releasing a DONE key here
        # re-armed a duplicate send; completing a never-claimed
        # key fabricated a delivery.
        state_fn = getattr(self._ledger, "state", None)
        state = state_fn(dedupe_key) if callable(state_fn) else ""
        if state not in ("uncertain", "in_flight"):
            raise DuplicateDeliveryError(
                f"dedupe key {dedupe_key!r} is "
                f"{state or 'unknown'}, not uncertain: "
                "reconciliation does not apply")
        stored = self._ledger.result(dedupe_key)
        if delivered:
            result = RouteResult(
                ok=True,
                route_id=stored.route_id if stored else "",
                message_id=message_id or (
                    stored.message_id if stored else ""),
                attempts=stored.attempts if stored else ())
            self._ledger.complete(dedupe_key, result)
            return result
        self._ledger.release(dedupe_key)
        return None

    # -- wave 20: chunked + live-card send path ----------------------

    def sender(
        self,
        request: RouteRequest
        | Callable[[Any], RouteRequest],
    ) -> Callable[[Any, str, str], RouteResult]:
        """Adapt this router to the parity dispatcher's sender seam.

        Returns ``sender(ctx, text, dedupe_key) -> RouteResult``:
        the text rides the capability-best route for *request*
        (a fixed request, or a factory reading the dispatch ctx —
        tenant/chat/platform), with failover and exactly-once
        dedupe from :meth:`send`. This is how the private-lane,
        host-card, and room senders inherit multi-route routing
        instead of binding to whichever adapter was wired first.
        The injected transport is resolved per route from
        :meth:`register_transport`.
        """
        def _send(ctx: Any, text: str,
                  dedupe_key: str) -> RouteResult:
            req = request(ctx) if callable(request) else request
            # Wave 22: the parity seam passes "" when the inbound
            # message has no id (each dispatch is a fresh send).
            # Minting a unique key keeps exactly-once semantics
            # per call; raising here was misread upstream as
            # delivery-unknown and parked a send that never ran.
            return self.send(
                req,
                lambda route: self._transport(route)(route, text),
                dedupe_key=dedupe_key or f"fresh:{uuid.uuid4().hex}")
        return _send

    def register_transport(
        self, route_id: str,
        transport: Callable[[Route, str], SendOutcome],
    ) -> None:
        """Bind the real send callable for one route id.

        ``transport(route, text) -> SendOutcome`` performs the
        adapter send. Kept separate from route descriptors so the
        router stays pure decision machinery until an adapter
        actually provisions a route.
        """
        with self._lock:
            self._transports[route_id] = transport

    def _transport(
            self, route: Route) -> Callable[[Route, str], SendOutcome]:
        with self._lock:
            transport = getattr(self, "_transports", {}).get(route.id)
        if transport is None:
            def _missing(_route: Route, _text: str) -> SendOutcome:
                return SendOutcome(
                    ok=False, retryable=True,
                    error=f"no transport registered for {route.id}")
            return _missing
        return transport

    def send_parts(
        self,
        request: RouteRequest,
        parts: Iterable[str],
        sender: Callable[[Route, str, int, int], SendOutcome],
        *,
        dedupe_key: str,
    ) -> ChunkedResult:
        """Send a lossless-chunked reply part by part, in order.

        Each part is its own exactly-once send
        (``<dedupe_key>#part<i>/<n>``) over the best route, so:
        a redelivered inbound message re-sends nothing, a retry
        after a mid-chain failure resumes at the first unlanded
        part, and an uncertain part parks the chain — later parts
        never jump past a possible hole. An empty part is a
        silence bug and is refused loudly.
        """
        texts = [str(p) for p in parts]
        if not texts or any(not t.strip() for t in texts):
            raise ValueError(
                "send_parts needs non-empty parts (no silent part)")
        if not dedupe_key:
            raise ValueError("dedupe_key is required (exactly-once)")
        total = len(texts)
        results: list[RouteResult] = []
        for index, text in enumerate(texts, 1):
            try:
                result = self.send(
                    request,
                    lambda route, t=text, i=index: sender(
                        route, t, i, total),
                    dedupe_key=f"{dedupe_key}#part{index}/{total}")
            except DuplicateDeliveryError as exc:
                return ChunkedResult(
                    ok=False, parts=tuple(results), total=total,
                    uncertain=True,
                    error=f"part {index}/{total} uncertain: {exc} "
                          "— chain parked, later parts withheld")
            except NoRouteError as exc:
                return ChunkedResult(
                    ok=False, parts=tuple(results), total=total,
                    error=f"part {index}/{total}: {exc}")
            results.append(result)
            if not result.ok:
                return ChunkedResult(
                    ok=False, parts=tuple(results), total=total,
                    uncertain=result.uncertain,
                    error=f"part {index}/{total} failed: "
                          f"{result.error} — later parts withheld "
                          "so the reply never lands with a hole")
        return ChunkedResult(ok=True, parts=tuple(results),
                             total=total)

    def update_card(
        self,
        request: RouteRequest,
        text: str,
        *,
        sender: Callable[[Route, str], SendOutcome],
        editor: Callable[[Route, str, str], SendOutcome] | None = None,
        dedupe_key: str,
        previous_route_id: str = "",
        previous_message_id: str = "",
    ) -> CardResult:
        """Publish a card, editing the previous one where possible.

        Live edits where the route supports them: when a previous
        card exists and the best route both supports ``edit`` and
        is the route that sent it, the editor updates it in place.
        Any other shape (route cannot edit, previous card rode a
        different route, no editor wired) sends a fresh card and
        says so (``edited=False``). ``dedupe_key`` is per card
        version: re-publishing the same version dedupes instead
        of re-editing/re-sending.
        """
        if not str(text or "").strip():
            raise ValueError("a card needs text (no silent card)")
        edited = {"value": False}
        # Card continuity is the job: when the previous route can
        # edit and is not degraded/down, try it first — picking a
        # marginally faster non-edit route first would abandon
        # the live card for a fresh message every update.
        if (editor is not None and previous_message_id
                and previous_route_id
                and previous_route_id not in request.prefer):
            with self._lock:
                prev = self._routes.get(previous_route_id)
                prev_health = (self._effective_health(
                    previous_route_id) if prev is not None else None)
            if prev is not None and "edit" in prev.capabilities \
                    and prev_health in (RouteHealth.HEALTHY,
                                        RouteHealth.UNKNOWN):
                from dataclasses import replace as _replace
                request = _replace(
                    request,
                    prefer=(previous_route_id,) + request.prefer)

        def _attempt(route: Route) -> SendOutcome:
            if (editor is not None and previous_message_id
                    and route.id == previous_route_id
                    and "edit" in route.capabilities):
                outcome = editor(route, previous_message_id, text)
                if outcome.ok:
                    edited["value"] = True
                    return SendOutcome(
                        ok=True,
                        message_id=outcome.message_id
                        or previous_message_id)
                if outcome.delivery_unknown:
                    # The edit may have landed: never stack a
                    # fresh card on top of it.
                    return outcome
                # Wave 22: an edit that definitively did not land
                # (message deleted, edit window expired, not
                # modified target gone) falls back to ONE fresh
                # card on the same route. Returning the edit
                # refusal as the send verdict left the card
                # silently stale — the live-edit fallback law.
                # If the fresh send also refuses definitively
                # (chat gone), that verdict stands honestly.
                return sender(route, text)
            return sender(route, text)

        result = self.send(request, _attempt, dedupe_key=dedupe_key)
        return CardResult(result=result,
                          edited=bool(edited["value"] and result.ok)
                          or bool(result.deduped and previous_message_id
                                  and result.message_id
                                  == previous_message_id))

    def stats(self) -> dict[str, dict[str, Any]]:
        """Per-route health/latency/cost snapshot for /platforms."""
        with self._lock:
            return {
                route_id: {
                    "platform": route.platform,
                    "transport": route.transport,
                    "available": route.available,
                    "health": self._effective_health(route_id).value,
                    "latency_ms": round(
                        self._state[route_id].ewma_latency_ms
                        if self._state[route_id].ewma_latency_ms
                        is not None else route.base_latency_ms, 1),
                    "cost_per_message": route.cost_per_message,
                    "successes": self._state[route_id].successes,
                    "failures": self._state[route_id].failures,
                    "last_error": self._state[route_id].last_error,
                }
                for route_id, route in sorted(self._routes.items())
            }
