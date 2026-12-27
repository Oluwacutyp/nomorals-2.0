"""Arena tick hooks + canonical economy binding (wave 30, B;
Life Sim bound wave 34).

Wave 29 built the Empire departments (combat, justice, vaults,
careers/quests, land, markets, casino, world) as standalone
systems, each naming the same two integrator seams: (1) call its
``advance``/sweep from the arena tick, (2) bind its money to the
canonical group-economy ledger instead of its standalone purse.
This module is that binding, in one place:

* **One money supply, no double mint.**  Every department is
  constructed over the arena's own :class:`GroupEconomy` and data
  dir.  Departments that take injected callables (quests/careers
  ``credit``, markets/casino ``ledger``+``balance_fn``, world
  debit/credit/balance) get adapters from :class:`EconomyBinding`
  that namespace every leg's ``op_id`` per department
  (``arena:<dept>:<op>``) so an op id minted by one department can
  never collide with another's in the shared ledger, and refuse
  legs with an empty ``op_id`` — an un-deduped leg is exactly how
  a retry double-mints, so it never reaches the ledger.  Earn-type
  credits (quest/career rewards) ride ``award`` (verified member,
  group earn caps); house debits ride ``contribute_treasury``;
  payouts ride ``wager_credit`` — the same legs the engine itself
  uses, so there is one monetary policy, not nine.

* **Tick integration.**  :func:`run_department_ticks` advances
  boss/clash (combat), jail (justice), bunker (vaults),
  departure (careers sweep over the arena-state slice) and the
  leveraged-BTC liquidation sweep (economy-gaps: the engine's
  ``check_btc_liquidations`` named itself the tick hook but no
  tick ever called it, so a crossed position only liquidated
  when its owner happened to open/close/view) for one
  tenant, each in its own receipt-idempotent transaction with an
  op id derived from the tick's base op.  The engine tick runs
  these hooks first, then its living/season/governance core, then
  the world season reset when the core closed a season — so a
  duplicate firing (same slot/op, any later clock) replays every
  receipt and advances/mints/notifies nothing twice, while a
  crash between hooks and core still completes on retry: hooks
  replay, core runs.  One department's failure is isolated and
  reported in ``hook_errors``; it never blocks the rest of the
  world, and it is never silent.

* **No state churn for unused departments.**  Justice/vaults only
  advance when their state file exists (a tenant that never used
  the jail/bunker gets no justice.json minted by the tick), and
  empty advances write no audit entry (see justice/vaults).

Departments are cached per (data_dir, economy) so the in-memory
departments (markets/casino/quests/careers) are singletons for a
store — constructing a second set would fork their state and
their receipts, which is a double-mint vector of its own.

Fake transport only in tests; no network anywhere in this module.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ..community.group_economy import GroupEconomy, canonical_member_key
from ..community.tenancy import tenant_id_of

__all__ = [
    "EconomyBinding", "claim_and_pay", "ArenaDepartments",
    "build_departments",
    "departments_for", "run_department_ticks",
    "world_season_reset_hook", "career_slice", "quest_slice",
    "tick_base_op",
    # wave 33: Life Sim snapshot persist seam
    "life_snapshot_path", "load_life_snapshot",
    "save_life_snapshot",
    # wave 51: Championship snapshot persist + hooks seam
    "tournament_snapshot_path", "load_tournament_snapshot",
    "save_tournament_snapshot", "publish_tournament_hooks",
    "saga_brief_for",
    # wave 54: Carnival + Guilds snapshot/hooks seams
    "carnival_snapshot_path", "load_carnival_snapshot",
    "save_carnival_snapshot", "publish_carnival_hooks",
    "guild_snapshot_path", "load_guild_snapshot",
    "save_guild_snapshot", "publish_guild_hooks",
    # wave 56: Living Seasonal snapshot/hooks seams
    "seasonal_snapshot_path", "load_seasonal_snapshot",
    "save_seasonal_snapshot", "publish_seasonal_hooks",
]


def _namespaced(dept: str, op_id: Any) -> str:
    """Ledger op id for one department leg, or "" when the caller
    supplied none (the binding refuses those legs)."""
    op = str(op_id or "").strip()
    if not op:
        return ""
    prefix = f"arena:{dept}:"
    return op if op.startswith(prefix) else prefix + op


class EconomyBinding:
    """Canonical-ledger adapters for every department money seam.

    All legs are exactly-once: the ledger dedupes by ``op_id``,
    the binding namespaces op ids per department so collisions
    across departments cannot alias two different legs onto one
    receipt, and a leg without an op id is refused (``False``)
    rather than minted un-deduped.
    """

    def __init__(self, economy: GroupEconomy):
        self.economy = economy

    # ── reads ────────────────────────────────────────────────────
    def balance(self, tenant: str, member: str) -> int:
        return int(self.economy.balance(
            tenant, canonical_member_key(member)))

    def treasury_balance(self, tenant: str) -> int:
        return int(self.economy.treasury_balance(tenant))

    def _ensure_verified(self, tenant: str, key: str) -> None:
        if not self.economy.is_verified(tenant, key):
            self.economy.verify_member(tenant, key)

    # ── earn credits: quests / careers ───────────────────────────
    def credit_earn(self, tenant: str, member: str, amount: int,
                    reason: str, ref: str, now: float,
                    op_id: str) -> bool:
        """``CreditFn`` contract (quests.run_receipt_op): reward
        legs ride ``award`` — verified member, group earn caps,
        receipt on retry.  ``False`` refuses the whole operation
        (the department rolls back), never a silent half-pay."""
        amount = int(amount)
        if amount <= 0:
            return True
        op = _namespaced("earn", op_id)
        key = canonical_member_key(member)
        if not op or not key or \
                self.economy.is_pseudo_member(key):
            return False
        self._ensure_verified(tenant, key)
        return self.economy.award(
            tenant, key, amount, str(reason or "arena reward"),
            ref=str(ref or "arena"), now=float(now),
            op_id=op) is not None

    # ── living-day claim payout (wave 40) ────────────────────────
    def pay_claim(self, claim: dict[str, Any]) -> dict[str, Any]:
        """Pay one ClaimLedger spec into the canonical economy.

        Exactly-once across the two ledgers: the claim record
        already exists (pending) before this runs, the award
        rides ``arena:claim:<key>`` — the op id GroupEconomy
        dedupes on, returning the original receipt on retry —
        and the caller marks the claim paid only on a receipt.
        Crash before the award: replay pays. Crash after the
        award, before the mark: replay gets the same receipt,
        balance moves once. Earn-cap refusal is ``pending``,
        never a lost claim and never a silent mint around the
        group's own cap.
        """
        tenant = str(claim.get("tenant") or "")
        key = canonical_member_key(claim.get("member") or "")
        coins = int(claim.get("coins") or 0)
        op = str(claim.get("payout_op_id")
                 or f"arena:claim:{claim.get('key') or ''}")
        if not tenant or not key or coins <= 0 \
                or self.economy.is_pseudo_member(key):
            return {"ok": False, "payout_status": "pending",
                    "reason": "bad_claim",
                    "detail": "claim needs tenant, real member, "
                              "positive coins",
                    "payout_op_id": op}
        self._ensure_verified(tenant, key)
        entry = self.economy.award(
            tenant, key, coins,
            f"arena living-day claim {claim.get('day') or ''} "
            f"{claim.get('title') or ''}".strip(),
            ref="arena:claim", op_id=op)
        if entry is None:
            return {"ok": False, "payout_status": "pending",
                    "reason": "earn_cap",
                    "detail": "group earn cap reached; claim "
                              "stays reserved and retryable",
                    "payout_op_id": op,
                    "balance": self.balance(tenant, key)}
        return {"ok": True, "payout_status": "paid",
                "payout_op_id": op, "coins": coins,
                "balance": self.balance(tenant, key),
                "receipt_op_id": getattr(entry, "op_id", op)}

    # ── signed-delta ledger: markets / casino ────────────────────
    def ledger_delta(self, dept: str) -> Callable[..., bool]:
        """``ledger(tenant, member, delta, op_id, reason)`` for
        markets/casino: debits land in the treasury (the house),
        credits are wager payouts — engine monetary policy."""
        def ledger(tenant: str, member: str, delta: int,
                   op_id: str, reason: str = "") -> bool:
            delta = int(delta)
            if delta == 0:
                return True
            op = _namespaced(dept, op_id)
            key = canonical_member_key(member)
            if not op or not key or \
                    self.economy.is_pseudo_member(key):
                return False
            self._ensure_verified(tenant, key)
            if delta < 0:
                return bool(self.economy.contribute_treasury(
                    tenant, key, -delta, op_id=op))
            return self.economy.wager_credit(
                tenant, key, delta,
                str(reason or f"arena {dept} payout"),
                ref=f"arena:{dept}", op_id=op) is not None
        return ledger

    # ── world debit/credit/balance ───────────────────────────────
    def world_hooks(self) -> dict[str, Callable[..., Any]]:
        """World's injected hooks, namespaced + op-id-guarded
        (supersedes ``world.economy_hooks`` for production: that
        adapter passes caller op ids through un-namespaced and
        would mint on an empty op id)."""
        def debit(tenant, member, amount, op_id, reason=""):
            amount = int(amount)
            if amount <= 0:
                return True
            op = _namespaced("world", op_id)
            key = canonical_member_key(member)
            if not op or not key or \
                    self.economy.is_pseudo_member(key):
                return False
            self._ensure_verified(tenant, key)
            return bool(self.economy.contribute_treasury(
                tenant, key, amount, op_id=op))

        def credit(tenant, member, amount, op_id, reason=""):
            amount = int(amount)
            if amount <= 0:
                return True
            op = _namespaced("world", op_id)
            key = canonical_member_key(member)
            if not op or not key or \
                    self.economy.is_pseudo_member(key):
                return False
            self._ensure_verified(tenant, key)
            return self.economy.wager_credit(
                tenant, key, amount,
                str(reason or "arena world payout"),
                ref="arena:world", op_id=op) is not None

        return {"debit": debit, "credit": credit,
                "balance": self.balance}


def claim_and_pay(arena: Any, ledger: Any, tenant: str,
                  member: str, *, day: Any = None
                  ) -> dict[str, Any]:
    """Claim today's living-day reward AND pay it, exactly once.

    The one composition the command surface calls: ClaimLedger
    reserves (or replays) the spec, EconomyBinding pays it into
    the arena's canonical GroupEconomy, the ledger marks the
    verdict. A replay of an already-paid claim pays nothing
    again; a replay of a pending claim retries the same op id.
    An arena without an economy (frozen fake) keeps the wave-39
    spec-only behaviour and says ``payout_status="unbound"``.
    """
    result = ledger.claim(tenant, member, day=day)
    if not result.get("ok"):
        return result
    claim = dict(result["claim"])
    economy = getattr(arena, "economy", None)
    if economy is None:
        return {**result, "payout_status": "unbound",
                "plain": result.get("plain", "") +
                " (payout unbound: no economy on this arena)"}
    if claim.get("payout_status") == "paid":
        balance = EconomyBinding(economy).balance(
            claim["tenant"], claim["member"])
        return {**result, "payout_status": "paid",
                "balance": balance,
                "plain": f"🎁 Already claimed and paid today: "
                         f"{claim['coins']} coins "
                         f"(balance {balance})."}
    payout = EconomyBinding(economy).pay_claim(claim)
    marked = ledger.mark_payout(
        claim["key"], status=payout["payout_status"],
        balance_after=payout.get("balance"),
        reason=payout.get("reason", ""))
    if marked.get("ok"):
        claim = marked["claim"]
    if payout["ok"]:
        plain = (f"🎁 Claimed {claim['coins']} coins — "
                 f"{claim['title']}. Paid into your wallet "
                 f"(balance {payout['balance']}).")
    else:
        plain = (f"🎁 Claim reserved: {claim['coins']} coins — "
                 f"{claim['title']}. Payout pending "
                 f"({payout.get('reason')}); it pays on retry, "
                 f"never twice.")
    return {**result, "claim": claim,
            "payout_status": payout["payout_status"],
            "payout_op_id": payout["payout_op_id"],
            "balance": payout.get("balance"),
            "plain": plain}


@dataclass
class ArenaDepartments:
    """Every wave-29 department, bound to one arena store."""

    arena: Any
    binding: EconomyBinding
    combat: Any
    justice: Any
    vaults: Any
    land: Any
    world: Any
    markets: Any
    casino: Any
    quests: Any
    careers: Any
    # wave 33/34: Life Sim department, bound to the arena's
    # canonical GroupEconomy ledger (wave 34): cash = wallet,
    # savings = bank vault, system/till/escrow = lagos:* ledger
    # accounts, no standalone purse in its snapshot state.
    life: Any = None
    # wave 51: Championship department, bound to the arena's
    # canonical GroupEconomy ledger (entry/backing/prizes are
    # ledger moves member<->cup:escrow<->treasury; sponsor seed
    # treasury-funded only, no fake mint into the real supply).
    tournament: Any = None
    # wave 54: Carnival grounds + Guild hall, both bound to
    # the arena's canonical GroupEconomy ledger (pass/stakes/
    # prizes member<->carnival:escrow<->treasury; guild money
    # member<->guild:<id>:treasury/guild:escrow<->treasury;
    # sponsor/NPC seeding treasury-funded only, no fake mint
    # into the real supply).
    carnival: Any = None
    guilds: Any = None
    # wave 56: Living Seasonal grounds.  The grounds move
    # no money themselves (points/stages/hidden honours are
    # their own book); the hub posts reward legs through
    # the canonical ledger, treasury-funded, exactly once.
    seasonal: Any = None

    def binding_report(self) -> dict[str, Any]:
        """Proof every department shares the one ledger/store and
        none kept a standalone purse.  Machine-checkable so a
        future constructor change that reintroduces a second
        money supply fails a test, not a member's balance."""
        economy = self.arena.economy
        data_dir = Path(self.arena.data_dir)
        return {
            "economy_shared": all(
                getattr(dept, "economy", None) is economy
                for dept in (self.justice, self.vaults, self.land)),
            "data_dir_shared": all(
                Path(dept.data_dir) == data_dir
                for dept in (self.justice, self.vaults, self.land,
                             self.world)),
            "combat_over_arena": self.combat.arena is self.arena,
            "quests_credit_bound": self.quests.credit is not None,
            "careers_credit_bound": self.careers.credit is not None,
            "markets_ledger_bound":
                self.markets._ledger is not None
                and self.markets._balance_fn is not None,
            "casino_ledger_bound":
                self.casino._ledger is not None
                and self.casino._balance_fn is not None,
            "world_hooks_bound":
                self.world._debit is not None
                and self.world._credit is not None
                and self.world._balance is not None,
            "life_bound": self.life is not None,
            # wave 34 canonical-ledger binding proof: the same
            # GroupEconomy instance, and no tenant state carries
            # a standalone accounts/minted purse.
            "life_economy_shared":
                self.life is not None
                and getattr(self.life, "economy", None) is economy,
            "life_no_standalone_purse":
                self.life is not None
                and all("accounts" not in st and "minted" not in st
                        for st in self.life.snapshot().values()
                        if isinstance(st, dict)),
            # snapshot seam wired (path/recovery detail rides
            # life_snapshot_path / life.snapshot_recovery)
            "life_snapshot_seam": self.life is not None,
            # wave 51 canonical-ledger binding proof
            "tournament_bound": self.tournament is not None,
            "tournament_economy_shared":
                self.tournament is not None
                and getattr(self.tournament, "economy", None)
                is economy,
            "tournament_snapshot_seam":
                self.tournament is not None,
            # wave 54 canonical-ledger binding proof
            "carnival_bound": self.carnival is not None,
            "carnival_economy_shared":
                self.carnival is not None
                and getattr(self.carnival, "economy", None)
                is economy,
            "carnival_snapshot_seam":
                self.carnival is not None,
            "guilds_bound": self.guilds is not None,
            "guilds_economy_shared":
                self.guilds is not None
                and getattr(self.guilds, "economy", None)
                is economy,
            "guilds_snapshot_seam": self.guilds is not None,
            # wave 56: seasonal grounds bound + snapshot seam;
            # no standalone purse exists to share (hub posts
            # reward legs on the canonical ledger)
            "seasonal_bound": self.seasonal is not None,
            "seasonal_snapshot_seam":
                self.seasonal is not None,
            "seasonal_no_standalone_purse":
                self.seasonal is not None
                and not hasattr(self.seasonal, "economy"),
        }


