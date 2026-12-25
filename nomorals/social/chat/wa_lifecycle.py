"""WhatsApp lifecycle department: view-once, status automation, versions.

Wave 29. Three lifecycles that previously lived as scattered toggles
and seams (``nomorals/social/pairing.py`` PERSONAL_TOGGLES
``view_once``/``status_saving``/``status_viewing``/``status_react``;
``runtime_provision`` status viewer/reactor seams; the Baileys and
whatsmeow bridges) get one complete, standalone department:

1. **View-once handling** — capture is *own-or-consented only*.
   Media the tenant sent themselves, or media whose sender gave an
   explicit, unexpired consent flag naming themselves, may be kept
   under a TTL with a bounded reveal count. Anything else is refused
   — this module contains no technique for defeating another
   person's view-once privacy, and the refusal is audited. Consent
   revocation purges. Expiry purges. Every decision lands in a
   hash-chained audit log that never carries media bytes, only a
   content hash.
2. **Auto status viewer / reactor / saver** — each verb is a
   separate per-tenant opt-in, default OFF (the pairing toggles'
   law: nobody acts as the owner because a default said so).
   Allow/block lists, per-tenant per-verb token-bucket rate limits,
   and dedupe (never view/react/save the same status twice) bound
   the automation. A ``read-self`` receipt verdict is *not* a landed
   view (read receipts off — the runtime_provision lesson) and is
   reported as ineffective, not counted. Saved statuses expire.
3. **Client version tracking / auto-update** — a radar over the four
   moving parts (Baileys, whatsmeow, the WA protocol schema, the WA
   app version itself), an app-version config that knows what is
   current / pinned / below-minimum, and a staged update pipeline:
   radar -> sandbox test -> canary -> promote, with a rollback plan
   generated up front and executed on canary/promote failure.
   Update notifications are exactly-once per
   (tenant, component, version, stage) via a claim ledger.
   Wave 76 wired the radar's real legs (npm registry + Go module
   proxy over an injected transport, offline-safe named errors —
   :func:`poll_bridge_currency`), current side parsed from the
   bridge pins registry, so a stale Baileys/whatsmeow/sqlite pin
   is a detected fact instead of a silent drift.

Everything runs over injected callables (fake transports, fake
fetchers, fake sandbox runners in tests). Nothing here opens a
socket, spawns a bridge, or sends real traffic. Tenant isolation is
structural: every store is keyed by tenant and cross-tenant access
reads as absence.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Union

__all__ = [
    "AuditLog", "AuditEntry",
    "Consent", "ViewOnceItem", "CaptureDecision", "ViewOnceVault",
    "StatusPost", "StatusControls", "StatusAction", "StatusAutomation",
    "TokenBucket",
    "Version", "parse_version", "compare_versions",
    "Component", "RadarSource", "DEFAULT_SOURCES",
    "BRIDGE_CURRENCY_SOURCES", "RadarReading",
    "VersionRadar", "AppVersionConfig", "VersionVerdict",
    "RadarFetchError", "RadarTransport", "default_radar_transport",
    "npm_latest_fetcher", "go_proxy_latest_fetcher",
    "bridge_radar_fetcher", "poll_bridge_currency",
    "UpdateStage", "UpdatePlan", "UpdateResult", "UpdatePipeline",
    "NotificationLedger", "WALifecycle",
]

Clock = Callable[[], float]


def _now(clock: Optional[Clock]) -> float:
    return float(clock() if clock else time.time())


def _hash(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, default=str).encode()
    return hashlib.sha256(raw).hexdigest()


# ── Audit ─────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class AuditEntry:
    seq: int
    ts: float
    tenant: str
    kind: str
    subject: str
    detail: Mapping[str, Any]
    prev_hash: str
    entry_hash: str


class AuditLog:
    """Append-only, hash-chained. Details must never carry media
    bytes or secrets — callers pass hashes/ids/reasons only, and
    ``append`` refuses byte values outright."""

    def __init__(self, clock: Optional[Clock] = None) -> None:
        self._clock = clock
        self._entries: list[AuditEntry] = []

    def append(self, tenant: str, kind: str, subject: str,
               detail: Optional[Mapping[str, Any]] = None) -> AuditEntry:
        detail = dict(detail or {})
        for v in detail.values():
            if isinstance(v, (bytes, bytearray)):
                raise ValueError("audit detail must not carry bytes")
        prev = self._entries[-1].entry_hash if self._entries else "0" * 64
        body = {"seq": len(self._entries), "ts": _now(self._clock),
                "tenant": tenant, "kind": kind, "subject": subject,
                "detail": detail, "prev": prev}
        entry = AuditEntry(body["seq"], body["ts"], tenant, kind,
                           subject, detail, prev, _hash(body))
        self._entries.append(entry)
        return entry

    def entries(self, tenant: Optional[str] = None,
                kind: Optional[str] = None) -> list[AuditEntry]:
        return [e for e in self._entries
                if (tenant is None or e.tenant == tenant)
                and (kind is None or e.kind == kind)]

    def verify(self) -> bool:
        prev = "0" * 64
        for e in self._entries:
            body = {"seq": e.seq, "ts": e.ts, "tenant": e.tenant,
                    "kind": e.kind, "subject": e.subject,
                    "detail": dict(e.detail), "prev": prev}
            if e.prev_hash != prev or e.entry_hash != _hash(body):
                return False
            prev = e.entry_hash
        return True


# ── Rate limiting ─────────────────────────────────────────────────────

class TokenBucket:
    """Per-key token bucket. ``allow`` consumes; refusal consumes
    nothing, so a rate-limited action may retry later."""

    def __init__(self, capacity: float, refill_per_s: float,
                 clock: Optional[Clock] = None) -> None:
        if capacity <= 0 or refill_per_s <= 0:
            raise ValueError("capacity and refill must be positive")
        self.capacity, self.refill = float(capacity), float(refill_per_s)
        self._clock = clock
        self._state: dict[str, tuple[float, float]] = {}

    def allow(self, key: str, cost: float = 1.0) -> bool:
        now = _now(self._clock)
        tokens, last = self._state.get(key, (self.capacity, now))
        tokens = min(self.capacity, tokens + (now - last) * self.refill)
        if tokens < cost:
            self._state[key] = (tokens, now)
            return False
        self._state[key] = (tokens - cost, now)
        return True

    def available(self, key: str) -> float:
        now = _now(self._clock)
        tokens, last = self._state.get(key, (self.capacity, now))
        return min(self.capacity, tokens + (now - last) * self.refill)


# ── 1. View-once ──────────────────────────────────────────────────────

@dataclass(frozen=True)
class Consent:
    """Explicit sender consent to capture their view-once media.
    ``granted_by`` must be the sender; a flag set by anyone else —
    including the receiving tenant — is not consent."""
    granted: bool
    granted_by: str
    expires_at: Optional[float] = None
    scope: str = "capture"  # capture | capture+reveal

    def valid_for(self, sender_id: str, now: float) -> bool:
        return (self.granted and self.granted_by == sender_id
                and (self.expires_at is None or now < self.expires_at))


@dataclass(frozen=True)
class ViewOnceItem:
    message_id: str
    sender_id: str
    media_ref: str            # opaque vault/bridge reference, not bytes
    media_kind: str = "photo"  # photo | video | voice
    content_hash: str = ""    # sha256 of media, computed by caller
    arrived_at: float = 0.0


@dataclass(frozen=True)
class CaptureDecision:
    captured: bool
    reason: str
    capture_id: str = ""
    expires_at: Optional[float] = None


@dataclass
class _Capture:
    capture_id: str
    tenant: str
    item: ViewOnceItem
    basis: str                # own | consented
    expires_at: float
    max_reveals: int
    reveals: int = 0


class ViewOnceVault:
    """Own/consented view-once capture with expiry + privacy audit.

    Default OFF per tenant (``enable`` opts in, mirroring the
    ``view_once`` pairing toggle). Even when on, another person's
    view-once without their explicit consent flag is refused and
    the refusal audited — there is no bypass path in this module.
    """

    MAX_TTL_S = 30 * 24 * 3600.0

    def __init__(self, audit: Optional[AuditLog] = None,
                 clock: Optional[Clock] = None,
                 default_ttl_s: float = 7 * 24 * 3600.0) -> None:
        self._clock = clock
        self.audit = audit or AuditLog(clock)
        self.default_ttl_s = min(float(default_ttl_s), self.MAX_TTL_S)
        self._enabled: dict[str, bool] = {}
        self._owners: dict[str, str] = {}
        self._captures: dict[str, _Capture] = {}

    def enable(self, tenant: str, owner_id: str, on: bool = True) -> None:
        self._enabled[tenant] = bool(on)
        self._owners[tenant] = owner_id
        self.audit.append(tenant, "viewonce.toggle", tenant,
                          {"on": bool(on)})

    def capture(self, tenant: str, item: ViewOnceItem,
                consent: Optional[Consent] = None,
                ttl_s: Optional[float] = None,
                max_reveals: int = 1) -> CaptureDecision:
        now = _now(self._clock)
        def refuse(reason: str) -> CaptureDecision:
            self.audit.append(tenant, "viewonce.capture_refused",
                              item.message_id,
                              {"reason": reason, "sender": item.sender_id})
            return CaptureDecision(False, reason)
        if not self._enabled.get(tenant, False):
            return refuse("capture not opted in for tenant")
        own = bool(self._owners.get(tenant)) and \
            item.sender_id == self._owners[tenant]
        if own:
            basis = "own"
        elif consent is not None and consent.valid_for(item.sender_id, now):
            basis = "consented"
        else:
            return refuse("not own media and no valid sender consent")
        if max_reveals < 1:
            return refuse("max_reveals must be >= 1")
        ttl = min(float(ttl_s or self.default_ttl_s), self.MAX_TTL_S)
        if ttl <= 0:
            return refuse("ttl must be positive")
        cid = _hash([tenant, item.message_id])[:24]
        if cid in self._captures:
            return CaptureDecision(True, "already captured", cid,
                                   self._captures[cid].expires_at)
        cap = _Capture(cid, tenant, item, basis, now + ttl, int(max_reveals))
        self._captures[cid] = cap
        self.audit.append(tenant, "viewonce.captured", item.message_id,
                          {"basis": basis, "capture_id": cid,
                           "content_hash": item.content_hash,
                           "expires_at": cap.expires_at,
                           "max_reveals": cap.max_reveals})
        return CaptureDecision(True, basis, cid, cap.expires_at)

    def reveal(self, tenant: str, capture_id: str,
               actor_id: str) -> Optional[ViewOnceItem]:
        """Reveal to the tenant owner only, within TTL and reveal
        budget. Cross-tenant / non-owner / expired / exhausted all
        read as absence (expired/exhausted also purge)."""
        now = _now(self._clock)
        cap = self._captures.get(capture_id)
        if cap is None or cap.tenant != tenant:
            return None
        if actor_id != self._owners.get(tenant):
            self.audit.append(tenant, "viewonce.reveal_refused",
                              cap.item.message_id,
                              {"reason": "actor is not tenant owner"})
            return None
        if now >= cap.expires_at:
            self._purge(cap, "expired")
            return None
        if cap.reveals >= cap.max_reveals:
            self._purge(cap, "reveal budget exhausted")
            return None
        cap.reveals += 1
        self.audit.append(tenant, "viewonce.revealed", cap.item.message_id,
                          {"capture_id": capture_id,
                           "reveal": cap.reveals,
                           "max_reveals": cap.max_reveals})
        if cap.reveals >= cap.max_reveals:
            item = cap.item
            self._purge(cap, "reveal budget exhausted")
            return item
        return cap.item

    def _purge(self, cap: _Capture, reason: str) -> None:
        self._captures.pop(cap.capture_id, None)
        self.audit.append(cap.tenant, "viewonce.purged",
                          cap.item.message_id,
                          {"capture_id": cap.capture_id, "reason": reason})

    def sweep_expired(self) -> int:
        now = _now(self._clock)
        dead = [c for c in self._captures.values() if now >= c.expires_at]
        for cap in dead:
            self._purge(cap, "expired")
        return len(dead)

    def revoke_consent(self, tenant: str, sender_id: str) -> int:
        """Sender withdraws consent: purge every consented capture
        of theirs for this tenant, immediately."""
        dead = [c for c in self._captures.values()
                if c.tenant == tenant and c.basis == "consented"
                and c.item.sender_id == sender_id]
        for cap in dead:
            self._purge(cap, "consent revoked")
        return len(dead)

    def list_captures(self, tenant: str) -> list[dict[str, Any]]:
        now = _now(self._clock)
        return [{"capture_id": c.capture_id, "message_id": c.item.message_id,
                 "sender_id": c.item.sender_id, "basis": c.basis,
                 "media_kind": c.item.media_kind,
                 "expires_at": c.expires_at,
                 "reveals_left": c.max_reveals - c.reveals}
                for c in self._captures.values()
                if c.tenant == tenant and now < c.expires_at]


# ── 2. Status automation ──────────────────────────────────────────────

@dataclass(frozen=True)
class StatusPost:
    status_id: str
    poster_id: str
    media_ref: str = ""
    content_hash: str = ""
    posted_at: float = 0.0
    caption: str = ""


@dataclass
class StatusControls:
    """Per-tenant opt-ins. Every verb defaults OFF; enabling one
    never enables another."""
    view: bool = False
    react: bool = False
    save: bool = False
    emoji_pool: tuple[str, ...] = ("❤️",)
    allowlist: frozenset[str] = frozenset()   # empty = everyone
    blocklist: frozenset[str] = frozenset()
    # verb -> (capacity, refill_per_s)
    rates: Mapping[str, tuple[float, float]] = field(default_factory=lambda: {
        "view": (30.0, 30.0 / 3600), "react": (20.0, 20.0 / 3600),
        "save": (30.0, 30.0 / 3600)})
    save_ttl_s: float = 24 * 3600.0


@dataclass(frozen=True)
class StatusAction:
    verb: str                 # view | react | save
    status_id: str
    outcome: str              # done | skipped_off | skipped_list |
                              # duplicate | rate_limited | failed |
                              # ineffective
    detail: str = ""


# transport(verb, payload) -> {"ok": bool, "error": str,
#                               "receipt_mode": str (view only)}
StatusTransport = Callable[[str, Mapping[str, Any]], Mapping[str, Any]]


class StatusAutomation:
    def __init__(self, audit: Optional[AuditLog] = None,
                 clock: Optional[Clock] = None) -> None:
        self._clock = clock
        self.audit = audit or AuditLog(clock)
        self._controls: dict[str, StatusControls] = {}
        self._buckets: dict[tuple[str, str], TokenBucket] = {}
        self._done: set[tuple[str, str, str]] = set()
        self._saved: dict[tuple[str, str], tuple[StatusPost, float]] = {}
        self._react_cursor: dict[str, int] = {}

    def set_controls(self, tenant: str, controls: StatusControls) -> None:
        self._controls[tenant] = controls
        self._buckets = {k: v for k, v in self._buckets.items()
                         if k[0] != tenant}
        self.audit.append(tenant, "status.controls", tenant,
                          {"view": controls.view, "react": controls.react,
                           "save": controls.save})

    def controls(self, tenant: str) -> StatusControls:
        return self._controls.get(tenant, StatusControls())

    def _bucket(self, tenant: str, verb: str,
                controls: StatusControls) -> TokenBucket:
        key = (tenant, verb)
        if key not in self._buckets:
            cap, refill = controls.rates.get(verb, (10.0, 10.0 / 3600))
            self._buckets[key] = TokenBucket(cap, refill, self._clock)
        return self._buckets[key]

    def process(self, tenant: str, post: StatusPost,
                transport: StatusTransport) -> list[StatusAction]:
        controls = self.controls(tenant)
        actions: list[StatusAction] = []
        listed_out = (post.poster_id in controls.blocklist or
                      (controls.allowlist
                       and post.poster_id not in controls.allowlist))
        for verb, enabled in (("view", controls.view),
                              ("react", controls.react),
                              ("save", controls.save)):
            if not enabled:
                actions.append(StatusAction(verb, post.status_id,
                                            "skipped_off"))
                continue
            if listed_out:
                actions.append(StatusAction(verb, post.status_id,
                                            "skipped_list"))
                continue
            key = (tenant, post.status_id, verb)
            if key in self._done:
                actions.append(StatusAction(verb, post.status_id,
                                            "duplicate"))
                continue
            if not self._bucket(tenant, verb, controls).allow(tenant):
                actions.append(StatusAction(verb, post.status_id,
                                            "rate_limited"))
                self.audit.append(tenant, "status.rate_limited",
                                  post.status_id, {"verb": verb})
                continue
            action = self._execute(tenant, verb, post, controls, transport)
            if action.outcome == "done":
                self._done.add(key)
            actions.append(action)
        return actions

    def _execute(self, tenant: str, verb: str, post: StatusPost,
                 controls: StatusControls,
                 transport: StatusTransport) -> StatusAction:
        now = _now(self._clock)
        if verb == "save":
            # Saving is local: keep ref+hash under TTL, no transport.
            self._saved[(tenant, post.status_id)] = \
                (post, now + controls.save_ttl_s)
            self.audit.append(tenant, "status.saved", post.status_id,
                              {"poster": post.poster_id,
                               "content_hash": post.content_hash,
                               "expires_at": now + controls.save_ttl_s})
            return StatusAction(verb, post.status_id, "done")
        payload: dict[str, Any] = {"poster_id": post.poster_id,
                                   "status_id": post.status_id}
        if verb == "react":
            pool = controls.emoji_pool or ("❤️",)
            idx = self._react_cursor.get(tenant, 0)
            payload["emoji"] = pool[idx % len(pool)]
            # cursor advances only on a landed reaction (below), so
            # a failed react retries with the same face
        try:
            res = dict(transport(verb, payload) or {})
        except Exception as exc:  # transport failure: retryable
            self.audit.append(tenant, "status.failed", post.status_id,
                              {"verb": verb, "error": str(exc)})
            return StatusAction(verb, post.status_id, "failed", str(exc))
        if not res.get("ok"):
            err = str(res.get("error") or "transport refused")
            self.audit.append(tenant, "status.failed", post.status_id,
                              {"verb": verb, "error": err})
            return StatusAction(verb, post.status_id, "failed", err)
        if verb == "view" and str(res.get("receipt_mode") or "") == "read-self":
            # Read receipts off: poster never notified. Not a landed
            # view, not deduped — a later settings fix can retry.
            self.audit.append(tenant, "status.view_ineffective",
                              post.status_id, {"receipt_mode": "read-self"})
            return StatusAction(verb, post.status_id, "ineffective",
                                "read receipts off (read-self)")
        if verb == "react":
            self._react_cursor[tenant] = \
                self._react_cursor.get(tenant, 0) + 1
        self.audit.append(tenant, f"status.{verb}", post.status_id,
                          {"poster": post.poster_id,
                           **({"emoji": payload["emoji"]}
                              if verb == "react" else {})})
        return StatusAction(verb, post.status_id, "done",
                            payload.get("emoji", ""))

    def saved(self, tenant: str) -> list[StatusPost]:
        now = _now(self._clock)
        return [p for (t, _), (p, exp) in self._saved.items()
                if t == tenant and now < exp]

    def sweep_expired(self) -> int:
        now = _now(self._clock)
        dead = [k for k, (_, exp) in self._saved.items() if now >= exp]
        for k in dead:
            self._saved.pop(k)
            self.audit.append(k[0], "status.save_expired", k[1], {})
        return len(dead)


# ── 3. Versions: radar, app-version config, staged updates ───────────

_VERSION_RE = re.compile(
    r"^v?(\d+(?:\.\d+)*)(?:[-+]([0-9A-Za-z.\-]+))?$")


@dataclass(frozen=True, order=False)
class Version:
    parts: tuple[int, ...]
    prerelease: str = ""
    raw: str = ""

    def _key(self, width: int) -> tuple:
        padded = self.parts + (0,) * (width - len(self.parts))
        # release > prerelease of same core; prereleases compare lexically
        return (padded, 0 if self.prerelease else 1, self.prerelease)


def parse_version(raw: str) -> Version:
    text = str(raw or "").strip()
    # whatsmeow Go pseudo-versions: v0.0.0-20240101120000-abcdef123456
    m = _VERSION_RE.match(text)
    if not m:
        raise ValueError(f"unparseable version: {raw!r}")
    parts = tuple(int(p) for p in m.group(1).split("."))
    return Version(parts, m.group(2) or "", text)


def compare_versions(a: str, b: str) -> int:
    va, vb = parse_version(a), parse_version(b)
    width = max(len(va.parts), len(vb.parts))
    ka, kb = va._key(width), vb._key(width)
    return (ka > kb) - (ka < kb)


class Component(Enum):
    BAILEYS = "baileys"
    WHATSMEOW = "whatsmeow"
    SQLITE = "sqlite"          # modernc.org/sqlite (Go bridge store)
    WA_PROTO = "wa_proto"
    WA_APP = "wa_app"


@dataclass(frozen=True)
class RadarSource:
    """One upstream to watch. ``locator`` is a registry identifier
    (npm package, Go module, proto schema id, app channel) — the
    injected fetcher owns turning it into a request, so no URL is
    guessed here."""
    component: Component
    locator: str
    kind: str  # npm | go_proxy | github_release | app_version | proto


DEFAULT_SOURCES: tuple[RadarSource, ...] = (
    RadarSource(Component.BAILEYS, "npm:@whiskeysockets/baileys", "npm"),
    RadarSource(Component.WHATSMEOW, "go:go.mau.fi/whatsmeow", "go_proxy"),
    RadarSource(Component.WA_PROTO, "proto:whatsapp-proto-schema", "proto"),
    RadarSource(Component.WA_APP, "app:whatsapp", "app_version"),
)

#: Wave 76 bridge-currency radar: exactly the dependencies the two
#: bridges pin (``bridge/package.json`` + ``bridge/gobridge/go.mod``
#: are the single source of the *current* side — see
#: ``whatsapp_bridge_rebuild.bridge_pins``).  Proto/app have no
#: public registry endpoint, so they are not polled here rather
#: than guessed at.
BRIDGE_CURRENCY_SOURCES: tuple[RadarSource, ...] = (
    RadarSource(Component.BAILEYS, "npm:@whiskeysockets/baileys", "npm"),
    RadarSource(Component.WHATSMEOW, "go:go.mau.fi/whatsmeow", "go_proxy"),
    RadarSource(Component.SQLITE, "go:modernc.org/sqlite", "go_proxy"),
)


def _extract_version(kind: str, payload: Mapping[str, Any]) -> str:
    if kind == "npm":
        tags = payload.get("dist-tags") or {}
        return str(tags.get("latest") or payload.get("version") or "")
    if kind == "go_proxy":
        return str(payload.get("Version") or payload.get("version") or "")
    if kind == "github_release":
        return str(payload.get("tag_name") or payload.get("version") or "")
    return str(payload.get("version") or payload.get("app_version") or "")


@dataclass(frozen=True)
class RadarReading:
    component: Component
    latest: str
    current: str
    update_available: bool
    breaking: bool          # major bump (or WA app minor-series jump)
    error: str = ""


class VersionRadar:
    """Poll injected fetchers; never raises on a bad source — the
    reading carries the error and the rest of the radar proceeds."""

    def __init__(self, sources: tuple[RadarSource, ...] = DEFAULT_SOURCES,
                 audit: Optional[AuditLog] = None,
                 clock: Optional[Clock] = None) -> None:
        self.sources = sources
        self.audit = audit or AuditLog(clock)

    def poll(self, current: Mapping[Component, str],
             fetcher: Callable[[RadarSource], Mapping[str, Any]],
             tenant: str = "system") -> list[RadarReading]:
        readings = []
        for src in self.sources:
            cur = str(current.get(src.component) or "")
            try:
                latest = _extract_version(src.kind, dict(fetcher(src) or {}))
                if not latest:
                    raise ValueError("source returned no version")
                parse_version(latest)  # validate
                avail = bool(cur) and compare_versions(latest, cur) > 0
                breaking = bool(avail and cur and
                                parse_version(latest).parts[0]
                                != parse_version(cur).parts[0])
                readings.append(RadarReading(src.component, latest, cur,
                                             avail, breaking))
                if avail:
                    self.audit.append(tenant, "version.update_available",
                                      src.component.value,
                                      {"current": cur, "latest": latest,
                                       "breaking": breaking})
            except Exception as exc:
                readings.append(RadarReading(src.component, "", cur,
                                             False, False, str(exc)))
                self.audit.append(tenant, "version.radar_error",
                                  src.component.value, {"error": str(exc)})
        return readings


# ── Wave 76: real radar fetchers (npm registry + Go module proxy) ──
#
# The wave-29 radar only ever ran over injected fake fetchers — no
# real source was wired, so "update available" could never fire in
# production.  These fetchers are the real legs: npm's
# ``/<pkg>/latest`` document and the Go module proxy's
# ``/<module>/@latest`` document.  The transport is injected
# (``transport(url, timeout) -> bytes | str | Mapping``) so tests
# drive them with fake legs and no network; the default transport
# is a capped, https-only urllib GET.  Every failure is a named
# :class:`RadarFetchError` — offline is a verdict, never a crash
# and never a guessed version.

#: transport(url, timeout) -> raw body (bytes/str) or parsed Mapping.
RadarTransport = Callable[[str, float],
                          Union[bytes, str, Mapping[str, Any]]]

_RADAR_MAX_BYTES = 2 * 1024 * 1024
_NPM_REGISTRY = "https://registry.npmjs.org"
_GO_PROXY = "https://proxy.golang.org"


class RadarFetchError(Exception):
    """A radar leg failed, with a stable machine name.

    ``name`` is one of ``radar_offline:<kind>`` (DNS/connect/
    timeout — the host is offline or the registry unreachable),
    ``radar_http_<status>:<kind>``, ``radar_bad_payload:<kind>``
    (answered, but not the document the registry contract promises),
    or ``radar_no_source:<kind>`` (no public endpoint exists for
    this kind — named, never guessed)."""

    def __init__(self, name: str, detail: str = "") -> None:
        self.name = name
        super().__init__(f"{name}: {detail}" if detail else name)


def default_radar_transport(url: str, timeout: float) -> bytes:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https":
        raise RadarFetchError("radar_bad_payload:transport",
                              f"refusing non-https radar URL {url}")
    request = urllib.request.Request(
        url, headers={"User-Agent": "devon-wa-radar/1",
                      "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as resp:
        body = resp.read(_RADAR_MAX_BYTES + 1)
    if len(body) > _RADAR_MAX_BYTES:
        raise RadarFetchError("radar_bad_payload:transport",
                              f"radar document over "
                              f"{_RADAR_MAX_BYTES} bytes: {url}")
    return body


def _radar_document(kind: str, url: str,
                    transport: RadarTransport,
                    timeout: float) -> Mapping[str, Any]:
    try:
        raw = transport(url, timeout)
    except RadarFetchError:
        raise
    except urllib.error.HTTPError as exc:
        raise RadarFetchError(f"radar_http_{exc.code}:{kind}",
                              f"{url} answered HTTP {exc.code}"
                              ) from exc
    except Exception as exc:  # noqa: BLE001 - offline is the verdict
        raise RadarFetchError(
            f"radar_offline:{kind}",
            f"{url} unreachable ({type(exc).__name__}: {exc})"
        ) from exc
    if isinstance(raw, Mapping):
        return raw
    try:
        text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) \
            else str(raw)
        doc = json.loads(text)
    except Exception as exc:  # noqa: BLE001
        raise RadarFetchError(f"radar_bad_payload:{kind}",
                              f"{url} did not return JSON") from exc
    if not isinstance(doc, dict):
        raise RadarFetchError(f"radar_bad_payload:{kind}",
                              f"{url} returned a non-object document")
    return doc


def _locator_name(source: RadarSource) -> str:
    return source.locator.split(":", 1)[-1].strip()


def npm_latest_fetcher(transport: Optional[RadarTransport] = None,
                       *, timeout: float = 10.0,
                       ) -> Callable[[RadarSource], Mapping[str, Any]]:
    """Real npm leg: ``GET registry.npmjs.org/<pkg>/latest``."""
    send = transport or default_radar_transport

    def fetch(source: RadarSource) -> Mapping[str, Any]:
        package = _locator_name(source)
        if not package:
            raise RadarFetchError("radar_bad_payload:npm",
                                  "empty npm locator")
        quoted = urllib.parse.quote(package, safe="")
        doc = _radar_document("npm",
                              f"{_NPM_REGISTRY}/{quoted}/latest",
                              send, timeout)
        version = str(doc.get("version") or "")
        if not version:
            raise RadarFetchError(
                "radar_bad_payload:npm",
                f"npm latest document for {package} has no version")
        return {"version": version, "dist-tags": {"latest": version}}

    return fetch


def go_proxy_latest_fetcher(transport: Optional[RadarTransport] = None,
                            *, timeout: float = 10.0,
                            ) -> Callable[[RadarSource], Mapping[str, Any]]:
    """Real Go leg: ``GET proxy.golang.org/<module>/@latest``.

    Module paths are case-encoded per the proxy protocol (``!``
    + lowercase for each uppercase letter); whatsmeow/sqlite are
    already lowercase, the encoding keeps the leg honest for any
    module the pins registry grows."""
    send = transport or default_radar_transport

    def fetch(source: RadarSource) -> Mapping[str, Any]:
        module = _locator_name(source)
        if not module:
            raise RadarFetchError("radar_bad_payload:go_proxy",
                                  "empty Go module locator")
        encoded = "".join("!" + c.lower() if c.isupper() else c
                          for c in module)
        doc = _radar_document("go_proxy",
                              f"{_GO_PROXY}/{encoded}/@latest",
                              send, timeout)
        version = str(doc.get("Version") or doc.get("version") or "")
        if not version:
            raise RadarFetchError(
                "radar_bad_payload:go_proxy",
                f"Go proxy @latest for {module} has no Version")
        return {"Version": version,
                "Time": str(doc.get("Time") or "")}

    return fetch


def bridge_radar_fetcher(transport: Optional[RadarTransport] = None,
                         *, timeout: float = 10.0,
                         ) -> Callable[[RadarSource], Mapping[str, Any]]:
    """Dispatch by source kind over one injected transport.
    Kinds with no public registry (proto schema, WA app) raise a
    named ``radar_no_source`` — the poll records it as that
    component's error and the rest of the radar proceeds."""
    npm = npm_latest_fetcher(transport, timeout=timeout)
    go = go_proxy_latest_fetcher(transport, timeout=timeout)

    def fetch(source: RadarSource) -> Mapping[str, Any]:
        if source.kind == "npm":
            return npm(source)
        if source.kind == "go_proxy":
            return go(source)
        raise RadarFetchError(
            f"radar_no_source:{source.kind}",
            f"no public registry endpoint for {source.locator} — "
            "not guessed")

    return fetch


