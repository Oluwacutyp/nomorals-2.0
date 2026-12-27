"""Arena careers department: registration, promotion/CEO
ladder with level-cap pass, paycheck roles/shifts/daily limits,
departure data handling, composed quickstart (wave 29, A).

living-world-class onboarding + work loop, surpassed on Devon's
terms, multi-tenant and public-first:

* **Registration with state/region assignment + welcome
  bonus.**  A member registers into one of the tenant's
  configured regions (``cfg["regions"]`` — Lagos/Abuja in one
  preset, North/South in another, never hardcoded).  No region
  named = deterministic balanced assignment: least-populated
  region, seeded tie-break, so a room fills evenly and tests
  can pin it.  The welcome bonus pays exactly once per
  tenant+member ever (structural, not just op_id): re-register,
  depart-and-return inside grace, and replayed taps never
  re-pay it.  The citizen view ``{region, since}`` matches the
  engine's governance record shape for the integrator.
* **Promotion / CEO ladder + level-cap pass.**  The engine's
  ``JOB_LADDER`` (Errand Runner -> CEO) is extended past CEO
  (Chair -> Founder -> Tycoon).  Each rank needs shifts *and* a
  level; level is capped (starting cap under tenant policy),
  XP beyond the cap is banked, never lost.  Raising the cap
  takes a **level-cap pass**: earn/buy one (``grant_cap_pass``,
  integrator-priced) or pass a deterministic seeded promotion
  exam (3 questions, server-side answers, fail cooldown).
  CEO itself sits above the starting cap, so the pass is a real
  gate on the ladder, not decoration.
* **Paycheck, roles, shifts, daily limits.**  A shift is worked
  in a role (solo/frontline/support/lead — pay/XP multipliers,
  rank-gated), inside the tenant's day window, under per-job
  cooldown and tenant daily limits (shifts/day, optional gross
  cap from ``cfg["daily_caps"]["work"]``).  Wages accrue to a
  pending paycheck with tax withheld on the payslip; claiming
  the paycheck credits the net exactly once; withheld tax is
  credited to the tenant council pool ledger at accrual.
  ``work_batch`` works all/count shifts under one receipt.  Payslips are
  kept (bounded) as the member's wage history.
* **Departure data handling.**  Leaving is archive + grace by
  default: status flips, perks freeze, data is retained, and
  returning inside the grace window restores everything (no
  second welcome bonus).  After grace, a sweep purges to a
  minimal tombstone + aggregate archive summary.  Instant wipe
  exists only when the *tenant's own policy* explicitly sets
  ``departure_mode="instant_wipe"`` (plus a confirm flag) —
  never the default, never a member's unilateral choice, and
  even then a welcome-bonus tombstone survives unless tenant
  policy explicitly waives it.  Tenant sovereignty: the system
  owner is not a tenant principal and cannot depart members
  from someone else's room.
* **Quickstart.**  One tap composes registration + welcome
  bonus + starter quest (via :mod:`.quests`) + first-action
  button menu, idempotent under op_id and structurally.
* **Exactly-once / menus / tenancy** — shared primitives from
  :mod:`.quests` (receipt ops, derived ledger op_ids, WA/TG/
  numbered menu payloads); one state slice per tenant, opaque
  member ids, no platform or phone-number assumptions.
"""
from __future__ import annotations

import copy
import hashlib
import random
import time
from typing import Any

from ..community.group_economy import canonical_member_key
from ..community.tenancy import tenant_id_of
from .clock import local_date, phase_at, window_label
from .config import JOB_LADDER, resolve_config
from .menus import Menu, MenuAction
from .quests import (
    CreditFn,
    QuestBook,
    Refuse,
    ensure_state,
    menu_payloads,
    run_receipt_op,
)

__all__ = [
    "DEFAULT_CAREER_POLICY", "resolve_career_policy",
    "CAREER_LADDER", "SHIFT_ROLES", "CAREER_COMMAND_INTENTS",
    "level_for_xp", "xp_for_level",
    "register_member", "change_region", "registration_status",
    "work_shift", "work_batch", "claim_paycheck", "career_status",
    "council_pool_status", "propose_council_spend",
    "approve_council_spend", "reject_council_spend",
    "promotion_status", "grant_cap_pass", "use_cap_pass",
    "start_promotion_exam", "submit_promotion_exam",
    "depart_member", "return_member", "departure_sweep",
    "quickstart", "career_menu", "CareerBook",
]

DEFAULT_CAREER_POLICY: dict[str, Any] = {
    "welcome_bonus": 250,
    # Daily limits: shifts per tenant-local day (None = the
    # tenant chose unlimited; the default is a real limit).
    "max_shifts_per_day": 4,
    # Level cap: starting cap, raise per pass/exam.
    "starting_level_cap": 15,
    "cap_raise_per_pass": 10,
    "exam_questions": 3,
    "exam_pass_mark": 2,
    "exam_fail_cooldown_h": 12,
    "region_change_cooldown_days": 7,
    # Departure: archive+grace is the default law.  A tenant
    # may set "archive_forever" or explicitly "instant_wipe".
    "departure_mode": "archive_grace",
    "departure_grace_days": 30,
    # Even a purge keeps a welcome-bonus tombstone unless the
    # tenant explicitly waives it (bonus-farming guard).
    "keep_welcome_tombstone": True,
    "rewelcome_after_purge": False,
    # Pending paycheck claimable during departure grace.
    "paycheck_claimable_in_grace": True,
}

CAREER_COMMAND_INTENTS: tuple[dict[str, Any], ...] = (
    {"name": "arena_register", "aliases": ["register2"],
     "args": "[region]", "phase": "any", "menu": "career_menu",
     "blurb": "Register as a citizen of a state/region "
              "(welcome bonus, balanced assignment)"},
    {"name": "arena_quickstart", "aliases": ["quickstart"],
     "args": "[region]", "phase": "any", "menu": "career_menu",
     "blurb": "One-tap onboarding: register + welcome bonus + "
              "starter quest + menu"},
    {"name": "arena_paycheck", "aliases": ["paycheck"],
     "args": "[claim|work [all|<n>] [role]]", "phase": "any",
     "menu": "career_menu",
     "blurb": "Pending paycheck, work all/count shifts in one "
              "batch, payslips, claim wages"},
    {"name": "arena_promotion", "aliases": ["promotion", "exam"],
     "args": "[exam|pass]", "phase": "any", "menu": "career_menu",
     "blurb": "Promotion ladder, level cap, cap pass / exam"},
    {"name": "arena_depart", "aliases": ["depart", "leave2"],
     "args": "", "phase": "any", "menu": "career_menu",
     "blurb": "Depart (archive + grace; return restores you)"},
    {"name": "arena_return", "aliases": ["return2"],
     "args": "", "phase": "any", "menu": "career_menu",
     "blurb": "Return from departure inside the grace window"},
)

#: Engine JOB_LADDER (same ids/pay/cooldowns/shift gates) with a
#: required level per rank, extended past CEO.  CEO's required
#: level (19) sits above the default starting cap (15): the
#: level-cap pass is a real rung on the ladder.
_REQ_LEVELS = (1, 4, 7, 10, 13, 16, 19)
CAREER_LADDER: tuple[dict[str, Any], ...] = tuple(
    {**job, "req_level": _REQ_LEVELS[i], "rank": i}
    for i, job in enumerate(JOB_LADDER)
) + (
    {"id": "chair", "title": "Chair", "min_shifts": 400,
     "pay": 600, "cooldown_h": 12, "req_level": 22, "rank": 7},
    {"id": "founder", "title": "Founder", "min_shifts": 650,
     "pay": 850, "cooldown_h": 12, "req_level": 25, "rank": 8},
    {"id": "tycoon", "title": "Tycoon", "min_shifts": 1000,
     "pay": 1200, "cooldown_h": 12, "req_level": 28, "rank": 9},
)

#: Shift roles: pay/XP multipliers, gated by ladder rank.
SHIFT_ROLES: dict[str, dict[str, Any]] = {
    "solo": {"title": "Solo", "pay_mult": 1.0, "xp_mult": 1.0,
             "min_rank": 0},
    "frontline": {"title": "Frontline", "pay_mult": 1.15,
                  "xp_mult": 1.0, "min_rank": 1},
    "support": {"title": "Support", "pay_mult": 0.95,
                "xp_mult": 1.5, "min_rank": 1},
    "lead": {"title": "Shift Lead", "pay_mult": 1.35,
             "xp_mult": 1.25, "min_rank": 4},
}

_ADMIN_ROLES = {"group_owner", "group_admin", "moderator", "admin"}