# ── Life Sim snapshot persist seam (wave 33) ──────────────────
# One file beside the other department state
# (``_departments/life_sim.json``), atomic tmp+replace, written
# after every life dispatch (hub) and every life tick advance
# (here) so command and tick surfaces share ONE state + receipts.
# A corrupt snapshot is never silently overwritten: it is moved
# aside (timestamped) and the recovery is named on the instance
# (``snapshot_recovery``) and in ``binding_report``.

def life_snapshot_path(data_dir: Any) -> Path:
    return Path(data_dir) / "_departments" / "life_sim.json"


def load_life_snapshot(life: Any, data_dir: Any) -> bool:
    """Restore ``life`` from its snapshot file.  True = restored,
    False = no file yet (fresh world, nothing minted)."""
    path = life_snapshot_path(data_dir)
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        # Pre-rename snapshot file: read legacy; the next save
        # migrates state to life_sim.json.
        legacy = path.with_name("lagos_life.json")
        try:
            raw = legacy.read_text(encoding="utf-8")
            path = legacy
        except OSError:
            return False
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("snapshot is not an object")
    except ValueError as exc:
        aside = path.with_name(
            f"{path.stem}.corrupt-{int(time.time())}.json")
        try:
            os.replace(path, aside)
        except OSError:
            aside = path
        life.snapshot_recovery = {
            "reason": f"{type(exc).__name__}: {exc}"[:200],
            "moved_to": str(aside)}
        return False
    life.restore(data)
    return True


