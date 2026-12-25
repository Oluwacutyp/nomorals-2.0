"""Arena quests department: starter quest, quickstart surface,
generated daily quests (wave 29, builder A).

living-world-class onboarding, surpassed on Devon's terms:

* **Starter quest** — a 5-step guided first session
  (register in a state/region -> check in -> work a shift ->
  deposit -> explore the world) with a completion bonus.  Every
  member gets a *generated variant*: guide, flavour, deposit
  target and rewards are drawn deterministically from a seed
  over (tenant, member, variant epoch), so the same member in
  the same room always sees the same quest, two rooms never
  share one, and tests can pin exact outcomes.  No LLM, no
  network, no wall-clock randomness.
* **Generated daily quests** — a fresh 3-step quest per
  tenant-local day, seeded the same way, from an event pool.
* **Event-driven progress** — the integrator feeds arena events
  (``registered``, ``checkin``, ``work_shift``, ``deposit``,
  ``explore``...) via :func:`record_event`; progress is banked
  even out of order, so a member who works before checking in
  is never punished for exploring.  Rewards are claimed by tap
  (button menu) or auto-claimed under tenant policy.
* **Exactly-once money** — same contract as the arena engine:
  every operation is receipt-idempotent under ``op_id`` (a retry
  replays the original result, ``duplicate=True``), every money
  leg carries a derived ``op_id`` into the injected ledger
  callable, and each step/bonus reward is structurally
  claimable once ever — resetting a quest cannot re-farm a
  claimed step.  With no ledger callable injected, legs land in
  an internal per-tenant ledger mirror so the department stands
  alone and is provable by running it.
* **Multi-tenant** — state is one slice per tenant (see
  :class:`QuestBook`); the integrator may instead pass its own
  tenant state dict to the module functions.  Tenant/member ids
  are opaque strings; nothing here assumes a platform, country
  or phone-number-shaped id.
* **Button menus** — quest menus are declared with the existing
  :mod:`.menus` model and rendered through its WhatsApp /
  Telegram / numbered-fallback renders, so button-less routes
  lose nothing.

The shared op-ledger primitives (:func:`run_receipt_op`,
:func:`menu_payloads`, :class:`Refuse`) live here and are reused
by :mod:`.careers`; both departments compose into the arena
without either editing shared files.  Registration, careers and
the composed quickstart live in :mod:`.careers`.
"""
from __future__ import annotations

import copy
import hashlib
import random
import time
from typing import Any, Callable

from ..community.group_economy import canonical_member_key
from ..community.tenancy import tenant_id_of
from .clock import local_date
from .config import resolve_config
from .menus import (Menu, MenuAction, render_numbered,
                    render_telegram, render_whatsapp)

__all__ = [
    "Refuse", "run_receipt_op", "menu_payloads", "ensure_state",
    "DEFAULT_QUEST_POLICY", "resolve_quest_policy",
    "STARTER_STEPS", "EVENT_ALIASES", "QUEST_COMMAND_INTENTS",
    "generate_starter_quest", "generate_daily_quest",
    "start_starter", "start_daily", "record_event",
    "claim_step", "claim_bonus", "reset_starter", "reroll_starter",
    "quest_status", "quest_menu", "QuestBook",
]

#: Ledger callable contract (the integrator binds the group
#: economy): ``credit(tenant, member, amount, reason, ref, now,
#: op_id)``.  It MUST dedupe by ``op_id`` (GroupEconomy does);
#: returning ``False`` refuses the leg and the whole operation.
CreditFn = Callable[..., Any]

DEFAULT_QUEST_POLICY: dict[str, Any] = {
    # Tap-to-claim by default (the button is the tutorial);
    # a tenant may auto-claim on completion instead.
    "auto_claim": False,
    "starter_bonus": 150,
    "daily_bonus": 60,
    "reward_mult": 1.0,
    # A member may reroll an untouched starter variant this many
    # times; claimed rewards are never re-rollable.
    "max_rerolls": 3,
}

#: Declared command intents for the integrator (same shape as
#: menus.COMMAND_INTENTS; wiring them is the integrator's wave).
QUEST_COMMAND_INTENTS: tuple[dict[str, Any], ...] = (
    {"name": "arena_quest", "aliases": ["quest", "quests"],
     "args": "[claim|daily|reset]", "phase": "any",
     "menu": "quest_menu",
     "blurb": "Starter/daily quest progress and claim buttons"},
    {"name": "arena_quickstart", "aliases": ["quickstart", "start2"],
     "args": "[region]", "phase": "any", "menu": "quest_menu",
     "blurb": "One-tap onboarding: register, welcome bonus, "
              "starter quest, first-shift menu"},
)

