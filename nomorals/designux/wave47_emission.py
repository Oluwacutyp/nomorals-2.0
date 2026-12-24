"""Design emission (Wave 47) — the wiring Wave 46 left owed.

Wave 46 built the designed moment (``ArenaDelightEngine.offer`` ->
``preview_packet``) and honestly named what it did *not* do: arena
event emission into the engine, WA/TG routes, persistence of engine
counters / tenant pins, and richmsg composition.  This module is
that seam, owned end to end by designux:

* **Emission intake** — arena-shaped payloads (canonical dicts,
  quest-event dicts ``{member,event,amount,source,command,
  dedupe_key}``, saga events/notifications ``{kind,event_key}``,
  ``{events: [...]}`` result envelopes, alias verbs) are normalised
  into one :class:`ArenaEventEmission`.  Event ids are taken from
  the payload or derived deterministically, so a replayed arena
  result dedupes instead of re-celebrating.  Unmapped arena events
  are recorded as ``unmapped`` — never guessed into a delight beat,
  never a crash in the arena's face.  Phone-number-shaped strings
  are redacted from subject/rows/copy (the sparks lesson: a quote
  must never expose a number).
* **Pipeline** — ``emit`` runs dry-run eligibility first (a packet
  build failure consumes nothing), builds the preview packet, then
  offers for real under one lock, checks the offered moment and the
  packet's delight fingerprint agree, composes richmsg, and routes
  per-platform legs.  Suppression reasons are read from the
  engine's own stat deltas, not invented.
* **WA/TG fake routes** — :class:`FakePlatformRoute` records legs,
  sends nothing, dedupes by ``(tenant, event_id, platform, kind)``
  so a routing retry is effectively-once, and supports failure
  injection.  A failed leg becomes a *pending leg*: delight is
  consumed exactly once, routing retries from the pending store
  (persisted) without ever re-offering the event.
* **Persistence** — counters, exactly-once ids, cooldowns, daily
  spend, tenant pins, receipts and pending legs snapshot to one
  versioned JSON document, written atomically (tmp + replace).
  A corrupt store raises and is left untouched: silently resetting
  exactly-once memory is how a group gets spammed twice.
* **Richmsg composition** — packet design metadata is composed
  into a richmsg-shaped interactive spec (``meta.design`` in
  richmsg's own shape, full designux provenance under
  ``meta.designux`` so it survives ``design_card``).  Richmsg is
  *injected*, never imported: designux still lifts out whole, and
  the tests prove the seam against the real richmsg builders,
  parity mapping and preview renderers.

Stdlib-only, imports only designux siblings, fake transport only.
Live WA/TG proof remains owed and every result says so.
Docs: ``docs/WAVE47_DESIGN.md``.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from .delight import CRITICAL_KINDS
from .formatting import PLATFORMS, Button
from .identity import THEME_NAMES, theme_family
from .wave46_design import (ARENA_EVENTS, ArenaDelightEngine,
                            FakeDesignTransport, PreviewPacket,
                            arena_event_names, preview_packet)

__all__ = [
    "WAVE47_VERSION", "EmissionError", "EmissionStoreError",
    "EVENT_ALIASES", "ArenaEventEmission", "normalise_emission",
    "extract_emissions", "derive_event_id", "redact_sensitive",
    "TenantDesignPin", "FakePlatformRoute", "RouteError",
    "engine_snapshot", "restore_engine",
    "DesignEmissionStore", "richmsg_spec_from_packet",
    "compose_richmsg", "EmissionResult", "DesignEmissionPipeline",
]

WAVE47_VERSION = 1
STORE_VERSION = 1
MAX_ROWS = 8
MAX_RECEIPTS = 500
MAX_PENDING = 1000

#: Arena-side verbs/kinds that honestly mean a Wave 46 delight
#: event.  Anything not here and not canonical is ``unmapped`` —
#: recorded, counted, never dressed up as a celebration it is not.
EVENT_ALIASES: dict[str, str] = {
    # canonical pass-through is implicit; these are arena spellings
    "champion": "champion_crowned", "crowned": "champion_crowned",
    "finale": "champion_crowned", "saga_finale": "champion_crowned",
    "match_started": "match_start", "game_start": "match_start",
    "boss_spawned": "match_start", "ring_spawned": "match_start",
    "first_move": "opening_move",
    "comeback_win": "comeback", "rally": "comeback",
    "underdog_win": "upset", "giant_killing": "upset",
    "close_finish": "photo_finish", "buzzer_beater": "photo_finish",
    "streak": "streak_milestone", "win_streak": "streak_milestone",
    "checkin_streak": "streak_milestone",
    "best": "personal_best", "new_best": "personal_best",
    "record_broken": "personal_best",
    "rematch": "rivalry_rematch", "rivalry": "rivalry_rematch",
    "mvp_quiet": "quiet_hero", "unsung_hero": "quiet_hero",
    "draw": "honourable_draw", "tie": "honourable_draw",
    "honorable_draw": "honourable_draw",
    "defeat": "graceful_defeat", "loss": "graceful_defeat",
    "season_start": "season_rollover",
    "saga_started": "season_rollover",
    "new_season": "season_rollover",
    "promotion": "level_up", "levelup": "level_up",
    "rank_up": "level_up", "promoted": "level_up",
}

_CRITICAL_HINTS = ("payment", "moderation", "security", "refusal",
                   "error", "invoice", "charge", "ban", "report")
_PHONE_RE = re.compile(r"\+?\d[\d\s\-()]{7,}\d")


class EmissionError(ValueError):
    """A malformed emission (programmer error, loud)."""


class EmissionStoreError(RuntimeError):
    """The persisted store is unreadable/corrupt; never auto-reset."""


class RouteError(RuntimeError):
    """A (fake) route leg failed; the leg goes pending for retry."""


def redact_sensitive(text: object) -> str:
    """Redact phone-number-shaped runs (>=9 digits, separators ok).

    Scores, streaks and short ids survive; a member's number in a
    subject, row or quote never reaches a card or a receipt."""
    def _sub(m: re.Match) -> str:
        digits = sum(c.isdigit() for c in m.group(0))
        return "[redacted]" if digits >= 9 else m.group(0)
    return _PHONE_RE.sub(_sub, str(text or ""))


def _clean(text: object, cap: int) -> str:
    return redact_sensitive(" ".join(str(text or "").split()))[:cap].strip()


def _slug(text: object, cap: int = 64) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_")
    return (s or "action")[:cap]


def derive_event_id(tenant: str, event: str, subject: str,
                    day: date, *distinguishers: object) -> str:
    """Deterministic id for payloads that carry none: the same
    arena result replayed derives the same id and dedupes.  Two
    genuinely distinct same-day moments for one subject need a
    distinguisher (match id, score…) or an explicit id — named in
    the emission (``event_id_derived``), never hidden."""
    raw = "\x00".join([tenant, event, subject, day.isoformat()]
                      + [str(d) for d in distinguishers if d not in
                         (None, "")])
    return "derived:" + hashlib.sha256(raw.encode()).hexdigest()[:24]


def _parse_day(value: object) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return datetime.fromtimestamp(float(value)).date()
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        raise EmissionError(f"unparseable day/date {value!r}")


def _magnitude(raw: dict) -> float:
    """Explicit magnitude wins; otherwise derive honestly from what
    the arena proved (streak length, score margin, amount) on a
    saturating scale, defaulting to a modest 0.5."""
    for key in ("magnitude", "intensity_hint"):
        if raw.get(key) is not None:
            try:
                return max(0.0, min(1.0, float(raw[key])))
            except (TypeError, ValueError):
                raise EmissionError(f"magnitude {raw[key]!r} not a number")
    for key, scale in (("streak", 14.0), ("margin", 20.0),
                       ("score_margin", 20.0), ("amount", 50.0)):
        v = raw.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
            return round(1.0 - math.exp(-float(v) / scale), 3)
    return 0.5


def _rows(raw: dict) -> tuple[tuple[str, str], ...]:
    rows = raw.get("rows") or raw.get("display_lines") or ()
    out: list[tuple[str, str]] = []
    if isinstance(rows, dict):
        rows = list(rows.items())
    for row in rows:
        if isinstance(row, (list, tuple)) and len(row) == 2:
            k, v = row
        elif isinstance(row, dict):
            k = row.get("label") or row.get("key") or row.get("title") or ""
            v = row.get("value") if row.get("value") is not None \
                else row.get("description", "")
        else:
            k, v = "", row
        k, v = _clean(k, 40), _clean(v, 80)
        if k or v:
            out.append((k or "•", v))
        if len(out) >= MAX_ROWS:
            break
    return tuple(out)


@dataclass(frozen=True)
class ArenaEventEmission:
    """One arena moment, normalised for the delight pipeline."""
    event: str                      # canonical ARENA_EVENTS name
    tenant: str
    event_id: str
    subject: str = "Champion"
    magnitude: float = 0.5
    day: date | None = None
    context_kind: str = "arena"
    rows: tuple[tuple[str, str], ...] = ()
    title: str = ""
    body: str = ""
    source: str = "canonical"       # canonical|alias|quest|saga|notify
    source_event: str = ""          # spelling the arena used
    event_id_derived: bool = False
    platforms: tuple[str, ...] | None = None
    theme: str | None = None        # explicit per-emission override
    buttons: tuple[tuple[str, str], ...] = ()  # (label, action)

    def to_dict(self) -> dict:
        return {"event": self.event, "tenant": self.tenant,
                "event_id": self.event_id,
                "event_id_derived": self.event_id_derived,
                "subject": self.subject, "magnitude": self.magnitude,
                "date": self.day.isoformat() if self.day else None,
                "context_kind": self.context_kind,
                "rows": [list(r) for r in self.rows],
                "title": self.title, "body": self.body,
                "source": self.source, "source_event": self.source_event,
                "platforms": list(self.platforms) if self.platforms
                else None, "theme": self.theme,
                "buttons": [list(b) for b in self.buttons]}


def _canonical_event(spelling: str) -> str | None:
    name = _slug(spelling)
    if name in ARENA_EVENTS:
        return name
    return EVENT_ALIASES.get(name)


def normalise_emission(raw: object, *, tenant: str | None = None,
                       day: date | None = None) -> ArenaEventEmission | None:
    """Normalise one arena payload, or ``None`` when it honestly
    maps to no delight event (caller records ``unmapped``).
    Malformed payloads (no tenant, bad day/magnitude/platform)
    raise :class:`EmissionError` — loud, never guessed."""
    if isinstance(raw, ArenaEventEmission):
        return raw
    if isinstance(raw, str):        # "boss_spawned:ring-7" combat style
        kind, _, rest = raw.partition(":")
        raw = {"kind": kind, "event_id": raw,
               "subject": rest or "Champion"}
    if not isinstance(raw, dict):
        raise EmissionError(f"emission must be a dict, got {type(raw).__name__}")
    spelling = str(raw.get("event") or raw.get("kind")
                   or raw.get("type") or raw.get("name") or "")
    if not spelling:
        raise EmissionError("emission carries no event/kind")
    event = _canonical_event(spelling)
    if event is None:
        return None
    source = ("canonical" if _slug(spelling) in ARENA_EVENTS else
              "quest" if "command" in raw or "dedupe_key" in raw else
              "saga" if _slug(spelling).startswith("saga") else
              "notify" if "event_key" in raw else "alias")
    tenant_v = _clean(raw.get("tenant") or raw.get("tenant_id")
                      or tenant or "", 80)
    if not tenant_v:
        raise EmissionError("emission carries no tenant (public-first: "
                            "every moment belongs to a tenant)")
    subject = _clean(raw.get("subject") or raw.get("member")
                     or raw.get("winner") or raw.get("player")
                     or "Champion", 40) or "Champion"
    day_v = _parse_day(raw.get("day") or raw.get("date")
                       or raw.get("ts") or raw.get("timestamp")) or day
    explicit_id = str(raw.get("event_id") or raw.get("id")
                      or raw.get("dedupe_key") or raw.get("event_key")
                      or raw.get("op_id") or "").strip()
    derived = not explicit_id
    event_id = explicit_id or derive_event_id(
        tenant_v, event, subject, day_v or date.today(),
        raw.get("match_id"), raw.get("score"), raw.get("command"),
        raw.get("source"))
    context = str(raw.get("context_kind") or raw.get("context")
                  or "").strip().lower()
    if context not in CRITICAL_KINDS and context != "arena":
        hay = f"{spelling} {raw.get('source', '')}".lower()
        context = next((k for k in CRITICAL_KINDS if k in hay), "arena")
        if context == "arena" and any(h in hay for h in _CRITICAL_HINTS):
            context = "payment" if "pay" in hay or "invoice" in hay \
                or "charge" in hay else "moderation"
    platforms = raw.get("platforms")
    if platforms is not None:
        platforms = tuple(str(p).strip().lower() for p in platforms)
        bad = [p for p in platforms if p not in PLATFORMS]
        if bad or not platforms:
            raise EmissionError(f"unknown platforms {bad or platforms!r}; "
                                f"have {sorted(PLATFORMS)}")
    buttons = []
    for b in raw.get("buttons") or ():
        if isinstance(b, dict):
            label, action = b.get("label") or b.get("text"), \
                b.get("action") or b.get("id")
        elif isinstance(b, (list, tuple)) and len(b) == 2:
            label, action = b
        else:
            raise EmissionError(f"bad button {b!r}")
        label, action = _clean(label, 64), _clean(action, 64)
        if label and action:
            buttons.append((label, action))
    theme = raw.get("theme")
    if theme is not None:
        theme = theme_family(str(theme)).name   # raises if unknown
    return ArenaEventEmission(
        event=event, tenant=tenant_v, event_id=event_id,
        subject=subject, magnitude=_magnitude(raw), day=day_v,
        context_kind=context, rows=_rows(raw),
        title=_clean(raw.get("title"), 80),
        body=_clean(raw.get("body") or raw.get("text")
                    if source == "canonical" else raw.get("body"), 280),
        source=source, source_event=spelling,
        event_id_derived=derived, platforms=platforms, theme=theme,
        buttons=tuple(buttons[:6]))


def extract_emissions(payload: object) -> list[object]:
    """Arena result envelope -> emission payloads.  Accepts a list,
    ``{events: [...]}``, ``{events: [...], notify: [...]}`` (saga),
    or a single emission dict/string."""
    if isinstance(payload, (list, tuple)):
        return list(payload)
    if isinstance(payload, dict) and ("events" in payload
                                      or "notify" in payload):
        out: list[object] = []
        for key in ("events", "notify"):
            items = payload.get(key) or []
            if isinstance(items, list):
                out.extend(items)
        return out
    return [payload]


# ------------------------------------------------------------------
# Tenant pins (persisted)
# ------------------------------------------------------------------

@dataclass(frozen=True)
class TenantDesignPin:
    """A tenant's standing design choices.  Every field is honoured
    by the pipeline or it does not exist here (no decorative pins):
    theme pin (with optional expiry -> rotation resumes), locale
    season axes, accessibility/motion needs, platform subset,
    muted events, and full opt-out.  Group admins are principals:
    pins are per-tenant, never Stephanie-only."""
    tenant: str
    theme: str | None = None
    pinned_until: date | None = None
    hemisphere: str = "north"
    climate: str = "temperate"
    accessible: bool = False
    reduced_motion: bool = False
    platforms: tuple[str, ...] = ("telegram", "whatsapp")
    muted_events: frozenset = frozenset()
    opt_out: bool = False

    def __post_init__(self):
        if not str(self.tenant or "").strip():
            raise EmissionError("pin needs a tenant")
        if self.theme is not None:
            object.__setattr__(self, "theme",
                               theme_family(self.theme).name)
        if self.hemisphere not in ("north", "south"):
            raise EmissionError(f"hemisphere {self.hemisphere!r}")
        if self.climate not in ("temperate", "tropical"):
            raise EmissionError(f"climate {self.climate!r}")
        plats = tuple(dict.fromkeys(
            str(p).strip().lower() for p in self.platforms))
        if not plats or any(p not in PLATFORMS for p in plats):
            raise EmissionError(f"platforms {self.platforms!r}")
        object.__setattr__(self, "platforms", plats)
        muted = frozenset(_canonical_event(str(e)) or _slug(e)
                          for e in self.muted_events)
        unknown = muted - set(ARENA_EVENTS)
        if unknown:
            raise EmissionError(f"muted_events unknown {sorted(unknown)}")
        object.__setattr__(self, "muted_events", muted)
        if isinstance(self.pinned_until, str):
            object.__setattr__(self, "pinned_until",
                               date.fromisoformat(self.pinned_until))

    def active_theme(self, day: date) -> tuple[str | None, str]:
        if not self.theme:
            return None, "rotation (no pin)"
        if self.pinned_until and day > self.pinned_until:
            return None, (f"rotation (pin {self.theme} expired "
                          f"{self.pinned_until.isoformat()})")
        return self.theme, f"pinned {self.theme}"

    def to_dict(self) -> dict:
        return {"tenant": self.tenant, "theme": self.theme,
                "pinned_until": self.pinned_until.isoformat()
                if self.pinned_until else None,
                "hemisphere": self.hemisphere, "climate": self.climate,
                "accessible": self.accessible,
                "reduced_motion": self.reduced_motion,
                "platforms": list(self.platforms),
                "muted_events": sorted(self.muted_events),
                "opt_out": self.opt_out}

    @classmethod
    def from_dict(cls, data: dict) -> "TenantDesignPin":
        if not isinstance(data, dict):
            raise EmissionStoreError(f"pin is not an object: {data!r}")
        try:
            return cls(tenant=str(data["tenant"]),
                       theme=data.get("theme"),
                       pinned_until=data.get("pinned_until"),
                       hemisphere=data.get("hemisphere", "north"),
                       climate=data.get("climate", "temperate"),
                       accessible=bool(data.get("accessible", False)),
                       reduced_motion=bool(data.get("reduced_motion",
                                                    False)),
                       platforms=tuple(data.get(
                           "platforms", ("telegram", "whatsapp"))),
                       muted_events=frozenset(
                           data.get("muted_events", ())),
                       opt_out=bool(data.get("opt_out", False)))
        except (KeyError, ValueError) as exc:
            raise EmissionStoreError(f"bad persisted pin: {exc}") from exc


# ------------------------------------------------------------------
# Fake WA/TG routes (record, dedupe, fail-inject; never send)
# ------------------------------------------------------------------

class FakePlatformRoute:
    """One platform's fake route.  Idempotent by leg key: a retry
    of an already-recorded leg returns the original receipt marked
    duplicate instead of recording a second send — the route-level
    half of exactly-once (the engine is the delight half)."""

    def __init__(self, platform: str):
        if platform not in PLATFORMS:
            raise EmissionError(f"unknown platform {platform!r}")
        self.platform = platform
        self.recorded: list[dict] = []
        self._by_key: dict[str, dict] = {}
        self._fail_next = 0
        self.available = True
        self.stats = {"attempted": 0, "recorded": 0,
                      "duplicates": 0, "failed": 0}

    def fail_next(self, n: int = 1) -> None:
        self._fail_next += max(0, int(n))

    @staticmethod
    def leg_key(leg: dict) -> str:
        return "\x00".join(str(leg.get(k, "")) for k in
                           ("tenant", "event_id", "platform", "kind"))

    def send(self, leg: dict) -> dict:
        if leg.get("platform") != self.platform:
            raise RouteError(f"leg for {leg.get('platform')!r} handed "
                             f"to {self.platform} route")
        self.stats["attempted"] += 1
        key = self.leg_key(leg)
        if key in self._by_key:
            self.stats["duplicates"] += 1
            return {**self._by_key[key], "duplicate": True}
        if not self.available or self._fail_next > 0:
            self._fail_next = max(0, self._fail_next - 1)
            self.stats["failed"] += 1
            raise RouteError(f"{self.platform} route unavailable "
                             f"(fake, injected)")
        receipt = {**leg, "fake": True,
                   "status": "spec-recorded-not-sent",
                   "receipt_id": "fake:" + hashlib.sha256(
                       key.encode()).hexdigest()[:16],
                   "duplicate": False}
        self.recorded.append(receipt)
        self._by_key[key] = receipt
        self.stats["recorded"] += 1
        return receipt


# ------------------------------------------------------------------
# Persistence: counters / pins / exactly-once memory / pending legs
# ------------------------------------------------------------------

def engine_snapshot(engine: ArenaDelightEngine) -> dict:
    """Serialise the engine's delivery discipline.  Reads the
    engine's private state through this one documented seam —
    Wave 46's class owns the rules, this owns their survival."""
    return {
        "budget_per_day": engine.budget_per_day,
        "max_remembered_ids": engine.max_remembered_ids,
        "seen": [[k, v] for k, v in engine._seen.items()],
        "last_fired": [[t, e, v] for (t, e), v
                       in engine._last_fired.items()],
        "spent": [[t, d, n] for (t, d), n in engine._spent.items()],
        "stats": dict(engine.stats),
    }