def poll_bridge_currency(repo: Optional[Union[str, Path]] = None, *,
                         transport: Optional[RadarTransport] = None,
                         timeout: float = 10.0,
                         audit: Optional[AuditLog] = None,
                         clock: Optional[Clock] = None,
                         tenant: str = "system",
                         ) -> list[RadarReading]:
    """Poll the real registries against the pinned bridge deps.

    Current versions come from the single-source pins registry
    (``whatsapp_bridge_rebuild.bridge_pins`` — parsed from
    ``bridge/package.json`` + ``bridge/gobridge/go.mod``, never a
    hardcoded duplicate).  Offline-safe: unreachable registries
    come back as readings carrying named ``radar_offline:*``
    errors, with ``update_available`` False — an offline host is
    told so, not told it is current."""
    from .whatsapp_bridge_rebuild import bridge_pins
    pins = bridge_pins(Path(repo) if repo is not None else None)
    current = {Component.BAILEYS: pins.baileys,
               Component.WHATSMEOW: pins.whatsmeow,
               Component.SQLITE: pins.sqlite}
    radar = VersionRadar(sources=BRIDGE_CURRENCY_SOURCES,
                         audit=audit, clock=clock)
    return radar.poll(current,
                      bridge_radar_fetcher(transport,
                                           timeout=timeout),
                      tenant=tenant)


