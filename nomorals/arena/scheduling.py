"""Arena tick scheduling: the canonical ``schedule_jobs`` seam.

Wave 27 (builder A).  Wave 26 declared "schedule ``Arena.tick``
per tenant" as integrator work and installed nothing.  This
module is that seam, arena-owned, following the house registrar
pattern (``agents/news_jobs.py``, ``community/economy_jobs.py``):

* **One heartbeat job** (``every 15m`` default) + **one daily
  backstop cron** (``cron 7 0 * * *`` UTC) registered through
  :func:`nomorals.scheduler.ensure.ensure_job` — the canonical
  idempotent upsert into ``schedule_jobs`` (in-place reconcile,
  user disable/routine/overlap edits and run history survive a
  boot re-registration).  Payload is a tool payload
  (``__arena_tick__``); the integrator binds that tool name to
  :func:`run_tick_batch` (see docs/WAVE27_ARENA.md — one binding).
  Per-tenant daily wall-clock specs (``daily 00:07 <tz>``) are
  generated for tenants that want their own midnight job, but the
  heartbeat alone is sufficient: every tenant's local day rolls
  inside some heartbeat, and the tick itself is tenant-local.
* **Dry-run**: :func:`ensure_arena_tick_jobs` with
  ``dry_run=True`` validates every spec (canonical-spec parse +
  cron grammar) and returns the exact registration plan without
  touching the scheduler — boot code and tests can prove the
  specs are installable before anything is written.
* **Exactly-once tick ledger**: a tick is claimed by *slot*
  (``floor(now / interval)`` bucket) in the tenant's own arena
  state before the world advances.  Heartbeat + backstop cron +
  restart catch-up + a second surface all firing for the same
  slot advance the world once; the rest get
  ``duplicate_tick=True`` with no events and no notifications.
  The ledger outlives the bounded op-receipt table and prunes by
  age.  Deterministic op_ids ride along as the second belt.
* **Catch-up**: a tenant whose last claimed slot is far behind
  does not replay hundreds of hourly raids.  Small gaps replay
  slot-by-slot (bounded); large gaps *coalesce* into one tick
  that records the covered range, and the living world compresses
  the missed days into one "while you were away" digest instead
  of a news spam flood.  Missed work is accounted, never dropped
  silently and never replayed unboundedly.
* **Per-tenant fairness**: a batch pass serves at most ``budget``
  tenants, ordered deficit-round-robin style by least-recently
  served (deterministic tenant-hash tiebreak), so a fleet of
  groups cannot starve the tail: every tenant is served within
  ``ceil(N / budget)`` passes.  A deterministic per-tenant jitter
  spreads tenants across the interval instead of thundering at
  the slot edge.  Owner-interactive work never waits behind this:
  the tick is background-only and each tenant tick is one
  serialized state transition.

Fake-only in tests: the scheduler is duck-typed, no network, no
real ``schedule_jobs`` writes from this module's tests.
"""
from __future__ import annotations

import hashlib
import math
import time
from typing import Any, Callable, Iterable

__all__ = [
    "ARENA_TICK_JOB", "ARENA_TICK_BACKSTOP_JOB", "ARENA_TICK_TOOL",
    "DEFAULT_HEARTBEAT_SPEC", "DEFAULT_BACKSTOP_SPEC",
    "DEFAULT_INTERVAL_S", "MAX_REPLAY_SLOTS",
    "tick_job_specs", "validate_spec", "dry_run_plan",
    "ensure_arena_tick_jobs", "tenant_daily_spec",
    "tick_slot", "slot_start", "tenant_jitter_s",
    "claim_tick_slot", "tick_ledger_view", "catch_up_plan",
    "plan_tick_batch", "run_tick_batch",
]

ARENA_TICK_JOB = "arena living-world tick"
ARENA_TICK_BACKSTOP_JOB = "arena living-world daily backstop"
#: Tool name the integrator binds to run_tick_batch (house style:
#: economy uses ``__economy_claim_tick__``).
ARENA_TICK_TOOL = "__arena_tick__"