def restore_engine(engine: ArenaDelightEngine, data: dict) -> None:
    if not isinstance(data, dict):
        raise EmissionStoreError("engine snapshot is not an object")
    try:
        seen = {str(k): float(v) for k, v in data.get("seen", [])}
        while len(seen) > engine.max_remembered_ids:
            seen.pop(next(iter(seen)))
        engine._seen = seen
        engine._last_fired = {(str(t), str(e)): float(v) for t, e, v
                              in data.get("last_fired", [])}
        engine._spent = {(str(t), str(d)): int(n) for t, d, n
                         in data.get("spent", [])}
        stats = data.get("stats") or {}
        engine.stats = {k: int(stats.get(k, 0)) for k in
                        ("offered", "delivered", "duplicate",
                         "cooldown", "budget", "critical")}
    except (TypeError, ValueError) as exc:
        raise EmissionStoreError(f"bad engine snapshot: {exc}") from exc


class DesignEmissionStore:
    """Versioned JSON persistence for the whole emission state.

    Atomic save (tmp file in the same directory + ``os.replace``).
    Load of a missing file is a fresh store (named); load of a
    corrupt or wrong-version file raises and leaves the file
    untouched — exactly-once memory is never silently reset."""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else None
        self.pins: dict[str, TenantDesignPin] = {}
        self.counters: dict[str, int] = {}
        self.receipts: list[dict] = []
        self.pending_legs: dict[str, dict] = {}   # leg_key -> leg
        self.sequences: dict[str, int] = {}       # tenant -> last seq
        self.loaded_from: str = "memory"

    def snapshot(self, engine: ArenaDelightEngine) -> dict:
        return {"version": STORE_VERSION, "wave": 47,
                "saved_at": time.time(),
                "engine": engine_snapshot(engine),
                "pins": {t: p.to_dict() for t, p in self.pins.items()},
                "counters": dict(self.counters),
                "receipts": self.receipts[-MAX_RECEIPTS:],
                "pending_legs": list(self.pending_legs.values()),
                "sequences": dict(self.sequences),
                "fake_transport_only": True,
                "live_proof": "owed — no real WA/TG send from here"}

    def apply(self, data: dict, engine: ArenaDelightEngine) -> None:
        if not isinstance(data, dict) or data.get("version") != STORE_VERSION:
            raise EmissionStoreError(
                f"store version {data.get('version') if isinstance(data, dict) else type(data).__name__!r} "
                f"!= {STORE_VERSION}; refusing to guess")
        restore_engine(engine, data.get("engine") or {})
        self.pins = {str(t): TenantDesignPin.from_dict(p)
                     for t, p in (data.get("pins") or {}).items()}
        self.counters = {str(k): int(v) for k, v in
                         (data.get("counters") or {}).items()}
        self.receipts = [dict(r) for r in data.get("receipts") or []
                         if isinstance(r, dict)][-MAX_RECEIPTS:]
        self.pending_legs = {}
        for leg in data.get("pending_legs") or []:
            if isinstance(leg, dict):
                self.pending_legs[FakePlatformRoute.leg_key(leg)] = leg
        self.sequences = {str(k): int(v) for k, v in
                          (data.get("sequences") or {}).items()}

    def save(self, engine: ArenaDelightEngine) -> dict:
        snap = self.snapshot(engine)
        if self.path is None:
            return {**snap, "persisted": False,
                    "reason": "no path configured (in-memory store)"}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(snap, ensure_ascii=False),
                       encoding="utf-8")
        os.replace(tmp, self.path)
        return {**snap, "persisted": True, "path": str(self.path)}

    def load(self, engine: ArenaDelightEngine) -> dict:
        if self.path is None or not self.path.exists():
            self.loaded_from = "fresh (no store file)"
            return {"loaded": False, "reason": self.loaded_from}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise EmissionStoreError(
                f"store at {self.path} unreadable ({exc}); left "
                f"untouched — fix or move it, never auto-reset "
                f"exactly-once memory") from exc
        self.apply(data, engine)
        self.loaded_from = str(self.path)
        return {"loaded": True, "path": str(self.path),
                "pins": len(self.pins), "receipts": len(self.receipts),
                "pending_legs": len(self.pending_legs)}