class VersionVerdict(Enum):
    CURRENT = "current"
    UPDATE_AVAILABLE = "update_available"
    BELOW_MINIMUM = "below_minimum"
    PINNED_HOLD = "pinned_hold"
    UNKNOWN = "unknown"


@dataclass
class AppVersionConfig:
    """What WA app/client version Devon presents and supports.

    ``current`` is the version in use; ``minimum_supported`` is the
    floor below which WA refuses old clients; ``pinned`` freezes
    auto-update (owner hold) without hiding that updates exist."""
    current: str
    minimum_supported: str = ""
    pinned: bool = False
    channel: str = "stable"

    def verdict(self, latest: str) -> VersionVerdict:
        if not latest:
            return VersionVerdict.UNKNOWN
        if self.minimum_supported and \
                compare_versions(self.current, self.minimum_supported) < 0:
            return VersionVerdict.BELOW_MINIMUM
        if compare_versions(latest, self.current) <= 0:
            return VersionVerdict.CURRENT
        return (VersionVerdict.PINNED_HOLD if self.pinned
                else VersionVerdict.UPDATE_AVAILABLE)

    def is_current(self, latest: str) -> bool:
        return self.verdict(latest) is VersionVerdict.CURRENT


class NotificationLedger:
    """Exactly-once notification claims. Claim before sending;
    ``complete`` seals it forever; ``fail`` releases for one retry
    path (a failed send was never delivered, so re-claiming does
    not duplicate). A second claim on a sealed/in-flight key is
    refused — that is the exactly-once guarantee."""

    def __init__(self) -> None:
        self._state: dict[str, str] = {}  # key -> claimed|sent

    @staticmethod
    def key(tenant: str, component: str, version: str, stage: str) -> str:
        return _hash([tenant, component, version, stage])

    def claim(self, key: str) -> bool:
        if key in self._state:
            return False
        self._state[key] = "claimed"
        return True

    def complete(self, key: str) -> None:
        self._state[key] = "sent"

    def fail(self, key: str) -> None:
        if self._state.get(key) == "claimed":
            del self._state[key]

    def sent(self, key: str) -> bool:
        return self._state.get(key) == "sent"