#: The 5 starter steps: event, base reward, title/hint pools.
#: ``{region}``/``{world}``/``{guide}``/``{target}`` are filled
#: from the tenant config + generated variant at generation time
#: and then frozen into the quest instance.
STARTER_STEPS: tuple[dict[str, Any], ...] = (
    {"id": "register", "event": "registered", "target": 1,
     "reward": 50,
     "titles": ("Become a {citizen} of {region}",
                "Plant your flag in {region}",
                "Sign the {region} register"),
     "hint": "Register and claim your welcome bonus."},
    {"id": "checkin", "event": "checkin", "target": 1,
     "reward": 40,
     "titles": ("First daily check-in",
                "Say good morning to {world}",
                "Start your streak"),
     "hint": "Tap Daily check-in; streaks pay every day."},
    {"id": "work", "event": "work_shift", "target": 1,
     "reward": 60,
     "titles": ("Work your first shift",
                "Clock in for the first time",
                "Earn your first paycheck"),
     "hint": "Daytime work pays clean money; promotions follow."},
    {"id": "deposit", "event": "deposit", "target": 100,
     "reward": 60,
     "titles": ("Bank {target} for safekeeping",
                "Move {target} into the vault",
                "Save {target} where robbers can't reach"),
     "hint": "Wallet cash can be robbed at night; the bank is safe."},
    {"id": "explore", "event": "explore", "target": 1,
     "reward": 50,
     "titles": ("Explore {world}",
                "See what {world} has to offer",
                "Take the grand tour"),
     "hint": "Visit the club, markets, season, government, "
             "passport office or the board game."},
)

#: Events that count as exploring for the final starter step.
EVENT_ALIASES: dict[str, str] = {
    "club": "explore", "markets": "explore", "season": "explore",
    "gov": "explore", "government": "explore",
    "passport": "explore", "board": "explore",
    "monopoly": "explore",  # pre-rename quest event (hidden)
    "nightlife": "explore", "wallet": "explore",
    "fun": "explore", "minigame": "explore",
    "fun_event": "explore", "coop": "explore",
    "duel": "explore", "claim": "explore",
    "festival": "explore", "chronicle": "explore",
    "world_map": "explore", "journey": "explore",
    "citizen": "registered", "register": "registered",
    "work": "work_shift", "shift": "work_shift",
    "daily_checkin": "checkin",
}

_GUIDES = ("Ada the Registrar", "Old Tomas", "Priya the Clerk",
           "Captain Noor", "Mama Zuri", "Felix the Fixer",
           "Sister June", "The Night Porter")
_STARTER_TITLES = ("First Steps in {world}", "New Blood",
                   "The {region} Welcome", "Day One",
                   "Keys to {world}", "Fresh Off the Bus")
_DAILY_POOL: tuple[dict[str, Any], ...] = (
    {"id": "d_checkin", "event": "checkin", "target": 1,
     "reward": 30, "title": "Check in today"},
    {"id": "d_work2", "event": "work_shift", "target": 2,
     "reward": 70, "title": "Work 2 shifts"},
    {"id": "d_deposit", "event": "deposit", "target": 150,
     "reward": 50, "title": "Bank 150"},
    {"id": "d_explore2", "event": "explore", "target": 2,
     "reward": 50, "title": "Explore 2 places"},
    {"id": "d_paycheck", "event": "paycheck_claimed", "target": 1,
     "reward": 40, "title": "Claim a paycheck"},
    {"id": "d_work1", "event": "work_shift", "target": 1,
     "reward": 40, "title": "Work a shift"},
)


class Refuse(Exception):
    """A named, member-facing refusal (engine ``_Refuse`` parity)."""

    def __init__(self, reason: str, **extra: Any) -> None:
        super().__init__(reason)
        self.reason = reason
        self.extra = extra


def resolve_quest_policy(cfg: dict[str, Any] | None = None,
                         overrides: dict[str, Any] | None = None,
                         ) -> dict[str, Any]:
    """Tenant policy: defaults <- cfg["quests"] <- overrides.
    Unknown keys / bad values raise ValueError naming the field,
    so a typo'd policy fails loudly instead of silently."""
    policy = dict(DEFAULT_QUEST_POLICY)
    for source in ((cfg or {}).get("quests"), overrides):
        if not source:
            continue
        if not isinstance(source, dict):
            raise ValueError("quest policy must be an object")
        for key, value in source.items():
            if key not in DEFAULT_QUEST_POLICY:
                raise ValueError(f"unknown quest policy key: {key}")
            policy[key] = value
    for key in ("starter_bonus", "daily_bonus", "max_rerolls"):
        if not isinstance(policy[key], int) or policy[key] < 0:
            raise ValueError(f"quest policy {key} must be int >= 0")
    if not (0 < float(policy["reward_mult"]) <= 100):
        raise ValueError("quest policy reward_mult out of range")
    policy["auto_claim"] = bool(policy["auto_claim"])
    return policy