# ------------------------------------------------------------------
# Richmsg composition (injected, never imported)
# ------------------------------------------------------------------

_RICHMSG_PALETTE = {"neon": "neon_noir", "royal": "royal",
                    "lagos_pop": "citrus_pop"}
_RICHMSG_TYPOGRAPHY = {"neon": "techno", "royal": "display_serif",
                       "lagos_pop": "rounded"}
_RICHMSG_LAYOUT = {"celebration": "center_stage", "result": "ticket",
                   "event": "banner_strip", "profile": "card_stack",
                   "announcement": "split_header"}
_RICHMSG_MOTIF = {"neon": "grid", "royal": "laurel",
                  "lagos_pop": "sunburst"}
_RICHMSG_ANIMATION = {"celebrate": "confetti_burst", "pop": "bounce_in",
                      "enter": "float", "ticker": "typewriter",
                      "shimmer": "shimmer"}


def _button_ids(buttons: list[dict]) -> list[dict]:
    out, seen = [], set()
    for b in buttons:
        bid = _slug(b.get("action") or b.get("label"))
        base, n = bid, 2
        while bid in seen:
            bid = f"{base}_{n}"[:64]
            n += 1
        seen.add(bid)
        out.append({"id": bid, "text": _clean(b.get("label"), 64)
                    or "Open", "kind": "reply",
                    "url": None, "phone": None})
    return out