class UpdateStage(Enum):
    RADAR = "radar"
    SANDBOX = "sandbox"
    CANARY = "canary"
    PROMOTE = "promote"
    ROLLED_BACK = "rolled_back"
    FAILED = "failed"
    DONE = "done"


@dataclass(frozen=True)
class UpdatePlan:
    component: Component
    from_version: str
    to_version: str
    breaking: bool
    sandbox_checks: tuple[str, ...]
    rollback_steps: tuple[str, ...]
    stages: tuple[UpdateStage, ...] = (
        UpdateStage.RADAR, UpdateStage.SANDBOX,
        UpdateStage.CANARY, UpdateStage.PROMOTE)


@dataclass(frozen=True)
class UpdateResult:
    plan: UpdatePlan
    final_stage: UpdateStage
    detail: str = ""
    notified: bool = False


class UpdatePipeline:
    """Staged auto-update with sandbox gate + rollback.

    Injected seams: ``sandbox_runner(plan) -> (ok, detail)`` runs
    the candidate in isolation (fake bridge, recorded fixtures);
    ``promoter(plan, stage) -> (ok, detail)`` applies canary then
    full promotion; ``rollback(plan) -> (ok, detail)`` restores
    ``from_version``; ``notifier(tenant, plan, stage)`` delivers.
    Sandbox failure stops before anything live is touched (no
    rollback needed); canary/promote failure executes the rollback
    plan. Breaking updates require explicit approval.
    """

    SANDBOX_CHECKS = ("bridge_handshake", "pairing_resume",
                      "send_receive_fixture", "status_verbs",
                      "viewonce_shape", "proto_roundtrip")

    def __init__(self, audit: Optional[AuditLog] = None,
                 clock: Optional[Clock] = None,
                 ledger: Optional[NotificationLedger] = None) -> None:
        self.audit = audit or AuditLog(clock)
        self.ledger = ledger or NotificationLedger()

    def plan(self, component: Component, from_version: str,
             to_version: str) -> UpdatePlan:
        if compare_versions(to_version, from_version) <= 0:
            raise ValueError("candidate is not newer than current")
        breaking = (parse_version(to_version).parts[0]
                    != parse_version(from_version).parts[0])
        rollback = (
            f"stop {component.value} candidate {to_version}",
            f"restore pinned {component.value} {from_version}",
            "restore session/auth state snapshot taken pre-canary",
            "replay queued outbound through restored version",
            "verify bridge handshake on restored version",
        )
        return UpdatePlan(component, from_version, to_version, breaking,
                          self.SANDBOX_CHECKS, rollback)

    def _notify(self, tenant: str, plan: UpdatePlan, stage: UpdateStage,
                notifier: Optional[Callable[..., Any]]) -> bool:
        if notifier is None:
            return False
        key = NotificationLedger.key(tenant, plan.component.value,
                                     plan.to_version, stage.value)
        if not self.ledger.claim(key):
            return False  # already sent / in flight: exactly-once
        try:
            notifier(tenant, plan, stage)
        except Exception as exc:
            self.ledger.fail(key)
            self.audit.append(tenant, "version.notify_failed",
                              plan.component.value,
                              {"stage": stage.value, "error": str(exc)})
            return False
        self.ledger.complete(key)
        self.audit.append(tenant, "version.notified", plan.component.value,
                          {"stage": stage.value,
                           "to_version": plan.to_version})
        return True

    def run(self, tenant: str, plan: UpdatePlan, *,
            sandbox_runner: Callable[[UpdatePlan], tuple[bool, str]],
            promoter: Callable[[UpdatePlan, UpdateStage], tuple[bool, str]],
            rollback: Callable[[UpdatePlan], tuple[bool, str]],
            notifier: Optional[Callable[..., Any]] = None,
            approved: bool = False) -> UpdateResult:
        comp = plan.component.value
        if plan.breaking and not approved:
            self.audit.append(tenant, "version.update_held", comp,
                              {"reason": "breaking update needs approval",
                               "to_version": plan.to_version})
            return UpdateResult(plan, UpdateStage.FAILED,
                                "breaking update needs approval")
        self._notify(tenant, plan, UpdateStage.RADAR, notifier)
        ok, detail = sandbox_runner(plan)
        self.audit.append(tenant, "version.sandbox", comp,
                          {"ok": ok, "detail": detail,
                           "checks": list(plan.sandbox_checks)})
        if not ok:
            self._notify(tenant, plan, UpdateStage.FAILED, notifier)
            return UpdateResult(plan, UpdateStage.FAILED,
                                f"sandbox failed: {detail}")
        for stage in (UpdateStage.CANARY, UpdateStage.PROMOTE):
            ok, detail = promoter(plan, stage)
            self.audit.append(tenant, f"version.{stage.value}", comp,
                              {"ok": ok, "detail": detail})
            if not ok:
                rb_ok, rb_detail = rollback(plan)
                self.audit.append(tenant, "version.rollback", comp,
                                  {"ok": rb_ok, "detail": rb_detail,
                                   "steps": list(plan.rollback_steps)})
                notified = self._notify(tenant, plan,
                                        UpdateStage.ROLLED_BACK, notifier)
                return UpdateResult(
                    plan,
                    UpdateStage.ROLLED_BACK if rb_ok else UpdateStage.FAILED,
                    f"{stage.value} failed: {detail}; "
                    f"rollback {'ok' if rb_ok else 'FAILED'}: {rb_detail}",
                    notified)
        notified = self._notify(tenant, plan, UpdateStage.DONE, notifier)
        return UpdateResult(plan, UpdateStage.DONE, "promoted", notified)