def ensure_state(state: dict[str, Any], tenant: str) -> dict[str, Any]:
    """Stamp/verify a department state slice for one tenant.
    A slice stamped for another tenant is refused, never merged:
    cross-tenant bleed is the bug this guard exists to kill."""
    tenant = tenant_id_of(tenant)
    stamped = state.get("tenant")
    if stamped and stamped != tenant:
        raise Refuse("tenant_mismatch", tenant=tenant,
                     state_tenant=stamped)
    state["tenant"] = tenant
    state.setdefault("members", {})
    state.setdefault("receipts", {})
    state.setdefault("ledger", [])
    state.setdefault("audit", [])
    return state


def _audit(state: dict[str, Any], kind: str, actor: str,
           detail: str, now: float) -> None:
    state["audit"].append({"kind": kind, "actor": actor,
                           "detail": str(detail)[:300], "at": now})
    state["audit"] = state["audit"][-1000:]


def run_receipt_op(state: dict[str, Any], tenant: str, member: str,
                   op_id: str, now: float | None,
                   fn: Callable[[float, Callable[..., None]],
                                dict[str, Any]],
                   *, credit: CreditFn | None = None,
                   action: str = "") -> dict[str, Any]:
    """One serialized, receipt-idempotent department operation.

    ``fn(moment, leg)`` mutates ``state`` and pays money only
    through ``leg(amount, reason, ref, suffix)``; each leg gets
    derived op_id ``<base_op>:<suffix>`` into the injected
    ledger (or the internal ledger mirror).  A refusal or ledger
    failure restores the pre-op state wholesale — no half-applied
    transitions.  Replaying ``op_id`` returns the stored receipt
    with ``duplicate=True``; reusing it for a different member or
    action is an ``op_id_conflict``, never a wrong replay.
    Refusals are receipted too (engine parity): a genuinely new
    attempt carries a new op_id.
    """
    tenant = tenant_id_of(tenant)
    ensure_state(state, tenant)
    key = canonical_member_key(member)
    if not key:
        return {"ok": False, "reason": "bad_member"}
    moment = float(now if now is not None else time.time())
    base_op = str(op_id or "")
    fingerprint = f"{action}:{key}"
    if base_op and base_op in state["receipts"]:
        stored = state["receipts"][base_op]
        if stored.get("_fp") not in (None, fingerprint):
            return {"ok": False, "reason": "op_id_conflict",
                    "op_id": base_op}
        replay = copy.deepcopy(
            {k: v for k, v in stored.items() if k != "_fp"})
        replay["duplicate"] = True
        return replay
    if not base_op:
        base_op = "auto:" + hashlib.sha256(
            f"{tenant}|{fingerprint}|{moment}|"
            f"{len(state['receipts'])}".encode()).hexdigest()[:24]
    snapshot = copy.deepcopy(state)

    def leg(amount: int, reason: str, ref: str, suffix: str) -> None:
        amount = int(amount)
        if amount <= 0:
            return
        leg_op = f"{base_op}:{suffix}"
        if any(e.get("op_id") == leg_op for e in state["ledger"]):
            return  # mirror already settled this leg
        if credit is not None:
            outcome = credit(tenant, key, amount, reason, ref,
                             moment, leg_op)
            if outcome is False:
                raise Refuse("ledger_refused", ref=ref)
        state["ledger"].append({
            "op_id": leg_op, "tenant": tenant, "member": key,
            "amount": amount, "reason": reason, "ref": ref,
            "at": moment, "external": credit is not None})
        state["ledger"] = state["ledger"][-5000:]

    try:
        result = fn(moment, leg)
    except Refuse as refuse:
        state.clear(); state.update(snapshot)
        result = {"ok": False, "reason": refuse.reason,
                  **refuse.extra}
    except Exception as exc:  # ledger/transport failure: no trace
        state.clear(); state.update(snapshot)
        result = {"ok": False, "reason": "ledger_error",
                  "detail": f"{type(exc).__name__}: {exc}"[:200]}
    result.setdefault("ok", True)
    result.setdefault("tenant", tenant)
    result.setdefault("member", key)
    if op_id:
        state["receipts"][str(op_id)] = {
            **copy.deepcopy(result), "_fp": fingerprint}
        while len(state["receipts"]) > 2000:
            state["receipts"].pop(next(iter(state["receipts"])))
    return result