def richmsg_spec_from_packet(packet: PreviewPacket | dict,
                             emission: ArenaEventEmission) -> dict:
    """Compose a richmsg-shaped interactive spec from a preview
    packet.  Shape matches richmsg's ``build_interactive_buttons``
    output + ``meta.design`` (its creative shape) so its preview
    renderers and Telegram parity consume it unchanged; the full
    designux provenance rides ``meta.designux`` (survives
    ``design_card``, which replaces ``meta.design``)."""
    p = packet.to_dict(include_svg=False) \
        if isinstance(packet, PreviewPacket) else packet
    delight = p.get("delight") or {}
    evolved = p.get("evolution") or {}
    palette = evolved.get("palette") or {}
    wa = (p.get("platforms") or {}).get("whatsapp") or {}
    buttons = _button_ids(list(wa.get("buttons") or
                               delight.get("buttons") or []))
    headline = delight.get("headline_plain") or p.get("title", "")
    body_lines = [headline, delight.get("body", "")]
    body = "\n".join(x for x in body_lines if x).strip() \
        or p.get("title", "Arena")
    overflow = list(wa.get("overflow_actions") or [])
    design = {
        "palette_name": _RICHMSG_PALETTE.get(p["theme"], "midnight_gold"),
        "palette": {"bg": palette.get("background", "#111111"),
                    "surface": palette.get("surface", "#222222"),
                    "accent": palette.get("accent", "#E8B84B"),
                    "text": palette.get("ink", "#FFFFFF"),
                    "muted": palette.get("muted", "#AAAAAA")},
        "typography_name": _RICHMSG_TYPOGRAPHY.get(p["theme"], "grotesk"),
        "typography": {"family": "system-ui, sans-serif",
                       "amount_weight": 800, "amount_scale": 2.4},
        "layout_name": _RICHMSG_LAYOUT.get(
            (p.get("card") or {}).get("card_kind", ""), "center_stage"),
        "layout": {"align": "center", "radius_px": 24,
                   "padding_px": 28},
        "motif": _RICHMSG_MOTIF.get(p["theme"], "sparkles"),
        "motif_density": evolved.get("pattern_density", 0.4),
        "motif_scale": 1.0, "gradient_angle_deg": 135,
        "occasion": emission.event, "headline": headline,
        "animation": {"kind": _RICHMSG_ANIMATION.get(
            delight.get("animation", ""), "shimmer"),
            "duration_ms": (p.get("card") or {}).get("duration_ms", 0),
            "reduced_motion_fallback": "static final frame, no motion"},
        "contrast_text_bg": (p.get("audit") or {}).get(
            "evolved_identity", {}).get("pairs", {}).get("ink_on_bg"),
        "label": None, "watermark": None,
    }
    return {
        "kind": "interactive",
        "fields": {
            "header": {"text": evolved.get("name", p.get("title", ""))},
            "body": {"text": body},
            "footer": {"text": f"{evolved.get('display', '')} · "
                               f"{p.get('season', '')}"},
            "buttons": buttons,
        },
        "meta": {
            "design": design,
            "occasion": emission.event,
            "occasion_label": emission.event.replace("_", " "),
            "body": delight.get("body", ""),
            "display_lines": [f"{k}: {v}" for k, v in emission.rows],
            "cta": [{"id": b["id"], "text": b["text"]} for b in buttons],
            "designux": {
                "wave": 47, "tenant": emission.tenant,
                "event": emission.event, "event_id": emission.event_id,
                "theme": p["theme"], "season": p["season"],
                "identity_name": evolved.get("name"),
                "identity_fingerprint": evolved.get("fingerprint"),
                "packet_fingerprint": p.get("fingerprint"),
                "delight_fingerprint": delight.get("fingerprint"),
                "pairing": {k: (p.get("pairing") or {}).get(k)
                            for k in ("header", "body", "accent",
                                      "score")},
                "palette_evolved": palette,
                "alt_text": delight.get("alt_text", ""),
                "accessible_text": delight.get("accessible_text", ""),
                "overflow_actions": overflow,
                "audit_ok": (p.get("audit") or {}).get("ok"),
                "critique": p.get("critique"),
                "fake_transport_only": True,
                "live_proof": "owed — no real WA/TG send from here",
            },
        },
    }