DEFAULT_HEARTBEAT_SPEC = "every 15m"
#: 00:07 UTC daily: after most local midnights have been seen by
#: the heartbeat, this guarantees at least one firing per UTC day
#: even if the heartbeat job was disabled/edited by the owner.
DEFAULT_BACKSTOP_SPEC = "cron 7 0 * * *"
DEFAULT_INTERVAL_S = 900.0
#: Gaps up to this many slots replay individually; beyond, coalesce.
MAX_REPLAY_SLOTS = 8
_LEDGER_KEEP_S = 30 * 86400.0
_LEDGER_MAX = 4096


# ── job specs / registrar seam ──────────────────────────────────

def _payload(action: str) -> dict[str, Any]:
    return {"tool": ARENA_TICK_TOOL, "args": {"action": action}}


def tick_job_specs(*, heartbeat_spec: str = DEFAULT_HEARTBEAT_SPEC,
                   backstop_spec: str = DEFAULT_BACKSTOP_SPEC,
                   tenants: Iterable[dict[str, Any]] | None = None,
                   ) -> list[dict[str, Any]]:
    """The full registration plan as data.

    ``tenants`` entries are ``{"tenant": id, "timezone": tz}``;
    each yields an optional per-tenant daily spec (their own
    midnight + 7 minutes).  The heartbeat + backstop pair is
    always present and always sufficient on its own."""
    specs: list[dict[str, Any]] = [
        {"name": ARENA_TICK_JOB, "spec": heartbeat_spec,
         "payload_kind": "tool", "payload": _payload("tick"),
         "routine": True, "overlap_policy": "skip",
         "missed_fire_policy": "fire_now",
         "owned_fields": {"overlap_policy", "missed_fire_policy"},
         "why": "heartbeat: advance every tenant's living world"},
        {"name": ARENA_TICK_BACKSTOP_JOB, "spec": backstop_spec,
         "payload_kind": "tool", "payload": _payload("backstop"),
         "routine": True, "overlap_policy": "skip",
         "missed_fire_policy": "fire_now",
         "owned_fields": {"overlap_policy", "missed_fire_policy"},
         "why": "daily backstop if the heartbeat was disabled"},
    ]
    for entry in tenants or ():
        tenant = str(entry.get("tenant") or "").strip()
        if not tenant:
            continue
        specs.append({
            "name": f"arena tick {tenant}",
            "spec": tenant_daily_spec(
                str(entry.get("timezone") or "UTC")),
            "payload_kind": "tool",
            "payload": {"tool": ARENA_TICK_TOOL,
                        "args": {"action": "tick",
                                 "tenant": tenant}},
            "routine": True, "overlap_policy": "skip",
            "missed_fire_policy": "fire_now",
            "owned_fields": {"overlap_policy",
                             "missed_fire_policy"},
            "why": "per-tenant local-midnight tick",
        })
    return specs


def tenant_daily_spec(timezone_name: str) -> str:
    """``daily HH:MM <tz>`` in the tenant's own zone (canonical
    scheduler daily-spec grammar).  Unknown zone -> UTC, said
    plainly in the spec itself rather than silently wrong."""
    from .clock import valid_timezone
    tz = str(timezone_name or "UTC").strip() or "UTC"
    if not valid_timezone(tz):
        tz = "UTC"
    return f"daily 00:07 {tz}"


def validate_spec(spec: str) -> dict[str, Any]:
    """Validate one schedule spec against the canonical grammar
    without registering anything.  Returns the canonical
    ``(kind, detail, tz)`` triple; raises ValueError if the spec
    would not install."""
    text = str(spec or "").strip()
    if not text:
        raise ValueError("empty schedule spec")
    from ..scheduler.ensure import canonical_spec
    canonical = canonical_spec(text)
    kind = canonical[0]
    if kind == "raw":
        raise ValueError(f"unparseable schedule spec: {spec!r}")
    if kind == "cron":
        # cron grammar is the scheduler's own recurrence parser
        from ..scheduler.recurrence import CronSpec
        CronSpec(str(canonical[1]))  # raises on bad grammar
    if kind == "every" and float(canonical[1]) <= 0:
        raise ValueError(f"non-positive interval: {spec!r}")
    return {"spec": text, "kind": kind, "detail": canonical[1],
            "timezone": canonical[2], "canonical": canonical}