def save_life_snapshot(life: Any, data_dir: Any) -> Path:
    """Persist ``life.snapshot()`` atomically beside arena state."""
    path = life_snapshot_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(life.snapshot()), encoding="utf-8")
    os.replace(tmp, path)
    return path


# ── Championship snapshot persist seam (wave 51) ─────────────
# One TournamentHall per arena store, persisted beside the
# other department state (``_departments/tournament.json``),
# atomic tmp+replace, written after every tournament dispatch
# (hub) and every tournament tick advance (here) so command
# and tick surfaces share ONE state + receipts.  Receipt menu
# renders are stripped (the hub re-renders on replay).  A
# corrupt snapshot is moved aside, never silently overwritten,
# and the recovery is named on the instance.

def tournament_snapshot_path(data_dir: Any) -> Path:
    return Path(data_dir) / "_departments" / "tournament.json"


def load_tournament_snapshot(hall: Any, data_dir: Any) -> bool:
    path = tournament_snapshot_path(data_dir)
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return False
    try:
        data = json.loads(raw)
        state = data.get("state") if isinstance(data, dict) \
            else None
        if not isinstance(state, dict):
            raise ValueError("snapshot has no state object")
    except ValueError as exc:
        aside = path.with_name(
            f"{path.stem}.corrupt-{int(time.time())}.json")
        try:
            os.replace(path, aside)
        except OSError:
            aside = path
        hall.snapshot_recovery = {
            "reason": f"{type(exc).__name__}: {exc}"[:200],
            "moved_to": str(aside)}
        return False
    hall.state = state
    hall.state.setdefault("version", 1)
    hall.state.setdefault("tenants", {})
    hall.state.setdefault("minted", 0)
    hall.state.setdefault("burned", 0)
    return True