def compose_richmsg(packet: PreviewPacket | dict,
                    emission: ArenaEventEmission, *,
                    build_interactive_buttons=None, design_card=None,
                    to_telegram=None, render_text_preview=None,
                    render_html_preview=None) -> dict:
    """Compose the richmsg bundle.  With richmsg callables injected
    the spec is rebuilt by richmsg's own builder, re-designed by
    its ``design_card`` (designux provenance re-attached after, so
    nothing is lost), parity-mapped and preview-rendered by
    richmsg itself.  Without them the designux-built spec stands
    and the gap is named — never claimed as richmsg-verified."""
    spec = richmsg_spec_from_packet(packet, emission)
    gaps: list[str] = []
    provenance = "designux-built richmsg-shaped spec"
    if build_interactive_buttons is not None:
        f = spec["fields"]
        rebuilt = build_interactive_buttons(
            body=f["body"]["text"],
            buttons=[{"id": b["id"], "text": b["text"]}
                     for b in f["buttons"]],
            header=f["header"]["text"], footer=f["footer"]["text"])
        rebuilt["meta"] = {**spec["meta"],
                           **(rebuilt.get("meta") or {})}
        spec = rebuilt
        provenance = "richmsg build_interactive_buttons"
    if design_card is not None:
        d = spec["meta"]["design"]
        designed = design_card(
            spec, palette=d["palette_name"],
            typography=d["typography_name"],
            layout=d["layout_name"], motif=d["motif"],
            headline=d["headline"],
            animation=d["animation"]["kind"],
            occasion=emission.event)
        # design_card replaced meta.design with richmsg's palette;
        # keep both truths: richmsg design + designux provenance.
        designed["meta"]["designux"] = spec["meta"]["designux"]
        designed["meta"]["design_evolved"] = d
        for k in ("occasion_label", "body", "display_lines", "cta"):
            designed["meta"].setdefault(k, spec["meta"].get(k))
        spec = designed
        provenance += " + richmsg design_card"
    telegram = None
    if to_telegram is not None:
        telegram = to_telegram(spec)
    else:
        gaps.append("telegram leg not richmsg-parity-mapped "
                    "(no to_telegram injected)")
    previews = {}
    if render_text_preview is not None:
        previews["text"] = render_text_preview(spec)
    if render_html_preview is not None:
        previews["html"] = render_html_preview(spec)
    if not previews:
        gaps.append("richmsg previews not rendered (no renderers "
                    "injected)")
    overflow = spec["meta"]["designux"]["overflow_actions"]
    if overflow:
        gaps.append("WhatsApp reply-button cap 3; overflow actions "
                    f"listed, not dropped: {overflow}")
    return {"spec": spec, "telegram": telegram, "previews": previews,
            "gaps": gaps, "provenance": provenance,
            "fake_transport_only": True}


