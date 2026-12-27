"""Arena vaults department: Shelter Bunker, Personal Vault, offshore.

Wave 29 (builder D).  Standalone beside the arena engine and
the justice department (:mod:`.justice`, whose tenant store,
authority law, buttons and hash-chained audit this module
reuses — one law, two departments).  State is
``<data_dir>/<tenant-stem>/vaults.json``; money moves only
through the canonical group-economy ledger.

* **Shelter Bunker** — offline shelter with a real airlock state
  machine (``outside → airlock_in → inside → airlock_out →
  outside``), capacity with a waitlist and timed reservations,
  supplies that deplete per occupant-hour, lockdown by group
  admin/council, shelter expiry, and protection effects
  (``offline_shelter`` / ``raid_immune`` / ``heat_frozen``)
  the integrator enforces while a member is inside.
* **Personal Vault** — there is no safe.  The one personal
  vault is the core bank vault ``bank:<member>`` on the
  canonical ledger; ``arena_safe`` / plain ``safe`` / the old
  ``safe_*`` button ids are aliases onto bank deposit/withdraw
  (``amount|all|half|%``, no fee) and statement.  A legacy
  treasury-backed claim in ``accounts[].safe`` migrates lazily
  and deterministically into ``bank:<member>`` on first touch
  (no fee, exactly-once); a treasury shortfall, a council/admin
  freeze, or an active bank-deposit blacklist holds the claim
  intact and named until it can land.  Council/admin freeze
  (rail ``safe``) stops Personal Vault outbound moves and the
  migration; deposits still land.
* **Offshore** — tenant-configured jurisdictions (fictional
  defaults, admins replace them; nothing is hardcoded to a
  real country), deposit/withdraw/wire fees plus a
  jurisdiction surcharge, delayed wire settlement on tick,
  cancellable pending wires, daily wire cap (0 = unlimited),
  and daily yield paid only from genuine treasury surplus.

Accounting law: offshore balances and any not-yet-migrated
legacy safe claim are *liabilities* backed by the group
treasury; Personal Vault money is a real ``bank:<member>``
ledger balance, counted once, never also as a vault liability.
An offshore deposit pays ``amount + fee`` into the treasury
and books ``amount`` of liability (the fee is treasury
surplus); an offshore withdrawal grants ``amount - fee`` and
releases ``amount`` of liability.  ``reserve_report`` shows
liabilities (offshore + held legacy claims) vs treasury and
the surplus/shortfall, and ``reserve_requirement`` is the
number an integrator must gate other treasury grants on.  If
the treasury has been drained elsewhere, offshore
withdrawals/wires and the legacy migration refuse/hold with
``treasury_shortfall`` and the member's claim is preserved in
full — a claim never evaporates because someone else spent
the reserve.  The legacy ``safe`` config section now only
carries the wire-fee schedule and the insured-cap figure for
held claims; Personal Vault deposit/withdraw charge no fee.

Authority is the justice/tenancy law: group owner/admins
configure and freeze; seated council members (read from the
justice roster in the same data root, or an injected checker)
share lockdown/freeze/restock authority; moderators are
staff-read; members move only their own money; the system
owner alone and bare ``"owner"`` have no standing.

Exactly-once and audit are inherited: ``op_id`` receipts,
``op_id_conflict`` on reuse for a different operation, one
hash-chained audit entry per executed mutation, notification
intents for the shared ledger, WA/TG/numbered buttons from one
model.  No network; fake transport only in tests.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import time
from pathlib import Path
from typing import Any, Callable

from ..community.group_economy import (
    BankBlacklistedError, GroupEconomy)
from .justice import (
    _a,
    _authority,
    _clean_text,
    _fp,
    _member_key,
    _notify,
    _Refuse,
    _require_key,
    _require_role,
    _TenantStore,
    parse_button,
    render_buttons,
)

__all__ = ["Vaults", "VAULT_MENUS", "DEFAULT_VAULT_CONFIG",
           "fee_for", "SAFE_SHARES", "normalize_safe_share",
           "PERSONAL_VAULT_LABEL"]

#: The one personal vault: core ``bank:<member>``.  No safe.
PERSONAL_VAULT_LABEL = "Personal Vault"

_MEMBER_ROLES = ("group_owner", "group_admin", "moderator",
                 "member")

DEFAULT_VAULT_CONFIG: dict[str, Any] = {
    "bunker": {
        "capacity": 20, "airlock_cycle_s": 120,
        "shelter_hours": 24, "entry_fee": 0,
        "supplies": 100, "supply_per_person_hour": 1,
        "waitlist_max": 50, "low_supplies": 20,
        "reserve_minutes": 15,
    },
    "safe": {
        "deposit_fee_pct": 1.0, "deposit_flat": 0,
        "withdraw_fee_pct": 1.0, "withdraw_flat": 0,
        "wire_fee_pct": 1.5, "wire_flat": 5,
        "insured_cap": 10000,
    },
    "offshore": {
        "deposit_fee_pct": 2.0, "deposit_flat": 0,
        "withdraw_fee_pct": 2.0, "withdraw_flat": 0,
        "wire_fee_pct": 2.5, "wire_flat": 10,
        "daily_wire_cap": 0,          # 0 = unlimited
        "jurisdictions": [
            {"id": "aurora_isles", "name": "Aurora Isles",
             "surcharge_pct": 0.5, "delay_hours": 6,
             "yield_bps_day": 5},
            {"id": "port_meridian", "name": "Port Meridian",
             "surcharge_pct": 1.0, "delay_hours": 12,
             "yield_bps_day": 8},
            {"id": "solace_city", "name": "Solace City",
             "surcharge_pct": 0.25, "delay_hours": 3,
             "yield_bps_day": 3},
        ],
    },
}

_CONFIG_BOUNDS: dict[str, dict[str, tuple[float, float]]] = {
    "bunker": {"capacity": (1, 10000),
               "airlock_cycle_s": (0, 86400),
               "shelter_hours": (1, 720),
               "entry_fee": (0, 10_000_000),
               "supplies": (0, 1_000_000),
               "supply_per_person_hour": (0, 1000),
               "waitlist_max": (0, 10000),
               "low_supplies": (0, 1_000_000),
               "reserve_minutes": (1, 1440)},
    "safe": {"deposit_fee_pct": (0, 50), "deposit_flat": (0, 10**6),
             "withdraw_fee_pct": (0, 50),
             "withdraw_flat": (0, 10**6),
             "wire_fee_pct": (0, 50), "wire_flat": (0, 10**6),
             "insured_cap": (0, 10**9)},
    "offshore": {"deposit_fee_pct": (0, 50),
                 "deposit_flat": (0, 10**6),
                 "withdraw_fee_pct": (0, 50),
                 "withdraw_flat": (0, 10**6),
                 "wire_fee_pct": (0, 50), "wire_flat": (0, 10**6),
                 "daily_wire_cap": (0, 10**9)},
}

VAULT_MENUS: dict[str, dict[str, Any]] = {
    "home": {"title": "🏦 Vaults & Shelter Bunker", "actions": [
        _a("bunker", "🛡 Shelter Bunker"),
        _a("safe", "🏦 Personal Vault"),
        _a("offshore", "🌍 Offshore"),
        _a("wire_quote", "💸 Wire quote"),
        _a("statement", "🧾 Statement"),
        _a("reserve", "📊 Reserve report"),
    ]},
    "bunker": {"title": "🛡 Shelter Bunker", "actions": [
        _a("bunker_enter", "🚪 Enter airlock"),
        _a("bunker_confirm", "✅ Cycle airlock"),
        _a("bunker_exit", "🚪 Exit"),
        _a("bunker_waitlist", "⏳ Join waitlist"),
        _a("home", "⬅ Back"),
    ]},
}


def fee_for(amount: int, pct: float, flat: int) -> int:
    """Flat + percentage fee, percentage rounded up so a fee
    schedule never silently rounds to free on small amounts."""
    return int(flat) + int(math.ceil(int(amount) *
                                     float(pct) / 100))


#: Personal Vault share specs (``safe`` alias): a plain word
#: moves a share of the Àpò Purse pocket (deposit) or of the
#: bank vault balance (withdraw) without arithmetic.
SAFE_SHARES: dict[str, float] = {
    "all": 1.0, "half": 0.5,
    "25%": 0.25, "50%": 0.5, "75%": 0.75,
}


def normalize_safe_share(spec: Any) -> str:
    """Canonical share spec or ``""`` when not a share word."""
    text = str(spec or "").strip().lower()
    if text == "100%":
        text = "all"
    return text if text in SAFE_SHARES else ""




def _account() -> dict[str, Any]:
    # "safe" is ONLY a legacy treasury-backed claim awaiting
    # migration into bank:<member>; new money never lands here.
    return {"safe": 0, "safe_migrated_total": 0,
            "safe_migration": {},
            "offshore": {}, "yield_owed": 0,
            "yield_at": 0.0,
            "frozen": {"safe": False, "offshore": False,
                       "reason": "", "by": ""},
            "bunker": {"status": "outside", "bunk": None,
                       "airlock_until": 0.0,
                       "shelter_until": 0.0,
                       "reserved_until": 0.0, "entered_at": 0.0},
            "ledger": []}


class Vaults(_TenantStore):
    """Shelter Bunker + Personal Vault (bank) + offshore."""

    _filename = "vaults.json"
    _defaults = DEFAULT_VAULT_CONFIG
    _bounds = _CONFIG_BOUNDS

    def __init__(self, economy: GroupEconomy | None = None, *,
                 data_dir: Path | str | None = None,
                 economy_dir: Path | str | None = None,
                 council_fn: Callable[[str], Any] | None = None
                 ) -> None:
        super().__init__(economy, data_dir=data_dir,
                         economy_dir=economy_dir)
        # council_fn(tenant) -> iterable of member keys.  The
        # default reads the justice roster beside vaults.json;
        # an integrator with its own roster injects it here.
        self._council_fn = council_fn
        # One-bank-rule clean-money hook, hub-wired:
        # (tenant, member) -> clean pocket balance.  Dirty
        # money cannot enter the Personal Vault through any
        # door; unset (standalone) = whole pocket is clean.
        self.clean_balance_hook = None

    def _empty(self) -> dict[str, Any]:
        return {"version": 1, "tenant": "", "config": {},
                "accounts": {}, "wires": {},
                "bunker": {"lockdown": False,
                           "lockdown_reason": "",
                           "supplies": None,
                           "last_supply_at": 0.0,
                           "low_warned": False,
                           "empty_warned": False,
                           "waitlist": []},
                "receipts": {}, "audit": [], "counters": {}}

    def _extra_config(self, section: str, key: str,
                      value: Any) -> Any:
        if (section, key) != ("offshore", "jurisdictions"):
            raise _Refuse("bad_config",
                          detail=f"{section}.{key} is not "
                                 f"configurable")
        if not isinstance(value, list) or \
                not 1 <= len(value) <= 16:
            raise _Refuse("bad_config",
                          detail="jurisdictions: 1-16 entries")
        out, seen = [], set()
        for entry in value:
            if not isinstance(entry, dict):
                raise _Refuse("bad_config",
                              detail="jurisdiction must be an "
                                     "object")
            jid = str(entry.get("id") or "").strip().lower()
            if not re.fullmatch(r"[a-z0-9_]{2,32}", jid) or \
                    jid in seen:
                raise _Refuse("bad_config",
                              detail=f"bad/duplicate "
                                     f"jurisdiction id {jid!r}")
            seen.add(jid)
            try:
                surcharge = float(entry.get("surcharge_pct") or 0)
                delay = float(entry.get("delay_hours") or 0)
                yld = float(entry.get("yield_bps_day") or 0)
            except (TypeError, ValueError):
                raise _Refuse("bad_config",
                              detail="jurisdiction numbers "
                                     "must be numeric")
            if not (0 <= surcharge <= 25 and 0 <= delay <= 720
                    and 0 <= yld <= 1000):
                raise _Refuse("bad_config",
                              detail="jurisdiction values out "
                                     "of bounds")
            out.append({"id": jid,
                        "name": _clean_text(entry.get("name"),
                                            60) or jid,
                        "surcharge_pct": surcharge,
                        "delay_hours": delay,
                        "yield_bps_day": yld})
        return out

    # ── authority (council from the justice roster) ──────────
    def _council_state(self, tenant: str,
                       now: float) -> dict[str, Any]:
        seats: list[dict[str, Any]] = []
        try:
            if self._council_fn is not None:
                for member in self._council_fn(tenant) or []:
                    key = _member_key(member)
                    if key:
                        seats.append({"member": key,
                                      "term_end": float("inf"),
                                      "removed_at": None})
            else:
                path = self._path(tenant).parent / "justice.json"
                if path.exists():
                    data = json.loads(path.read_text(
                        encoding="utf-8"))
                    seats = list((data.get("council") or {})
                                 .get("seats") or [])
        except Exception:  # noqa: BLE001 - fail closed
            # An unreadable roster seats nobody: council power
            # fails closed, group admins are unaffected.
            seats = []
        return {"council": {"seats": seats}}

    def _auth(self, tenant: str, actor: str, role: Any,
              now: float) -> str:
        return _authority(self._council_state(tenant, now),
                          actor, role, now)

    def _require_council_or_admin(self, tenant: str, actor: str,
                                  role: Any, now: float,
                                  what: str) -> str:
        auth = self._auth(tenant, actor, role, now)
        if auth not in ("council", "admin"):
            raise _Refuse(
                "not_authorized", authority=auth or "none",
                detail=f"{what} needs a seated council member "
                       f"or this group's owner/admin")
        return auth

    def _require_staff(self, tenant: str, actor: str, role: Any,
                       now: float, what: str) -> str:
        auth = self._auth(tenant, actor, role, now)
        if auth not in ("council", "admin", "moderator"):
            raise _Refuse("not_authorized",
                          authority=auth or "none",
                          detail=f"{what} needs council, group "
                                 f"admin/owner or moderator")
        return auth

    # ── accounts / ledger / reserve ──────────────────────────
    def _acct(self, state: dict[str, Any],
              member: str) -> dict[str, Any]:
        acct = state["accounts"].setdefault(member, _account())
        for key, default in _account().items():
            acct.setdefault(key, copy.deepcopy(default))
        return acct

    @staticmethod
    def _offshore_total(acct: dict[str, Any]) -> int:
        return sum(int(v) for v in
                   (acct.get("offshore") or {}).values())

    def _book(self, acct: dict[str, Any], kind: str, amount: int,
              fee: int, now: float, detail: str = "",
              bank_after: int | None = None) -> None:
        acct.setdefault("ledger", []).append({
            "seq": len(acct["ledger"]) + 1, "kind": kind,
            "amount": int(amount), "fee": int(fee), "at": now,
            "safe_after": int(acct["safe"]),
            "legacy_claim_after": int(acct["safe"]),
            "bank_after": bank_after,
            "offshore_after": self._offshore_total(acct),
            "detail": _clean_text(detail, 200)})

    def _liabilities(self, state: dict[str, Any]) -> dict[str, int]:
        safe = sum(int(a["safe"]) for a in
                   state["accounts"].values())
        offshore = sum(self._offshore_total(a) for a in
                       state["accounts"].values())
        pending = sum(int(w["amount"]) for w in
                      state["wires"].values()
                      if w["status"] == "pending")
        owed = sum(int(a.get("yield_owed") or 0) for a in
                   state["accounts"].values())
        return {"safe": safe, "legacy_safe_claim": safe,
                "offshore": offshore,
                "pending_wires": pending, "yield_owed": owed,
                "total": safe + offshore + pending + owed}

    # ── legacy safe claim -> Personal Vault migration ────────
    def _migration_hold(self, tenant: str, member: str,
                        acct: dict[str, Any], claim: int,
                        moment: float) -> dict[str, Any] | None:
        """Named hold for a legacy claim, or None if it can land.
        Frozen / shortfall / blacklist: claim intact, never a
        partial or fee-shaved migration."""
        if acct["frozen"].get("safe"):
            return {"status": "held", "reason": "account_frozen",
                    "amount": claim, "claim_held": claim,
                    "fee": 0,
                    "detail": "Personal Vault frozen by "
                              "council/admin; legacy claim held "
                              "intact until unfreeze",
                    "freeze_reason": acct["frozen"].get("reason")}
        active = self.economy.bank_blacklist(
            tenant, member, now=moment)
        if active is not None:
            return {"status": "held",
                    "reason": "bank_blacklisted",
                    "amount": claim, "claim_held": claim,
                    "fee": 0, "case_id": active["case_id"],
                    "until": active["until"],
                    "detail": "bank-deposit blacklist stands; "
                              "legacy claim held intact until "
                              "it lifts"}
        treasury = self.economy.treasury_balance(tenant)
        if treasury < claim:
            return {"status": "held",
                    "reason": "treasury_shortfall",
                    "amount": claim, "claim_held": claim,
                    "fee": 0, "treasury": treasury,
                    "shortfall": claim - treasury,
                    "detail": "reserve drained elsewhere; "
                              "legacy claim held intact in "
                              "full"}
        return None

    def _migrate_claim(self, tenant: str, member: str,
                       acct: dict[str, Any],
                       moment: float) -> dict[str, Any]:
        """Lazy deterministic migration inside a vault
        transaction: treasury -> bank:<member>, no fee,
        exactly-once.  The economy op_id derives from the
        claim identity (amount + ledger length + already
        migrated total), so a crash between the ledger leg and
        the vaults.json save replays the receipt instead of
        paying twice, and a later new claim never collides
        with an old receipt."""
        claim = int(acct.get("safe") or 0)
        if claim <= 0:
            return {"status": "none", "amount": 0,
                    "claim_held": 0, "fee": 0}
        digest = hashlib.sha256(
            f"{tenant}\x00{member}\x00{claim}\x00"
            f"{len(acct.get('ledger') or [])}\x00"
            f"{int(acct.get('safe_migrated_total') or 0)}"
            .encode()).hexdigest()[:24]
        op_id = f"vault-safe-migrate:{digest}"
        # Receipt first: a crash after the ledger leg but
        # before the vaults.json save must replay, never be
        # re-held by a treasury/blacklist/freeze state that
        # changed after the money already landed in bank.
        already = self.economy.receipt_exists(
            tenant, op_id, 2)
        if not already:
            hold = self._migration_hold(tenant, member, acct,
                                        claim, moment)
            if hold is not None:
                acct["safe_migration"] = {
                    "status": "held", "reason": hold["reason"],
                    "amount": claim, "at": moment}
                return hold
        try:
            moved = already or \
                self.economy.treasury_to_bank_vault(
                    tenant, member, claim, now=moment,
                    op_id=op_id)
        except BankBlacklistedError as exc:
            hold = {"status": "held",
                    "reason": "bank_blacklisted",
                    "amount": claim, "claim_held": claim,
                    "fee": 0, "case_id": exc.case_id,
                    "until": exc.until,
                    "detail": "bank-deposit blacklist stands; "
                              "legacy claim held intact"}
            acct["safe_migration"] = {
                "status": "held", "reason": hold["reason"],
                "amount": claim, "at": moment}
            return hold
        if not moved:
            hold = self._migration_hold(tenant, member, acct,
                                        claim, moment) or {
                "status": "held", "reason": "treasury_shortfall",
                "amount": claim, "claim_held": claim, "fee": 0,
                "detail": "reserve cannot cover the legacy "
                          "claim; held intact in full"}
            acct["safe_migration"] = {
                "status": "held", "reason": hold["reason"],
                "amount": claim, "at": moment}
            return hold
        acct["safe"] = 0
        acct["safe_migrated_total"] = int(
            acct.get("safe_migrated_total") or 0) + claim
        acct["safe_migration"] = {
            "status": "migrated", "amount": claim,
            "at": moment, "op_id": op_id}
        bank = self.economy.bank_balance(tenant, member)
        self._book(acct, "safe_migration", claim, 0, moment,
                   "legacy safe claim -> Personal Vault "
                   "bank vault (no fee)", bank_after=bank)
        return {"status": "migrated", "amount": claim,
                "claim_held": 0, "fee": 0, "op_id": op_id,
                "bank": bank}

    def migrate_legacy_safe(self, tenant: str, member: str, *,
                            now: float | None = None
                            ) -> dict[str, Any]:
        """Public lazy migration touch: migrate this member's
        legacy claim if one exists; a held claim is returned
        named, intact.  No claim = no write."""
        key = _member_key(member)
        if not key:
            return {"ok": False, "reason": "bad_member",
                    "migration": {"status": "none", "amount": 0,
                                  "claim_held": 0, "fee": 0}}
        peek = self._read(tenant, now, lambda st, c, n: {
            "claim": int((st["accounts"].get(key) or {})
                         .get("safe") or 0)})
        if not peek.get("claim"):
            return {"ok": True, "member": key,
                    "bank": self.economy.bank_balance(tenant, key),
                    "legacy_safe_claim": 0,
                    "migration": {"status": "none", "amount": 0,
                                  "claim_held": 0, "fee": 0}}

        def fn(state, cfg, moment, base_op):
            acct = self._acct(state, key)
            migration = self._migrate_claim(
                tenant, key, acct, moment)
            return {"member": key, "migration": migration,
                    "bank": self.economy.bank_balance(
                        tenant, key),
                    "legacy_safe_claim": int(acct["safe"]),
                    "_audit": ("safe_migration",
                               f"member={key} "
                               f"status={migration['status']} "
                               f"amount={migration['amount']} "
                               f"reason="
                               f"{migration.get('reason', '')}")
                    if migration["status"] != "none" else None}
        return self._run(tenant, "safe_migration", key, "", now,
                         _fp("safe_migration", key), fn)

    def reserve_requirement(self, tenant: str) -> int:
        """Treasury sparks that must stay reserved for vault
        liabilities.  Integrators gate other treasury grants
        on ``treasury - reserve_requirement``."""
        return int(self._read(tenant, None, lambda s, c, n: {
            "total": self._liabilities(s)["total"]})["total"])

    def reserve_report(self, tenant: str, actor: str, role: str,
                       *, now: float | None = None
                       ) -> dict[str, Any]:
        actor_key = _member_key(actor)

        def fn(state, cfg, moment):
            _require_key(actor_key, "actor")
            self._require_staff(tenant, actor_key, role, moment,
                                "the reserve report")
            liabilities = self._liabilities(state)
            treasury = self.economy.treasury_balance(tenant)
            members = len(state["accounts"])
            insured = min(liabilities["safe"],
                          int(cfg["safe"]["insured_cap"]) *
                          max(1, members))
            return {"liabilities": liabilities,
                    "treasury": treasury,
                    "surplus": treasury - liabilities["total"],
                    "shortfall": max(0, liabilities["total"] -
                                     treasury),
                    "reserve_ratio": round(
                        treasury / liabilities["total"], 3)
                    if liabilities["total"] else None,
                    "insured_safe": insured,
                    "accounts": members}
        return self._read(tenant, now, fn)

    def balances(self, tenant: str, member: str, *,
                 now: float | None = None) -> dict[str, Any]:
        """Personal Vault (bank) + offshore + bunker balances.

        Lazy touch: a legacy safe claim migrates into
        ``bank:<member>`` first (or is returned held, named).
        ``safe``/``locked`` are alias reads of the bank vault
        balance — the same money, counted once; the unmigrated
        claim rides separately as ``legacy_safe_claim``."""
        key = _member_key(member)
        migration = self.migrate_legacy_safe(
            tenant, key, now=now).get("migration") or {}

        def fn(state, cfg, moment):
            _require_key(key)
            acct = self._acct(state, key)
            pocket = self.economy.balance(tenant, key)
            bank = self.economy.bank_balance(tenant, key)
            return {"member": key, "bank": bank,
                    "personal_vault": bank,
                    "safe": bank, "locked": bank,
                    "legacy_safe_claim": int(acct["safe"]),
                    "migration": migration,
                    "offshore": dict(acct["offshore"]),
                    "offshore_total": self._offshore_total(acct),
                    "yield_owed": int(acct["yield_owed"]),
                    "frozen": copy.deepcopy(acct["frozen"]),
                    "wallet": pocket, "pocket": pocket,
                    "bunker": copy.deepcopy(acct["bunker"]),
                    "jurisdictions": cfg["offshore"]
                    ["jurisdictions"]}
        return self._read(tenant, now, fn)

    def balance_snapshot(self, tenant: str, member: str, *,
                         now: float | None = None
                         ) -> dict[str, Any]:
        """ONE canonical balance read for every bank door.

        ``bank`` / ``personal_vault`` / ``safe`` / ``locked``
        are alias reads of the single ``bank:<member>``
        balance, counted ONCE in ``total``; ``wallet`` /
        ``pocket`` are the single pocket balance.  Every
        surface (vault, safe alias, deposit, treasury card)
        reads this snapshot instead of re-deriving its own
        view, so no door can double-count the vault or
        disagree with another.  A held legacy claim rides
        separately, never folded into the total silently."""
        bal = self.balances(tenant, member, now=now)
        if not bal.get("ok", True):
            return bal
        pocket = int(bal.get("pocket") or 0)
        bank = int(bal.get("bank") or 0)
        offshore = int(bal.get("offshore_total") or 0)
        return {"ok": True, "member": bal.get("member"),
                "pocket": pocket, "wallet": pocket,
                "bank": bank, "personal_vault": bank,
                "safe": bank, "locked": bank,
                "offshore_total": offshore,
                "legacy_safe_claim": int(
                    bal.get("legacy_safe_claim") or 0),
                "migration": bal.get("migration"),
                "total": pocket + bank + offshore}

    def bank_frozen(self, tenant: str, member: str, *,
                    now: float | None = None) -> dict[str, Any]:
        """The one frozen-vault read every bank door shares
        (empire/floor/engine withdraw gates consult this, so
        a council freeze binds all doors, not just vaults)."""
        key = _member_key(member)

        def fn(state, cfg, moment):
            acct = self._acct(state, key)
            frozen = acct["frozen"]
            return {"member": key,
                    "frozen": bool(frozen.get("safe")),
                    "reason": frozen.get("reason") or "",
                    "by": frozen.get("by") or ""}
        return self._read(tenant, now, fn)

    def statement(self, tenant: str, actor: str, role: str, *,
                  member: str = "", limit: int = 50,
                  now: float | None = None) -> dict[str, Any]:
        actor_key = _member_key(actor)
        member_key = _member_key(member) if member else ""
        # lazy migration touch for the scoped member
        migration = self.migrate_legacy_safe(
            tenant, member_key or actor_key, now=now
        ).get("migration") or {}

        def fn(state, cfg, moment):
            _require_key(actor_key, "actor")
            auth = self._auth(tenant, actor_key, role, moment)
            if auth in ("council", "admin", "moderator"):
                scope = member_key or actor_key
            elif auth == "member":
                if member_key and member_key != actor_key:
                    raise _Refuse(
                        "not_authorized",
                        detail="members read their own statement")
                scope = actor_key
            else:
                raise _Refuse("not_authorized",
                              authority=auth or "none")
            acct = self._acct(state, scope)
            rows = acct["ledger"][-max(1, int(limit)):]
            pocket = self.economy.balance(tenant, scope)
            bank = self.economy.bank_balance(tenant, scope)
            return {"member": scope, "entries": copy.deepcopy(rows),
                    "bank": bank, "personal_vault": bank,
                    "safe": bank, "locked": bank,
                    "legacy_safe_claim": int(acct["safe"]),
                    "migration": migration,
                    "wallet": pocket, "pocket": pocket,
                    "offshore_total": self._offshore_total(acct)}
        return self._read(tenant, now, fn)

    # ── Personal Vault (bank) / offshore deposit & withdraw ───────────────────
    def _jurisdiction(self, cfg: dict[str, Any],
                      jurisdiction: str) -> dict[str, Any]:
        for entry in cfg["offshore"]["jurisdictions"]:
            if entry["id"] == str(jurisdiction or "").lower():
                return entry
        raise _Refuse("unknown_jurisdiction",
                      jurisdiction=jurisdiction,
                      known=[e["id"] for e in cfg["offshore"]
                             ["jurisdictions"]])

    def _bank_deposit(self, tenant: str, member: str, role: str,
                      amount: int, now: float | None,
                      op_id: str, spec: str = ""
                      ) -> dict[str, Any]:
        """Pocket -> Personal Vault ``bank:<member>``, no fee.

        ``safe`` alias entry point.  Share words resolve inside
        the transaction (receipt replay never re-resolves
        ``all`` against an emptied pocket); ``all`` is the
        whole pocket, exact.  A bank-deposit blacklist refuses
        named and moves nothing."""
        member_key = _member_key(member)
        share = normalize_safe_share(spec) if spec else ""

        def fn(state, cfg, moment, base_op):
            _require_key(member_key)
            _require_role(role, _MEMBER_ROLES, "depositing")
            acct = self._acct(state, member_key)
            migration = self._migrate_claim(
                tenant, member_key, acct, moment)
            pocket_before = self.economy.balance(
                tenant, member_key)
            if share:
                amount_i = pocket_before if share == "all" \
                    else int(pocket_before * SAFE_SHARES[share])
                if amount_i <= 0:
                    raise _Refuse(
                        "funds", spec=share, amount=0,
                        wallet=pocket_before, pocket=pocket_before,
                        migration=migration,
                        legacy_safe_claim=int(acct["safe"]),
                        detail="nothing in the Àpò pocket to "
                               "deposit yet")
            else:
                amount_i = int(amount)
                if amount_i <= 0:
                    raise _Refuse("bad_amount", amount=amount_i)
            if self.clean_balance_hook is not None:
                clean = int(self.clean_balance_hook(
                    tenant, member_key))
                if amount_i > clean:
                    raise _Refuse(
                        "dirty_money", amount=amount_i,
                        clean=clean,
                        dirty=max(0, pocket_before - clean),
                        detail="only clean money can enter "
                               "the Personal Vault; launder "
                               "first — same rule at every "
                               "bank door")
            try:
                moved = self.economy.bank_deposit(
                    tenant, member_key, amount_i, now=moment,
                    op_id=base_op + ":deposit")
            except BankBlacklistedError as exc:
                raise _Refuse(
                    "bank_blacklisted", amount=amount_i,
                    case_id=exc.case_id, until=exc.until,
                    migration=migration,
                    legacy_safe_claim=int(acct["safe"]),
                    detail="bank deposits are blacklisted "
                           f"under case {exc.case_id} until "
                           f"{exc.until}; nothing moved, any "
                           "legacy claim held intact") from exc
            if not moved:
                raise _Refuse(
                    "funds", amount=amount_i, fee=0,
                    wallet=self.economy.balance(
                        tenant, member_key),
                    migration=migration,
                    legacy_safe_claim=int(acct["safe"]))
            bank = self.economy.bank_balance(tenant, member_key)
            self._book(acct, "safe_deposit", amount_i, 0, moment,
                       "personal_vault bank deposit",
                       bank_after=bank)
            pocket_left = pocket_before - amount_i
            return {"member": member_key, "rail": "bank",
                    "rail_alias": "safe", "jurisdiction": None,
                    "spec": share or None,
                    "deposited": amount_i, "fee": 0,
                    "bank": bank, "personal_vault": bank,
                    "safe": bank, "locked": bank,
                    "legacy_safe_claim": int(acct["safe"]),
                    "migration": migration,
                    "pocket_before": pocket_before,
                    "pocket": pocket_left,
                    "pocket_left": pocket_left,
                    "wallet": pocket_left,
                    "offshore_total": self._offshore_total(acct),
                    "_audit": ("safe_deposit",
                               f"member={member_key} "
                               f"amount={amount_i} fee=0 "
                               f"dest=bank:{member_key}")}
        return self._run(
            tenant, "safe_deposit", member_key, op_id, now,
            _fp("safe_deposit", member_key,
                f"share:{share}" if share else amount, ""),
            fn)

    def _deposit(self, tenant: str, member: str, role: str,
                 amount: int, rail: str, jurisdiction: str,
                 now: float | None, op_id: str,
                 spec: str = "") -> dict[str, Any]:
        if rail in ("safe", "bank"):
            return self._bank_deposit(tenant, member, role,
                                      amount, now, op_id,
                                      spec=spec)
        member_key = _member_key(member)
        op = f"{rail}_deposit"

        def fn(state, cfg, moment, base_op):
            _require_key(member_key)
            _require_role(role, _MEMBER_ROLES, "depositing")
            acct = self._acct(state, member_key)
            migration = self._migrate_claim(
                tenant, member_key, acct, moment)
            conf = cfg[rail]
            pocket_before = self.economy.balance(
                tenant, member_key)
            amount_i = int(amount)
            if amount_i <= 0:
                raise _Refuse("bad_amount", amount=amount_i)
            fee = fee_for(amount_i, conf["deposit_fee_pct"],
                          conf["deposit_flat"])
            jur = self._jurisdiction(cfg, jurisdiction)
            fee += fee_for(amount_i, jur["surcharge_pct"], 0)
            if not self._pay_treasury(tenant, member_key,
                                      amount_i + fee, moment,
                                      base_op + ":deposit"):
                raise _Refuse("funds", amount=amount_i, fee=fee,
                              wallet=self.economy.balance(
                                  tenant, member_key))
            acct["offshore"][jur["id"]] = int(
                acct["offshore"].get(jur["id"]) or 0) + amount_i
            if not acct["yield_at"]:
                acct["yield_at"] = moment
            bank = self.economy.bank_balance(tenant, member_key)
            self._book(acct, op, amount_i, fee, moment,
                       jurisdiction, bank_after=bank)
            pocket_left = pocket_before - amount_i - fee
            return {"member": member_key, "rail": rail,
                    "jurisdiction": jurisdiction or None,
                    "spec": None,
                    "deposited": amount_i, "fee": fee,
                    "bank": bank, "personal_vault": bank,
                    "safe": bank, "locked": bank,
                    "legacy_safe_claim": int(acct["safe"]),
                    "migration": migration,
                    "pocket_before": pocket_before,
                    "pocket": pocket_left,
                    "pocket_left": pocket_left,
                    "wallet": pocket_left,
                    "offshore_total": self._offshore_total(acct),
                    "_audit": (op, f"member={member_key} "
                                   f"amount={amount_i} fee={fee}")}
        return self._run(
            tenant, op, member_key, op_id, now,
            _fp(op, member_key, amount, jurisdiction), fn)

    # Personal Vault names; safe_* are kept aliases (ids and
    # callers working), all landing in bank:<member>, no fee.
    def personal_vault_deposit(self, tenant: str, member: str,
                               role: str, amount: int, *,
                               now: float | None = None,
                               op_id: str = "") -> dict[str, Any]:
        return self._bank_deposit(tenant, member, role, amount,
                                  now, op_id)

    def safe_deposit(self, tenant: str, member: str, role: str,
                     amount: int, *, now: float | None = None,
                     op_id: str = "") -> dict[str, Any]:
        return self._bank_deposit(tenant, member, role, amount,
                                  now, op_id)

    def safe_deposit_share(self, tenant: str, member: str,
                           role: str, spec: str, *,
                           now: float | None = None,
                           op_id: str = "") -> dict[str, Any]:
        """Deposit ``all|half|25%|50%|75%`` of the Àpò pocket
        into the Personal Vault; ``all`` is exact, no fee."""
        share = normalize_safe_share(spec)
        if not share:
            return {"ok": False, "reason": "bad_amount",
                    "spec": str(spec or "")}
        return self._bank_deposit(tenant, member, role, 0, now,
                                  op_id, spec=share)

    def offshore_deposit(self, tenant: str, member: str,
                         role: str, amount: int,
                         jurisdiction: str, *,
                         now: float | None = None,
                         op_id: str = "") -> dict[str, Any]:
        return self._deposit(tenant, member, role, amount,
                             "offshore", jurisdiction, now, op_id)

    def _bank_withdraw(self, tenant: str, member: str, role: str,
                       amount: int, now: float | None,
                       op_id: str, spec: str = ""
                       ) -> dict[str, Any]:
        """Personal Vault ``bank:<member>`` -> pocket, no fee.
        Frozen (rail ``safe``) stops outbound; a held legacy
        claim is not withdrawable until it migrates — named,
        intact, never silently netted."""
        member_key = _member_key(member)
        share = normalize_safe_share(spec) if spec else ""

        def fn(state, cfg, moment, base_op):
            _require_key(member_key)
            _require_role(role, _MEMBER_ROLES, "withdrawing")
            acct = self._acct(state, member_key)
            if acct["frozen"].get("safe"):
                claim = int(acct["safe"])
                raise _Refuse(
                    "account_frozen", rail="safe",
                    freeze_reason=acct["frozen"].get("reason"),
                    legacy_safe_claim=claim,
                    migration={"status": "held",
                               "reason": "account_frozen",
                               "amount": claim,
                               "claim_held": claim, "fee": 0}
                    if claim else {"status": "none",
                                   "amount": 0,
                                   "claim_held": 0, "fee": 0},
                    detail="Personal Vault frozen by "
                           "council/admin; balance and any "
                           "legacy claim held intact")
            migration = self._migrate_claim(
                tenant, member_key, acct, moment)
            available = self.economy.bank_balance(
                tenant, member_key)
            if share:
                amount_i = available if share == "all" else int(
                    available * SAFE_SHARES[share])
                if amount_i <= 0:
                    held = int(acct["safe"])
                    raise _Refuse(
                        "migration_held" if held
                        else "insufficient_vault",
                        spec=share, available=available,
                        rail="bank", migration=migration,
                        legacy_safe_claim=held,
                        detail=("legacy claim held intact "
                                f"({migration.get('reason')}); "
                                "nothing in the Personal "
                                "Vault to withdraw yet")
                        if held else
                        "nothing in the Personal Vault "
                        "to withdraw yet")
            else:
                amount_i = int(amount)
                if amount_i <= 0:
                    raise _Refuse("bad_amount", amount=amount_i)
            if amount_i > available:
                raise _Refuse(
                    "insufficient_vault", available=available,
                    rail="bank", migration=migration,
                    legacy_safe_claim=int(acct["safe"]))
            if not self.economy.bank_withdraw(
                    tenant, member_key, amount_i, now=moment,
                    op_id=base_op + ":withdraw"):
                raise _Refuse(
                    "insufficient_vault", available=available,
                    rail="bank", migration=migration,
                    legacy_safe_claim=int(acct["safe"]))
            bank = self.economy.bank_balance(tenant, member_key)
            self._book(acct, "safe_withdraw", -amount_i, 0,
                       moment, "personal_vault bank withdraw",
                       bank_after=bank)
            pocket = self.economy.balance(tenant, member_key)
            return {"member": member_key, "rail": "bank",
                    "rail_alias": "safe", "jurisdiction": None,
                    "spec": share or None,
                    "withdrawn": amount_i, "fee": 0,
                    "net": amount_i,
                    "bank": bank, "personal_vault": bank,
                    "safe": bank, "locked": bank,
                    "legacy_safe_claim": int(acct["safe"]),
                    "migration": migration,
                    "pocket": pocket, "wallet": pocket,
                    "offshore_total": self._offshore_total(acct),
                    "_audit": ("safe_withdraw",
                               f"member={member_key} "
                               f"amount={amount_i} fee=0 "
                               f"src=bank:{member_key}")}
        return self._run(
            tenant, "safe_withdraw", member_key, op_id, now,
            _fp("safe_withdraw", member_key,
                f"share:{share}" if share else amount, ""),
            fn)

    def _withdraw(self, tenant: str, member: str, role: str,
                  amount: int, rail: str, jurisdiction: str,
                  now: float | None, op_id: str,
                  spec: str = "") -> dict[str, Any]:
        if rail in ("safe", "bank"):
            return self._bank_withdraw(tenant, member, role,
                                       amount, now, op_id,
                                       spec=spec)
        member_key = _member_key(member)
        op = f"{rail}_withdraw"

        def fn(state, cfg, moment, base_op):
            _require_key(member_key)
            _require_role(role, _MEMBER_ROLES, "withdrawing")
            acct = self._acct(state, member_key)
            if acct["frozen"].get(rail):
                raise _Refuse("account_frozen", rail=rail,
                              freeze_reason=acct["frozen"].get(
                                  "reason"))
            migration = self._migrate_claim(
                tenant, member_key, acct, moment)
            if jurisdiction:
                jur = self._jurisdiction(cfg, jurisdiction)
            elif acct["offshore"]:
                jid = max(acct["offshore"],
                          key=lambda j: acct["offshore"][j])
                jur = self._jurisdiction(cfg, jid)
            else:
                raise _Refuse("insufficient_vault",
                              available=0)
            available = int(acct["offshore"].get(jur["id"])
                            or 0)
            amount_i = int(amount)
            if amount_i <= 0:
                raise _Refuse("bad_amount", amount=amount_i)
            if amount_i > available:
                raise _Refuse("insufficient_vault",
                              available=available, rail=rail)
            conf = cfg[rail]
            fee = fee_for(amount_i, conf["withdraw_fee_pct"],
                          conf["withdraw_flat"])
            fee += fee_for(amount_i, jur["surcharge_pct"], 0)
            if fee >= amount_i:
                raise _Refuse("fee_exceeds_amount", fee=fee,
                              amount=amount_i)
            net = amount_i - fee
            if not self._grant_treasury(tenant, member_key, net,
                                        f"{rail} withdrawal",
                                        moment,
                                        base_op + ":withdraw"):
                raise _Refuse(
                    "treasury_shortfall", net=net,
                    detail="reserve drained elsewhere; your "
                           "offshore claim is preserved in "
                           "full")
            acct["offshore"][jur["id"]] = available - amount_i
            bank = self.economy.bank_balance(tenant, member_key)
            self._book(acct, op, -amount_i, fee, moment,
                       jurisdiction, bank_after=bank)
            pocket = self.economy.balance(tenant, member_key)
            return {"member": member_key, "rail": rail,
                    "jurisdiction": jur.get("id"),
                    "spec": None,
                    "withdrawn": amount_i, "fee": fee, "net": net,
                    "bank": bank, "personal_vault": bank,
                    "safe": bank, "locked": bank,
                    "legacy_safe_claim": int(acct["safe"]),
                    "migration": migration,
                    "pocket": pocket, "wallet": pocket,
                    "offshore_total": self._offshore_total(acct),
                    "_audit": (op, f"member={member_key} "
                                   f"amount={amount_i} fee={fee}")}
        return self._run(
            tenant, op, member_key, op_id, now,
            _fp(op, member_key, amount, jurisdiction), fn)

    def personal_vault_withdraw(self, tenant: str, member: str,
                                role: str, amount: int, *,
                                now: float | None = None,
                                op_id: str = "") -> dict[str, Any]:
        return self._bank_withdraw(tenant, member, role, amount,
                                   now, op_id)

    def safe_withdraw(self, tenant: str, member: str, role: str,
                      amount: int, *, now: float | None = None,
                      op_id: str = "") -> dict[str, Any]:
        return self._bank_withdraw(tenant, member, role, amount,
                                   now, op_id)

    def safe_withdraw_share(self, tenant: str, member: str,
                            role: str, spec: str, *,
                            now: float | None = None,
                            op_id: str = "") -> dict[str, Any]:
        """Withdraw ``all|half|25%|50%|75%`` of the Personal
        Vault bank balance; ``all`` is exact, no fee."""
        share = normalize_safe_share(spec)
        if not share:
            return {"ok": False, "reason": "bad_amount",
                    "spec": str(spec or "")}
        return self._bank_withdraw(tenant, member, role, 0, now,
                                   op_id, spec=share)

    def offshore_withdraw(self, tenant: str, member: str,
                          role: str, amount: int,
                          jurisdiction: str = "", *,
                          now: float | None = None,
                          op_id: str = "") -> dict[str, Any]:
        return self._withdraw(tenant, member, role, amount,
                              "offshore", jurisdiction, now, op_id)

    def freeze_account(self, tenant: str, actor: str, role: str,
                       target: str, rail: str = "all", *,
                       reason: str = "",
                       now: float | None = None,
                       op_id: str = "") -> dict[str, Any]:
        """Council/admin compliance freeze: outbound moves stop,
        deposits still land, balances are untouched."""
        return self._set_freeze(tenant, actor, role, target, rail,
                                True, reason, now, op_id)

    def unfreeze_account(self, tenant: str, actor: str, role: str,
                         target: str, rail: str = "all", *,
                         now: float | None = None,
                         op_id: str = "") -> dict[str, Any]:
        return self._set_freeze(tenant, actor, role, target, rail,
                                False, "", now, op_id)

    def _set_freeze(self, tenant: str, actor: str, role: str,
                    target: str, rail: str, frozen: bool,
                    reason: str, now: float | None,
                    op_id: str) -> dict[str, Any]:
        actor_key, target_key = _member_key(actor), \
            _member_key(target)
        if rail == "bank":
            rail = "safe"  # Personal Vault outbound freeze
        op = "freeze" if frozen else "unfreeze"

        def fn(state, cfg, moment, base_op):
            _require_key(actor_key, "actor")
            _require_key(target_key, "target")
            auth = self._require_council_or_admin(
                tenant, actor_key, role, moment,
                "freezing accounts")
            if rail not in ("safe", "offshore", "all"):
                raise _Refuse("bad_rail", rail=rail)
            acct = self._acct(state, target_key)
            for name in ("safe", "offshore"):
                if rail in (name, "all"):
                    acct["frozen"][name] = frozen
            acct["frozen"]["reason"] = _clean_text(reason, 200) \
                if frozen else ""
            acct["frozen"]["by"] = actor_key if frozen else ""
            return {"member": target_key,
                    "frozen": copy.deepcopy(acct["frozen"]),
                    "notify": [_notify(
                        target_key, f"arena_vault_{op}",
                        f"🏦 Your "
                        f"{'Personal Vault' if rail in ('safe', 'all') else rail} was "
                        f"{'frozen' if frozen else 'unfrozen'}"
                        + (f": {reason}" if reason else "."),
                        f"vault:{op}:{target_key}:{base_op}")],
                    "_audit": (op, f"target={target_key} "
                                   f"rail={rail} auth={auth}")}
        return self._run(tenant, op, actor_key, op_id, now,
                         _fp(op, actor_key, target_key, rail), fn)

    # ── wires (Personal Vault instant, offshore delayed) ─────
    @staticmethod
    def _norm_rail(rail: str) -> str:
        return "bank" if str(rail or "").lower() in (
            "safe", "bank", "vault", "personal_vault") \
            else str(rail or "").lower()

    @staticmethod
    def _norm_dest(dest: str) -> str:
        # dest "safe" reroutes to the recipient's Personal
        # Vault bank:<member>; no safe liability is ever booked.
        return "bank" if str(dest or "").lower() in (
            "safe", "bank", "vault", "personal_vault") \
            else str(dest or "").lower()

    def _wire_quote(self, cfg: dict[str, Any], amount: int,
                    rail: str, jurisdiction: str,
                    dest: str) -> dict[str, Any]:
        rail_n = self._norm_rail(rail)
        dest_n = self._norm_dest(dest)
        if rail_n not in ("bank", "offshore"):
            raise _Refuse("bad_rail", rail=rail)
        if dest_n not in ("wallet", "bank", "offshore"):
            raise _Refuse("bad_dest", dest=dest)
        amount_i = int(amount)
        if amount_i <= 0:
            raise _Refuse("bad_amount", amount=amount_i)
        # bank rail keeps the legacy "safe" wire-fee schedule
        conf = cfg["safe" if rail_n == "bank" else rail_n]
        fee = fee_for(amount_i, conf["wire_fee_pct"],
                      conf["wire_flat"])
        jur = None
        delay_h = 0.0
        if rail_n == "offshore":
            jur = self._jurisdiction(cfg, jurisdiction)
            fee += fee_for(amount_i, jur["surcharge_pct"], 0)
            delay_h = float(jur["delay_hours"])
        if dest_n == "offshore" and rail_n == "bank":
            raise _Refuse("bad_dest",
                          detail="Personal Vault wires settle "
                                 "to wallet/bank; use the "
                                 "offshore rail for offshore "
                                 "destinations")
        return {"rail": rail_n,
                "rail_alias": "safe" if rail_n == "bank"
                else None,
                "dest": dest_n,
                "dest_alias": "safe" if dest_n == "bank"
                and str(dest).lower() == "safe" else None,
                "amount": amount_i,
                "fee": fee, "total_debit": amount_i + fee,
                "net": amount_i,
                "jurisdiction": (jur or {}).get("id"),
                "delay_hours": delay_h,
                "fee_breakdown": {
                    "flat": int(conf["wire_flat"]),
                    "pct": conf["wire_fee_pct"],
                    "surcharge_pct": (jur or {}).get(
                        "surcharge_pct", 0)}}

    def quote_wire(self, tenant: str, sender: str, recipient: str,
                   amount: int, rail: str = "safe", *,
                   jurisdiction: str = "", dest: str = "wallet",
                   now: float | None = None) -> dict[str, Any]:
        sender_key, recipient_key = _member_key(sender), \
            _member_key(recipient)
        migration = self.migrate_legacy_safe(
            tenant, sender_key, now=now).get("migration") or {}

        def fn(state, cfg, moment):
            _require_key(sender_key, "sender")
            _require_key(recipient_key, "recipient")
            quote = self._wire_quote(cfg, amount, rail,
                                     jurisdiction, dest)
            acct = self._acct(state, sender_key)
            available = self.economy.bank_balance(
                tenant, sender_key) \
                if quote["rail"] == "bank" \
                else int(acct["offshore"].get(
                    quote["jurisdiction"]) or 0)
            quote.update({
                "sender": sender_key, "recipient": recipient_key,
                "available": available,
                "sufficient": available >= quote["total_debit"],
                "frozen": bool(acct["frozen"].get(
                    "safe" if quote["rail"] == "bank"
                    else quote["rail"])),
                "legacy_safe_claim": int(acct["safe"]),
                "migration": migration,
                "settle_at": moment + quote["delay_hours"] * 3600})
            return {"quote": quote}
        return self._read(tenant, now, fn)

    def wire(self, tenant: str, sender: str, role: str,
             recipient: str, amount: int, rail: str = "safe", *,
             jurisdiction: str = "", dest: str = "wallet",
             expected_fee: int | None = None,
             now: float | None = None,
             op_id: str = "") -> dict[str, Any]:
        """Wire money to another member.

        ``amount`` is what the recipient receives; the fee is
        debited on top.  Rail ``safe``/``bank`` is the sender's
        Personal Vault ``bank:<sender>`` and settles instantly
        (recipient wallet, or recipient Personal Vault when
        dest is ``safe``/``bank`` — dest ``safe`` reroutes to
        bank, never a safe liability).  Offshore wires book a
        pending wire that ``advance`` settles after the
        jurisdiction delay — cancellable until then, fee
        refunded on cancel.  ``expected_fee`` pins a prior
        quote: if fees changed since the quote, the wire
        refuses instead of silently charging the new schedule."""
        sender_key, recipient_key = _member_key(sender), \
            _member_key(recipient)

        def fn(state, cfg, moment, base_op):
            _require_key(sender_key, "sender")
            _require_key(recipient_key, "recipient")
            _require_role(role, _MEMBER_ROLES, "wiring")
            if sender_key == recipient_key:
                raise _Refuse("self_wire")
            quote = self._wire_quote(cfg, amount, rail,
                                     jurisdiction, dest)
            if expected_fee is not None and \
                    int(expected_fee) != quote["fee"]:
                raise _Refuse("quote_changed",
                              expected_fee=int(expected_fee),
                              fee=quote["fee"])
            acct = self._acct(state, sender_key)
            freeze_rail = "safe" if quote["rail"] == "bank" \
                else quote["rail"]
            if acct["frozen"].get(freeze_rail):
                raise _Refuse("account_frozen",
                              rail=freeze_rail,
                              legacy_safe_claim=int(acct["safe"]))
            migration = self._migrate_claim(
                tenant, sender_key, acct, moment)
            total = quote["total_debit"]
            if quote["rail"] == "bank":
                available = self.economy.bank_balance(
                    tenant, sender_key)
            else:
                available = int(acct["offshore"].get(
                    quote["jurisdiction"]) or 0)
                cap = int(cfg["offshore"]["daily_wire_cap"])
                if cap:
                    day = time.strftime(
                        "%Y-%m-%d", time.gmtime(moment))
                    sent = sum(int(w["amount"]) for w in
                               state["wires"].values()
                               if w["sender"] == sender_key and
                               w["rail"] == "offshore" and
                               w["status"] != "cancelled" and
                               time.strftime(
                                   "%Y-%m-%d", time.gmtime(
                                       w["created_at"])) == day)
                    if sent + quote["amount"] > cap:
                        raise _Refuse("daily_wire_cap", cap=cap,
                                      sent_today=sent)
            if total > available:
                raise _Refuse("insufficient_vault",
                              available=available,
                              total_debit=total,
                              migration=migration,
                              legacy_safe_claim=int(acct["safe"]))
            if quote["dest"] == "bank":
                # recipient Personal Vault credit is a bank
                # deposit: blacklist refuses before any leg
                active = self.economy.bank_blacklist(
                    tenant, recipient_key, now=moment)
                if active is not None:
                    raise _Refuse(
                        "bank_blacklisted",
                        case_id=active["case_id"],
                        until=active["until"],
                        detail="recipient bank deposits are "
                               "blacklisted; wire refused, "
                               "nothing moved")
            wire_id = self._next_id(state, "wire", "wire")
            if quote["rail"] == "bank":
                src = self.economy.bank_member(sender_key)
                dst = self.economy.bank_member(recipient_key) \
                    if quote["dest"] == "bank" else recipient_key
                try:
                    moved = self.economy.paired_move(
                        tenant, src, dst, quote["amount"],
                        "wire", f"Personal Vault wire {wire_id}",
                        now=moment, op_id=base_op + ":wire")
                    fee_moved = quote["fee"] <= 0 or \
                        self.economy.paired_move(
                            tenant, src, "", quote["fee"],
                            "wire_fee",
                            f"wire fee {wire_id}",
                            now=moment,
                            op_id=base_op + ":wire-fee")
                except BankBlacklistedError as exc:
                    raise _Refuse(
                        "bank_blacklisted",
                        case_id=exc.case_id, until=exc.until,
                        detail="recipient bank deposits are "
                               "blacklisted; wire refused"
                    ) from exc
                if not moved or not fee_moved:
                    raise _Refuse("insufficient_vault",
                                  available=available,
                                  total_debit=total)
                bank = self.economy.bank_balance(
                    tenant, sender_key)
                self._book(acct, "wire_out", -total, quote["fee"],
                           moment, f"to {recipient_key}",
                           bank_after=bank)
                if quote["dest"] == "bank":
                    recip = self._acct(state, recipient_key)
                    self._book(
                        recip, "wire_in", quote["amount"], 0,
                        moment, f"from {sender_key}",
                        bank_after=self.economy.bank_balance(
                            tenant, recipient_key))
                record = {"id": wire_id, "sender": sender_key,
                          "recipient": recipient_key, **quote,
                          "status": "settled",
                          "created_at": moment,
                          "settle_at": moment,
                          "settled_at": moment}
                state["wires"][wire_id] = record
                notify = [_notify(
                    recipient_key, "arena_wire",
                    f"💸 {quote['amount']} wired to you "
                    f"({wire_id}).",
                    f"vault:wire:{wire_id}")]
            else:
                acct["offshore"][quote["jurisdiction"]] = \
                    available - total
                self._book(acct, "wire_out", -total, quote["fee"],
                           moment, f"to {recipient_key} "
                                   f"pending {wire_id}")
                record = {"id": wire_id, "sender": sender_key,
                          "recipient": recipient_key, **quote,
                          "status": "pending",
                          "created_at": moment,
                          "settle_at": moment +
                          quote["delay_hours"] * 3600,
                          "settled_at": None,
                          "settle_failed_warned": False}
                state["wires"][wire_id] = record
                notify = [_notify(
                    sender_key, "arena_wire_pending",
                    f"💸 Offshore wire {wire_id} pending — "
                    f"settles after {quote['delay_hours']}h. "
                    f"Cancel anytime before settlement.",
                    f"vault:wire_pending:{wire_id}")]
            return {"wire": copy.deepcopy(record), "quote": quote,
                    "notify": notify, "migration": migration,
                    "_audit": ("wire",
                               f"id={wire_id} "
                               f"rail={quote['rail']} "
                               f"dest={quote['dest']} "
                               f"amount={quote['amount']} "
                               f"fee={quote['fee']} "
                               f"status={record['status']}")}
        return self._run(tenant, "wire", sender_key, op_id, now,
                         _fp("wire", sender_key, recipient_key,
                             amount, rail, jurisdiction, dest),
                         fn)

    def cancel_wire(self, tenant: str, sender: str, role: str,
                    wire_id: str, *, now: float | None = None,
                    op_id: str = "") -> dict[str, Any]:
        sender_key = _member_key(sender)

        def fn(state, cfg, moment, base_op):
            _require_key(sender_key, "sender")
            _require_role(role, _MEMBER_ROLES, "cancelling wires")
            record = state["wires"].get(wire_id)
            if not record or record["sender"] != sender_key:
                raise _Refuse("unknown_wire", wire=wire_id)
            if record["status"] != "pending":
                raise _Refuse("wire_not_pending",
                              status=record["status"])
            acct = self._acct(state, sender_key)
            refund = int(record["total_debit"])
            jid = record["jurisdiction"]
            acct["offshore"][jid] = int(
                acct["offshore"].get(jid) or 0) + refund
            self._book(acct, "wire_cancel_refund", refund, 0,
                       moment, wire_id)
            record["status"] = "cancelled"
            record["cancelled_at"] = moment
            return {"wire": copy.deepcopy(record),
                    "refunded": refund,
                    "_audit": ("wire_cancel", f"id={wire_id} "
                                              f"refund={refund}")}
        return self._run(tenant, "cancel_wire", sender_key, op_id,
                         now, _fp("wire_cancel", sender_key,
                                  wire_id), fn)

    def wires(self, tenant: str, actor: str, role: str, *,
              member: str = "", limit: int = 50,
              now: float | None = None) -> dict[str, Any]:
        actor_key = _member_key(actor)
        member_key = _member_key(member) if member else ""

        def fn(state, cfg, moment):
            _require_key(actor_key, "actor")
            auth = self._auth(tenant, actor_key, role, moment)
            if auth in ("council", "admin", "moderator"):
                scope = member_key
            elif auth == "member":
                if member_key and member_key != actor_key:
                    raise _Refuse("not_authorized")
                scope = actor_key
            else:
                raise _Refuse("not_authorized",
                              authority=auth or "none")
            rows = [copy.deepcopy(w) for w in
                    state["wires"].values()
                    if not scope or scope in (w["sender"],
                                              w["recipient"])]
            rows.sort(key=lambda w: w["created_at"])
            return {"wires": rows[-max(1, int(limit)):],
                    "total": len(rows)}
        return self._read(tenant, now, fn)

    def claim_yield(self, tenant: str, member: str, role: str, *,
                    now: float | None = None,
                    op_id: str = "") -> dict[str, Any]:
        """Move owed offshore yield into the balance once the
        treasury surplus genuinely covers it."""
        member_key = _member_key(member)

        def fn(state, cfg, moment, base_op):
            _require_key(member_key)
            _require_role(role, _MEMBER_ROLES, "claiming yield")
            acct = self._acct(state, member_key)
            owed = int(acct.get("yield_owed") or 0)
            if owed <= 0:
                raise _Refuse("no_yield_owed")
            # owed yield is already booked as a liability;
            # claiming converts it to an offshore balance, so
            # total liabilities do not grow — the claim needs
            # the reserve to cover liabilities in full, not
            # surplus on top of them.
            liabilities = self._liabilities(state)["total"]
            surplus = self.economy.treasury_balance(tenant) - \
                liabilities
            if surplus < 0:
                raise _Refuse("treasury_shortfall", owed=owed,
                              shortfall=-surplus)
            if not acct["offshore"]:
                jur = cfg["offshore"]["jurisdictions"][0]["id"]
                acct["offshore"][jur] = 0
            jid = max(acct["offshore"],
                      key=lambda j: acct["offshore"][j])
            acct["offshore"][jid] = int(acct["offshore"][jid]) \
                + owed
            acct["yield_owed"] = 0
            self._book(acct, "yield_claim", owed, 0, moment, jid)
            return {"member": member_key, "yield_claimed": owed,
                    "offshore_total": self._offshore_total(acct),
                    "_audit": ("yield_claim",
                               f"member={member_key} "
                               f"amount={owed}")}
        return self._run(tenant, "claim_yield", member_key, op_id,
                         now, _fp("yield_claim", member_key), fn)

    # ── bunker ───────────────────────────────────────────────
    def _bunker(self, state: dict[str, Any],
                cfg: dict[str, Any]) -> dict[str, Any]:
        bunker = state.setdefault("bunker", {})
        if bunker.get("supplies") is None:
            bunker["supplies"] = int(cfg["bunker"]["supplies"])
        bunker.setdefault("waitlist", [])
        bunker.setdefault("lockdown", False)
        return bunker

    @staticmethod
    def _occupants(state: dict[str, Any]) -> list[str]:
        return [m for m, a in state["accounts"].items()
                if a["bunker"]["status"] in
                ("airlock_in", "inside", "reserved")]

    def bunker_status(self, tenant: str, member: str = "", *,
                      now: float | None = None) -> dict[str, Any]:
        key = _member_key(member) if member else ""

        def fn(state, cfg, moment):
            bunker = self._bunker(state, cfg)
            occupants = self._occupants(state)
            inside = [m for m in occupants
                      if state["accounts"][m]["bunker"]["status"]
                      == "inside"]
            result: dict[str, Any] = {
                "capacity": int(cfg["bunker"]["capacity"]),
                "occupancy": len(occupants), "inside": len(inside),
                "free": max(0, int(cfg["bunker"]["capacity"]) -
                            len(occupants)),
                "supplies": bunker["supplies"],
                "lockdown": bool(bunker["lockdown"]),
                "waitlist": list(bunker["waitlist"]),
                "airlock_cycle_s": cfg["bunker"]
                ["airlock_cycle_s"],
                "entry_fee": cfg["bunker"]["entry_fee"]}
            if key:
                acct = self._acct(state, key)
                status = acct["bunker"]["status"]
                result["member"] = key
                result["bunker"] = copy.deepcopy(acct["bunker"])
                result["sheltered"] = status == "inside"
                result["effects"] = {
                    "offline_shelter": status == "inside",
                    "raid_immune": status == "inside",
                    "heat_frozen": status == "inside"}
                result["menu"] = self.bunker_menu(status)
            return result
        return self._read(tenant, now, fn)

    def is_sheltered(self, tenant: str, member: str, *,
                     now: float | None = None) -> bool:
        return bool(self.bunker_status(tenant, member, now=now)
                    .get("sheltered"))

    def enter_bunker(self, tenant: str, member: str, role: str,
                     *, now: float | None = None,
                     op_id: str = "") -> dict[str, Any]:
        """Enter the airlock.  Shelter starts only when the
        airlock cycle completes (``confirm_airlock``/tick) —
        the airlock is a state machine, not a label."""
        member_key = _member_key(member)

        def fn(state, cfg, moment, base_op):
            _require_key(member_key)
            _require_role(role, _MEMBER_ROLES, "entering the "
                                                "bunker")
            bunker = self._bunker(state, cfg)
            acct = self._acct(state, member_key)
            status = acct["bunker"]["status"]
            if status in ("airlock_in", "inside", "airlock_out"):
                raise _Refuse("already_in_bunker", status=status)
            if bunker["lockdown"] and status != "reserved":
                raise _Refuse("bunker_lockdown",
                              lockdown_reason=bunker.get(
                                  "lockdown_reason", ""))
            occupants = self._occupants(state)
            if status != "reserved" and len(occupants) >= \
                    int(cfg["bunker"]["capacity"]):
                raise _Refuse("bunker_full",
                              capacity=cfg["bunker"]["capacity"],
                              waitlist=len(bunker["waitlist"]),
                              menu=self.bunker_menu("outside"))
            fee = int(cfg["bunker"]["entry_fee"])
            if fee and not self._pay_treasury(
                    tenant, member_key, fee, moment,
                    base_op + ":bunker_fee"):
                raise _Refuse("funds", fee=fee,
                              wallet=self.economy.balance(
                                  tenant, member_key))
            taken = {a["bunker"].get("bunk") for a in
                     state["accounts"].values()
                     if a["bunker"]["status"] in
                     ("airlock_in", "inside", "reserved")}
            bunk = 1
            while bunk in taken:
                bunk += 1
            if member_key in bunker["waitlist"]:
                bunker["waitlist"].remove(member_key)
            acct["bunker"].update({
                "status": "airlock_in", "bunk": bunk,
                "airlock_until": moment + float(
                    cfg["bunker"]["airlock_cycle_s"]),
                "reserved_until": 0.0, "entered_at": moment})
            return {"member": member_key,
                    "bunker": copy.deepcopy(acct["bunker"]),
                    "fee": fee,
                    "menu": self.bunker_menu("airlock_in"),
                    "_audit": ("bunker_enter",
                               f"member={member_key} bunk={bunk} "
                               f"fee={fee}")}
        return self._run(tenant, "enter_bunker", member_key, op_id,
                         now, _fp("bunker_enter", member_key), fn)

    def confirm_airlock(self, tenant: str, member: str, role: str,
                        *, now: float | None = None,
                        op_id: str = "") -> dict[str, Any]:
        member_key = _member_key(member)

        def fn(state, cfg, moment, base_op):
            _require_key(member_key)
            _require_role(role, _MEMBER_ROLES, "cycling the "
                                                "airlock")
            acct = self._acct(state, member_key)
            status = acct["bunker"]["status"]
            if status not in ("airlock_in", "airlock_out"):
                raise _Refuse("not_in_airlock", status=status)
            until = float(acct["bunker"]["airlock_until"])
            if moment < until:
                raise _Refuse("airlock_cycling",
                              wait_s=int(until - moment))
            notify = self._complete_airlock(state, cfg, member_key,
                                            acct, moment)
            return {"member": member_key,
                    "bunker": copy.deepcopy(acct["bunker"]),
                    "notify": notify,
                    "menu": self.bunker_menu(
                        acct["bunker"]["status"]),
                    "_audit": ("airlock_cycle",
                               f"member={member_key} "
                               f"status={acct['bunker']['status']}")}
        return self._run(tenant, "confirm_airlock", member_key,
                         op_id, now,
                         _fp("airlock", member_key), fn)

    def _complete_airlock(self, state: dict[str, Any],
                          cfg: dict[str, Any], member: str,
                          acct: dict[str, Any],
                          moment: float) -> list[dict[str, Any]]:
        if acct["bunker"]["status"] == "airlock_in":
            acct["bunker"]["status"] = "inside"
            acct["bunker"]["shelter_until"] = moment + float(
                cfg["bunker"]["shelter_hours"]) * 3600
            return [_notify(
                member, "arena_bunker_inside",
                "🛡 Airlock cycled — you are sheltered offline.",
                f"vault:bunker_inside:{member}:"
                f"{int(acct['bunker']['entered_at'])}")]
        acct["bunker"].update({"status": "outside", "bunk": None,
                               "shelter_until": 0.0})
        return [_notify(
            member, "arena_bunker_outside",
            "🚪 Airlock cycled — you are outside.",
            f"vault:bunker_outside:{member}:{int(moment)}")]

    def exit_bunker(self, tenant: str, member: str, role: str, *,
                    now: float | None = None,
                    op_id: str = "") -> dict[str, Any]:
        member_key = _member_key(member)

        def fn(state, cfg, moment, base_op):
            _require_key(member_key)
            _require_role(role, _MEMBER_ROLES, "exiting the "
                                                "bunker")
            acct = self._acct(state, member_key)
            status = acct["bunker"]["status"]
            if status == "reserved":
                acct["bunker"].update({"status": "outside",
                                       "bunk": None,
                                       "reserved_until": 0.0})
            elif status in ("inside", "airlock_in"):
                acct["bunker"]["status"] = "airlock_out"
                acct["bunker"]["airlock_until"] = moment + float(
                    cfg["bunker"]["airlock_cycle_s"])
            else:
                raise _Refuse("not_in_bunker", status=status)
            return {"member": member_key,
                    "bunker": copy.deepcopy(acct["bunker"]),
                    "menu": self.bunker_menu(
                        acct["bunker"]["status"]),
                    "_audit": ("bunker_exit",
                               f"member={member_key}")}
        return self._run(tenant, "exit_bunker", member_key, op_id,
                         now, _fp("bunker_exit", member_key), fn)

    def join_waitlist(self, tenant: str, member: str, role: str,
                      *, now: float | None = None,
                      op_id: str = "") -> dict[str, Any]:
        member_key = _member_key(member)

        def fn(state, cfg, moment, base_op):
            _require_key(member_key)
            _require_role(role, _MEMBER_ROLES, "the waitlist")
            bunker = self._bunker(state, cfg)
            acct = self._acct(state, member_key)
            if acct["bunker"]["status"] != "outside":
                raise _Refuse("already_in_bunker",
                              status=acct["bunker"]["status"])
            if member_key in bunker["waitlist"]:
                raise _Refuse("already_waitlisted",
                              position=bunker["waitlist"].index(
                                  member_key) + 1)
            if len(bunker["waitlist"]) >= int(
                    cfg["bunker"]["waitlist_max"]):
                raise _Refuse("waitlist_full")
            bunker["waitlist"].append(member_key)
            return {"member": member_key,
                    "position": len(bunker["waitlist"]),
                    "_audit": ("bunker_waitlist",
                               f"member={member_key}")}
        return self._run(tenant, "join_waitlist", member_key,
                         op_id, now,
                         _fp("waitlist", member_key), fn)

    def leave_waitlist(self, tenant: str, member: str, role: str,
                       *, now: float | None = None,
                       op_id: str = "") -> dict[str, Any]:
        member_key = _member_key(member)

        def fn(state, cfg, moment, base_op):
            _require_key(member_key)
            _require_role(role, _MEMBER_ROLES, "the waitlist")
            bunker = self._bunker(state, cfg)
            if member_key not in bunker["waitlist"]:
                raise _Refuse("not_waitlisted")
            bunker["waitlist"].remove(member_key)
            return {"member": member_key, "removed": True,
                    "_audit": ("bunker_waitlist_leave",
                               f"member={member_key}")}
        return self._run(tenant, "leave_waitlist", member_key,
                         op_id, now,
                         _fp("waitlist_leave", member_key), fn)

    def set_lockdown(self, tenant: str, actor: str, role: str,
                     on: bool, *, reason: str = "",
                     now: float | None = None,
                     op_id: str = "") -> dict[str, Any]:
        """Admin/council lockdown: no new entries (reservations
        and exits still honoured — lockdown never traps)."""
        actor_key = _member_key(actor)

        def fn(state, cfg, moment, base_op):
            _require_key(actor_key, "actor")
            auth = self._require_council_or_admin(
                tenant, actor_key, role, moment, "bunker lockdown")
            bunker = self._bunker(state, cfg)
            bunker["lockdown"] = bool(on)
            bunker["lockdown_reason"] = _clean_text(reason, 200) \
                if on else ""
            return {"lockdown": bool(on),
                    "notify": [_notify(
                        "group", "arena_bunker_lockdown",
                        f"🛡 Bunker lockdown "
                        f"{'ON' if on else 'lifted'}"
                        + (f": {reason}" if reason and on
                           else "."),
                        f"vault:lockdown:{base_op}")],
                    "_audit": ("bunker_lockdown",
                               f"on={bool(on)} auth={auth}")}
        return self._run(tenant, "set_lockdown", actor_key, op_id,
                         now, _fp("lockdown", actor_key, on), fn)

    def restock_bunker(self, tenant: str, actor: str, role: str,
                       supplies: int, *,
                       now: float | None = None,
                       op_id: str = "") -> dict[str, Any]:
        actor_key = _member_key(actor)

        def fn(state, cfg, moment, base_op):
            _require_key(actor_key, "actor")
            auth = self._require_council_or_admin(
                tenant, actor_key, role, moment, "restocking")
            if int(supplies) <= 0:
                raise _Refuse("bad_amount", supplies=supplies)
            bunker = self._bunker(state, cfg)
            bunker["supplies"] = int(bunker["supplies"]) + \
                int(supplies)
            bunker["low_warned"] = False
            bunker["empty_warned"] = False
            return {"supplies": bunker["supplies"],
                    "_audit": ("bunker_restock",
                               f"added={int(supplies)} "
                               f"auth={auth}")}
        return self._run(tenant, "restock_bunker", actor_key,
                         op_id, now,
                         _fp("restock", actor_key, supplies), fn)

    # ── tick ─────────────────────────────────────────────────
    def advance(self, tenant: str, *, now: float | None = None,
                op_id: str = "") -> dict[str, Any]:
        """One vaults tick: airlock completion, shelter expiry,
        reservation expiry + waitlist promotion, supplies
        depletion, offshore wire settlement, yield accrual.

        Status/flag-guarded transitions: a second tick
        re-notifies and re-settles nothing."""
        def fn(state, cfg, moment, base_op):
            events: list[dict[str, Any]] = []
            notify: list[dict[str, Any]] = []
            bunker = self._bunker(state, cfg)
            # supplies deplete for the elapsed period first,
            # while the occupants who consumed them are still
            # recorded inside (shelter expiry below must not
            # erase the consumption that already happened).
            inside_before = [a for a in state["accounts"].values()
                             if a["bunker"]["status"] == "inside"]
            last = float(bunker.get("last_supply_at") or 0)
            if not last and inside_before:
                last = min(float(a["bunker"].get("entered_at")
                                 or moment)
                           for a in inside_before)
            if last and inside_before and moment > last:
                used = int((moment - last) / 3600 *
                           len(inside_before) *
                           float(cfg["bunker"]
                                 ["supply_per_person_hour"]))
                if used:
                    bunker["supplies"] = max(
                        0, int(bunker["supplies"]) - used)
                    events.append({"kind": "supplies_used",
                                   "used": used,
                                   "supplies": bunker["supplies"]})
            bunker["last_supply_at"] = moment
            for member, acct in list(state["accounts"].items()):
                status = acct["bunker"]["status"]
                if status in ("airlock_in", "airlock_out") and \
                        float(acct["bunker"]["airlock_until"]) \
                        <= moment:
                    notify += self._complete_airlock(
                        state, cfg, member, acct, moment)
                    events.append({"kind": "airlock_completed",
                                   "member": member,
                                   "status": acct["bunker"]
                                   ["status"]})
                elif status == "inside" and \
                        float(acct["bunker"]["shelter_until"]) \
                        <= moment:
                    acct["bunker"]["status"] = "airlock_out"
                    acct["bunker"]["airlock_until"] = moment + \
                        float(cfg["bunker"]["airlock_cycle_s"])
                    events.append({"kind": "shelter_expired",
                                   "member": member})
                    notify.append(_notify(
                        member, "arena_shelter_expired",
                        "🛡 Shelter time ended — cycling out "
                        "through the airlock.",
                        f"vault:shelter_expired:{member}:"
                        f"{int(acct['bunker']['entered_at'])}"))
                elif status == "reserved" and \
                        float(acct["bunker"]["reserved_until"]) \
                        <= moment:
                    acct["bunker"].update(
                        {"status": "outside", "bunk": None,
                         "reserved_until": 0.0})
                    events.append({"kind": "reservation_expired",
                                   "member": member})
            inside = sum(1 for a in state["accounts"].values()
                         if a["bunker"]["status"] == "inside") \
                or len(inside_before)
            if inside and int(bunker["supplies"]) <= int(
                    cfg["bunker"]["low_supplies"]) and \
                    not bunker.get("low_warned"):
                bunker["low_warned"] = True
                events.append({"kind": "supplies_low",
                               "supplies": bunker["supplies"]})
                notify.append(_notify(
                    "group", "arena_bunker_supplies_low",
                    f"🛡 Bunker supplies low "
                    f"({bunker['supplies']}) — restock soon.",
                    f"vault:supplies_low:{int(moment)}"))
            if inside and int(bunker["supplies"]) == 0 and \
                    not bunker.get("empty_warned"):
                bunker["empty_warned"] = True
                events.append({"kind": "supplies_empty"})
                notify.append(_notify(
                    "group", "arena_bunker_supplies_empty",
                    "🛡 Bunker supplies are EMPTY.",
                    f"vault:supplies_empty:{int(moment)}"))
            # waitlist promotion into free bunks
            while bunker["waitlist"] and \
                    len(self._occupants(state)) < int(
                        cfg["bunker"]["capacity"]) and \
                    not bunker["lockdown"]:
                member = bunker["waitlist"].pop(0)
                acct = self._acct(state, member)
                if acct["bunker"]["status"] != "outside":
                    continue
                acct["bunker"].update({
                    "status": "reserved",
                    "reserved_until": moment + float(
                        cfg["bunker"]["reserve_minutes"]) * 60})
                events.append({"kind": "waitlist_promoted",
                               "member": member})
                notify.append(_notify(
                    member, "arena_bunker_reserved",
                    "🛡 A bunk opened — reserved for you. "
                    "Enter the airlock before it lapses.",
                    f"vault:bunker_reserved:{member}:"
                    f"{int(moment)}"))
            # offshore wire settlement
            for record in state["wires"].values():
                if record["status"] != "pending" or \
                        float(record["settle_at"]) > moment:
                    continue
                if record["dest"] == "wallet":
                    if not self._grant_treasury(
                            tenant, record["recipient"],
                            int(record["amount"]),
                            "offshore wire", moment,
                            f"vault:settle:{record['id']}"):
                        if not record.get("settle_failed_warned"):
                            record["settle_failed_warned"] = True
                            events.append(
                                {"kind": "wire_settle_failed",
                                 "id": record["id"]})
                            notify.append(_notify(
                                "group",
                                "arena_wire_settle_failed",
                                f"💸 Wire {record['id']} cannot "
                                f"settle: treasury shortfall. "
                                f"Claim preserved.",
                                f"vault:settle_failed:"
                                f"{record['id']}"))
                        continue
                elif record["dest"] in ("safe", "bank"):
                    # dest safe reroutes to the recipient's
                    # Personal Vault bank:<member> (incl. legacy
                    # pending records); shortfall/blacklist
                    # holds the wire pending, claim intact.
                    recip = self._acct(state, record["recipient"])
                    try:
                        settled_leg = \
                            self.economy.treasury_to_bank_vault(
                                tenant, record["recipient"],
                                int(record["amount"]),
                                now=moment,
                                op_id=f"vault:settle:"
                                      f"{record['id']}")
                        hold_reason = "treasury_shortfall"
                    except BankBlacklistedError:
                        settled_leg = False
                        hold_reason = "bank_blacklisted"
                    if not settled_leg:
                        if not record.get(
                                "settle_failed_warned"):
                            record["settle_failed_warned"] = True
                            events.append(
                                {"kind": "wire_settle_failed",
                                 "id": record["id"],
                                 "reason": hold_reason})
                            notify.append(_notify(
                                "group",
                                "arena_wire_settle_failed",
                                f"💸 Wire {record['id']} cannot "
                                f"settle into the Personal "
                                f"Vault: {hold_reason}. Claim "
                                f"preserved.",
                                f"vault:settle_failed:"
                                f"{record['id']}"))
                        continue
                    record["dest"] = "bank"
                    self._book(
                        recip, "wire_in", int(record["amount"]),
                        0, moment, f"from {record['sender']}",
                        bank_after=self.economy.bank_balance(
                            tenant, record["recipient"]))
                else:  # dest offshore liability credit
                    recip = self._acct(state, record["recipient"])
                    jid = record["jurisdiction"]
                    recip["offshore"][jid] = int(
                        recip["offshore"].get(jid) or 0) + \
                        int(record["amount"])
                    self._book(recip, "wire_in",
                               int(record["amount"]), 0, moment,
                               f"from {record['sender']}")
                record["status"] = "settled"
                record["settled_at"] = moment
                events.append({"kind": "wire_settled",
                               "id": record["id"]})
                notify.append(_notify(
                    record["recipient"], "arena_wire_settled",
                    f"💸 Offshore wire {record['id']} settled: "
                    f"{record['amount']}.",
                    f"vault:wire_settled:{record['id']}"))
            # offshore yield from genuine surplus only
            jurisdictions = {e["id"]: e for e in cfg["offshore"]
                             ["jurisdictions"]}
            for member, acct in state["accounts"].items():
                total = self._offshore_total(acct)
                if not total or not acct.get("yield_at"):
                    continue
                days = (moment - float(acct["yield_at"])) / 86400
                if days < 1:
                    continue
                whole_days = int(days)
                earned = 0
                for jid, balance in acct["offshore"].items():
                    bps = float((jurisdictions.get(jid) or {})
                                .get("yield_bps_day") or 0)
                    earned += int(int(balance) * bps / 10000 *
                                  whole_days)
                acct["yield_at"] = float(acct["yield_at"]) + \
                    whole_days * 86400
                if earned <= 0:
                    continue
                liabilities = self._liabilities(state)["total"]
                surplus = self.economy.treasury_balance(tenant) \
                    - liabilities
                paid = min(earned, max(0, surplus))
                if paid:
                    jid = max(acct["offshore"],
                              key=lambda j: acct["offshore"][j])
                    acct["offshore"][jid] = int(
                        acct["offshore"][jid]) + paid
                    self._book(acct, "yield", paid, 0, moment, jid)
                if earned - paid:
                    acct["yield_owed"] = int(
                        acct.get("yield_owed") or 0) + \
                        (earned - paid)
                events.append({"kind": "yield_accrued",
                               "member": member,
                               "earned": earned, "paid": paid,
                               "owed": earned - paid})
            return {"events": events, "notify": notify,
                    "_audit": ("advance",
                               f"events={len(events)}")
                    if events else None}
        # fingerprint excludes `now`: the op id IS the tick
        # identity, a duplicate firing at a later clock replays
        # the receipt instead of conflicting with it
        return self._run(tenant, "advance", "", op_id, now,
                         _fp("advance"), fn)

    # ── menus / buttons ──────────────────────────────────────
    def menu(self, menu_id: str = "home") -> dict[str, Any]:
        spec = VAULT_MENUS.get(menu_id) or VAULT_MENUS["home"]
        return render_buttons(spec["title"], "",
                              list(spec["actions"]),
                              prefix="vault")

    def bunker_menu(self, status: str) -> dict[str, Any]:
        if status == "outside":
            actions = [_a("bunker_enter", "🚪 Enter airlock"),
                       _a("bunker_waitlist", "⏳ Join waitlist")]
        elif status == "reserved":
            actions = [_a("bunker_enter", "🚪 Claim bunk"),
                       _a("bunker_exit", "↩ Release reservation")]
        elif status in ("airlock_in", "airlock_out"):
            actions = [_a("bunker_confirm", "✅ Cycle airlock")]
        else:  # inside
            actions = [_a("bunker_exit", "🚪 Exit via airlock"),
                       _a("bunker_status", "🛡 Shelter status")]
        actions.append(_a("home", "⬅ Back"))
        return render_buttons("🛡 Shelter Bunker", f"Status: {status}",
                              actions, prefix="vault")

    def account_menu(self, rail: str = "safe") -> dict[str, Any]:
        # safe/bank rail = Personal Vault; safe_* ids kept.
        bank_rail = self._norm_rail(rail) == "bank"
        prefix = "safe" if bank_rail else rail
        title = PERSONAL_VAULT_LABEL if bank_rail \
            else rail.title()
        actions = [_a(f"{prefix}_deposit", "⬇ Deposit"),
                   _a(f"{prefix}_withdraw", "⬆ Withdraw"),
                   _a(f"{prefix}_wire", "💸 Wire"),
                   _a("statement", "🧾 Statement")]
        return render_buttons(f"🏦 {title}", "", actions,
                              prefix="vault")

    @staticmethod
    def parse_menu_reply(text: Any, menu: dict[str, Any]
                         ) -> str | None:
        return parse_button(text, menu.get("actions") or [],
                            prefix="vault")