def menu_payloads(menu: Menu, bound: Any = None) -> dict[str, Any]:
    """One menu, every surface: numbered text always, WhatsApp
    buttons/list, Telegram inline keyboard (existing renders)."""
    return {"menu_id": menu.id, "title": menu.title,
            "actions": menu.action_ids(),
            "numbered": render_numbered(menu),
            "whatsapp": render_whatsapp(menu, bound=bound),
            "telegram": render_telegram(menu, bound=bound)}


# ── generation (deterministic, seeded) ──────────────────────────

def _rng(*parts: Any) -> random.Random:
    seed = hashlib.sha256(
        "|".join(str(p) for p in parts).encode()).hexdigest()
    return random.Random(seed)


def _jitter(rng: random.Random, base: int, mult: float) -> int:
    scaled = base * mult * rng.uniform(0.8, 1.25)
    return max(5, int(round(scaled / 5.0)) * 5)


def generate_starter_quest(tenant: str, member: str,
                           cfg: dict[str, Any] | None = None,
                           *, region: str = "", epoch: int = 0,
                           policy: dict[str, Any] | None = None,
                           now: float = 0.0) -> dict[str, Any]:
    """The member's starter-quest variant, generated purely from
    (tenant, member, epoch): same inputs, same quest, forever.
    Rewards/targets/flavour vary per member and per room."""
    cfg = cfg or resolve_config(None)
    pol = resolve_quest_policy(cfg, policy)
    key = canonical_member_key(member)
    rng = _rng("starter", tenant_id_of(tenant), key, epoch)
    theme = cfg.get("theme") or {}
    fill = {"world": theme.get("world_name", "The Arena"),
            "citizen": theme.get("citizen_name", "citizen"),
            "region": region or "your state",
            "guide": rng.choice(_GUIDES)}
    steps = []
    for spec in STARTER_STEPS:
        target = int(spec["target"])
        if spec["id"] == "deposit":
            target = rng.choice((50, 75, 100, 100, 150, 200))
        title = rng.choice(spec["titles"]).format(
            target=target, **fill)
        steps.append({
            "id": spec["id"], "event": spec["event"],
            "title": title, "hint": spec["hint"],
            "target": target, "progress": 0,
            "reward": _jitter(rng, int(spec["reward"]),
                              float(pol["reward_mult"])),
            "claimed": False, "completed_at": None})
    return {
        "id": "starter", "kind": "starter", "epoch": int(epoch),
        "seed": hashlib.sha256(
            f"starter|{tenant}|{key}|{epoch}".encode()
        ).hexdigest()[:16],
        "title": rng.choice(_STARTER_TITLES).format(**fill),
        "guide": fill["guide"], "region": region,
        "status": "active", "created_at": float(now),
        "steps": steps,
        "bonus": _jitter(rng, int(pol["starter_bonus"]),
                         float(pol["reward_mult"])),
        "bonus_claimed": False, "completed_at": None,
    }


def generate_daily_quest(tenant: str, member: str, day: str,
                         cfg: dict[str, Any] | None = None,
                         *, policy: dict[str, Any] | None = None,
                         now: float = 0.0) -> dict[str, Any]:
    """A 3-step daily quest for one tenant-local day, seeded by
    (tenant, member, day): regenerating it is a no-op."""
    cfg = cfg or resolve_config(None)
    pol = resolve_quest_policy(cfg, policy)
    key = canonical_member_key(member)
    rng = _rng("daily", tenant_id_of(tenant), key, day)
    picked = rng.sample(list(_DAILY_POOL), 3)
    steps = [{
        "id": s["id"], "event": s["event"], "title": s["title"],
        "hint": "", "target": int(s["target"]), "progress": 0,
        "reward": _jitter(rng, int(s["reward"]),
                          float(pol["reward_mult"])),
        "claimed": False, "completed_at": None} for s in picked]
    return {
        "id": f"daily:{day}", "kind": "daily", "day": day,
        "seed": hashlib.sha256(
            f"daily|{tenant}|{key}|{day}".encode()).hexdigest()[:16],
        "title": f"Daily quests — {day}", "guide": "",
        "status": "active", "created_at": float(now),
        "steps": steps,
        "bonus": _jitter(rng, int(pol["daily_bonus"]),
                         float(pol["reward_mult"])),
        "bonus_claimed": False, "completed_at": None,
    }