def save_tournament_snapshot(hall: Any, data_dir: Any) -> Path:
    import copy as _copy
    state = _copy.deepcopy(hall.state)
    for tenant in (state.get("tenants") or {}).values():
        for receipt in (tenant.get("receipts")
                        or {}).values():
            if isinstance(receipt, dict):
                for key in ("whatsapp", "telegram",
                            "numbered", "actions", "menu",
                            "discord", "web", "surfaces",
                            "plain", "proof"):
                    receipt.pop(key, None)
    path = tournament_snapshot_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"state": state}),
                   encoding="utf-8")
    os.replace(tmp, path)
    return path


def _build_tournament(arena: Any) -> Any:
    """TournamentHall over the arena store, bound to the
    arena's canonical GroupEconomy ledger (wave 51)."""
    from .tournament import TournamentHall
    hall = TournamentHall(economy=arena.economy)
    load_tournament_snapshot(hall, arena.data_dir)
    return hall


# ── Carnival / Guilds snapshot persist seams (wave 54) ───────
# One CarnivalGrounds + one GuildHall per arena store,
# persisted beside the other department state
# (``_departments/carnival.json`` / ``guilds.json``), atomic
# tmp+replace, written after every carnival/guild dispatch
# (hub) and every tick advance (here) so command and tick
# surfaces share ONE state + receipts.  Receipt menu renders
# and pending-hook queues are stripped (the hub re-renders
# on replay; hooks already published).  A corrupt snapshot
# is moved aside, never silently overwritten, and the
# recovery is named on the instance.

def _department_snapshot_path(data_dir: Any,
                              name: str) -> Path:
    return Path(data_dir) / "_departments" / f"{name}.json"


def _load_department_snapshot(dept: Any, data_dir: Any,
                              name: str) -> bool:
    path = _department_snapshot_path(data_dir, name)
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return False
    try:
        data = json.loads(raw)
        state = data.get("state") if isinstance(data, dict) \
            else None
        if not isinstance(state, dict):
            raise ValueError("snapshot has no state object")
    except ValueError as exc:
        aside = path.with_name(
            f"{path.stem}.corrupt-{int(time.time())}.json")
        try:
            os.replace(path, aside)
        except OSError:
            aside = path
        dept.snapshot_recovery = {
            "reason": f"{type(exc).__name__}: {exc}"[:200],
            "moved_to": str(aside)}
        return False
    dept.state = state
    dept.state.setdefault("version", 1)
    dept.state.setdefault("tenants", {})
    dept.state.setdefault("minted", 0)
    dept.state.setdefault("burned", 0)
    return True


def _save_department_snapshot(dept: Any, data_dir: Any,
                              name: str) -> Path:
    import copy as _copy
    state = _copy.deepcopy(dept.state)
    for tenant in (state.get("tenants") or {}).values():
        if isinstance(tenant, dict):
            tenant.pop("_pending_legs", None)
            tenant.pop("_pending_hooks", None)
        for receipt in (tenant.get("receipts")
                        or {}).values():
            if isinstance(receipt, dict):
                for key in ("whatsapp", "telegram",
                            "numbered", "actions", "menu"):
                    receipt.pop(key, None)
    path = _department_snapshot_path(data_dir, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"state": state}),
                   encoding="utf-8")
    os.replace(tmp, path)
    return path


def carnival_snapshot_path(data_dir: Any) -> Path:
    return _department_snapshot_path(data_dir, "carnival")


def load_carnival_snapshot(grounds: Any,
                           data_dir: Any) -> bool:
    return _load_department_snapshot(
        grounds, data_dir, "carnival")


def save_carnival_snapshot(grounds: Any,
                           data_dir: Any) -> Path:
    return _save_department_snapshot(
        grounds, data_dir, "carnival")


def _build_carnival(arena: Any) -> Any:
    """CarnivalGrounds over the arena store, bound to the
    arena's canonical GroupEconomy ledger (wave 54)."""
    from .carnival import CarnivalGrounds
    grounds = CarnivalGrounds(economy=arena.economy)
    load_carnival_snapshot(grounds, arena.data_dir)
    return grounds


def guild_snapshot_path(data_dir: Any) -> Path:
    return _department_snapshot_path(data_dir, "guilds")


def load_guild_snapshot(hall: Any, data_dir: Any) -> bool:
    return _load_department_snapshot(hall, data_dir, "guilds")


def save_guild_snapshot(hall: Any, data_dir: Any) -> Path:
    return _save_department_snapshot(hall, data_dir, "guilds")


def _build_guilds(arena: Any) -> Any:
    """GuildHall over the arena store, bound to the arena's
    canonical GroupEconomy ledger (wave 54)."""
    from .guilds import GuildHall
    hall = GuildHall(economy=arena.economy)
    load_guild_snapshot(hall, arena.data_dir)
    return hall


def seasonal_snapshot_path(data_dir: Any) -> Path:
    return _department_snapshot_path(data_dir, "seasonal")


def load_seasonal_snapshot(grounds: Any,
                           data_dir: Any) -> bool:
    return _load_department_snapshot(
        grounds, data_dir, "seasonal")


def save_seasonal_snapshot(grounds: Any,
                           data_dir: Any) -> Path:
    return _save_department_snapshot(
        grounds, data_dir, "seasonal")


def _build_seasonal(arena: Any) -> Any:
    """SeasonalGrounds over the arena store (wave 56).
    Pure book (points/stages/hidden honours); reward legs
    post through the canonical ledger in the hub."""
    from .seasonal import SeasonalGrounds
    grounds = SeasonalGrounds()
    load_seasonal_snapshot(grounds, arena.data_dir)
    return grounds


_SAGA_DEPARTMENTS = ("quests", "markets", "governance",
                     "news", "nightlife", "justice", "land",
                     "careers")


def saga_brief_for(arena: Any, tenant: str) -> dict[str, Any]:
    """The open saga chapter's brief (any department) for the
    championship genesis bend, or {} when no chapter is open.
    Read-only peek at arena state; never mints a saga slice."""
    try:
        state = arena._load(tenant)  # noqa: SLF001 - peek
    except Exception:  # noqa: BLE001 - no brief, named upstream
        return {}
    if not isinstance(state.get("saga"), dict):
        return {}
    from .wave46_saga import saga_department_brief
    for dept in _SAGA_DEPARTMENTS:
        brief = saga_department_brief(state, dept)
        if brief.get("active"):
            return brief
    return {}