def resolve_career_policy(cfg: dict[str, Any] | None = None,
                          overrides: dict[str, Any] | None = None,
                          ) -> dict[str, Any]:
    """Tenant policy: defaults <- cfg["careers"] <- overrides.
    Unknown keys / bad values raise ValueError naming the field."""
    policy = dict(DEFAULT_CAREER_POLICY)
    for source in ((cfg or {}).get("careers"), overrides):
        if not source:
            continue
        if not isinstance(source, dict):
            raise ValueError("career policy must be an object")
        for key, value in source.items():
            if key not in DEFAULT_CAREER_POLICY:
                raise ValueError(f"unknown career policy key: {key}")
            policy[key] = value
    for key in ("welcome_bonus", "starting_level_cap",
                "cap_raise_per_pass", "exam_questions",
                "exam_pass_mark", "departure_grace_days"):
        if not isinstance(policy[key], int) or policy[key] < 0:
            raise ValueError(f"career policy {key} must be int >= 0")
    limit = policy["max_shifts_per_day"]
    if limit is not None and (not isinstance(limit, int)
                              or limit < 1):
        raise ValueError("career policy max_shifts_per_day must "
                         "be int >= 1 or None (unlimited)")
    if policy["departure_mode"] not in (
            "archive_grace", "archive_forever", "instant_wipe"):
        raise ValueError("career policy departure_mode must be "
                         "archive_grace|archive_forever|instant_wipe")
    if policy["exam_pass_mark"] > policy["exam_questions"]:
        raise ValueError("career policy exam_pass_mark exceeds "
                         "exam_questions")
    for key in ("keep_welcome_tombstone", "rewelcome_after_purge",
                "paycheck_claimable_in_grace"):
        policy[key] = bool(policy[key])
    return policy


# ── levels ──────────────────────────────────────────────────────

def xp_for_level(level: int) -> int:
    """Cumulative XP to *reach* ``level`` (level 1 = 0 XP).
    Tuned to the ladder: at 10 XP/shift a solo worker reaches
    each rank's required level shortly after its shift gate
    (support role, 1.5x XP, keeps pace), the starting cap of
    15 bites before Director (16), and CEO (19) needs a pass."""
    level = max(1, int(level))
    return 5 * (level - 1) * level


def level_for_xp(xp: int) -> int:
    level = 1
    while xp_for_level(level + 1) <= int(xp):
        level += 1
    return level


# ── member state ────────────────────────────────────────────────