# ── Facade ────────────────────────────────────────────────────────────

class WALifecycle:
    """One department object: shared audit, three lifecycles."""

    def __init__(self, clock: Optional[Clock] = None,
                 app_version: Optional[AppVersionConfig] = None) -> None:
        self.audit = AuditLog(clock)
        self.viewonce = ViewOnceVault(self.audit, clock)
        self.status = StatusAutomation(self.audit, clock)
        self.radar = VersionRadar(audit=self.audit, clock=clock)
        self.pipeline = UpdatePipeline(self.audit, clock)
        self.app_version = app_version or AppVersionConfig(current="")

    def poll_bridge_currency(
            self, repo: Optional[Union[str, Path]] = None, *,
            transport: Optional[RadarTransport] = None,
            timeout: float = 10.0,
            tenant: str = "system") -> list[RadarReading]:
        """Wave 76: this department's radar over the real npm / Go
        proxy registries, current side from the pins registry.
        Shares the department audit log."""
        return poll_bridge_currency(
            repo, transport=transport, timeout=timeout,
            audit=self.audit, tenant=tenant)

    def sweep(self) -> dict[str, int]:
        return {"viewonce_purged": self.viewonce.sweep_expired(),
                "status_saves_purged": self.status.sweep_expired()}

    def health(self) -> dict[str, Any]:
        return {"audit_ok": self.audit.verify(),
                "audit_entries": len(self.audit.entries()),
                "app_version": self.app_version.current,
                "app_pinned": self.app_version.pinned}