#: Hook kinds that also notify the room (major transitions);
#: every hook publishes into living news, match-by-match
#: detail stays news-only so the room is never spammed.
_TOURNAMENT_NOTIFY_KINDS = frozenset({
    "tournament_open", "tournament_seeded",
    "tournament_champion", "tournament_cancelled"})


def _publish_department_hooks(
        arena: Any, tenant: str,
        hooks: list[dict[str, Any]], *, now: float,
        base_op: str, source: str, prefix: str,
        notify_kinds: frozenset, icon: str,
        default_kind: str) -> dict[str, Any]:
    """Publish department hooks into the living news feed
    (exactly once per hook id, inside the arena's receipt-
    idempotent ``_run``) and return group notify intents for
    the major transitions (ledger-deduped by event_key at
    delivery).  Saga pressure rides the news item; nothing
    here sends."""
    rows = [h for h in (hooks or []) if isinstance(h, dict)
            and h.get("headline")]
    if not rows:
        return {"published": 0, "notify": []}
    tenant = tenant_id_of(tenant)

    def fn(state, cfg, moment, _base_op):
        from .clock import local_date
        living = state.get("living")
        published = 0
        if isinstance(living, dict) and isinstance(
                living.get("news"), list):
            day = local_date(cfg.get("timezone") or "UTC",
                             moment)
            seen = {n.get("fingerprint")
                    for n in living["news"]
                    if isinstance(n, dict)}
            for hook in rows:
                fp = prefix + str(hook.get("id") or "")
                if fp in seen:
                    continue
                seen.add(fp)
                living["news"].append({
                    "id": "news-" + fp[len(prefix):][:16],
                    "day": day,
                    "headline": str(hook["headline"])[:120],
                    "body": str(hook["headline"])[:500],
                    "kind": str(hook.get("kind")
                                or default_kind),
                    "actors": [], "faction": None,
                    "region": "",
                    "source": source,
                    "department": str(
                        hook.get("department") or ""),
                    "saga_pressure": str(
                        hook.get("saga_pressure") or ""),
                    "novelty": 1.0, "fingerprint": fp})
                published += 1
            living["news"] = living["news"][-120:]
            stats = living.get("stats")
            if isinstance(stats, dict) and published:
                stats["news_published"] = int(
                    stats.get("news_published") or 0) + published
        return {"ok": True, "published": published}

    result = arena._run(  # noqa: SLF001 - receipt seam
        tenant, f"{base_op}:{source}-news", now, fn)
    notify = [{
        "member": "group", "kind": str(h.get("kind")),
        "text": icon + " " + str(h["headline"]),
        "event_key": f"arena:{prefix}{h.get('id')}"}
        for h in rows
        if h.get("kind") in notify_kinds]
    return {"published": int(result.get("published") or 0)
            if not result.get("duplicate") else 0,
            "duplicate": bool(result.get("duplicate")),
            "notify": [] if result.get("duplicate")
            else notify}


def publish_tournament_hooks(arena: Any, tenant: str,
                             hooks: list[dict[str, Any]], *,
                             now: float,
                             base_op: str) -> dict[str, Any]:
    """Championship hooks -> living news + major notify
    (wave 51; generic publisher, cup fingerprints kept)."""
    return _publish_department_hooks(
        arena, tenant, hooks, now=now, base_op=base_op,
        source="tournament", prefix="cup:",
        notify_kinds=_TOURNAMENT_NOTIFY_KINDS, icon="🏆",
        default_kind="tournament")


#: Carnival hook kinds that also notify the room; slot
#: detail stays news-only so the room is never spammed.
_CARNIVAL_NOTIFY_KINDS = frozenset({
    "carnival_open", "carnival_finale", "carnival_cancel"})


def publish_carnival_hooks(arena: Any, tenant: str,
                           hooks: list[dict[str, Any]], *,
                           now: float,
                           base_op: str) -> dict[str, Any]:
    """Carnival hooks -> living news + major notify
    (wave 54)."""
    return _publish_department_hooks(
        arena, tenant, hooks, now=now, base_op=base_op,
        source="carnival", prefix="carnival:",
        notify_kinds=_CARNIVAL_NOTIFY_KINDS, icon="🎪",
        default_kind="carnival")


#: Guild hook kinds that also notify the room; joins and
#: pact detail stay news-only.
_GUILD_NOTIFY_KINDS = frozenset({
    "guild_founded", "guild_disbanded", "war_declared",
    "war_settled", "quest_done"})


def publish_guild_hooks(arena: Any, tenant: str,
                        hooks: list[dict[str, Any]], *,
                        now: float,
                        base_op: str) -> dict[str, Any]:
    """Guild hooks -> living news + major notify (wave 54)."""
    return _publish_department_hooks(
        arena, tenant, hooks, now=now, base_op=base_op,
        source="guilds", prefix="guild:",
        notify_kinds=_GUILD_NOTIFY_KINDS, icon="⚜",
        default_kind="guilds")


#: Seasonal hook kinds that also notify the room; joins and
#: random detail stay news-only so the room is never spammed.
_SEASONAL_NOTIFY_KINDS = frozenset({
    "observance_live", "hidden_achievement",
    "stage_advancement", "title_advancement"})


def publish_seasonal_hooks(arena: Any, tenant: str,
                           hooks: list[dict[str, Any]], *,
                           now: float,
                           base_op: str) -> dict[str, Any]:
    """Seasonal hooks -> living news + major notify
    (wave 56)."""
    return _publish_department_hooks(
        arena, tenant, hooks, now=now, base_op=base_op,
        source="seasonal", prefix="seasonal:",
        notify_kinds=_SEASONAL_NOTIFY_KINDS, icon="🎉",
        default_kind="seasonal")


def _new_hooks(dept: Any, tenant: str,
               before_ids: set) -> list[dict[str, Any]]:
    """Hooks a department minted since ``before_ids`` was
    captured (diff by hook id; the department's own capped
    hook log is the record, results may or may not carry
    them)."""
    tenant_state = (getattr(dept, "state", {})
                    .get("tenants") or {}).get(str(tenant)) \
        or {}
    return [h for h in tenant_state.get("hooks") or []
            if isinstance(h, dict)
            and h.get("id") not in before_ids]


def _hook_ids(dept: Any, tenant: str) -> set:
    tenant_state = (getattr(dept, "state", {})
                    .get("tenants") or {}).get(str(tenant)) \
        or {}
    return {h.get("id")
            for h in tenant_state.get("hooks") or []
            if isinstance(h, dict)}


_DEPARTMENTS: dict[tuple[str, int], ArenaDepartments] = {}
_DEPARTMENTS_LOCK = threading.Lock()