# ------------------------------------------------------------------
# The pipeline
# ------------------------------------------------------------------

@dataclass
class EmissionResult:
    status: str     # delivered|partial|suppressed|unmapped|preview|
                    # opted_out|muted|error
    reason: str = ""
    emission: dict | None = None
    moment: dict | None = None
    packet: dict | None = None
    richmsg: dict | None = None
    legs: list = field(default_factory=list)
    pin: dict | None = None
    sequence: int | None = None
    counters: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"status": self.status, "reason": self.reason,
                "emission": self.emission, "moment": self.moment,
                "packet": self.packet, "richmsg": self.richmsg,
                "legs": self.legs, "pin": self.pin,
                "sequence": self.sequence, "counters": self.counters,
                "fake_transport_only": True,
                "live_proof": "owed — no real WA/TG send from here"}


class DesignEmissionPipeline:
    """Arena emission -> delight engine -> preview packet ->
    richmsg composition -> WA/TG fake routes, with persistence.

    One lock serialises emission (per-tenant order is therefore
    total order; sequence numbers prove it).  The lock is held
    across dry-run/offer/route so eligibility cannot change
    between check and consume — fast path stays in-memory, the
    only I/O is the optional atomic store save."""

    def __init__(self, *, engine: ArenaDelightEngine | None = None,
                 store: DesignEmissionStore | None = None,
                 routes: dict[str, FakePlatformRoute] | None = None,
                 clock=time.time, richmsg_hooks: dict | None = None,
                 budget_per_day: int = 6):
        self.clock = clock
        self.engine = engine or ArenaDelightEngine(
            budget_per_day=budget_per_day, clock=clock)
        self.store = store or DesignEmissionStore()
        self.routes = routes or {p: FakePlatformRoute(p)
                                 for p in ("telegram", "whatsapp")}
        self.richmsg_hooks = dict(richmsg_hooks or {})
        self._lock = threading.RLock()
        self.load_report = self.store.load(self.engine)

    @classmethod
    def open(cls, path: str | Path, **kw) -> "DesignEmissionPipeline":
        return cls(store=DesignEmissionStore(path), **kw)

    # -- pins ------------------------------------------------------
    def set_pin(self, pin: TenantDesignPin, *, save: bool = True) -> dict:
        with self._lock:
            self.store.pins[pin.tenant] = pin
            if save:
                self.store.save(self.engine)
            return pin.to_dict()

    def get_pin(self, tenant: str) -> TenantDesignPin:
        return self.store.pins.get(tenant) or TenantDesignPin(tenant)

    def clear_pin(self, tenant: str, *, save: bool = True) -> bool:
        with self._lock:
            existed = self.store.pins.pop(tenant, None) is not None
            if save and existed:
                self.store.save(self.engine)
            return existed

    def list_pins(self) -> dict:
        return {t: p.to_dict() for t, p in sorted(self.store.pins.items())}

    # -- counters / health ----------------------------------------
    def counters(self) -> dict:
        return {"pipeline": dict(self.store.counters),
                "engine": dict(self.engine.stats),
                "routes": {p: dict(r.stats)
                           for p, r in self.routes.items()},
                "pending_legs": len(self.store.pending_legs),
                "pins": len(self.store.pins),
                "receipts": len(self.store.receipts)}

    def describe(self) -> dict:
        return {"department": "designux emission (wave 47)",
                "events": arena_event_names(),
                "aliases": sorted(EVENT_ALIASES),
                "themes": list(THEME_NAMES),
                "routes": {p: {"fake": True, "available": r.available}
                           for p, r in self.routes.items()},
                "store": {"path": str(self.store.path)
                          if self.store.path else None,
                          "loaded_from": self.store.loaded_from},
                "counters": self.counters(),
                "live_proof": "owed — fake routes only"}

    def save(self) -> dict:
        with self._lock:
            return self.store.save(self.engine)

    def _bump(self, key: str) -> None:
        self.store.counters[key] = self.store.counters.get(key, 0) + 1

    def _record(self, result: EmissionResult) -> None:
        em = result.emission or {}
        self.store.receipts.append({
            "status": result.status, "reason": result.reason,
            "tenant": em.get("tenant"), "event": em.get("event"),
            "event_id": em.get("event_id"),
            "sequence": result.sequence, "at": self.clock(),
            "legs": [{"platform": l.get("platform"),
                      "kind": l.get("kind"),
                      "status": l.get("status")} for l in result.legs]})
        del self.store.receipts[:-MAX_RECEIPTS]

    # -- routing ---------------------------------------------------
    def _legs_for(self, emission: ArenaEventEmission,
                  packet: PreviewPacket, richmsg: dict) -> list[dict]:
        legs: list[dict] = []
        p = packet.to_dict(include_svg=False)
        for platform in packet.platforms:
            view = packet.platforms[platform]
            base = {"tenant": emission.tenant,
                    "event_id": emission.event_id,
                    "event": emission.event, "platform": platform,
                    "packet_fingerprint": packet.fingerprint}
            legs.append({**base, "kind": "message",
                         "text": view["text"], "plain": view["plain"],
                         "accessible_text": view["accessible_text"],
                         "buttons": view["buttons"],
                         "overflow_actions": view["overflow_actions"],
                         "gaps": view["gaps"],
                         "chunks": view["chunk_count"],
                         "within_budget": view["within_budget"]})
            legs.append({**base, "kind": "animated_card",
                         "mode": view["animated_leg"],
                         "alt_text": p["card"]["alt_text"],
                         "poster_fallback": platform == "whatsapp"})
            if platform == "whatsapp":
                legs.append({**base, "kind": "richmsg_spec",
                             "spec": richmsg["spec"],
                             "provenance": richmsg["provenance"]})
            if platform == "telegram" and richmsg.get("telegram"):
                legs.append({**base, "kind": "richmsg_telegram_parity",
                             "telegram": richmsg["telegram"]})
        return legs

    def _route_legs(self, legs: list[dict]) -> tuple[list[dict], list[dict]]:
        """Route each leg; failures go pending (bounded), successes
        clear any pending twin.  Returns (receipts, failures)."""
        receipts, failures = [], []
        for leg in legs:
            route = self.routes.get(leg["platform"])
            key = FakePlatformRoute.leg_key(leg)
            if route is None:
                failures.append({**leg, "status": "no-route",
                                 "error": f"no route for {leg['platform']}"})
                self.store.pending_legs[key] = leg
                continue
            try:
                receipt = route.send(leg)
                receipts.append(receipt)
                self.store.pending_legs.pop(key, None)
            except RouteError as exc:
                failures.append({**leg, "status": "pending-retry",
                                 "error": str(exc)})
                self.store.pending_legs[key] = leg
        while len(self.store.pending_legs) > MAX_PENDING:
            self.store.pending_legs.pop(
                next(iter(self.store.pending_legs)))
            self._bump("pending_evicted")
        return receipts, failures

    def retry_pending(self, *, save: bool = True) -> dict:
        """Re-route pending legs only.  Delight is never re-offered:
        the event was consumed once; this is routing catching up,
        and route dedupe makes a double-retry harmless."""
        with self._lock:
            legs = list(self.store.pending_legs.values())
            receipts, failures = self._route_legs(legs)
            self._bump("retry_runs")
            if save:
                self.store.save(self.engine)
            return {"attempted": len(legs), "recorded": len(receipts),
                    "still_pending": len(failures),
                    "receipts": receipts, "failures": failures,
                    "fake_transport_only": True}

    # -- emission --------------------------------------------------
    def emit(self, raw: object, *, tenant: str | None = None,
             day: date | None = None, dry_run: bool = False,
             save: bool = True, include_svg: bool = False
             ) -> EmissionResult:
        with self._lock:
            try:
                emission = normalise_emission(raw, tenant=tenant, day=day)
            except EmissionError as exc:
                result = EmissionResult("error", str(exc),
                                        counters=self.counters())
                if not dry_run:
                    self._bump("error")
                    self._record(result)
                return result
            if emission is None:
                if not dry_run:
                    self._bump("unmapped")
                spelling = raw.get("event") or raw.get("kind") \
                    if isinstance(raw, dict) else str(raw)
                result = EmissionResult(
                    "unmapped",
                    f"arena event {spelling!r} maps to no delight "
                    f"event; recorded, not guessed",
                    emission={"source_event": str(spelling),
                              "tenant": tenant},
                    counters=self.counters())
                if not dry_run:
                    self._record(result)
                    if save:
                        self.store.save(self.engine)
                return result
            return self._emit_normalised(emission, dry_run=dry_run,
                                         save=save,
                                         include_svg=include_svg)

    def _emit_normalised(self, emission: ArenaEventEmission, *,
                         dry_run: bool, save: bool,
                         include_svg: bool) -> EmissionResult:
        day = emission.day or date.today()
        pin = self.get_pin(emission.tenant)
        pin_theme, pin_reason = pin.active_theme(day)
        theme = emission.theme or pin_theme
        pin_view = {**pin.to_dict(), "theme_source":
                    "emission override" if emission.theme else pin_reason,
                    "theme_applied": theme}
        base = {"emission": emission.to_dict(), "pin": pin_view}
        if pin.opt_out:
            result = EmissionResult(
                "opted_out", "tenant opted out of delight moments",
                counters=self.counters(), **base)
            if not dry_run:
                self._bump("opted_out")
                self._record(result)
                if save:
                    self.store.save(self.engine)
            return result
        if emission.event in pin.muted_events:
            result = EmissionResult(
                "muted", f"tenant muted {emission.event}",
                counters=self.counters(), **base)
            if not dry_run:
                self._bump("muted")
                self._record(result)
                if save:
                    self.store.save(self.engine)
            return result
        platforms = emission.platforms or pin.platforms
        offer_kw = dict(subject=emission.subject,
                        magnitude=emission.magnitude,
                        context_kind=emission.context_kind,
                        theme=theme, hemisphere=pin.hemisphere,
                        climate=pin.climate,
                        reduced_motion=pin.reduced_motion)
        # 1. Eligibility first (dry): a packet-build failure below
        #    must consume nothing.  Stats are restored so a dry
        #    probe is truly free.
        stats_before = dict(self.engine.stats)
        probe = self.engine.offer(emission.event, emission.tenant,
                                  event_id=emission.event_id, day=day,
                                  dry_run=True, **offer_kw)
        self.engine.stats = stats_before
        if probe is None:
            # Re-offer for real only to let the engine count/name
            # the suppression in its own stats (it will refuse).
            before = dict(self.engine.stats)
            self.engine.offer(emission.event, emission.tenant,
                              event_id=emission.event_id, day=day,
                              dry_run=dry_run, **offer_kw)
            if dry_run:
                self.engine.stats = stats_before
            reason = next((k for k in ("duplicate", "cooldown",
                                       "budget", "critical")
                           if self.engine.stats[k] > before[k]),
                          "suppressed")
            if dry_run:
                reason = self._dry_reason(emission, day, pin)
            result = EmissionResult("suppressed", reason,
                                    counters=self.counters(), **base)
            if not dry_run:
                self._bump(f"suppressed_{reason}")
                self._record(result)
                if save:
                    self.store.save(self.engine)
            return result
        # 2. Build packet + richmsg before consuming anything.
        transport = FakeDesignTransport()
        packet = preview_packet(
            emission.tenant, day, title=emission.title or "Arena",
            body=emission.body or probe.body, rows=emission.rows,
            buttons=tuple(Button(l, a) for l, a in emission.buttons),
            event=emission.event, subject=emission.subject,
            magnitude=emission.magnitude, theme=theme,
            context_kind=emission.context_kind,
            reduced_motion=pin.reduced_motion,
            accessible=pin.accessible, hemisphere=pin.hemisphere,
            climate=pin.climate, platforms=platforms,
            transport=transport)
        richmsg = compose_richmsg(packet, emission,
                                  **self.richmsg_hooks)
        if dry_run:
            return EmissionResult(
                "preview", "dry run: nothing consumed, nothing routed",
                moment=probe.to_dict(),
                packet=packet.to_dict(include_svg=include_svg),
                richmsg=richmsg, counters=self.counters(), **base)
        # 3. Consume exactly once, then route.  Under the lock the
        #    real offer cannot disagree with the probe; if it ever
        #    did, that is a bug and it is named, not papered over.
        moment = self.engine.offer(emission.event, emission.tenant,
                                   event_id=emission.event_id, day=day,
                                   **offer_kw)
        if moment is None:                       # pragma: no cover
            self._bump("suppressed_race")
            result = EmissionResult(
                "suppressed", "engine refused after probe (bug)",
                counters=self.counters(), **base)
            self._record(result)
            if save:
                self.store.save(self.engine)
            return result
        coherent = bool(packet.delight) and \
            packet.delight["fingerprint"] == moment.fingerprint
        if not coherent:                         # pragma: no cover
            self._bump("incoherent_packet")
        seq = self.store.sequences.get(emission.tenant, 0) + 1
        self.store.sequences[emission.tenant] = seq
        legs = self._legs_for(emission, packet, richmsg)
        receipts, failures = self._route_legs(legs)
        status = "delivered" if not failures else "partial"
        self._bump(status)
        result = EmissionResult(
            status,
            "routed to fake WA/TG routes" if not failures else
            f"{len(failures)} leg(s) pending retry; delight consumed "
            f"exactly once, routing will catch up",
            moment=moment.to_dict(),
            packet=packet.to_dict(include_svg=include_svg),
            richmsg=richmsg, legs=receipts + failures,
            sequence=seq, counters=self.counters(), **base)
        result.packet["emission"] = {
            "event_id": emission.event_id, "sequence": seq,
            "fingerprint_coherent": coherent,
            "theme_source": pin_view["theme_source"]}
        self._record(result)
        if save:
            self.store.save(self.engine)
        return result

    def _dry_reason(self, emission: ArenaEventEmission, day: date,
                    pin: TenantDesignPin) -> str:
        if emission.context_kind in CRITICAL_KINDS:
            return "critical"
        if f"{emission.tenant}\x00{emission.event_id}" in self.engine._seen:
            return "duplicate"
        last = self.engine._last_fired.get(
            (emission.tenant, emission.event), -1e18)
        if self.clock() - last < ARENA_EVENTS[emission.event]["cooldown_s"]:
            return "cooldown"
        if self.engine.budget_left(emission.tenant, day) <= 0:
            return "budget"
        return "suppressed"

    def emit_many(self, payload: object, **kw) -> dict:
        """Emit an arena envelope/list in order; one bad item never
        kills the batch, and per-tenant order is preserved."""
        save = kw.pop("save", True)
        results = [self.emit(item, save=False, **kw)
                   for item in extract_emissions(payload)]
        if save and not kw.get("dry_run"):
            with self._lock:
                self.store.save(self.engine)
        summary: dict[str, int] = {}
        for r in results:
            summary[r.status] = summary.get(r.status, 0) + 1
        return {"results": [r.to_dict() for r in results],
                "summary": summary, "counters": self.counters(),
                "fake_transport_only": True,
                "live_proof": "owed — no real WA/TG send from here"}


def _demo() -> dict:  # pragma: no cover - manual standalone proof
    pipe = DesignEmissionPipeline()
    pipe.set_pin(TenantDesignPin("demo-group", theme="lagos_pop"),
                 save=False)
    out = pipe.emit_many({"events": [
        {"event": "comeback", "tenant": "demo-group",
         "event_id": "demo-1", "subject": "Ada", "magnitude": 0.9,
         "rows": [["Score", "3–2"]]},
        {"kind": "saga_finale", "tenant": "demo-group",
         "event_key": "demo-2", "member": "Ada"},
        {"event": "paycheck_claimed", "tenant": "demo-group",
         "member": "Ada", "command": "arena_work"},
    ]}, save=False)
    return {"describe": pipe.describe(), "summary": out["summary"],
            "statuses": [r["status"] for r in out["results"]]}


if __name__ == "__main__":  # pragma: no cover
    print(json.dumps(_demo(), indent=2, ensure_ascii=False))