def dry_run_plan(*, heartbeat_spec: str = DEFAULT_HEARTBEAT_SPEC,
                 backstop_spec: str = DEFAULT_BACKSTOP_SPEC,
                 tenants: Iterable[dict[str, Any]] | None = None,
                 ) -> dict[str, Any]:
    """Validate + describe exactly what registration WOULD write
    to ``schedule_jobs``.  Touches no scheduler."""
    jobs = []
    for entry in tick_job_specs(heartbeat_spec=heartbeat_spec,
                                backstop_spec=backstop_spec,
                                tenants=tenants):
        checked = validate_spec(entry["spec"])
        jobs.append({**entry, "validated": {
            "kind": checked["kind"], "detail": checked["detail"],
            "timezone": checked["timezone"]}})
    return {"ok": True, "dry_run": True, "jobs": jobs,
            "tool": ARENA_TICK_TOOL,
            "binding": "integrator binds tool "
                       f"{ARENA_TICK_TOOL!r} to "
                       "nomorals.arena.scheduling.run_tick_batch"}


def ensure_arena_tick_jobs(
        scheduler: Any, *,
        heartbeat_spec: str = DEFAULT_HEARTBEAT_SPEC,
        backstop_spec: str = DEFAULT_BACKSTOP_SPEC,
        tenants: Iterable[dict[str, Any]] | None = None,
        dry_run: bool = False) -> dict[str, Any]:
    """Register (or dry-run) the arena tick jobs.

    Idempotent by name through the canonical ``ensure_job``
    upsert: re-running at boot reconciles spec/payload in place
    and preserves owner edits (disabled stays disabled).  With
    ``dry_run=True`` the scheduler is never called — pass
    ``scheduler=None`` freely."""
    plan = dry_run_plan(heartbeat_spec=heartbeat_spec,
                        backstop_spec=backstop_spec,
                        tenants=tenants)
    if dry_run:
        return plan
    if scheduler is None:
        return {"ok": False, "reason": "no_scheduler",
                "dry_run": False, "jobs": plan["jobs"]}
    from ..scheduler.ensure import ensure_job
    out = []
    for entry in plan["jobs"]:
        job = ensure_job(
            scheduler, entry["name"], entry["spec"],
            entry["payload_kind"], entry["payload"],
            routine=entry["routine"],
            overlap_policy=entry["overlap_policy"],
            missed_fire_policy=entry["missed_fire_policy"],
            owned_fields=set(entry["owned_fields"]))
        out.append({"name": entry["name"], "spec": entry["spec"],
                    "status": job.get("status"),
                    "job_id": job.get("id"),
                    "already_scheduled":
                        job.get("status") != "created",
                    "enabled": job.get("enabled", True)})
    return {"ok": True, "dry_run": False, "jobs": out,
            "tool": ARENA_TICK_TOOL}


# ── slots + exactly-once ledger ─────────────────────────────────

def tick_slot(now: float, interval_s: float = DEFAULT_INTERVAL_S
              ) -> int:
    """The slot bucket containing ``now``."""
    interval = max(60.0, float(interval_s))
    return int(math.floor(float(now) / interval))


def slot_start(slot: int,
               interval_s: float = DEFAULT_INTERVAL_S) -> float:
    return float(slot) * max(60.0, float(interval_s))


def tenant_jitter_s(tenant: str,
                    interval_s: float = DEFAULT_INTERVAL_S) -> float:
    """Deterministic per-tenant offset inside the interval, so a
    fleet of tenants spreads across the slot instead of all
    advancing at the edge.  Same tenant => same offset, every
    surface, every restart."""
    digest = hashlib.sha256(
        f"arena-tick-jitter|{tenant}".encode()).hexdigest()
    frac = int(digest[:12], 16) / float(0xFFFFFFFFFFFF)
    return round(frac * max(60.0, float(interval_s)) * 0.8, 3)


def _ledger(state: dict[str, Any]) -> dict[str, Any]:
    return state.setdefault("tick_ledger",
                            {"slots": {}, "last_slot": None,
                             "claimed": 0, "duplicates": 0,
                             "coalesced_slots": 0})