def _build_life(arena: Any) -> Any:
    """LifeSim over the arena store, bound to the arena's
    canonical GroupEconomy ledger (wave 34 — no standalone
    purse; a legacy purse in the snapshot migrates into the
    ledger on restore, exactly once).  Tenant config applied
    per dispatch/tick (preset/regions/timezone/theme/life_sim
    policy from the tenant's own arena config)."""
    from .life_sim import LifeSim
    life = LifeSim(economy=arena.economy)
    load_life_snapshot(life, arena.data_dir)
    return life


def build_departments(arena: Any) -> ArenaDepartments:
    """Construct (once per store) every department bound to the
    arena's economy + data dir.  Cached: the in-memory
    departments' state/receipts must never fork."""
    key = (str(Path(arena.data_dir)), id(arena.economy))
    with _DEPARTMENTS_LOCK:
        cached = _DEPARTMENTS.get(key)
        if cached is not None and cached.arena is arena:
            return cached
        from .careers import CareerBook
        from .casino import CasinoEngine
        from .combat import CombatDepartment
        from .justice import Justice
        from .land import LandOffice
        from .markets import MarketEngine
        from .quests import QuestBook
        from .vaults import Vaults
        from .world import World

        binding = EconomyBinding(arena.economy)
        hooks = binding.world_hooks()
        departments = ArenaDepartments(
            arena=arena,
            binding=binding,
            combat=CombatDepartment(arena),
            justice=Justice(economy=arena.economy,
                            data_dir=arena.data_dir),
            vaults=Vaults(economy=arena.economy,
                          data_dir=arena.data_dir),
            land=LandOffice(
                economy=arena.economy, data_dir=arena.data_dir,
                # live arena config + clean-money view, read-only
                config_provider=lambda t: arena.config(t),
                clean_balance_hook=lambda t, m:
                    arena.wallet(t, m).get("clean", 0)),
            world=World(arena.data_dir, debit=hooks["debit"],
                        credit=hooks["credit"],
                        balance=hooks["balance"]),
            markets=MarketEngine(
                ledger=binding.ledger_delta("markets"),
                balance_fn=binding.balance),
            casino=CasinoEngine(
                ledger=binding.ledger_delta("casino"),
                balance_fn=binding.balance),
            quests=QuestBook(credit=binding.credit_earn),
            careers=CareerBook(credit=binding.credit_earn),
            life=_build_life(arena),
            tournament=_build_tournament(arena),
            carnival=_build_carnival(arena),
            guilds=_build_guilds(arena),
            seasonal=_build_seasonal(arena),
        )
        _DEPARTMENTS[key] = departments
        return departments


#: Readable alias for call sites that resolve rather than build.
departments_for = build_departments


def tick_base_op(tenant: str, op_id: str = "",
                 slot: int | None = None) -> str:
    """The tick's identity for derived hook op ids: the caller's
    op id, else the scheduler slot identity (same derivation as
    scheduling.run_tick_batch), else a fresh manual-tick id."""
    # Slot is the canonical tick identity; op_id is only a
    # delivery id. Preferring op_id let a backstop firing of an
    # already-claimed slot (new op_id) rerun department hooks.
    if slot is not None:
        digest = hashlib.sha256(
            str(tenant).encode()).hexdigest()[:12]
        return f"arena-tick:{digest}:{int(slot)}"
    if op_id:
        return str(op_id)
    return f"arena-tick:manual:{time.time_ns()}"


def career_slice(state: dict[str, Any],
                 tenant: str) -> dict[str, Any]:
    """The careers department slice inside arena state (combat
    precedent: ``state["combat"]``).  Command wiring drives the
    careers module functions over this slice inside ``Arena._run``
    with ``binding.credit_earn``; the tick sweeps departures from
    the same slice, so there is one record of who departed."""
    from .quests import ensure_state
    return ensure_state(state.setdefault("careers", {}), tenant)


def quest_slice(state: dict[str, Any],
                tenant: str) -> dict[str, Any]:
    """The quests department slice inside arena state."""
    from .quests import ensure_state
    return ensure_state(state.setdefault("quests", {}), tenant)


def _normalize_events(department: str,
                      raw: list[Any]) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for event in raw or []:
        if isinstance(event, dict):
            events.append({"department": department, **event})
        else:
            text = str(event)
            events.append({
                "department": department,
                "kind": text.split(":", 1)[0],
                "detail": text})
    return events


def _fresh(result: dict[str, Any]) -> bool:
    """A hook result contributes events/notify only when it is
    not a receipt replay — the first firing already reported."""
    return not result.get("duplicate")