# ── member quest state ──────────────────────────────────────────

def _member(state: dict[str, Any], member: str) -> tuple[str, dict]:
    key = canonical_member_key(member)
    if not key:
        raise Refuse("bad_member")
    record = state["members"].setdefault(key, {
        "quests": {}, "claimed_steps": [], "variant_epoch": 0,
        "rerolls": 0})
    record.setdefault("quests", {})
    record.setdefault("claimed_steps", [])
    record.setdefault("variant_epoch", 0)
    record.setdefault("rerolls", 0)
    return key, record


def _public(quest: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(quest)
    steps = out["steps"]
    out["steps_done"] = sum(1 for s in steps
                            if s["progress"] >= s["target"])
    out["steps_total"] = len(steps)
    current = next((s for s in steps
                    if s["progress"] < s["target"]), None)
    out["current_step"] = current["id"] if current else None
    out["claimable"] = [s["id"] for s in steps
                        if s["progress"] >= s["target"]
                        and not s["claimed"]]
    out["bonus_claimable"] = bool(
        all(s["claimed"] for s in steps)
        and not out["bonus_claimed"])
    return out


def _settle_claims(state: dict[str, Any], key: str,
                   record: dict[str, Any], quest: dict[str, Any],
                   leg: Callable[..., None], moment: float,
                   *, only_step: str = "") -> dict[str, Any]:
    """Pay every claimable step (or one named step) + the
    completion bonus when the last step lands.  Structural
    exactly-once: a step id in ``claimed_steps`` never pays
    again, across resets/rerolls/replays."""
    paid: list[dict[str, Any]] = []
    total = 0
    for step in quest["steps"]:
        if only_step and step["id"] != only_step:
            continue
        if step["claimed"] or step["progress"] < step["target"]:
            continue
        claim_key = f"{quest['kind']}:{step['id']}" \
            if quest["kind"] == "starter" \
            else f"{quest['id']}:{step['id']}"
        if claim_key in record["claimed_steps"]:
            step["claimed"] = True  # settled in a prior life
            continue
        leg(step["reward"], f"quest step: {step['title']}",
            f"arena:quest:{quest['kind']}:{step['id']}",
            f"quest:{quest['id']}:{step['id']}")
        step["claimed"] = True
        record["claimed_steps"].append(claim_key)
        paid.append({"step": step["id"], "reward": step["reward"]})
        total += int(step["reward"])
    bonus_paid = 0
    if all(s["claimed"] for s in quest["steps"]) \
            and not quest["bonus_claimed"]:
        bonus_key = f"{quest['kind']}:bonus" \
            if quest["kind"] == "starter" else f"{quest['id']}:bonus"
        if bonus_key not in record["claimed_steps"]:
            leg(quest["bonus"], f"quest complete: {quest['title']}",
                f"arena:quest:{quest['kind']}:bonus",
                f"quest:{quest['id']}:bonus")
            record["claimed_steps"].append(bonus_key)
            bonus_paid = int(quest["bonus"])
            total += bonus_paid
        quest["bonus_claimed"] = True
        quest["status"] = "completed"
        quest["completed_at"] = moment
    if paid or bonus_paid:
        _audit(state, "quest_claim", key,
               f"quest={quest['id']} paid={total}", moment)
    return {"paid": paid, "bonus_paid": bonus_paid, "total": total}


# ── operations ──────────────────────────────────────────────────

def start_starter(state: dict[str, Any], tenant: str, member: str,
                  *, cfg: dict[str, Any] | None = None,
                  policy: dict[str, Any] | None = None,
                  region: str = "", now: float | None = None,
                  op_id: str = "",
                  credit: CreditFn | None = None) -> dict[str, Any]:
    """Start (or return) the member's starter quest.  Starting
    twice is the same quest; a completed starter stays completed."""
    cfg = cfg or resolve_config(None)

    def fn(moment, leg):
        key, record = _member(state, member)
        quest = record["quests"].get("starter")
        already = quest is not None
        if quest is None:
            quest = generate_starter_quest(
                tenant, key, cfg, region=region,
                epoch=int(record["variant_epoch"]), policy=policy,
                now=moment)
            record["quests"]["starter"] = quest
            _audit(state, "quest_start", key,
                   f"starter epoch={quest['epoch']}", moment)
        return {"ok": True, "already": already,
                "quest": _public(quest),
                "menu": menu_payloads(quest_menu(quest))}
    return run_receipt_op(state, tenant, member, op_id, now, fn,
                          credit=credit, action="quest_start")


def start_daily(state: dict[str, Any], tenant: str, member: str,
                *, cfg: dict[str, Any] | None = None,
                policy: dict[str, Any] | None = None,
                now: float | None = None, op_id: str = "",
                credit: CreditFn | None = None) -> dict[str, Any]:
    """Today's generated daily quest (tenant-local day bucket)."""
    cfg = cfg or resolve_config(None)

    def fn(moment, leg):
        key, record = _member(state, member)
        day = local_date(cfg.get("timezone") or "UTC", moment)
        qid = f"daily:{day}"
        quest = record["quests"].get(qid)
        already = quest is not None
        if quest is None:
            quest = generate_daily_quest(
                tenant, key, day, cfg, policy=policy, now=moment)
            record["quests"][qid] = quest
            # bound history: keep starter + last 14 dailies
            dailies = sorted(q for q in record["quests"]
                             if q.startswith("daily:"))
            for old in dailies[:-14]:
                record["quests"].pop(old, None)
        return {"ok": True, "already": already, "day": day,
                "quest": _public(quest),
                "menu": menu_payloads(quest_menu(quest))}
    return run_receipt_op(state, tenant, member, op_id, now, fn,
                          credit=credit, action="quest_daily")


def record_event(state: dict[str, Any], tenant: str, member: str,
                 event: str, *, amount: int = 1,
                 cfg: dict[str, Any] | None = None,
                 policy: dict[str, Any] | None = None,
                 now: float | None = None, op_id: str = "",
                 credit: CreditFn | None = None) -> dict[str, Any]:
    """Feed one arena event into every active quest.  Progress
    banks out of order; deposit-style steps take ``amount``.
    Under ``auto_claim`` policy, completions pay immediately."""
    cfg = cfg or resolve_config(None)
    pol = resolve_quest_policy(cfg, policy)
    canonical = EVENT_ALIASES.get(str(event).strip().lower(),
                                  str(event).strip().lower())

    def fn(moment, leg):
        key, record = _member(state, member)
        advanced, completed, settlements = [], [], []
        for quest in record["quests"].values():
            if quest["status"] != "active":
                continue
            touched = False
            for step in quest["steps"]:
                if step["event"] != canonical \
                        or step["progress"] >= step["target"]:
                    continue
                step["progress"] = min(
                    int(step["target"]),
                    int(step["progress"]) + max(1, int(amount)))
                touched = True
                advanced.append({"quest": quest["id"],
                                 "step": step["id"],
                                 "progress": step["progress"],
                                 "target": step["target"]})
                if step["progress"] >= step["target"]:
                    step["completed_at"] = moment
                    completed.append({"quest": quest["id"],
                                      "step": step["id"],
                                      "reward": step["reward"]})
            if touched and pol["auto_claim"]:
                settlements.append({
                    "quest": quest["id"],
                    **_settle_claims(state, key, record, quest,
                                     leg, moment)})
        return {"ok": True, "event": canonical,
                "advanced": advanced, "completed": completed,
                "settlements": settlements,
                "quests": [_public(q) for q in
                           record["quests"].values()
                           if q["status"] == "active"]}
    return run_receipt_op(state, tenant, member, op_id, now, fn,
                          credit=credit, action="quest_event")


def claim_step(state: dict[str, Any], tenant: str, member: str,
               quest_id: str = "starter", step_id: str = "",
               *, cfg: dict[str, Any] | None = None,
               now: float | None = None, op_id: str = "",
               credit: CreditFn | None = None) -> dict[str, Any]:
    """Claim one completed step's reward (default: all claimable
    in the quest).  The completion bonus rides the last claim.
    Claiming nothing is a named refusal, never a silent zero."""
    def fn(moment, leg):
        key, record = _member(state, member)
        quest = record["quests"].get(quest_id)
        if quest is None:
            raise Refuse("no_quest", quest=quest_id)
        if step_id:
            step = next((s for s in quest["steps"]
                         if s["id"] == step_id), None)
            if step is None:
                raise Refuse("unknown_step", step=step_id)
            if step["claimed"]:
                raise Refuse("already_claimed", step=step_id)
            if step["progress"] < step["target"]:
                raise Refuse("step_incomplete", step=step_id,
                             progress=step["progress"],
                             target=step["target"])
        settled = _settle_claims(state, key, record, quest, leg,
                                 moment, only_step=step_id)
        if not settled["paid"] and not settled["bonus_paid"]:
            raise Refuse("nothing_to_claim", quest=quest_id)
        return {"ok": True, **settled, "quest": _public(quest),
                "menu": menu_payloads(quest_menu(quest))}
    return run_receipt_op(state, tenant, member, op_id, now, fn,
                          credit=credit, action="quest_claim")


def claim_bonus(state: dict[str, Any], tenant: str, member: str,
                quest_id: str = "starter", *,
                now: float | None = None, op_id: str = "",
                credit: CreditFn | None = None) -> dict[str, Any]:
    """Claim the completion bonus once every step is claimed
    (normally it rides the last step claim automatically)."""
    def fn(moment, leg):
        key, record = _member(state, member)
        quest = record["quests"].get(quest_id)
        if quest is None:
            raise Refuse("no_quest", quest=quest_id)
        if quest["bonus_claimed"]:
            raise Refuse("already_claimed", quest=quest_id)
        if not all(s["claimed"] for s in quest["steps"]):
            raise Refuse("steps_unclaimed", quest=quest_id,
                         claimable=_public(quest)["claimable"])
        settled = _settle_claims(state, key, record, quest, leg,
                                 moment)
        return {"ok": True, **settled, "quest": _public(quest)}
    return run_receipt_op(state, tenant, member, op_id, now, fn,
                          credit=credit, action="quest_bonus")


def reset_starter(state: dict[str, Any], tenant: str, member: str,
                  *, cfg: dict[str, Any] | None = None,
                  policy: dict[str, Any] | None = None,
                  region: str = "", now: float | None = None,
                  op_id: str = "",
                  credit: CreditFn | None = None) -> dict[str, Any]:
    """Restart starter progress (e.g. after a long absence).
    Claimed step/bonus rewards are remembered forever and never
    pay twice; unclaimed progress simply starts over."""
    cfg = cfg or resolve_config(None)

    def fn(moment, leg):
        key, record = _member(state, member)
        quest = generate_starter_quest(
            tenant, key, cfg, region=region,
            epoch=int(record["variant_epoch"]), policy=policy,
            now=moment)
        for step in quest["steps"]:
            if f"starter:{step['id']}" in record["claimed_steps"]:
                step["progress"] = step["target"]
                step["claimed"] = True
        if "starter:bonus" in record["claimed_steps"]:
            quest["bonus_claimed"] = True
            quest["status"] = "completed"
        record["quests"]["starter"] = quest
        _audit(state, "quest_reset", key, "starter", moment)
        return {"ok": True, "quest": _public(quest),
                "menu": menu_payloads(quest_menu(quest))}
    return run_receipt_op(state, tenant, member, op_id, now, fn,
                          credit=credit, action="quest_reset")


def reroll_starter(state: dict[str, Any], tenant: str, member: str,
                   *, cfg: dict[str, Any] | None = None,
                   policy: dict[str, Any] | None = None,
                   region: str = "", now: float | None = None,
                   op_id: str = "",
                   credit: CreditFn | None = None) -> dict[str, Any]:
    """Draw a new generated variant of an untouched starter
    quest (bounded by policy ``max_rerolls``).  Once any step is
    claimed the variant is locked — no reward shopping."""
    cfg = cfg or resolve_config(None)
    pol = resolve_quest_policy(cfg, policy)

    def fn(moment, leg):
        key, record = _member(state, member)
        quest = record["quests"].get("starter")
        if quest is not None and any(
                s["claimed"] for s in quest["steps"]):
            raise Refuse("variant_locked",
                         detail="a step is already claimed")
        if int(record["rerolls"]) >= int(pol["max_rerolls"]):
            raise Refuse("reroll_limit",
                         max_rerolls=int(pol["max_rerolls"]))
        record["rerolls"] = int(record["rerolls"]) + 1
        record["variant_epoch"] = int(record["variant_epoch"]) + 1
        quest = generate_starter_quest(
            tenant, key, cfg, region=region,
            epoch=int(record["variant_epoch"]), policy=policy,
            now=moment)
        record["quests"]["starter"] = quest
        _audit(state, "quest_reroll", key,
               f"epoch={quest['epoch']}", moment)
        return {"ok": True, "quest": _public(quest),
                "rerolls_left": int(pol["max_rerolls"])
                - int(record["rerolls"]),
                "menu": menu_payloads(quest_menu(quest))}
    return run_receipt_op(state, tenant, member, op_id, now, fn,
                          credit=credit, action="quest_reroll")


def quest_status(state: dict[str, Any], tenant: str, member: str,
                 *, now: float | None = None) -> dict[str, Any]:
    """Read-only status + menu payloads (no receipt, no writes
    beyond member-record materialisation in the caller's slice)."""
    ensure_state(state, tenant)
    key, record = _member(state, member)
    quests = [_public(q) for q in record["quests"].values()]
    starter = next((q for q in quests if q["id"] == "starter"),
                   None)
    menu = quest_menu(record["quests"].get("starter"))
    return {"ok": True, "tenant": tenant_id_of(tenant),
            "member": key, "quests": quests, "starter": starter,
            "menu": menu_payloads(menu)}


def quest_menu(quest: dict[str, Any] | None) -> Menu:
    """The quest button menu (existing .menus model): claim when
    something is claimable, the current step's own command as
    the next action, daily quest, back home.  <=10 actions so
    WhatsApp list + Telegram keyboard + numbered all carry it."""
    if quest is None:
        body = "No starter quest yet — one tap starts it."
        actions = [
            MenuAction("quest_start", "🎯 Start starter quest",
                       "arena_quest"),
            MenuAction("quickstart", "🚀 Quickstart",
                       "arena_quickstart"),
            MenuAction("home", "⬅ Back", "arena_home"),
        ]
        return Menu(id="quest_menu", title="🎯 Quests", body=body,
                    actions=actions)
    pub = _public(quest)
    lines = [f"{quest['title']} — {pub['steps_done']}/"
             f"{pub['steps_total']} steps"]
    if quest.get("guide"):
        lines.append(f"Guide: {quest['guide']}")
    for step in quest["steps"]:
        mark = "✅" if step["claimed"] else (
            "🎁" if step["progress"] >= step["target"] else "⬜")
        lines.append(f"{mark} {step['title']} "
                     f"({step['progress']}/{step['target']}) "
                     f"— {step['reward']}")
    if not quest["bonus_claimed"]:
        lines.append(f"🏆 Completion bonus: {quest['bonus']}")
    actions: list[MenuAction] = []
    if pub["claimable"] or pub["bonus_claimable"]:
        actions.append(MenuAction(
            "quest_claim", "🎁 Claim reward", "arena_quest"))
    current = next((s for s in quest["steps"]
                    if s["progress"] < s["target"]), None)
    if current is not None:
        nxt = {"registered": ("quickstart", "🚀 Register",
                              "arena_quickstart"),
               "checkin": ("checkin", "✅ Daily check-in",
                           "arena_checkin"),
               "work_shift": ("work", "💼 Work a shift",
                              "arena_work"),
               "deposit": ("deposit", "🏦 Deposit",
                           "arena_deposit"),
               "explore": ("home", "🗺 Explore", "arena_home"),
               }.get(current["event"],
                     ("quest_daily", "📅 Daily quest",
                      "arena_quest"))
        if nxt[0] not in [a.id for a in actions]:
            actions.append(MenuAction(nxt[0], nxt[1], nxt[2],
                                      hint=current["hint"]))
    if not any(a.id == "quest_daily" for a in actions):
        actions.append(MenuAction("quest_daily", "📅 Daily quest",
                                  "arena_quest"))
    if not any(a.id == "home" for a in actions):
        actions.append(MenuAction("home", "⬅ Back", "arena_home"))
    return Menu(id="quest_menu", title="🎯 Quests",
                body="\n".join(lines), actions=actions[:10])


class QuestBook:
    """Standalone multi-tenant quest department: one state slice
    per tenant, JSON-serialisable snapshot/restore.  The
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

    def start_starter(self, tenant, member, **kw):
        kw.setdefault("credit", self.credit)
        return start_starter(self.state(tenant), tenant, member, **kw)

    def start_daily(self, tenant, member, **kw):
        kw.setdefault("credit", self.credit)
        return start_daily(self.state(tenant), tenant, member, **kw)

    def record_event(self, tenant, member, event, **kw):
        kw.setdefault("credit", self.credit)
        return record_event(self.state(tenant), tenant, member,
                            event, **kw)

    def claim_step(self, tenant, member, **kw):
        kw.setdefault("credit", self.credit)
        return claim_step(self.state(tenant), tenant, member, **kw)

    def claim_bonus(self, tenant, member, **kw):
        kw.setdefault("credit", self.credit)
        return claim_bonus(self.state(tenant), tenant, member, **kw)

    def reset_starter(self, tenant, member, **kw):
        kw.setdefault("credit", self.credit)
        return reset_starter(self.state(tenant), tenant, member, **kw)

    def reroll_starter(self, tenant, member, **kw):
        kw.setdefault("credit", self.credit)
        return reroll_starter(self.state(tenant), tenant, member, **kw)

    def status(self, tenant, member, **kw):
        return quest_status(self.state(tenant), tenant, member, **kw)