def claim_tick_slot(state: dict[str, Any], slot: int, now: float,
                    *, source: str = "heartbeat",
                    covered_from: int | None = None) -> bool:
    """Claim ``slot`` in the tenant's tick ledger.

    True = this caller advances the world; False = the slot was
    already claimed (duplicate firing) and the caller must do
    nothing.  ``covered_from`` records a coalesced catch-up range
    ``[covered_from, slot]`` as claimed in one entry."""
    ledger = _ledger(state)
    slots: dict[str, Any] = ledger["slots"]
    key = str(int(slot))
    if key in slots:
        ledger["duplicates"] = int(ledger.get("duplicates") or 0) + 1
        return False
    # a coalesced range already covering this slot also dedupes
    for entry in slots.values():
        lo = entry.get("covered_from")
        if lo is not None and int(lo) <= int(slot) \
                <= int(entry["slot"]):
            ledger["duplicates"] = \
                int(ledger.get("duplicates") or 0) + 1
            return False
    entry: dict[str, Any] = {"slot": int(slot), "at": float(now),
                             "source": str(source)}
    if covered_from is not None and int(covered_from) < int(slot):
        entry["covered_from"] = int(covered_from)
        ledger["coalesced_slots"] = int(
            ledger.get("coalesced_slots") or 0) \
            + (int(slot) - int(covered_from))
    slots[key] = entry
    ledger["claimed"] = int(ledger.get("claimed") or 0) + 1
    last = ledger.get("last_slot")
    ledger["last_slot"] = int(slot) if last is None \
        else max(int(last), int(slot))
    _prune_ledger(ledger, now)
    return True


def _prune_ledger(ledger: dict[str, Any], now: float) -> None:
    slots = ledger["slots"]
    cutoff = float(now) - _LEDGER_KEEP_S
    for key in [k for k, v in slots.items()
                if float(v.get("at") or 0) < cutoff]:
        slots.pop(key, None)
    while len(slots) > _LEDGER_MAX:
        slots.pop(next(iter(slots)))


def tick_ledger_view(state: dict[str, Any]) -> dict[str, Any]:
    ledger = state.get("tick_ledger") or {}
    slots = ledger.get("slots") or {}
    return {"last_slot": ledger.get("last_slot"),
            "claimed": int(ledger.get("claimed") or 0),
            "duplicates_suppressed":
                int(ledger.get("duplicates") or 0),
            "coalesced_slots":
                int(ledger.get("coalesced_slots") or 0),
            "slots_retained": len(slots)}


def catch_up_plan(state: dict[str, Any], now: float, *,
                  interval_s: float = DEFAULT_INTERVAL_S,
                  max_replay: int = MAX_REPLAY_SLOTS
                  ) -> dict[str, Any]:
    """What a firing at ``now`` owes this tenant.

    * ``current`` — the slot to advance now (always exactly one
      live tick; the world advances to *now*, not to a stale slot).
    * ``missed`` — slots between the last claim and current.
    * ``mode`` — ``fresh`` (no gap), ``replay`` (small gap: the
      caller may step the living world day-by-day; still ONE
      economy tick), or ``coalesce`` (large gap: one tick, range
      recorded, missed days compressed into a digest).
    * ``covered_from`` — first missed slot when coalescing."""
    current = tick_slot(now, interval_s)
    ledger = state.get("tick_ledger") or {}
    last = ledger.get("last_slot")
    if last is None:
        return {"current_slot": current, "missed": 0,
                "mode": "fresh", "covered_from": None,
                "last_slot": None}
    missed = max(0, current - int(last) - 1)
    if missed == 0:
        mode, covered = "fresh", None
    elif missed <= max(0, int(max_replay)):
        mode, covered = "replay", int(last) + 1
    else:
        mode, covered = "coalesce", int(last) + 1
    return {"current_slot": current, "missed": missed,
            "mode": mode, "covered_from": covered,
            "last_slot": int(last)}


# ── per-tenant fairness ─────────────────────────────────────────

def _tenant_rank(tenant: str) -> str:
    return hashlib.sha256(
        f"arena-fairness|{tenant}".encode()).hexdigest()