def run_department_ticks(arena: Any, tenant: str, *,
                         now: float, base_op: str
                         ) -> dict[str, Any]:
    """Advance boss/clash, jail, bunker, Life Sim and departure
    for one
    tenant.  Each hook is receipt-idempotent under
    ``<base_op>:<hook>``; failures are isolated per department
    and named in ``errors`` (the tick still advances the rest).
    """
    tenant = tenant_id_of(tenant)
    departments = build_departments(arena)
    events: list[dict[str, Any]] = []
    notify: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    hooks: dict[str, dict[str, Any]] = {}

    def run(name: str, fn: Callable[[], dict[str, Any]]) -> None:
        try:
            result = fn() or {}
        except Exception as exc:  # noqa: BLE001 - isolate dept
            errors[name] = f"{type(exc).__name__}: {exc}"[:300]
            hooks[name] = {"ok": False, "error": errors[name]}
            return
        hooks[name] = {
            "ok": bool(result.get("ok", True)),
            "duplicate": bool(result.get("duplicate")),
            "events": len(result.get("events") or []),
            "notify": len(result.get("notify") or []),
        }
        if result.get("skipped"):
            hooks[name]["skipped"] = result["skipped"]
        if not _fresh(result):
            hooks[name]["events"] = 0
            hooks[name]["notify"] = 0
            return
        events.extend(_normalize_events(
            name, result.get("events") or []))
        notify.extend(result.get("notify") or [])
        if result.get("purged"):
            events.append({
                "department": name, "kind": "departure_purged",
                "purged": list(result["purged"]),
                "mode": result.get("mode")})

    # boss/clash: expiry, threat strikes, personnel prune,
    # day-seeded pressure spawns (combat.advance)
    run("combat", lambda: departments.combat.advance(
        tenant, now=now, op_id=f"{base_op}:combat",
        spawn_pressure=True))
    # jail: sentence expiry, bail forfeit, decree/SLA advance —
    # only when the tenant ever used justice (no file minted)
    if departments.justice._path(tenant).exists():
        run("justice", lambda: departments.justice.advance(
            tenant, now=now, op_id=f"{base_op}:justice"))
    else:
        hooks["justice"] = {"ok": True, "skipped": "no_state",
                            "events": 0, "notify": 0}
    # bunker: airlock/shelter/reservation, wire settlement, yield
    if departments.vaults._path(tenant).exists():
        run("vaults", lambda: departments.vaults.advance(
            tenant, now=now, op_id=f"{base_op}:vaults"))
    else:
        hooks["vaults"] = {"ok": True, "skipped": "no_state",
                           "events": 0, "notify": 0}
    # Life Sim (wave 33): daily settlement (rent/interest/
    # wages/trading/routes/drift/spoilage/wear/term expiry) via
    # LifeSim.advance — day-bucketed + receipt-idempotent under
    # <base_op>:life, snapshot persisted after.  Only for tenants
    # that ever entered the life world: the tick mints no life
    # state (and no world float) for a room that never played.
    life = getattr(departments, "life", None)
    if life is None or not life.has_tenant(tenant):
        hooks["life"] = {"ok": True, "skipped": "no_state",
                         "events": 0, "notify": 0}
    else:
        def life_tick() -> dict[str, Any]:
            cfg = (arena.config(tenant).get("config")
                   if hasattr(arena, "config") else None)
            if isinstance(cfg, dict) and cfg:
                life.set_config(tenant, cfg)
            result = dict(life.advance(
                tenant, now=now, op_id=f"{base_op}:life"))
            if not result.get("duplicate"):
                save_life_snapshot(life, arena.data_dir)
            settled = result.get("settled_days") or []
            result["events"] = ([{
                "kind": "life_settled", "settled_days": settled,
                "rent": result.get("rent"),
                "evictions": result.get("evictions"),
                "interest": result.get("interest"),
                "wages": result.get("wages")}] if settled
                and not result.get("duplicate") else [])
            result.setdefault("notify", [])
            return result
        run("life", life_tick)
    # departure: grace-expired purge over the arena-state careers
    # slice AND the bound CareerBook slice (either wiring the
    # command surface uses; the sweep is idempotent, purging a
    # record from one slice can never re-purge it from the other)
    def departure() -> dict[str, Any]:
        from .careers import departure_sweep

        def fn(state, cfg, moment, _base_op):
            swept = departure_sweep(
                career_slice(state, tenant), tenant,
                cfg=cfg, now=moment)
            return {"ok": True, "events": [],
                    "notify": [], "purged": swept["purged"],
                    "mode": swept["mode"]}
        result = arena._run(
            tenant, f"{base_op}:departure", now, fn)
        if _fresh(result):
            book = departments.careers.sweep(tenant, now=now)
            extra = [m for m in book.get("purged") or []
                     if m not in result.get("purged", [])]
            if extra:
                result = {**result,
                          "purged": list(result.get("purged") or [])
                          + extra}
        return result
    run("departure", departure)
    # BTC liquidation (economy-gaps): sweep crossed leveraged
    # positions on the tick, not only on owner interaction.
    # Guarded on open positions (no quote fetch, no state churn
    # for a tenant that never traded BTC); receipt-idempotent
    # under <base_op>:btc-liquidations, and the engine's settle
    # legs derive from the position id alone, so a duplicate
    # tick / crash-retry can never pay a liquidation twice.  A
    # stale/unavailable quote is a named skip, never a
    # liquidation on a stale price and never a tick failure:
    # the refusal is not receipted, so the next tick retries.
    def btc_liquidations() -> dict[str, Any]:
        count_fn = getattr(arena, "btc_position_count", None)
        check = getattr(arena, "check_btc_liquidations", None)
        if count_fn is None or check is None:
            return {"ok": True, "skipped": "no_btc_desk",
                    "events": [], "notify": []}
        if not int(count_fn(tenant, now=now) or 0):
            return {"ok": True, "skipped": "no_positions",
                    "events": [], "notify": []}
        result = dict(check(
            tenant, now=now,
            op_id=f"{base_op}:btc-liquidations") or {})
        if not result.get("ok"):
            return {"ok": True,
                    "skipped": str(result.get("reason")
                                   or "btc_quote_refused"),
                    "events": [], "notify": []}
        liquidated = result.get("liquidated") or []
        return {
            "ok": True,
            "duplicate": bool(result.get("duplicate")),
            "events": [{
                "kind": "btc_liquidation",
                "position_id": row.get("position_id")
                or (row.get("position") or {}).get("id"),
                "side": row.get("side"),
                "payout": row.get("payout"),
                "liquidated": True,
            } for row in liquidated if isinstance(row, dict)],
            "notify": list(result.get("notify") or []),
            "count": len(liquidated),
        }
    run("btc_liquidations", btc_liquidations)
    # Championship (wave 51): advance the tenant's season on
    # schedule (close registration, play due rounds, finish,
    # rest, open next), persist the hall, publish hooks into
    # living news + group notify.  State-guarded exactly-once
    # in the hall; news publish is receipt-idempotent under
    # <base_op>:tournament-news.  Only for tenants that ever
    # entered the hall: the tick mints no championship (and no
    # sponsor leg) for a room that never played.
    hall = getattr(departments, "tournament", None)
    if hall is None or not hall.has_tenant(tenant):
        hooks["tournament"] = {"ok": True,
                               "skipped": "no_state",
                               "events": 0, "notify": 0}
    else:
        def tournament_tick() -> dict[str, Any]:
            cfg = (arena.config(tenant).get("config")
                   if hasattr(arena, "config") else None)
            result = dict(hall.tick(
                tenant, now=now,
                cfg=cfg if isinstance(cfg, dict) else None,
                saga_brief=saga_brief_for(arena, tenant)
                or None))
            save_tournament_snapshot(hall, arena.data_dir)
            published = publish_tournament_hooks(
                arena, tenant, result.get("hooks") or [],
                now=now, base_op=base_op)
            result["events"] = [{
                "kind": "tournament_advance",
                "transitions": result.get("events") or [],
                "hooks": len(result.get("hooks") or []),
                "news_published": published["published"],
            }] if (result.get("events")
                   or result.get("hooks")) else []
            result["notify"] = published["notify"]
            return result
        run("tournament", tournament_tick)
    # Carnival (wave 54): resolve due stage slots, settle
    # the finale, rest, open the next generated edition on
    # schedule, persist the grounds, publish hooks into
    # living news + group notify.  Receipt-idempotent under
    # <base_op>:carnival (state-guarded in the grounds too);
    # news publish receipt-idempotent under
    # <base_op>:carnival-news.  Only for tenants that ever
    # entered the fairground: the tick mints no edition (and
    # no sponsor leg) for a room that never played.
    grounds = getattr(departments, "carnival", None)
    if grounds is None or not grounds.has_tenant(tenant):
        hooks["carnival"] = {"ok": True,
                             "skipped": "no_state",
                             "events": 0, "notify": 0}
    else:
        def carnival_tick() -> dict[str, Any]:
            cfg = (arena.config(tenant).get("config")
                   if hasattr(arena, "config") else None)
            before = _hook_ids(grounds, tenant)
            result = dict(grounds.advance(
                tenant, now=now,
                op_id=f"{base_op}:carnival",
                cfg=cfg if isinstance(cfg, dict) else None,
                saga_brief=saga_brief_for(arena, tenant)
                or None))
            save_carnival_snapshot(grounds, arena.data_dir)
            fresh = ([] if result.get("duplicate")
                     else _new_hooks(grounds, tenant, before))
            published = publish_carnival_hooks(
                arena, tenant, fresh, now=now,
                base_op=base_op)
            result["events"] = [{
                "kind": "carnival_advance",
                "transitions": result.get("events") or [],
                "hooks": len(fresh),
                "news_published": published["published"],
            }] if (result.get("events") or fresh) \
                and not result.get("duplicate") else []
            result["notify"] = published["notify"]
            return result
        run("carnival", carnival_tick)
    # Guilds (wave 54): dues, expiry, war settlement and the
    # NPC living world on schedule, persist the hall, publish
    # hooks.  Receipt-idempotent under <base_op>:guilds
    # (status-guarded in the hall too).  Only for tenants
    # that ever entered the hall: the tick seeds no NPC
    # guilds (and no treasury seed) for a room that never
    # played.
    guild_hall = getattr(departments, "guilds", None)
    if guild_hall is None or not guild_hall.has_tenant(tenant):
        hooks["guilds"] = {"ok": True,
                           "skipped": "no_state",
                           "events": 0, "notify": 0}
    else:
        def guild_tick() -> dict[str, Any]:
            cfg = (arena.config(tenant).get("config")
                   if hasattr(arena, "config") else None)
            before = _hook_ids(guild_hall, tenant)
            result = dict(guild_hall.tick(
                tenant, now=now,
                cfg=cfg if isinstance(cfg, dict) else None,
                op_id=f"{base_op}:guilds"))
            save_guild_snapshot(guild_hall, arena.data_dir)
            fresh = ([] if result.get("duplicate")
                     else _new_hooks(guild_hall, tenant,
                                     before))
            published = publish_guild_hooks(
                arena, tenant, fresh, now=now,
                base_op=base_op)
            result["events"] = [{
                "kind": "guild_tick",
                "transitions": result.get("events") or [],
                "hooks": len(fresh),
                "news_published": published["published"],
            }] if (result.get("events") or fresh) \
                and not result.get("duplicate") else []
            result["notify"] = published["notify"]
            return result
        run("guilds", guild_tick)
    # Living Seasonal (wave 56): announce today's live
    # observances + group random happening on the tenant-
    # local day, one catch-up digest after a gap, persist
    # the grounds, publish hooks into living news + group
    # notify.  Exactly-once per tenant-local day inside the
    # grounds; news publish receipt-idempotent under
    # <base_op>:seasonal-news.  Only for tenants that ever
    # entered the living year: the tick mints no seasonal
    # state for a room that never played.
    seasonal = getattr(departments, "seasonal", None)
    if seasonal is None or not seasonal.has_tenant(tenant):
        hooks["seasonal"] = {"ok": True,
                             "skipped": "no_state",
                             "events": 0, "notify": 0}
    else:
        def seasonal_tick() -> dict[str, Any]:
            cfg = (arena.config(tenant).get("config")
                   if hasattr(arena, "config") else None)
            before = _hook_ids(seasonal, tenant)
            result = dict(seasonal.tick(
                tenant, now=now,
                cfg=cfg if isinstance(cfg, dict) else None))
            save_seasonal_snapshot(seasonal, arena.data_dir)
            fresh = ([] if result.get("duplicate")
                     else _new_hooks(seasonal, tenant, before))
            published = publish_seasonal_hooks(
                arena, tenant, fresh, now=now,
                base_op=base_op)
            result["events"] = [{
                "kind": "seasonal_tick",
                "today": result.get("today"),
                "live": [r.get("id") for r in
                         result.get("live") or []],
                "missed": [r.get("id") for r in
                           result.get("missed") or []],
                "hooks": len(fresh),
                "news_published": published["published"],
            }] if fresh and not result.get(
                "duplicate") else []
            result["notify"] = published["notify"]
            return result
        run("seasonal", seasonal_tick)
    # saga (wave 46): generated seasonal story arc — genesis,
    # chapter unlock/close, finale, pending-payout retry, NPC
    # warmth decay, inside the arena's receipt-idempotent _run
    # under <base_op>:saga.  Reward legs ride the canonical
    # binding with deterministic saga op ids (see wave46_saga),
    # so a duplicate tick replays the receipt and a crash/retry
    # dedupes in the ledger — nothing advances or mints twice.
    def saga_tick() -> dict[str, Any]:
        from .wave46_saga import advance_saga

        def fn(state, cfg, moment, _base_op):
            return advance_saga(
                state, tenant, cfg, moment,
                credit=departments.binding.credit_earn)
        return arena._run(tenant, f"{base_op}:saga", now, fn)
    run("saga", saga_tick)

    return {"events": events, "notify": notify,
            "errors": errors, "hooks": hooks}