def _member(state: dict[str, Any], member: str,
            policy: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    key = canonical_member_key(member)
    if not key:
        raise Refuse("bad_member")
    record = state["members"].setdefault(key, {
        "registration": None,
        "career": {
            "shifts": 0, "xp": 0,
            "level_cap": int(policy["starting_level_cap"]),
            "cap_passes": 0, "cap_passes_used": 0,
            "promotions": 0, "job_id": CAREER_LADDER[0]["id"],
            "last_shift_at": 0.0,
            "daily": {"date": "", "shifts": 0, "gross": 0},
            "pending_paycheck": {"gross": 0, "tax": 0, "net": 0,
                                 "shifts": 0},
            "payslips": [], "exam": None,
            "exam_cooldown_until": 0.0, "exams_taken": 0,
            "exams_passed": 0,
        },
    })
    state.setdefault("tombstones", {})
    return key, record


def _tombstone_key(tenant: str, key: str) -> str:
    return hashlib.sha256(f"{tenant}|{key}".encode()).hexdigest()


def _level(record: dict[str, Any]) -> dict[str, Any]:
    career = record["career"]
    raw = level_for_xp(int(career["xp"]))
    cap = int(career["level_cap"])
    level = min(raw, cap)
    return {"level": level, "raw_level": raw, "level_cap": cap,
            "xp": int(career["xp"]),
            "banked_xp": max(0, int(career["xp"])
                             - xp_for_level(cap)),
            "level_capped": raw > cap,
            "xp_to_next": (xp_for_level(level + 1)
                           - int(career["xp"])
                           if level < cap else None)}


def _rank(record: dict[str, Any]) -> dict[str, Any]:
    job_id = record["career"].get("job_id")
    for job in CAREER_LADDER:
        if job["id"] == job_id:
            return job
    return CAREER_LADDER[0]


def _next_rank(record: dict[str, Any]) -> dict[str, Any] | None:
    rank = int(_rank(record)["rank"])
    return CAREER_LADDER[rank + 1] \
        if rank + 1 < len(CAREER_LADDER) else None


def _promotion_facts(record: dict[str, Any]) -> dict[str, Any]:
    career = record["career"]
    level = _level(record)
    nxt = _next_rank(record)
    if nxt is None:
        return {"current": dict(_rank(record)), "next": None,
                "eligible": False, "blocked_by": "top_of_ladder",
                **level}
    shifts_ok = int(career["shifts"]) >= int(nxt["min_shifts"])
    level_ok = level["level"] >= int(nxt["req_level"])
    cap_blocks = int(nxt["req_level"]) > level["level_cap"]
    if shifts_ok and level_ok:
        blocked = ""
    elif cap_blocks and shifts_ok:
        blocked = "level_cap"
    elif not shifts_ok:
        blocked = "shifts"
    else:
        blocked = "level"
    return {"current": dict(_rank(record)), "next": dict(nxt),
            "eligible": bool(shifts_ok and level_ok),
            "blocked_by": blocked,
            "shifts": int(career["shifts"]),
            "shifts_needed": max(
                0, int(nxt["min_shifts"]) - int(career["shifts"])),
            "cap_passes": int(career["cap_passes"]), **level}


def _apply_promotions(state: dict[str, Any], key: str,
                      record: dict[str, Any],
                      moment: float) -> list[dict[str, Any]]:
    """Promote through every rank the member now qualifies for
    (shifts + capped level).  Returns the promotions applied."""
    promoted = []
    while True:
        facts = _promotion_facts(record)
        if not facts["eligible"]:
            return promoted
        nxt = facts["next"]
        record["career"]["job_id"] = nxt["id"]
        record["career"]["promotions"] = \
            int(record["career"]["promotions"]) + 1
        promoted.append(dict(nxt))
        state["audit"].append({
            "kind": "promotion", "actor": key,
            "detail": f"job={nxt['id']}", "at": moment})
        state["audit"] = state["audit"][-1000:]


def _require_active(record: dict[str, Any]) -> dict[str, Any]:
    reg = record.get("registration")
    if not reg:
        raise Refuse("not_registered",
                     detail="register first (quickstart does it "
                            "in one tap)")
    if reg.get("status") != "active":
        raise Refuse("departed", status=reg.get("status"),
                     grace_until=reg.get("grace_until"))
    return reg


def _citizen_view(reg: dict[str, Any] | None) -> dict[str, Any] | None:
    """Engine-governance-compatible citizen record shape."""
    if not reg:
        return None
    return {"region": reg["region"], "since": reg["since"]}


# ── registration ────────────────────────────────────────────────

def _assign_region(state: dict[str, Any], tenant: str, key: str,
                   regions: list[str]) -> str:
    """Balanced assignment: least-populated active region,
    seeded deterministic tie-break (same room+member+counts,
    same answer; a room fills evenly instead of piling up)."""
    counts = {r: 0 for r in regions}
    for record in state["members"].values():
        reg = record.get("registration") or {}
        if reg.get("status") == "active" \
                and reg.get("region") in counts:
            counts[reg["region"]] += 1
    fewest = min(counts.values())
    tied = [r for r in regions if counts[r] == fewest]
    if len(tied) == 1:
        return tied[0]
    rng = random.Random(hashlib.sha256(
        f"region|{tenant}|{key}|{sorted(counts.items())}"
        .encode()).hexdigest())
    return rng.choice(tied)


def register_member(state: dict[str, Any], tenant: str, member: str,
                    region: str = "", *,
                    cfg: dict[str, Any] | None = None,
                    policy: dict[str, Any] | None = None,
                    now: float | None = None, op_id: str = "",
                    credit: CreditFn | None = None) -> dict[str, Any]:
    """Register into a state/region + welcome bonus (once ever).

    Explicit region is validated against the tenant's configured
    regions (case-insensitive); omitted region is balanced-
    assigned.  Already-active members get their existing record
    back with no second bonus; departed members inside grace
    are told to return (their data is intact, not re-created).
    """
    cfg = cfg or resolve_config(None)
    pol = resolve_career_policy(cfg, policy)
    regions = [str(r) for r in (cfg.get("regions") or ["North"])]

    def fn(moment, leg):
        key, record = _member(state, member, pol)
        reg = record.get("registration")
        if reg and reg.get("status") == "active":
            return {"ok": True, "already": True,
                    "registration": copy.deepcopy(reg),
                    "citizen": _citizen_view(reg),
                    "welcome_bonus": 0,
                    "menu": menu_payloads(career_menu(record))}
        if reg and reg.get("status") == "departed":
            raise Refuse("departed_in_grace",
                         grace_until=reg.get("grace_until"),
                         detail="return to restore your data; "
                                "no new registration needed")
        if region:
            match = next((r for r in regions
                          if r.lower() == str(region).lower()), None)
            if match is None:
                raise Refuse("unknown_region", region=region,
                             regions=regions)
            assigned, how = match, "chosen"
        else:
            assigned = _assign_region(state, tenant, key, regions)
            how = "balanced"
        tomb = state.get("tombstones", {}).get(
            _tombstone_key(tenant, key)) or {}
        bonus = int(pol["welcome_bonus"])
        if tomb.get("welcome_claimed") \
                and not pol["rewelcome_after_purge"]:
            bonus = 0
        if bonus > 0:
            leg(bonus, "welcome bonus", "arena:welcome", "welcome")
        record["registration"] = {
            "status": "active", "region": assigned,
            "region_assignment": how, "since": moment,
            "registered_at": moment, "welcome_bonus": bonus,
            "welcome_claimed": True, "departed_at": None,
            "grace_until": None, "return_count": 0,
            "region_changed_at": None,
        }
        state["audit"].append({
            "kind": "register", "actor": key,
            "detail": f"region={assigned} bonus={bonus}",
            "at": moment})
        state["audit"] = state["audit"][-1000:]
        return {"ok": True, "already": False,
                "registration": copy.deepcopy(
                    record["registration"]),
                "citizen": _citizen_view(record["registration"]),
                "welcome_bonus": bonus,
                "menu": menu_payloads(career_menu(record))}
    return run_receipt_op(state, tenant, member, op_id, now, fn,
                          credit=credit, action="register")


def change_region(state: dict[str, Any], tenant: str, member: str,
                  region: str, *,
                  cfg: dict[str, Any] | None = None,
                  policy: dict[str, Any] | None = None,
                  now: float | None = None, op_id: str = "",
                  credit: CreditFn | None = None) -> dict[str, Any]:
    """Move state/region under tenant cooldown policy.  Career,
    quest and bonus history move with the member; ``since``
    (citizenship start) is preserved."""
    cfg = cfg or resolve_config(None)
    pol = resolve_career_policy(cfg, policy)
    regions = [str(r) for r in (cfg.get("regions") or ["North"])]

    def fn(moment, leg):
        key, record = _member(state, member, pol)
        reg = _require_active(record)
        match = next((r for r in regions
                      if r.lower() == str(region).lower()), None)
        if match is None:
            raise Refuse("unknown_region", region=region,
                         regions=regions)
        if match == reg["region"]:
            return {"ok": True, "already": True,
                    "registration": copy.deepcopy(reg)}
        last = float(reg.get("region_changed_at")
                     or reg.get("registered_at") or 0)
        wait = float(pol["region_change_cooldown_days"]) * 86400 \
            - (moment - last)
        if wait > 0:
            raise Refuse("cooldown", action="change_region",
                         wait_s=int(wait))
        old = reg["region"]
        reg["region"] = match
        reg["region_assignment"] = "chosen"
        reg["region_changed_at"] = moment
        state["audit"].append({
            "kind": "region_change", "actor": key,
            "detail": f"{old}->{match}", "at": moment})
        return {"ok": True, "already": False, "from": old,
                "registration": copy.deepcopy(reg),
                "citizen": _citizen_view(reg)}
    return run_receipt_op(state, tenant, member, op_id, now, fn,
                          credit=credit, action="change_region")


def registration_status(state: dict[str, Any], tenant: str,
                        member: str) -> dict[str, Any]:
    ensure_state(state, tenant)
    pol = resolve_career_policy()
    key, record = _member(state, member, pol)
    reg = record.get("registration")
    return {"ok": True, "tenant": tenant_id_of(tenant),
            "member": key, "registered": bool(reg),
            "registration": copy.deepcopy(reg),
            "citizen": _citizen_view(reg)}


# ── shifts / paycheck ───────────────────────────────────────────

#: Sentinel: no integrator-supplied shift limit, so the tenant
#: career policy decides.  An explicit ``shift_limit`` (the pass
#: consumer: world pass tiers grant 35 free / up to 700+ shifts)
#: is authoritative — ``None`` means that consumer grants
#: unlimited shifts today, an int caps today at that many.
SHIFT_LIMIT_UNSET: Any = object()


def _effective_shift_limit(pol, shift_limit):
    if shift_limit is SHIFT_LIMIT_UNSET:
        return pol["max_shifts_per_day"]
    if shift_limit is None:
        return None
    if isinstance(shift_limit, bool) or \
            not isinstance(shift_limit, int) or shift_limit < 1:
        raise Refuse("bad_shift_limit", shift_limit=shift_limit)
    return shift_limit


def _council_pool(state) -> int:
    return int(state.get("council_pool") or 0)


def council_pool_status(state: dict[str, Any], tenant: str
                        ) -> dict[str, Any]:
    """Named reader door for the tenant council pool: the
    authoritative pooled balance (paycheck tax withheld at
    accrual) plus how many ledger rows back it.  Read-only,
    tenant-isolated, and member ids stay out of the view —
    the council surface shows the pool, not who paid what."""
    ensure_state(state, tenant)
    rows = [e for e in state.get("ledger") or []
            if isinstance(e, dict)
            and e.get("account") == "council_pool"]
    tax_rows = [e for e in rows
                if e.get("kind") != "council_spend"]
    spend_rows = [e for e in rows
                  if e.get("kind") == "council_spend"]
    proposals = state.get("council_spend_proposals") or []
    open_props = [_proposal_view(p) for p in proposals
                  if isinstance(p, dict)
                  and p.get("status") == "open"] \
        if isinstance(proposals, list) else []
    return {"ok": True, "tenant": tenant_id_of(tenant),
            "council_pool": _council_pool(state),
            "council_pool_ledger_entries": len(tax_rows),
            "council_pool_source": "paycheck_tax",
            "council_pool_spend_entries": len(spend_rows),
            "council_pool_spent_total": sum(
                -int(e.get("amount") or 0)
                for e in spend_rows),
            "council_pool_open_proposals": open_props}


def _credit_council_tax(state, tenant, key, tax, moment, source):
    """Withheld paycheck tax lands in the tenant's council pool
    with a ledger row naming the taxpayer — tax is pooled at
    accrual (shift/batch), never minted to the member and never
    moved again at claim, so one receipt moves it exactly once.
    The pool lives on this tenant's careers slice
    (``state["council_pool"]``); tenant slices never share it."""
    tax = int(tax)
    if tax <= 0:
        return _council_pool(state)
    pool = _council_pool(state) + tax
    state["council_pool"] = pool
    state.setdefault("ledger", []).append({
        "op_id": f"council_tax:{tenant_id_of(tenant)}:{key}:"
                 f"{moment}:{pool}",
        "tenant": tenant_id_of(tenant), "member": key,
        "account": "council_pool", "amount": tax,
        "reason": f"paycheck tax ({source})",
        "ref": "arena:council_pool", "at": moment,
        "external": False})
    state["ledger"] = state["ledger"][-5000:]
    return pool


# ── council pool spend (economy-gaps) ─────────────────────────
# The tax pool was readable (council_pool_status / arena_council)
# but had no spend door on this slice: paycheck tax pooled
# forever, while the only councilspend governance lived on the
# septorch floor's separate pool.  This is the spend seam for
# THIS pool, on the floor's two-person rule, hardened:
#
# * propose — any member names amount + purpose (+ optional
#   recipient member to credit); amount must be covered by the
#   pool at proposal AND again at approval.
# * approve — consent is a second person: the proposer can
#   never self-approve, and the approver must hold governance
#   standing in this tenant (a live council seat, supplied by
#   the caller from the justice roster, or this room's
#   group_owner/group_admin role).  Bare "owner" is not tenant
#   standing (justice.normalize_role parity).
# * reject — proposer or a governance holder closes it.
# * exactly-once — every step is a receipt op (op_id replay
#   returns the stored receipt); the status transition
#   open -> approved/rejected is structural, so a second
#   approve under a fresh op_id refuses by name; the recipient
#   credit leg derives from the proposal id alone
#   (``council-spend:<id>``), so a crash after the credit but
#   before the state save replays into the ledger's dedupe,
#   never a second payment.  A refused credit rolls the whole
#   approval back (pool, proposal, ledger) via run_receipt_op.
# * no recipient = a council expenditure sink (the floor's
#   semantics): pool debits, ledger row names purpose/proposer/
#   approver, money leaves the pool exactly once.

_COUNCIL_ADMIN_ROLES = ("group_owner", "group_admin")


def _council_proposals(state) -> list:
    rows = state.setdefault("council_spend_proposals", [])
    if not isinstance(rows, list):
        raise Refuse("council_state_corrupt",
                     detail="council spend proposals are not "
                            "a list; kept, refused rather "
                            "than emptied")
    return rows


def _proposal_view(prop: dict[str, Any]) -> dict[str, Any]:
    """Surface view: id/amount/purpose/status only — proposer,
    approver and recipient member ids stay out of the council
    view (council_pool_status discipline)."""
    return {"id": prop.get("id"),
            "amount": int(prop.get("amount") or 0),
            "purpose": prop.get("purpose") or "",
            "status": prop.get("status") or "open",
            "has_recipient": bool(prop.get("recipient")),
            "approvals": len(prop.get("approvals") or []),
            "approvals_needed": 1,
            "at": prop.get("at")}


def _council_authority(key: str, role: Any,
                       council_members: Any) -> str:
    seats = {canonical_member_key(m)
             for m in (council_members or ())}
    if key and key in seats:
        return "council"
    if str(role or "").strip().lower() in _COUNCIL_ADMIN_ROLES:
        return "admin"
    return ""


def _find_proposal(state, proposal_id: Any) -> dict[str, Any]:
    pid = str(proposal_id or "").strip().upper()
    prop = next((p for p in _council_proposals(state)
                 if isinstance(p, dict)
                 and str(p.get("id") or "").upper() == pid),
                None)
    if prop is None:
        raise Refuse("unknown_council_proposal", proposal=pid,
                     detail=f"no council spend proposal {pid}")
    if prop.get("status") != "open":
        raise Refuse("council_proposal_not_open", proposal=pid,
                     status=prop.get("status"),
                     detail=f"proposal {pid} is already "
                            f"{prop.get('status')}; a spend "
                            "settles exactly once")
    return prop


def propose_council_spend(state: dict[str, Any], tenant: str,
                          member: str, amount: Any,
                          purpose: Any, *,
                          recipient: str = "",
                          now: float | None = None,
                          op_id: str = "") -> dict[str, Any]:
    """Open a council-pool spend proposal (no money moves)."""
    def fn(moment, leg):
        key = canonical_member_key(member)
        if isinstance(amount, bool):
            raise Refuse("bad_amount", amount=amount)
        try:
            value = int(amount)
        except (TypeError, ValueError):
            raise Refuse("bad_amount", amount=amount) from None
        text = " ".join(str(purpose or "").split())[:200]
        if value <= 0:
            raise Refuse("bad_amount", amount=value,
                         detail="council spend amount must "
                                "be positive")
        if not text:
            raise Refuse("bad_purpose",
                         detail="name what the pool spend "
                                "is for")
        pool = _council_pool(state)
        if value > pool:
            raise Refuse("council_pool_insufficient",
                         council_pool=pool, amount=value,
                         detail=f"council pool {pool:,} "
                                f"cannot cover {value:,}")
        seq = int(state.get("council_spend_seq") or 0) + 1
        state["council_spend_seq"] = seq
        digest = hashlib.sha256(
            f"{tenant_id_of(tenant)}|{key}|{seq}|{value}|"
            f"{text}".encode()).hexdigest()[:6].upper()
        prop = {"id": f"CSP-{digest}", "amount": value,
                "purpose": text, "by": key,
                "recipient": canonical_member_key(recipient),
                "at": moment, "status": "open",
                "approvals": []}
        rows = _council_proposals(state)
        rows.append(prop)
        # bound closed history; open proposals never prune
        closed = [p for p in rows
                  if p.get("status") != "open"]
        if len(closed) > 500:
            drop = {id(p) for p in closed[:-500]}
            state["council_spend_proposals"] = [
                p for p in rows if id(p) not in drop]
        state.setdefault("audit", []).append({
            "kind": "council_spend_propose", "actor": key,
            "detail": f"{prop['id']} amount={value} "
                      f"purpose={text[:80]}", "at": moment})
        state["audit"] = state["audit"][-1000:]
        return {"ok": True, "proposal": _proposal_view(prop),
                "council_pool": pool,
                "detail": f"Proposal {prop['id']}: {value:,} "
                          f"for {text} — needs a council "
                          "member or group admin (not the "
                          "proposer) to approve: council "
                          f"spend approve {prop['id']}"}
    return run_receipt_op(
        state, tenant, member, op_id, now, fn,
        action="council_spend_propose")


def approve_council_spend(state: dict[str, Any], tenant: str,
                          member: str, proposal_id: Any, *,
                          role: str = "",
                          council_members: Any = (),
                          now: float | None = None,
                          op_id: str = "",
                          credit: CreditFn | None = None
                          ) -> dict[str, Any]:
    """Consent + settle: a governance holder other than the
    proposer approves; the pool debits and the recipient (when
    named) credits, exactly once (see seam doc above)."""
    def fn(moment, leg):
        key = canonical_member_key(member)
        prop = _find_proposal(state, proposal_id)
        if prop.get("by") == key:
            raise Refuse(
                "council_self_approve", proposal=prop["id"],
                detail="proposer cannot self-approve — "
                       "another council member or group "
                       "admin must consent to pool spend")
        authority = _council_authority(
            key, role, council_members)
        if not authority:
            raise Refuse(
                "not_authorized", proposal=prop["id"],
                detail="council pool spend approval needs a "
                       "seated council member or this "
                       "group's owner/admin")
        value = int(prop["amount"])
        pool = _council_pool(state)
        if value > pool:
            raise Refuse("council_pool_insufficient",
                         council_pool=pool, amount=value,
                         proposal=prop["id"],
                         detail=f"council pool {pool:,} no "
                                f"longer covers {value:,}")
        recipient = str(prop.get("recipient") or "")
        if recipient and credit is None:
            raise Refuse(
                "council_credit_unbound", proposal=prop["id"],
                detail="proposal names a recipient but no "
                       "ledger credit is bound; refusing "
                       "rather than debiting the pool "
                       "into nowhere")
        # settle: pool debit + ledger row, then recipient
        # credit last under the proposal-scoped leg id; a
        # refused/raising credit rolls all of it back.
        state["council_pool"] = pool - value
        prop["approvals"] = list(prop.get("approvals") or []) \
            + [key]
        prop["status"] = "approved"
        prop["approved_by"] = key
        prop["approved_at"] = moment
        prop["authority"] = authority
        leg_op = f"council-spend:{prop['id']}"
        state.setdefault("ledger", []).append({
            "op_id": leg_op, "tenant": tenant_id_of(tenant),
            "member": recipient or key,
            "account": "council_pool", "amount": -value,
            "kind": "council_spend",
            "reason": f"council spend {prop['id']}: "
                      f"{prop['purpose']}",
            "ref": "arena:council_pool", "at": moment,
            "external": bool(recipient and credit),
            "proposal": prop["id"], "proposed_by": prop["by"],
            "approved_by": key,
            "pool_after": state["council_pool"]})
        state["ledger"] = state["ledger"][-5000:]
        if recipient:
            outcome = credit(
                tenant_id_of(tenant), recipient, value,
                f"council pool spend {prop['id']}: "
                f"{prop['purpose']}",
                "arena:council_pool", moment, leg_op)
            if outcome is False:
                raise Refuse("ledger_refused",
                             proposal=prop["id"],
                             detail="recipient credit was "
                                    "refused; pool and "
                                    "proposal unchanged")
        state.setdefault("audit", []).append({
            "kind": "council_spend_approve", "actor": key,
            "detail": f"{prop['id']} amount={value} "
                      f"authority={authority}",
            "at": moment})
        state["audit"] = state["audit"][-1000:]
        return {"ok": True, "proposal": _proposal_view(prop),
                "spent": value,
                "council_pool": state["council_pool"],
                "pool_after": state["council_pool"],
                "authority": authority,
                "detail": f"{prop['id']} approved: "
                          f"{value:,} for {prop['purpose']} "
                          f"· council pool "
                          f"{state['council_pool']:,}"}
    return run_receipt_op(
        state, tenant, member, op_id, now, fn,
        action="council_spend_approve")


def reject_council_spend(state: dict[str, Any], tenant: str,
                         member: str, proposal_id: Any, *,
                         role: str = "",
                         council_members: Any = (),
                         now: float | None = None,
                         op_id: str = "") -> dict[str, Any]:
    """Close an open proposal without spending: proposer or a
    governance holder only."""
    def fn(moment, leg):
        key = canonical_member_key(member)
        prop = _find_proposal(state, proposal_id)
        if prop.get("by") != key and not _council_authority(
                key, role, council_members):
            raise Refuse(
                "not_authorized", proposal=prop["id"],
                detail="only the proposer, a seated council "
                       "member or this group's owner/admin "
                       "can reject a council spend proposal")
        prop["status"] = "rejected"
        prop["rejected_by"] = key
        prop["rejected_at"] = moment
        state.setdefault("audit", []).append({
            "kind": "council_spend_reject", "actor": key,
            "detail": prop["id"], "at": moment})
        state["audit"] = state["audit"][-1000:]
        return {"ok": True, "proposal": _proposal_view(prop),
                "council_pool": _council_pool(state),
                "detail": f"{prop['id']} rejected; council "
                          f"pool {_council_pool(state):,} "
                          "unchanged"}
    return run_receipt_op(
        state, tenant, member, op_id, now, fn,
        action="council_spend_reject")


def _prepare_work(state, tenant, member, role, cfg, pol,
                  shift_limit, moment):
    """Shared gates for one shift and a batch: registration,
    role, day window, daily reset + effective shift limit,
    per-job cooldown (checked once, at the door — shifts inside
    one batch are back-to-back work, not cooldown violations)."""
    key, record = _member(state, member, pol)
    reg = _require_active(record)
    role_spec = SHIFT_ROLES.get(str(role).strip().lower())
    if role_spec is None:
        raise Refuse("unknown_role", role=role,
                     roles=sorted(SHIFT_ROLES))
    job = _rank(record)
    if int(job["rank"]) < int(role_spec["min_rank"]):
        raise Refuse("role_locked", role=role,
                     need_rank=int(role_spec["min_rank"]),
                     rank=int(job["rank"]))
    if cfg.get("enforce_windows", True):
        facts = phase_at(cfg, moment)
        if not facts["is_day"]:
            raise Refuse(
                "closed", phase="day",
                window=window_label(cfg, "day"),
                local_time=facts["local_time"],
                timezone=facts["timezone"],
                detail="shifts run in the day window")
    career = record["career"]
    today = local_date(cfg.get("timezone") or "UTC", moment)
    if career["daily"].get("date") != today:
        career["daily"] = {"date": today, "shifts": 0, "gross": 0}
    limit = _effective_shift_limit(pol, shift_limit)
    if limit is not None \
            and int(career["daily"]["shifts"]) >= int(limit):
        raise Refuse("daily_shift_limit", limit=int(limit),
                     day=today)
    last = float(career.get("last_shift_at") or 0)
    wait = float(job["cooldown_h"]) * 3600 - (moment - last)
    if last and wait > 0:
        raise Refuse("cooldown", action="work", wait_s=int(wait))
    return key, record, reg, role_spec, limit, today


def _apply_shift(state, key, record, reg, role, role_spec, cfg,
                 region_tax, moment):
    """Apply one shift at the member's *current* rank (so a
    promotion mid-batch re-prices every later shift), accruing
    gross/tax/net to the pending paycheck.  Returns the shift
    row, or None when the tenant daily gross cap is exhausted."""
    career = record["career"]
    job = _rank(record)
    gross = int(round(
        int(job["pay"])
        * float((cfg.get("work") or {}).get("pay_mult", 1.0))
        * float(role_spec["pay_mult"])))
    cap = (cfg.get("daily_caps") or {}).get("work")
    capped = False
    if cap is not None:
        room = int(cap) - int(career["daily"]["gross"])
        if room <= 0:
            return None
        if gross > room:
            gross, capped = room, True
    gov = cfg.get("governance") or {}
    rate = float(gov.get("tax_rate_pct", 5))
    if region_tax:
        rate += float(region_tax.get(reg["region"], 0) or 0)
    rate = max(float(gov.get("tax_min_pct", 0)),
               min(float(gov.get("tax_max_pct", 30)), rate))
    tax = int(gross * rate // 100)
    xp_gain = int(round(
        int((cfg.get("work") or {}).get("xp_per_shift", 10))
        * float(role_spec["xp_mult"])))
    career["shifts"] = int(career["shifts"]) + 1
    career["xp"] = int(career["xp"]) + xp_gain
    career["last_shift_at"] = moment
    career["daily"]["shifts"] = int(career["daily"]["shifts"]) + 1
    career["daily"]["gross"] = int(career["daily"]["gross"]) + gross
    pending = career["pending_paycheck"]
    pending["gross"] = int(pending["gross"]) + gross
    pending["tax"] = int(pending["tax"]) + tax
    pending["net"] = int(pending["net"]) + gross - tax
    pending["shifts"] = int(pending["shifts"]) + 1
    promoted = _apply_promotions(state, key, record, moment)
    return {"job": dict(job), "gross": gross, "tax": tax,
            "net": gross - tax, "tax_rate_pct": rate,
            "capped": capped, "xp_gain": xp_gain,
            "promoted": promoted}


def work_shift(state: dict[str, Any], tenant: str, member: str,
               role: str = "solo", *,
               cfg: dict[str, Any] | None = None,
               policy: dict[str, Any] | None = None,
               region_tax: dict[str, Any] | None = None,
               shift_limit: Any = SHIFT_LIMIT_UNSET,
               now: float | None = None, op_id: str = "",
               credit: CreditFn | None = None) -> dict[str, Any]:
    """Work one shift in a role: day-window gate, per-job
    cooldown, daily shift/gross limits, XP (banked past the
    level cap), promotion check.  Wages accrue to the pending
    paycheck; withheld tax is credited to the tenant council
    pool ledger at accrual; claim pays the net."""
    cfg = cfg or resolve_config(None)
    pol = resolve_career_policy(cfg, policy)

    def fn(moment, leg):
        key, record, reg, role_spec, limit, today = _prepare_work(
            state, tenant, member, role, cfg, pol, shift_limit,
            moment)
        row = _apply_shift(state, key, record, reg, role,
                           role_spec, cfg, region_tax, moment)
        if row is None:
            raise Refuse(
                "daily_cap", category="work",
                cap=int((cfg.get("daily_caps") or {})["work"]),
                day=today)
        pool = _credit_council_tax(state, tenant, key, row["tax"],
                                   moment, "shift")
        career = record["career"]
        state["audit"].append({
            "kind": "shift", "actor": key,
            "detail": f"job={row['job']['id']} role={role} "
                      f"gross={row['gross']} tax={row['tax']}",
            "at": moment})
        state["audit"] = state["audit"][-1000:]
        return {"ok": True, "job": row["job"], "role": role,
                "gross": row["gross"], "tax": row["tax"],
                "net": row["net"],
                "tax_rate_pct": row["tax_rate_pct"],
                "capped": row["capped"], "xp_gain": row["xp_gain"],
                **_level(record),
                "shifts": int(career["shifts"]),
                "shifts_today": int(career["daily"]["shifts"]),
                "daily_shift_limit": limit,
                "shifts_remaining": (
                    None if limit is None else max(
                        0, int(limit)
                        - int(career["daily"]["shifts"]))),
                "day": today, "council_pool": pool,
                "pending_paycheck": dict(career["pending_paycheck"]),
                "promoted": row["promoted"],
                "promotion": _promotion_facts(record),
                "menu": menu_payloads(career_menu(record))}
    return run_receipt_op(state, tenant, member, op_id, now, fn,
                          credit=credit, action="work_shift")


def work_batch(state: dict[str, Any], tenant: str, member: str,
               count: Any = "all", role: str = "solo", *,
               cfg: dict[str, Any] | None = None,
               policy: dict[str, Any] | None = None,
               region_tax: dict[str, Any] | None = None,
               shift_limit: Any = SHIFT_LIMIT_UNSET,
               now: float | None = None, op_id: str = "",
               credit: CreditFn | None = None) -> dict[str, Any]:
    """Work many shifts as ONE receipt: ``count="all"`` works
    every shift left today under the effective limit (tenant
    policy, or the pass consumer's ``shift_limit``); an int
    works up to that many.  Partial batches are honest, never
    silent: hitting the daily shift limit or gross cap stops
    the batch and names ``stopped_reason``.  A promotion
    mid-batch re-prices later shifts at the new rank.  Total
    withheld tax is credited to the council pool ledger once,
    wages accrue to the pending paycheck, and replaying
    ``op_id`` returns the stored receipt — exactly once.
    ``"all"`` under an unlimited limit is refused as unbounded
    (name a count); no other ceiling is invented."""
    cfg = cfg or resolve_config(None)
    pol = resolve_career_policy(cfg, policy)
    if isinstance(count, str) and count.strip().lower() == "all":
        requested: Any = "all"
    else:
        try:
            requested = int(str(count).strip())
        except (TypeError, ValueError):
            return {"ok": False, "reason": "bad_count",
                    "detail": "work all or work <n>"}
        if isinstance(count, bool) or requested < 1:
            return {"ok": False, "reason": "bad_count",
                    "detail": "work all or work <n> with n >= 1"}

    def fn(moment, leg):
        key, record, reg, role_spec, limit, today = _prepare_work(
            state, tenant, member, role, cfg, pol, shift_limit,
            moment)
        career = record["career"]
        remaining = None if limit is None else max(
            0, int(limit) - int(career["daily"]["shifts"]))
        if requested == "all":
            if remaining is None:
                raise Refuse(
                    "batch_unbounded",
                    detail="shifts are unlimited today; "
                           "name a count, e.g. work 10")
            target = remaining
        else:
            target = requested if remaining is None else min(
                requested, remaining)
        totals = {"gross": 0, "tax": 0, "net": 0, "xp_gain": 0}
        segments: list[dict[str, Any]] = []
        promoted: list[dict[str, Any]] = []
        capped = False
        stopped = ""
        worked = 0
        for _ in range(target):
            row = _apply_shift(state, key, record, reg, role,
                               role_spec, cfg, region_tax, moment)
            if row is None:
                stopped = "daily_cap"
                break
            worked += 1
            capped = capped or row["capped"]
            promoted.extend(row["promoted"])
            for field in totals:
                totals[field] += int(row[field])
            if segments and segments[-1]["job"] == row["job"]["id"]:
                seg = segments[-1]
                seg["shifts"] += 1
                for field in ("gross", "tax", "net", "xp_gain"):
                    seg[field] += int(row[field])
            else:
                segments.append({
                    "job": row["job"]["id"],
                    "title": row["job"]["title"], "shifts": 1,
                    "gross": row["gross"], "tax": row["tax"],
                    "net": row["net"], "xp_gain": row["xp_gain"]})
        if worked == 0:
            raise Refuse(
                "daily_cap", category="work",
                cap=int((cfg.get("daily_caps") or {})["work"]),
                day=today)
        if not stopped and requested != "all" \
                and worked < requested:
            stopped = "daily_shift_limit"
        pool = _credit_council_tax(state, tenant, key,
                                   totals["tax"], moment, "batch")
        state["audit"].append({
            "kind": "work_batch", "actor": key,
            "detail": f"worked={worked} role={role} "
                      f"gross={totals['gross']} "
                      f"tax={totals['tax']} "
                      f"promoted={[p['id'] for p in promoted]}",
            "at": moment})
        state["audit"] = state["audit"][-1000:]
        return {"ok": True, "worked": worked,
                "requested": requested, "role": role,
                "gross": totals["gross"], "tax": totals["tax"],
                "net": totals["net"], "xp_gain": totals["xp_gain"],
                "capped": capped, "stopped_reason": stopped,
                "segments": segments, "promoted": promoted,
                "job": dict(_rank(record)), **_level(record),
                "shifts": int(career["shifts"]),
                "shifts_today": int(career["daily"]["shifts"]),
                "daily_shift_limit": limit,
                "shifts_remaining": (
                    None if limit is None else max(
                        0, int(limit)
                        - int(career["daily"]["shifts"]))),
                "day": today, "council_pool": pool,
                "pending_paycheck": dict(career["pending_paycheck"]),
                "promotion": _promotion_facts(record),
                "menu": menu_payloads(career_menu(record))}
    return run_receipt_op(state, tenant, member, op_id, now, fn,
                          credit=credit, action="work_batch")


def claim_paycheck(state: dict[str, Any], tenant: str, member: str,
                   *, cfg: dict[str, Any] | None = None,
                   policy: dict[str, Any] | None = None,
                   now: float | None = None, op_id: str = "",
                   credit: CreditFn | None = None) -> dict[str, Any]:
    """Claim the pending paycheck: net credited exactly once
    (pending zeroes structurally; op_id replay on top), a
    payslip is appended to wage history.  Departed members may
    claim during grace under tenant policy — wages earned are
    never held hostage to departure."""
    cfg = cfg or resolve_config(None)
    pol = resolve_career_policy(cfg, policy)

    def fn(moment, leg):
        key, record = _member(state, member, pol)
        reg = record.get("registration")
        if not reg:
            raise Refuse("not_registered")
        if reg.get("status") != "active" and not (
                pol["paycheck_claimable_in_grace"]
                and reg.get("status") == "departed"
                and float(reg.get("grace_until") or 0) >= moment):
            raise Refuse("departed", status=reg.get("status"))
        career = record["career"]
        pending = career["pending_paycheck"]
        if int(pending["shifts"]) <= 0:
            raise Refuse("no_paycheck",
                         detail="work a shift first")
        payslip = {"gross": int(pending["gross"]),
                   "tax": int(pending["tax"]),
                   "net": int(pending["net"]),
                   "shifts": int(pending["shifts"]),
                   "job": _rank(record)["id"],
                   "region": reg["region"], "claimed_at": moment}
        leg(payslip["net"], "paycheck claim", "arena:paycheck",
            "paycheck")
        career["pending_paycheck"] = {"gross": 0, "tax": 0,
                                      "net": 0, "shifts": 0}
        career["payslips"] = (career["payslips"] + [payslip])[-50:]
        state["audit"].append({
            "kind": "paycheck", "actor": key,
            "detail": f"net={payslip['net']} "
                      f"shifts={payslip['shifts']}", "at": moment})
        return {"ok": True, "payslip": payslip,
                "council_pool": _council_pool(state),
                "pending_paycheck": dict(
                    career["pending_paycheck"]),
                "menu": menu_payloads(career_menu(record))}
    return run_receipt_op(state, tenant, member, op_id, now, fn,
                          credit=credit, action="claim_paycheck")


def career_status(state: dict[str, Any], tenant: str, member: str,
                  *, cfg: dict[str, Any] | None = None,
                  ) -> dict[str, Any]:
    cfg = cfg or resolve_config(None)
    ensure_state(state, tenant)
    pol = resolve_career_policy(cfg)
    key, record = _member(state, member, pol)
    career = record["career"]
    return {"ok": True, "tenant": tenant_id_of(tenant),
            "member": key,
            "registration": copy.deepcopy(
                record.get("registration")),
            "citizen": _citizen_view(record.get("registration")),
            "job": dict(_rank(record)),
            "ladder": [{**j, "unlocked":
                        int(career["shifts"])
                        >= int(j["min_shifts"])}
                       for j in CAREER_LADDER],
            "shifts": int(career["shifts"]),
            "daily": dict(career["daily"]),
            "council_pool": _council_pool(state),
            "pending_paycheck": dict(career["pending_paycheck"]),
            "payslips": copy.deepcopy(career["payslips"]),
            "promotion": _promotion_facts(record),
            "roles": {name: {**spec, "unlocked":
                             int(_rank(record)["rank"])
                             >= int(spec["min_rank"])}
                      for name, spec in SHIFT_ROLES.items()},
            "menu": menu_payloads(career_menu(record))}


def promotion_status(state: dict[str, Any], tenant: str,
                     member: str, *,
                     cfg: dict[str, Any] | None = None,
                     ) -> dict[str, Any]:
    ensure_state(state, tenant)
    pol = resolve_career_policy(cfg or resolve_config(None))
    key, record = _member(state, member, pol)
    return {"ok": True, "tenant": tenant_id_of(tenant),
            "member": key, **_promotion_facts(record),
            "menu": menu_payloads(career_menu(record))}


# ── level-cap pass + promotion exam ─────────────────────────────

def grant_cap_pass(state: dict[str, Any], tenant: str, member: str,
                   count: int = 1, *, source: str = "grant",
                   cfg: dict[str, Any] | None = None,
                   policy: dict[str, Any] | None = None,
                   now: float | None = None, op_id: str = "",
                   credit: CreditFn | None = None) -> dict[str, Any]:
    """Grant level-cap pass(es): the integrator prices/sells or
    awards them (shop, event, admin); this department owns the
    inventory and the cap raise.  Receipt-idempotent."""
    pol = resolve_career_policy(cfg or resolve_config(None), policy)
    if not isinstance(count, int) or count < 1:
        return {"ok": False, "reason": "bad_count"}

    def fn(moment, leg):
        key, record = _member(state, member, pol)
        _require_active(record)
        record["career"]["cap_passes"] = \
            int(record["career"]["cap_passes"]) + count
        state["audit"].append({
            "kind": "cap_pass_grant", "actor": key,
            "detail": f"count={count} source={source}",
            "at": moment})
        return {"ok": True, "granted": count, "source": source,
                "cap_passes": int(record["career"]["cap_passes"]),
                **_level(record)}
    return run_receipt_op(state, tenant, member, op_id, now, fn,
                          credit=credit, action="grant_cap_pass")


def _raise_cap(state: dict[str, Any], key: str,
               record: dict[str, Any], pol: dict[str, Any],
               moment: float, how: str) -> dict[str, Any]:
    before = int(record["career"]["level_cap"])
    record["career"]["level_cap"] = \
        before + int(pol["cap_raise_per_pass"])
    promoted = _apply_promotions(state, key, record, moment)
    state["audit"].append({
        "kind": "level_cap_raise", "actor": key,
        "detail": f"{before}->{record['career']['level_cap']} "
                  f"via {how}", "at": moment})
    return {"level_cap_before": before,
            "level_cap": int(record["career"]["level_cap"]),
            "promoted": promoted, **_level(record),
            "promotion": _promotion_facts(record)}


def use_cap_pass(state: dict[str, Any], tenant: str, member: str,
                 *, cfg: dict[str, Any] | None = None,
                 policy: dict[str, Any] | None = None,
                 now: float | None = None, op_id: str = "",
                 credit: CreditFn | None = None) -> dict[str, Any]:
    """Spend one level-cap pass: cap rises, banked XP counts,
    any promotion it unblocks applies immediately."""
    pol = resolve_career_policy(cfg or resolve_config(None), policy)

    def fn(moment, leg):
        key, record = _member(state, member, pol)
        _require_active(record)
        if int(record["career"]["cap_passes"]) < 1:
            raise Refuse("no_cap_pass",
                         detail="earn/buy a pass or take the "
                                "promotion exam")
        record["career"]["cap_passes"] = \
            int(record["career"]["cap_passes"]) - 1
        record["career"]["cap_passes_used"] = \
            int(record["career"]["cap_passes_used"]) + 1
        result = _raise_cap(state, key, record, pol, moment, "pass")
        return {"ok": True,
                "cap_passes": int(record["career"]["cap_passes"]),
                **result,
                "menu": menu_payloads(career_menu(record))}
    return run_receipt_op(state, tenant, member, op_id, now, fn,
                          credit=credit, action="use_cap_pass")


_EXAM_TEMPLATES = (
    ("A shift pays {a} gross and tax is {b}%. Tax taken?",
     lambda a, b: a * b // 100),
    ("You bank {a} a day for {b} days. Total banked?",
     lambda a, b: a * b),
    ("A crew of {b} splits {a} evenly. Each share?",
     lambda a, b: a // b),
    ("Pay rises from {a} to {a} plus {b}%. New pay?",
     lambda a, b: a + a * b // 100),
    ("{b} shifts at {a} net each. Paycheck net?",
     lambda a, b: a * b),
)


def start_promotion_exam(state: dict[str, Any], tenant: str,
                         member: str, *,
                         cfg: dict[str, Any] | None = None,
                         policy: dict[str, Any] | None = None,
                         now: float | None = None, op_id: str = "",
                         credit: CreditFn | None = None,
                         ) -> dict[str, Any]:
    """Start the promotion exam: deterministic seeded questions
    (tenant+member+attempt), answers kept server-side only.
    Passing raises the level cap exactly like a cap pass."""
    pol = resolve_career_policy(cfg or resolve_config(None), policy)

    def fn(moment, leg):
        key, record = _member(state, member, pol)
        _require_active(record)
        career = record["career"]
        if float(career.get("exam_cooldown_until") or 0) > moment:
            raise Refuse(
                "cooldown", action="promotion_exam",
                wait_s=int(float(career["exam_cooldown_until"])
                           - moment))
        attempt = int(career["exams_taken"]) + 1
        rng = random.Random(hashlib.sha256(
            f"exam|{tenant}|{key}|{attempt}".encode()).hexdigest())
        questions, answers = [], []
        for template, solve in rng.sample(
                list(_EXAM_TEMPLATES),
                min(int(pol["exam_questions"]),
                    len(_EXAM_TEMPLATES))):
            a = rng.choice((40, 60, 80, 100, 120, 150, 200, 240))
            b = rng.choice((2, 4, 5, 10, 20, 25))
            if "{b}%" in template and b > 25:
                b = 10
            questions.append(template.format(a=a, b=b))
            answers.append(int(solve(a, b)))
        career["exam"] = {"attempt": attempt,
                          "questions": questions,
                          "answers": answers,
                          "started_at": moment}
        return {"ok": True, "attempt": attempt,
                "questions": questions,
                "pass_mark": int(pol["exam_pass_mark"]),
                "promotion": _promotion_facts(record)}
    return run_receipt_op(state, tenant, member, op_id, now, fn,
                          credit=credit, action="exam_start")


def submit_promotion_exam(state: dict[str, Any], tenant: str,
                          member: str, answers: list[Any], *,
                          cfg: dict[str, Any] | None = None,
                          policy: dict[str, Any] | None = None,
                          now: float | None = None, op_id: str = "",
                          credit: CreditFn | None = None,
                          ) -> dict[str, Any]:
    """Grade the exam.  Pass = level cap rises (+ promotion if
    unblocked).  Fail = tenant-policy cooldown before retaking.
    One submission per started exam, structurally."""
    pol = resolve_career_policy(cfg or resolve_config(None), policy)

    def fn(moment, leg):
        key, record = _member(state, member, pol)
        _require_active(record)
        career = record["career"]
        exam = career.get("exam")
        if not exam:
            raise Refuse("no_exam",
                         detail="start the promotion exam first")
        given = []
        for value in list(answers or []):
            try:
                given.append(int(str(value).strip()))
            except (TypeError, ValueError):
                given.append(None)
        correct = sum(1 for want, got in
                      zip(exam["answers"], given) if want == got)
        career["exam"] = None
        career["exams_taken"] = int(career["exams_taken"]) + 1
        passed = correct >= int(pol["exam_pass_mark"])
        result: dict[str, Any] = {
            "ok": True, "passed": passed, "correct": correct,
            "questions": len(exam["answers"]),
            "pass_mark": int(pol["exam_pass_mark"])}
        if passed:
            career["exams_passed"] = \
                int(career["exams_passed"]) + 1
            result.update(_raise_cap(state, key, record, pol,
                                     moment, "exam"))
        else:
            career["exam_cooldown_until"] = moment + float(
                pol["exam_fail_cooldown_h"]) * 3600
            result["retry_at"] = career["exam_cooldown_until"]
            result.update(_level(record))
        result["menu"] = menu_payloads(career_menu(record))
        return result
    return run_receipt_op(state, tenant, member, op_id, now, fn,
                          credit=credit, action="exam_submit")


# ── departure ───────────────────────────────────────────────────

def _purge(state: dict[str, Any], tenant: str, key: str,
           record: dict[str, Any], pol: dict[str, Any],
           moment: float, how: str) -> dict[str, Any]:
    """Reduce a member record to tombstone + aggregate archive.
    Personal/game detail goes; what remains is exactly what the
    tenant policy allows: a welcome-bonus guard hash and
    anonymised aggregate stats for room history."""
    reg = record.get("registration") or {}
    career = record.get("career") or {}
    archive = {"region": reg.get("region"),
               "shifts": int(career.get("shifts") or 0),
               "promotions": int(career.get("promotions") or 0),
               "job": career.get("job_id"),
               "purged_at": moment, "how": how}
    if pol["keep_welcome_tombstone"]:
        state.setdefault("tombstones", {})[
            _tombstone_key(tenant, key)] = {
            "welcome_claimed": bool(reg.get("welcome_claimed")),
            "departed_at": reg.get("departed_at"),
            "archive": archive}
    state["members"].pop(key, None)
    state["audit"].append({
        "kind": "departure_purge", "actor": key,
        "detail": f"how={how}", "at": moment})
    return archive


def depart_member(state: dict[str, Any], tenant: str, member: str,
                  *, actor: str = "", role: str = "member",
                  reason: str = "", confirm_wipe: bool = False,
                  cfg: dict[str, Any] | None = None,
                  policy: dict[str, Any] | None = None,
                  now: float | None = None, op_id: str = "",
                  credit: CreditFn | None = None) -> dict[str, Any]:
    """Depart a member.  Default law is archive + grace: data
    retained, perks frozen, return restores everything.  Only
    a tenant policy of ``instant_wipe`` (plus ``confirm_wipe``)
    wipes immediately; ``archive_forever`` never purges.
    Self-departure, or the tenant's own group principals —
    the system owner is refused (tenant sovereignty)."""
    cfg = cfg or resolve_config(None)
    pol = resolve_career_policy(cfg, policy)

    def fn(moment, leg):
        key, record = _member(state, member, pol)
        actor_key = canonical_member_key(actor) if actor else key
        if actor_key != key and str(role).strip().lower() \
                not in _ADMIN_ROLES:
            raise Refuse("not_admin",
                         detail="only the member or this "
                                "tenant's group principals may "
                                "depart a member")
        reg = record.get("registration")
        if not reg:
            raise Refuse("not_registered")
        if reg.get("status") == "departed":
            return {"ok": True, "already": True,
                    "registration": copy.deepcopy(reg),
                    "mode": pol["departure_mode"]}
        mode = pol["departure_mode"]
        if mode == "instant_wipe":
            if not confirm_wipe:
                raise Refuse(
                    "confirm_required",
                    detail="tenant policy is instant_wipe; "
                           "pass confirm_wipe to proceed")
            reg["status"] = "departed"
            reg["departed_at"] = moment
            archive = _purge(state, tenant, key, record, pol,
                             moment, "instant_wipe")
            return {"ok": True, "already": False, "mode": mode,
                    "wiped": True, "archive": archive,
                    "tombstone_kept": bool(
                        pol["keep_welcome_tombstone"])}
        reg["status"] = "departed"
        reg["departed_at"] = moment
        reg["departure_reason"] = str(reason)[:200]
        reg["grace_until"] = None if mode == "archive_forever" \
            else moment + int(pol["departure_grace_days"]) * 86400
        state["audit"].append({
            "kind": "depart", "actor": key,
            "detail": f"mode={mode} by={actor_key}", "at": moment})
        return {"ok": True, "already": False, "mode": mode,
                "wiped": False,
                "registration": copy.deepcopy(reg),
                "grace_until": reg["grace_until"],
                "data_retained": True,
                "menu": menu_payloads(career_menu(record))}
    return run_receipt_op(state, tenant, member, op_id, now, fn,
                          credit=credit, action="depart")


def return_member(state: dict[str, Any], tenant: str, member: str,
                  *, cfg: dict[str, Any] | None = None,
                  policy: dict[str, Any] | None = None,
                  now: float | None = None, op_id: str = "",
                  credit: CreditFn | None = None) -> dict[str, Any]:
    """Return from departure: inside grace (or archive-forever)
    everything is restored as it was — region, career, pending
    paycheck, no second welcome bonus.  After a purge there is
    nothing to restore; register fresh."""
    pol = resolve_career_policy(cfg or resolve_config(None), policy)

    def fn(moment, leg):
        key, record = _member(state, member, pol)
        reg = record.get("registration")
        if not reg:
            raise Refuse("not_registered",
                         detail="no archived record; register "
                                "fresh (quickstart)")
        if reg.get("status") == "active":
            return {"ok": True, "already": True,
                    "registration": copy.deepcopy(reg)}
        grace = reg.get("grace_until")
        if grace is not None and float(grace) < moment:
            raise Refuse("grace_expired", grace_until=grace,
                         detail="archive is due for purge; "
                                "register fresh")
        reg["status"] = "active"
        reg["departed_at"] = None
        reg["grace_until"] = None
        reg["return_count"] = int(reg.get("return_count") or 0) + 1
        state["audit"].append({
            "kind": "return", "actor": key,
            "detail": f"returns={reg['return_count']}",
            "at": moment})
        return {"ok": True, "already": False, "restored": True,
                "registration": copy.deepcopy(reg),
                "citizen": _citizen_view(reg),
                "welcome_bonus": 0,
                "menu": menu_payloads(career_menu(record))}
    return run_receipt_op(state, tenant, member, op_id, now, fn,
                          credit=credit, action="return")


def departure_sweep(state: dict[str, Any], tenant: str, *,
                    cfg: dict[str, Any] | None = None,
                    policy: dict[str, Any] | None = None,
                    now: float | None = None) -> dict[str, Any]:
    """Purge every departed record whose grace has expired
    (archive_grace tenants).  Idempotent; safe on a tick.
    Archive-forever tenants purge nothing, ever."""
    cfg = cfg or resolve_config(None)
    pol = resolve_career_policy(cfg, policy)
    ensure_state(state, tenant)
    moment = float(now if now is not None else time.time())
    if pol["departure_mode"] != "archive_grace":
        return {"ok": True, "tenant": tenant_id_of(tenant),
                "purged": [], "mode": pol["departure_mode"]}
    purged = []
    for key in list(state["members"]):
        record = state["members"][key]
        reg = record.get("registration") or {}
        grace = reg.get("grace_until")
        if reg.get("status") == "departed" and grace is not None \
                and float(grace) < moment:
            _purge(state, tenant, key, record, pol, moment,
                   "grace_expired")
            purged.append(key)
    return {"ok": True, "tenant": tenant_id_of(tenant),
            "purged": purged, "mode": pol["departure_mode"]}


# ── quickstart + menus ──────────────────────────────────────────

def quickstart(state: dict[str, Any], tenant: str, member: str,
               region: str = "", *,
               quest_book: QuestBook | None = None,
               cfg: dict[str, Any] | None = None,
               policy: dict[str, Any] | None = None,
               quest_policy: dict[str, Any] | None = None,
               now: float | None = None, op_id: str = "",
               credit: CreditFn | None = None) -> dict[str, Any]:
    """One-tap onboarding: register (state/region + welcome
    bonus) -> starter quest started with step 1 banked ->
    first-action button menu.  Idempotent: a second tap (or a
    replayed op_id) returns the same member, same quest, and
    pays nothing twice.  Without a ``quest_book`` the quest is
    generated as a preview and labelled not persisted."""
    cfg = cfg or resolve_config(None)
    moment = float(now if now is not None else time.time())
    reg = register_member(
        state, tenant, member, region, cfg=cfg, policy=policy,
        now=moment,
        op_id=f"{op_id}:register" if op_id else "",
        credit=credit)
    if not reg.get("ok"):
        # departed-in-grace is a return, not a dead end
        if reg.get("reason") == "departed_in_grace":
            back = return_member(
                state, tenant, member, cfg=cfg, policy=policy,
                now=moment,
                op_id=f"{op_id}:return" if op_id else "",
                credit=credit)
            if back.get("ok"):
                reg = {**back, "welcome_bonus": 0,
                       "returned": True}
            else:
                return back
        else:
            return reg
    region_name = (reg.get("registration") or {}).get("region", "")
    quest_result: dict[str, Any]
    if quest_book is not None:
        quest_kw = {"credit": credit} if credit is not None else {}
        quest_result = quest_book.start_starter(
            tenant, member, cfg=cfg, policy=quest_policy,
            region=region_name, now=moment,
            op_id=f"{op_id}:quest" if op_id else "", **quest_kw)
        quest_book.record_event(
            tenant, member, "registered", cfg=cfg,
            policy=quest_policy, now=moment,
            op_id=f"{op_id}:quest-registered" if op_id else "",
            **quest_kw)
        quest_result = quest_book.status(tenant, member)
        quest_persisted = True
    else:
        from .quests import generate_starter_quest
        quest = generate_starter_quest(
            tenant, member, cfg, region=region_name,
            policy=quest_policy, now=moment)
        quest["steps"][0]["progress"] = 1
        quest_result = {"ok": True, "starter": quest}
        quest_persisted = False
    ensure_state(state, tenant)
    pol = resolve_career_policy(cfg, policy)
    _, record = _member(state, member, pol)
    starter = quest_result.get("starter")
    menu = career_menu(record, starter=starter)
    return {"ok": True, "tenant": tenant_id_of(tenant),
            "member": canonical_member_key(member),
            "already": bool(reg.get("already")),
            "returned": bool(reg.get("returned")),
            "registration": reg.get("registration"),
            "citizen": reg.get("citizen"),
            "welcome_bonus": int(reg.get("welcome_bonus") or 0),
            "quest": starter, "quest_persisted": quest_persisted,
            "next_step": (starter or {}).get("current_step")
            if isinstance(starter, dict) else None,
            "menu": menu_payloads(menu)}


def career_menu(record: dict[str, Any] | None,
                starter: dict[str, Any] | None = None) -> Menu:
    """Career button menu (existing .menus model): register/
    quickstart when unregistered, return when departed, else
    shift/paycheck/promotion/quest/home with live amounts in
    the body.  <=10 actions for WA list + TG + numbered."""
    reg = (record or {}).get("registration")
    if not reg:
        return Menu(
            id="career_menu", title="🚀 Get started",
            body="Register in a state/region, claim your "
                 "welcome bonus, and start your first quest — "
                 "one tap.",
            actions=[
                MenuAction("quickstart", "🚀 Quickstart",
                           "arena_quickstart"),
                MenuAction("register", "🏛 Register",
                           "arena_register"),
                MenuAction("home", "⬅ Back", "arena_home"),
            ])
    if reg.get("status") != "active":
        grace = reg.get("grace_until")
        body = ("You're departed; your data is archived"
                + (" until grace ends." if grace else
                   " with no expiry.")
                + " Returning restores everything.")
        return Menu(
            id="career_menu", title="👋 Welcome back?",
            body=body,
            actions=[
                MenuAction("return", "↩ Return & restore",
                           "arena_return"),
                MenuAction("paycheck", "🧾 Claim paycheck",
                           "arena_paycheck"),
                MenuAction("home", "⬅ Back", "arena_home"),
            ])
    career = record["career"]
    job = _rank(record)
    level = _level(record)
    pending = career["pending_paycheck"]
    facts = _promotion_facts(record)
    lines = [
        f"{job['title']} · level {level['level']}/"
        f"{level['level_cap']} · {reg['region']}",
        f"Shifts: {career['shifts']} · pending paycheck: "
        f"{pending['net']} net ({pending['shifts']} shifts)",
    ]
    if facts["next"]:
        lines.append(
            f"Next: {facts['next']['title']} "
            f"({facts['blocked_by'] or 'ready'})")
    if starter:
        lines.append(
            f"Quest: {starter.get('title', 'Starter')} "
            f"{starter.get('steps_done', 0)}/"
            f"{starter.get('steps_total', 5)}")
    actions = [
        MenuAction("work", "💼 Work a shift", "arena_work",
                   phase="day"),
        MenuAction("work_all", "💼 Work all shifts",
                   "arena_paycheck", phase="day",
                   args=("work", "all")),
        MenuAction("paycheck", "🧾 Paycheck", "arena_paycheck"),
        MenuAction("promotion", "📈 Promotion", "arena_promotion"),
        MenuAction("quest", "🎯 Quests", "arena_quest"),
        MenuAction("jobs", "🪜 Job ladder", "arena_jobs",
                   phase="day"),
        MenuAction("depart", "👋 Depart", "arena_depart"),
        MenuAction("home", "⬅ Back", "arena_home"),
    ]
    return Menu(id="career_menu", title="💼 Career",
                body="\n".join(lines), actions=actions[:10])


class CareerBook:
    """Standalone multi-tenant careers department: one state
    slice per tenant, JSON-serialisable snapshot/restore.  The
    integrator may equally drive the module functions over its
    own tenant state and bind ``credit`` to the group economy."""

    def __init__(self, credit: CreditFn | None = None) -> None:
        self.credit = credit
        self._states: dict[str, dict[str, Any]] = {}

    def state(self, tenant: str) -> dict[str, Any]:
        tenant = tenant_id_of(tenant)
        return ensure_state(
            self._states.setdefault(tenant, {}), tenant)

    def snapshot(self) -> dict[str, Any]:
        return copy.deepcopy(self._states)

    def restore(self, snapshot: dict[str, Any]) -> None:
        self._states = copy.deepcopy(snapshot or {})

    def register(self, tenant, member, region="", **kw):
        kw.setdefault("credit", self.credit)
        return register_member(self.state(tenant), tenant, member,
                               region, **kw)

    def change_region(self, tenant, member, region, **kw):
        kw.setdefault("credit", self.credit)
        return change_region(self.state(tenant), tenant, member,
                             region, **kw)

    def work_shift(self, tenant, member, role="solo", **kw):
        kw.setdefault("credit", self.credit)
        return work_shift(self.state(tenant), tenant, member,
                          role, **kw)

    def work_batch(self, tenant, member, count="all",
                   role="solo", **kw):
        kw.setdefault("credit", self.credit)
        return work_batch(self.state(tenant), tenant, member,
                          count, role, **kw)

    def claim_paycheck(self, tenant, member, **kw):
        kw.setdefault("credit", self.credit)
        return claim_paycheck(self.state(tenant), tenant, member,
                              **kw)

    def status(self, tenant, member, **kw):
        return career_status(self.state(tenant), tenant, member,
                             **kw)

    def council_pool(self, tenant):
        """Reader door: this tenant's council pool (see
        :func:`council_pool_status`)."""
        return council_pool_status(self.state(tenant), tenant)

    def propose_council_spend(self, tenant, member, amount,
                              purpose, **kw):
        return propose_council_spend(
            self.state(tenant), tenant, member, amount,
            purpose, **kw)

    def approve_council_spend(self, tenant, member,
                              proposal_id, **kw):
        kw.setdefault("credit", self.credit)
        return approve_council_spend(
            self.state(tenant), tenant, member, proposal_id,
            **kw)

    def reject_council_spend(self, tenant, member,
                             proposal_id, **kw):
        return reject_council_spend(
            self.state(tenant), tenant, member, proposal_id,
            **kw)

    def promotion_status(self, tenant, member, **kw):
        return promotion_status(self.state(tenant), tenant,
                                member, **kw)

    def grant_cap_pass(self, tenant, member, count=1, **kw):
        kw.setdefault("credit", self.credit)
        return grant_cap_pass(self.state(tenant), tenant, member,
                              count, **kw)

    def use_cap_pass(self, tenant, member, **kw):
        kw.setdefault("credit", self.credit)
        return use_cap_pass(self.state(tenant), tenant, member,
                            **kw)

    def start_exam(self, tenant, member, **kw):
        kw.setdefault("credit", self.credit)
        return start_promotion_exam(self.state(tenant), tenant,
                                    member, **kw)

    def submit_exam(self, tenant, member, answers, **kw):
        kw.setdefault("credit", self.credit)
        return submit_promotion_exam(self.state(tenant), tenant,
                                     member, answers, **kw)

    def depart(self, tenant, member, **kw):
        kw.setdefault("credit", self.credit)
        return depart_member(self.state(tenant), tenant, member,
                             **kw)

    def return_member(self, tenant, member, **kw):
        kw.setdefault("credit", self.credit)
        return return_member(self.state(tenant), tenant, member,
                             **kw)

    def sweep(self, tenant, **kw):
        return departure_sweep(self.state(tenant), tenant, **kw)

    def quickstart(self, tenant, member, region="", **kw):
        kw.setdefault("credit", self.credit)
        return quickstart(self.state(tenant), tenant, member,
                          region, **kw)