def plan_tick_batch(tenants: Iterable[str], *,
                    budget: int | None = None,
                    fairness: dict[str, Any] | None = None,
                    now: float | None = None) -> dict[str, Any]:
    """Order + bound one batch pass.

    Least-recently-served first (never-served = oldest), tenant
    hash as the deterministic tiebreak, at most ``budget``
    tenants served.  Returns the serve order, the deferred tail,
    and the fairness state to persist for the next pass.  Every
    tenant is served within ``ceil(N/budget)`` passes — the
    starvation bound is arithmetic, not hopeful."""
    moment = float(now if now is not None else time.time())
    served_at = dict((fairness or {}).get("served_at") or {})
    unique = list(dict.fromkeys(str(t) for t in tenants if str(t)))
    ordered = sorted(
        unique,
        key=lambda t: (float(served_at.get(t, 0.0)),
                       _tenant_rank(t)))
    cap = len(ordered) if budget is None \
        else max(0, int(budget))
    serve, deferred = ordered[:cap], ordered[cap:]
    for tenant in serve:
        served_at[tenant] = moment
    # fairness state only tracks live tenants
    served_at = {t: served_at[t] for t in unique
                 if t in served_at}
    passes = math.ceil(len(unique) / cap) if cap else None
    return {"serve": serve, "deferred": deferred,
            "fairness": {"served_at": served_at},
            "starvation_bound_passes": passes,
            "budget": cap, "tenants": len(unique)}


def run_tick_batch(arena: Any, tenants: Iterable[str], *,
                   now: float | None = None,
                   budget: int | None = None,
                   fairness: dict[str, Any] | None = None,
                   interval_s: float = DEFAULT_INTERVAL_S,
                   generator: Callable | None = None,
                   living_generator: Callable | None = None,
                   source: str = "heartbeat") -> dict[str, Any]:
    """One scheduler firing: tick each due tenant exactly once.

    This is the function the ``__arena_tick__`` tool binding
    calls.  Each tenant ticks with a deterministic op_id derived
    from (tenant, slot) AND the in-state slot ledger, so a
    duplicate firing — heartbeat racing the backstop, a restart
    catch-up, two surfaces — advances nothing twice.  One
    tenant's failure never blocks the rest; it is reported in
    ``errors`` and its slot stays unclaimed for the next firing
    (the claim happens inside the tenant's own transition)."""
    moment = float(now if now is not None else time.time())
    plan = plan_tick_batch(tenants, budget=budget,
                           fairness=fairness, now=moment)
    slot = tick_slot(moment, interval_s)
    results: dict[str, Any] = {}
    errors: dict[str, str] = {}
    notify: list[dict[str, Any]] = []
    for tenant in plan["serve"]:
        digest = hashlib.sha256(tenant.encode()).hexdigest()[:12]
        try:
            out = arena.tick(
                tenant, now=moment, generator=generator,
                living_generator=living_generator,
                slot=slot, source=source,
                interval_s=interval_s,
                op_id=f"arena-tick:{digest}:{slot}")
        except Exception as exc:  # noqa: BLE001 - isolate tenants
            errors[tenant] = f"{type(exc).__name__}: {exc}"
            continue
        # duplicate via slot ledger OR via deterministic op_id
        # receipt replay: either way nothing advanced twice and
        # no notification is re-emitted from this batch
        duplicate = bool(out.get("duplicate_tick")
                         or out.get("duplicate"))
        results[tenant] = {
            "ok": bool(out.get("ok")),
            "duplicate_tick": duplicate,
            "events": 0 if duplicate
            else len(out.get("events") or []),
            "notify": 0 if duplicate
            else len(out.get("notify") or []),
            "catch_up": out.get("catch_up"),
        }
        if not duplicate:
            for intent in out.get("notify") or []:
                notify.append({**intent, "tenant": tenant})
    return {"ok": not errors, "slot": slot, "at": moment,
            "served": plan["serve"], "deferred": plan["deferred"],
            "results": results, "errors": errors,
            "notify": notify, "fairness": plan["fairness"],
            "starvation_bound_passes":
                plan["starvation_bound_passes"]}