def world_season_reset_hook(arena: Any, tenant: str, *,
                            now: float, base_op: str,
                            season_number: Any
                            ) -> dict[str, Any]:
    """Fresh-restart re-registration in the world department when
    the engine tick closed a season (elders/kingmakers exempt —
    world law).  Exactly-once under a season-scoped op id, and a
    no-op for tenants that never used the world department."""
    tenant = tenant_id_of(tenant)
    departments = build_departments(arena)
    if not departments.world._path(tenant).exists():
        return {"ok": True, "skipped": "no_state", "events": [],
                "notify": []}
    result = departments.world.season_reset(
        tenant, role="system", now=now,
        op_id=f"{base_op}:world-season:{season_number}")
    if result.get("duplicate") or not result.get("ok"):
        return {**result, "events": [], "notify": []}
    return {
        **result,
        "events": [{
            "department": "world", "kind": "world_season_reset",
            "season": result.get("season"),
            "exempt_kept": result.get("exempt_kept"),
            "must_reregister": result.get("must_reregister")}],
        "notify": [{
            "member": "group", "kind": "arena_season_reset",
            "text": "🌍 A new season begins — re-register to "
                    "play. Elders and Kingmakers stay active.",
            "event_key":
                f"arena:world_season:{result.get('season')}"}],
    }
