"""Arena engine: the living-world economy/governance department.

Wave 26 (builder F) — benchmarked against the living-world-class
WhatsApp arena bot (button menus, Season 3, daily streak, office
hours, nightlife, wallet/deposit; amendment: dirty/clean money,
enforcement heat, laundering, snitching/raids, daily caps,
real-time active windows, 24/7 crypto/forex/stocks/rent/board,
daytime passport/visa, president/governors, referendum laws, tax
holidays, citizens voting with council barred) and built to
surpass it on Devon's terms:

* **Tenant-owned, global.**  Timezone, day/night windows, theme
  labels, currency display, locale, regions, tax, caps — all
  per-tenant config with global presets (see :mod:`.config`).
  Nigeria/WAT/GTA is one preset, never a hardcoded assumption.
* **One money supply.**  Sparks live in the canonical group
  economy ledger (:class:`GroupEconomy`); arena state tracks only
  the *dirty subset* of a wallet, heat, streaks, offices, games.
  Every money leg carries an ``op_id`` into the ledger, and every
  arena operation is receipt-idempotent: a retry returns the
  original result and moves nothing twice.
* **Canonical identity + isolation.**  Members fold through
  ``canonical_member_key`` (JID spellings = one person); state is
  one file per tenant under a collision-proof stem; group-admin
  config goes through tenancy principals (system owner is NOT a
  tenant principal).
* **Audit + notifications.**  Every mutation appends to a bounded
  per-tenant audit log; user-facing events return notification
  intents the surface delivers exactly-once through the shared
  notification ledger (:meth:`Arena.deliver_notifications`).

Fake transport only in tests; no network anywhere in this module.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import random
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from ..community.department import safe_group_stem
from ..community.group_economy import CURRENCY_DISCLAIMER, GroupEconomy, canonical_member_key
from ..community.tenancy import Principal, can, tenant_id_of
from .board import CHANCE_CARDS, JAIL_INDEX, board_for, owns_set, render_board, rent_for
from .clock import local_date, phase_at, window_label
from .config import (
    ASSETS,
    BOTTLES,
    HEIST_ROLES,
    HEIST_TARGETS,
    JOB_LADDER,
    PRESETS,
    PROPERTIES,
    format_money,
    resolve_config,
    validate_patch,
)
from .menu_pagination import paginate_menu
from .menus import build_menu, render_numbered, render_telegram, render_whatsapp

__all__ = ["Arena", "ArenaError", "CORE_QUEST_EVENTS",
           "quest_events_for"]

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows host
    fcntl = None  # type: ignore[assignment]

_DATA_DIR = Path.home() / ".devon" / "arena"
# Role vocabulary is tenant-local and explicit.  Bare "owner" is
# deliberately NOT an alias: it is ambiguous between the system
# owner (never a tenant principal) and the group's owner, and
# silently mapping it to group_owner is exactly how a system-owner
# identity would leak arena config in someone else's group.
# Callers must say group_owner/group_admin (the room's own
# principals) or system_owner (refused by can()).
_ADMIN_ALIASES = {"admin": "group_admin",
                  "group_owner": "group_owner",
                  "group_admin": "group_admin",
                  "moderator": "moderator", "member": "member",
                  "system_owner": "system_owner"}


class ArenaError(RuntimeError):
    """Malformed arena call (bad tenant, bad config...)."""


class _Refuse(Exception):
    def __init__(self, reason: str, **extra: Any) -> None:
        super().__init__(reason)
        self.reason = reason
        self.extra = extra


def _member_record() -> dict[str, Any]:
    return {
        "dirty": 0, "heat": 0.0, "heat_at": 0.0, "jail_until": 0.0,
        "shield_until": 0.0, "prestige": 0, "score_total": 0,
        "checkin": {"last_day": "", "streak": 0, "best": 0,
                    "freezes": 0, "total": 0},
        "work": {"job_id": "", "shifts": 0, "xp": 0,
                 "last_shift_at": 0.0, "promotions": 0},
        "club": {"pass_until": 0.0, "bottles": {}, "party_id": ""},
        "cooldowns": {}, "daily": {"date": "", "cats": {}},
        "interest_last_day": "", "rent_last_day": "",
        "holdings": {}, "leveraged_btc": [], "properties": [],
        "passport": None, "visas": {}, "citizen": None,
        "menu": None, "badges": [],
    }


def _empty_state() -> dict[str, Any]:
    return {
        "config_overrides": {}, "members": {}, "parties": {},
        "heists": {}, "board_games": {}, "markets": {},
        "season": None, "season_archive": [], "season_counter": 0,
        "governance": {"offices": {}, "office_history": [],
                       "elections": [], "referendums": [],
                       "laws": [], "region_tax": {}},
        "receipts": {}, "audit": [], "counters": {},
    }


# ── core-verb quest events (wave 31) ────────────────────────────
# The engine owns core-verb semantics, so it owns the derivation
# of quest events from a core result: which canonical event(s) a
# successful verb proves, for whom, with what amount, and whether
# it was a mutation (auto-starts onboarding) or a read/visit
# (banks explore progress on an existing quest only).  The
# surface binding feeds these into quests.record_event under an
# op_id derived from the command op_id, so a redelivered message
# replays the quest receipt instead of double-counting, and a
# crash between the core verb and the feed heals on redelivery.
# Amounts ride only deposit-style events: spraying 500 must never
# complete an "explore 2 places" step in one tap.
#
# command -> ((event, source, mutating), ...); ``source`` is the
# distinct place/activity for explore dedupe (club != markets).
CORE_QUEST_EVENTS: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "arena_home": (("explore", "home", False),),
    "arena_checkin": (("checkin", "checkin", True),),
    "arena_wallet": (("wallet", "wallet", False),),
    "arena_deposit": (("deposit", "bank", True),),
    "arena_withdraw": (("withdraw", "bank", True),),
    "arena_interest": (("interest", "bank", True),),
    "arena_launder": (("launder", "launder", True),),
    "arena_shield": (("shield", "shield", True),),
    "arena_work": (("work_shift", "work", True),),
    "arena_jobs": (("explore", "jobs", False),),
    "arena_rent": (("rent", "property", True),),
    "arena_night": (("nightlife", "nightlife", False),),
    "arena_club": (("club", "club", True),),
    "arena_bottle": (("bottle", "club", True),
                     ("club", "club", True)),
    "arena_party": (("party", "club", True),
                    ("club", "club", True)),
    "arena_spray": (("spray", "club", True),
                    ("club", "club", True)),
    "arena_hustle": (("hustle", "hustle", True),
                     ("nightlife", "hustle", True)),
    "arena_heist": (("nightlife", "heist", False),),
    "arena_heist_start": (("heist", "heist", True),
                          ("nightlife", "heist", True)),
    "arena_heist_join": (("heist", "heist", True),
                         ("nightlife", "heist", True)),
    "arena_heist_go": (("heist", "heist", True),
                       ("nightlife", "heist", True)),
    "arena_rob": (("rob", "rob", True),
                  ("nightlife", "rob", True)),
    "arena_snitch": (("snitch", "snitch", True),
                     ("nightlife", "snitch", True)),
    "arena_markets": (("markets", "markets", False),),
    "arena_buy": (("trade", "markets", True),
                  ("markets", "markets", True)),
    "arena_sell": (("trade", "markets", True),
                   ("markets", "markets", True)),
    "arena_portfolio": (("markets", "portfolio", False),),
    "arena_property": (("property", "property", True),
                       ("markets", "property", True)),
    "arena_season": (("season", "season", False),),
    "arena_gov": (("gov", "gov", False),),
    "arena_citizen": (("registered", "citizen", True),
                      ("gov", "gov", True)),
    "arena_offices": (("gov", "gov", False),),
    "arena_nominate": (("nominate", "gov", True),
                       ("gov", "gov", True)),
    "arena_vote": (("vote", "gov", True),
                   ("gov", "gov", True)),
    "arena_referendum": (("referendum", "gov", True),
                         ("gov", "gov", True)),
    "arena_tax": (("gov", "gov", False),),
    "arena_passport": (("passport", "passport", True),),
    "arena_visa": (("visa", "passport", True),
                   ("passport", "passport", True)),
    "arena_board": (("board", "board", True),),
    "arena_board_join": (("board", "board", True),),
    "arena_board_roll": (("board", "board", True),),
    "arena_board_buy": (("board", "board", True),),
    # Fun / living-world kinds (post-wave-31 catalog growth):
    # play verbs are mutating quest progress, page views bank
    # explore like arena_home/arena_jobs.  Every core kind except
    # arena_config derives events — a new kind without a row here
    # silently starves quests (the wave-70 new-node failure).
    "arena_fun": (("explore", "fun", False),),
    "arena_minigame": (("minigame", "fun", True),
                       ("explore", "fun", True)),
    "arena_minigame_answer": (("minigame", "fun", True),
                              ("explore", "fun", True)),
    "arena_streak": (("explore", "streak", False),),
    "arena_theme": (("explore", "theme", False),),
    "arena_fun_event": (("fun_event", "fun", True),
                        ("explore", "fun", True)),
    "arena_season_arc": (("explore", "season", False),),
    "arena_coop": (("coop", "fun", True),
                   ("explore", "fun", True)),
    "arena_duel": (("duel", "fun", True),
                   ("explore", "fun", True)),
    "arena_fonts": (("explore", "fonts", False),),
    "arena_festival": (("explore", "festival", False),),
    "arena_chronicle": (("explore", "chronicle", False),),
    "arena_world_map": (("explore", "world_map", False),),
    "arena_design_audit": (("explore", "design", False),),
    "arena_today": (("explore", "today", False),),
    "arena_claim": (("claim", "fun", True),
                    ("explore", "fun", True)),
    "arena_journey": (("explore", "journey", False),),
    "arena_poster": (("explore", "poster", False),),
    # arena_config: tenant administration, never quest progress
}

# Refusals that PROVE the underlying daily event already happened
# (the member checked in before the quest existed / after a
# reset): bank it once per tenant-local day via dedupe_key, so
# onboarding never dead-ends until tomorrow.
_PROVEN_DAILY_REFUSALS = {
    "arena_checkin": ("already_checked_in", "checkin"),
    "arena_interest": ("already_claimed", "interest"),
    "arena_rent": ("already_claimed", "rent"),
}


def quest_events_for(command: str, member: str,
                     result: dict[str, Any],
                     args: Any = ()) -> list[dict[str, Any]]:
    """Quest events a core-command result proves (wave 31).

    Pure derivation over ``(command, result, args)`` — the same
    list for the original dispatch and any duplicate replay, so
    the binding can feed it under a derived op_id exactly once.
    Each entry: ``{member, event, amount, source, mutating,
    command}`` plus ``dedupe_key`` for proven-daily refusals.
    Heist resolution feeds every crew member, not just the
    leader who tapped go."""
    name = str(command or "").strip().lower().lstrip("/")
    if name and not name.startswith("arena_"):
        name = f"arena_{name}"
    # Wave-50 naming: pre-rename board kinds prove the same events
    name = {"arena_monopoly": "arena_board",
            "arena_monopoly_join": "arena_board_join",
            "arena_monopoly_roll": "arena_board_roll",
            "arena_monopoly_buy": "arena_board_buy"}.get(name, name)
    if not isinstance(result, dict):
        return []
    argv = [str(a).lower() for a in (args or ())]
    if not result.get("ok"):
        proven = _PROVEN_DAILY_REFUSALS.get(name)
        if proven and result.get("reason") == proven[0] \
                and result.get("day"):
            event = proven[1]
            return [{"member": str(member), "event": event,
                     "amount": 1, "source": event,
                     "mutating": True, "command": name,
                     "dedupe_key": f"{event}:{result['day']}"}]
        return []
    spec = CORE_QUEST_EVENTS.get(name)
    if name == "arena_markets" and len(argv) >= 2 \
            and argv[0] in ("btc", "bitcoin") \
            and argv[1] in ("long", "short", "close"):
        # leveraged BTC desk trades prove trade progress,
        # like spot buy/sell; desk reads stay explore
        spec = (("trade", "crypto_desk", True),
                ("markets", "crypto_desk", True))
    if not spec:
        return []
    # subverb reads hiding inside mutating primaries
    read_only = False
    if name == "arena_property" and not (
            argv and argv[0] in ("buy", "sell")):
        read_only = True
    elif name == "arena_referendum" and not (
            argv and argv[0] in ("propose", "vote", "close")):
        read_only = True
    elif name == "arena_board" and (
            (argv and argv[0] in ("state", "board"))
            or result.get("game")):
        read_only = True
    elif name == "arena_passport" and result.get("menu"):
        read_only = True
    members = [str(member)]
    if name == "arena_heist_go":
        crew = result.get("crew")
        if isinstance(crew, dict) and crew:
            members = [str(m) for m in crew]
    events: list[dict[str, Any]] = []
    for who in members:
        for event, source, mutating in spec:
            amount = 1
            if event == "deposit":
                amount = max(1, int(result.get("amount") or 1))
            events.append({
                "member": who, "event": event, "amount": amount,
                "source": source,
                "mutating": bool(mutating and not read_only),
                "command": name})
    return events


class Arena:
    """Living-world department over one GroupEconomy ledger."""

    def __init__(self, economy: GroupEconomy | None = None, *,
                 data_dir: Path | str | None = None,
                 economy_dir: Path | str | None = None,
                 price_fn: Callable[[str], Any] | None = None
                 ) -> None:
        """``price_fn(symbol)`` feeds the leveraged BTC desk:
        a quote dict (``price`` plus ``quote_ts``/``freshness``
        as :func:`nomorals.integrations.market_data.quote`
        returns), a ``(price, quote_ts)`` pair, or a bare price
        (an explicit injected price, fresh at call time).  The
        default is the real ``market_data.quote`` for BTC,
        imported lazily so arena import never touches network
        code."""
        self.economy = economy or GroupEconomy(economy_dir)
        self.data_dir = Path(data_dir) if data_dir else _DATA_DIR
        self.price_fn = price_fn
        self._lock = threading.RLock()

    # ── store ────────────────────────────────────────────────────
    def _path(self, tenant: str) -> Path:
        return self.data_dir / safe_group_stem(tenant) / "arena.json"

    def _load(self, tenant: str) -> dict[str, Any]:
        path = self._path(tenant)
        if not path.exists():
            return _empty_state()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ArenaError(
                f"arena state unreadable for {tenant}: {exc}") from exc
        state = _empty_state()
        if isinstance(data, dict):
            state.update(data)
        # Wave-50 naming: pre-rename board games bucket migrates
        # on load; the next save persists only the new key.
        if "monopoly_games" in state:
            legacy = state.pop("monopoly_games") or {}
            merged = dict(legacy)
            merged.update(state.get("board_games") or {})
            state["board_games"] = merged
        return state

    def _save(self, tenant: str, state: dict[str, Any]) -> None:
        # Wave 28 root fix: stamp the tenant INTO its own state.
        # The directory stem is a reversible encoding, but a tick
        # enumerating "known tenants" must never have to guess a
        # tenant back out of a filename (legacy stems are lossy);
        # the record carries its own identity, like every other
        # group record in the system.
        state["tenant"] = tenant
        path = self._path(tenant)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False),
                       encoding="utf-8")
        os.replace(tmp, path)

    @staticmethod
    def _decode_stem(stem: str) -> str | None:
        """Inverse of ``safe_group_stem`` for pre-wave-28 state
        files that carry no tenant stamp.  Returns the tenant
        only when the decode round-trips exactly and names a
        valid tenant — a lossy legacy stem decodes to nothing
        rather than to a guessed tenant."""
        out: list[str] = []
        i = 0
        while i < len(stem):
            ch = stem[i]
            if ch != "_":
                out.append(ch)
                i += 1
            elif stem[i:i + 2] == "__":
                out.append("_")
                i += 2
            elif stem[i:i + 2] == "_x":
                end = stem.find("_", i + 2)
                if end < 0:
                    return None
                try:
                    out.append(chr(int(stem[i + 2:end], 16)))
                except ValueError:
                    return None
                i = end + 1
            else:
                out.append(":")
                i += 1
        tenant = "".join(out)
        try:
            tenant = tenant_id_of(tenant)
        except Exception:  # noqa: BLE001 - not a tenant stem
            return None
        return tenant if safe_group_stem(tenant) == stem else None

    def known_tenants(self) -> dict[str, Any]:
        """Every tenant with arena state on disk — the tick's
        enumeration source (wave 28).

        Reads the tenant stamp wave 28 writes into each state
        file; pre-stamp files fall back to the reversible stem
        decode (round-trip verified).  Unreadable/foreign files
        are reported in ``skipped``, never silently ticked as a
        guessed tenant and never allowed to block the rest."""
        tenants: list[str] = []
        skipped: list[dict[str, str]] = []
        if not self.data_dir.is_dir():
            return {"tenants": [], "skipped": []}
        for child in sorted(self.data_dir.iterdir()):
            state_file = child / "arena.json"
            if not child.is_dir() or not state_file.is_file():
                continue
            tenant = None
            try:
                data = json.loads(
                    state_file.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    stamped = str(data.get("tenant") or "").strip()
                    if stamped:
                        tenant = tenant_id_of(stamped)
            except Exception as exc:  # noqa: BLE001 - isolate file
                skipped.append({"stem": child.name,
                                "error": f"{type(exc).__name__}: "
                                         f"{exc}"[:200]})
                continue
            if tenant is None:
                tenant = self._decode_stem(child.name)
            if tenant is None:
                skipped.append({"stem": child.name,
                                "error": "no tenant stamp and stem "
                                         "does not round-trip"})
                continue
            # the stamp must agree with where the file lives, or
            # a copied/misfiled state would tick the wrong room
            if safe_group_stem(tenant) != child.name:
                skipped.append({"stem": child.name,
                                "error": "tenant stamp disagrees "
                                         "with state location"})
                continue
            tenants.append(tenant)
        return {"tenants": sorted(dict.fromkeys(tenants)),
                "skipped": skipped}

    def _run(self, tenant: str, op_id: str, now: float | None,
             fn: Callable[[dict[str, Any], dict[str, Any], float, str],
                          dict[str, Any]]) -> dict[str, Any]:
        """One serialized, receipt-idempotent arena operation.

        Money legs run (with derived op_ids) before the state save;
        a crash/retry replays the transition while the economy
        ledger dedupes every leg — exactly-once end to end.
        """
        tenant = tenant_id_of(tenant)
        moment = float(now if now is not None else time.time())
        base_op = str(op_id or uuid.uuid4().hex)
        with self._lock:
            lock_path = self._path(tenant).parent / "arena.lock"
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            with open(lock_path, "a+", encoding="utf-8") as lock_fh:
                if fcntl is not None:
                    fcntl.flock(lock_fh, fcntl.LOCK_EX)
                try:
                    state = self._load(tenant)
                    if op_id and op_id in state["receipts"]:
                        replay = copy.deepcopy(
                            state["receipts"][op_id])
                        replay["duplicate"] = True
                        return replay
                    cfg = self._effective_cfg(state, moment)
                    if not cfg.get("enabled", True):
                        result = {"ok": False, "reason": "disabled"}
                    else:
                        try:
                            result = fn(state, cfg, moment, base_op)
                        except _Refuse as refuse:
                            result = {"ok": False,
                                      "reason": refuse.reason,
                                      **refuse.extra}
                    result.setdefault("ok", True)
                    if op_id:
                        state["receipts"][op_id] = copy.deepcopy(result)
                        # bounded receipts; oldest evicted first
                        while len(state["receipts"]) > 2000:
                            state["receipts"].pop(
                                next(iter(state["receipts"])))
                    self._save(tenant, state)
                    return result
                finally:
                    if fcntl is not None:
                        fcntl.flock(lock_fh, fcntl.LOCK_UN)

    def _read(self, tenant: str, now: float | None,
              fn: Callable[[dict[str, Any], dict[str, Any], float],
                           dict[str, Any]]) -> dict[str, Any]:
        tenant = tenant_id_of(tenant)
        moment = float(now if now is not None else time.time())
        with self._lock:
            state = self._load(tenant)
            return fn(state, self._effective_cfg(state, moment), moment)

    # ── config / laws ────────────────────────────────────────────
    def _effective_cfg(self, state: dict[str, Any],
                       now: float) -> dict[str, Any]:
        cfg = resolve_config(state.get("config_overrides") or {})
        cfg["_tax_holiday_until"] = 0.0
        for law in state["governance"]["laws"]:
            if law.get("status") != "active":
                continue
            if law.get("expires_at") and \
                    float(law["expires_at"]) <= now:
                continue
            kind, params = law.get("kind"), law.get("params") or {}
            if kind == "tax_rate":
                cfg["governance"]["tax_rate_pct"] = float(
                    params.get("rate_pct", cfg["governance"]
                               ["tax_rate_pct"]))
            elif kind == "tax_holiday":
                cfg["_tax_holiday_until"] = max(
                    cfg["_tax_holiday_until"],
                    float(law.get("expires_at") or 0))
            elif kind == "club_hours":
                cfg["night_window"] = [str(params["start"]),
                                       str(params["end"])]
            elif kind == "daily_cap":
                cfg["daily_caps"][str(params["category"])] = \
                    params.get("cap")
            elif kind == "launder_fee":
                cfg["dirty"]["launder_fee_pct"] = float(
                    params["fee_pct"])
            elif kind == "interest_rate":
                cfg["bank"]["interest_daily_pct"] = float(
                    params["rate_pct"])
            elif kind == "work_pay_mult":
                cfg["work"]["pay_mult"] = float(params["mult"])
        # living-world events bend the same config (clamped in
        # .events); laws and events compose, neither overrides
        from .events import merged_effects
        effects = merged_effects(state, now)
        cfg["_event_effects"] = effects
        if "work_pay_mult" in effects:
            cfg["work"]["pay_mult"] = float(
                cfg["work"]["pay_mult"]) * effects["work_pay_mult"]
        if "launder_fee_delta" in effects:
            cfg["dirty"]["launder_fee_pct"] = max(0.0, min(90.0,
                float(cfg["dirty"]["launder_fee_pct"])
                + effects["launder_fee_delta"]))
        if "interest_delta_pct" in effects:
            cfg["bank"]["interest_daily_pct"] = max(0.0,
                float(cfg["bank"]["interest_daily_pct"])
                + effects["interest_delta_pct"])
        if "tax_delta_pct" in effects:
            cfg["governance"]["tax_rate_pct"] = float(
                cfg["governance"]["tax_rate_pct"]) \
                + effects["tax_delta_pct"]
        if "heat_decay_mult" in effects:
            cfg["dirty"]["heat_decay_per_hour"] = float(
                cfg["dirty"]["heat_decay_per_hour"]) \
                * effects["heat_decay_mult"]
        return cfg

    def config(self, tenant: str, *,
               now: float | None = None) -> dict[str, Any]:
        return self._read(tenant, now, lambda s, c, n: {
            "ok": True, "config": {k: v for k, v in c.items()
                                   if not k.startswith("_")},
            "presets": sorted(PRESETS)})

    def configure(self, tenant: str, actor: str, role: str,
                  patch: dict[str, Any], *,
                  now: float | None = None,
                  op_id: str = "") -> dict[str, Any]:
        """Group-admin config.  Only the tenant's own principals
        (role group_owner/group_admin/moderator per can()) may
        configure: the system owner (role system_owner, or the
        ambiguous bare "owner") is refused — tenant settings
        belong to the group's own principals."""
        def fn(state, cfg, moment, base_op):
            self._require_admin(tenant, actor, role)
            try:
                clean = validate_patch(patch)
            except ValueError as exc:
                raise _Refuse("bad_config", detail=str(exc))
            overrides = state["config_overrides"]
            for key, value in clean.items():
                if isinstance(value, dict) and \
                        isinstance(overrides.get(key), dict):
                    merged = dict(overrides[key]); merged.update(value)
                    overrides[key] = merged
                else:
                    overrides[key] = copy.deepcopy(value)
            self._audit(state, "configure", actor,
                        f"keys={sorted(clean)}", moment)
            new_cfg = self._effective_cfg(state, moment)
            return {"ok": True,
                    "config": {k: v for k, v in new_cfg.items()
                               if not k.startswith("_")}}
        return self._run(tenant, op_id, now, fn)

    def _require_admin(self, tenant: str, actor: str,
                       role: str) -> None:
        mapped = _ADMIN_ALIASES.get(str(role or "").strip().lower(),
                                    str(role or ""))
        principal = Principal(user_id=canonical_member_key(actor),
                              role=mapped, tenant_id=tenant,
                              source="platform_status", verified=True)
        decision = can(principal, "tenant.economy_admin",
                       tenant_id=tenant)
        if not decision.allowed:
            raise _Refuse("not_admin", detail=decision.reason)

    # ── member / money helpers ───────────────────────────────────
    def _member(self, state: dict[str, Any],
                member: Any) -> tuple[str, dict[str, Any]]:
        key = canonical_member_key(member)
        if not key or self.economy.is_pseudo_member(key):
            raise _Refuse("bad_member")
        record = state["members"].setdefault(key, _member_record())
        for field_name, default in _member_record().items():
            record.setdefault(field_name, copy.deepcopy(default))
        return key, record

    def _ensure_verified(self, tenant: str, key: str) -> None:
        if not self.economy.is_verified(tenant, key):
            self.economy.verify_member(tenant, key)

    def _wallet(self, tenant: str, key: str) -> int:
        return self.economy.balance(tenant, key)

    def _dirty(self, tenant: str, key: str,
               record: dict[str, Any]) -> int:
        wallet = max(0, self._wallet(tenant, key))
        record["dirty"] = max(0, min(int(record.get("dirty") or 0),
                                     wallet))
        return record["dirty"]

    def _clean(self, tenant: str, key: str,
               record: dict[str, Any]) -> int:
        return max(0, self._wallet(tenant, key)) - \
            self._dirty(tenant, key, record)

    def _credit_earn(self, tenant: str, key: str, amount: int,
                     reason: str, ref: str, now: float,
                     op: str) -> None:
        if amount <= 0:
            return
        self._ensure_verified(tenant, key)
        entry = self.economy.award(tenant, key, int(amount), reason,
                                   ref=ref, now=now, op_id=op)
        if entry is None:
            raise _Refuse("earn_cap",
                          detail="group earn cap reached")

    def _credit_payout(self, tenant: str, key: str, amount: int,
                       reason: str, ref: str, now: float,
                       op: str) -> None:
        if amount <= 0:
            return
        self._ensure_verified(tenant, key)
        self.economy.wager_credit(tenant, key, int(amount), reason,
                                  ref=ref, now=now, op_id=op)

    def _debit_house(self, tenant: str, key: str,
                     record: dict[str, Any], amount: int,
                     now: float, op: str, *,
                     dirty_first: bool = True,
                     clean_only: bool = False) -> None:
        amount = int(amount)
        if amount <= 0:
            return
        if clean_only and amount > self._clean(tenant, key, record):
            raise _Refuse("dirty_money",
                          detail="this needs clean money; launder "
                                 "first or earn clean",
                          clean=self._clean(tenant, key, record),
                          dirty=self._dirty(tenant, key, record))
        if amount > self._wallet(tenant, key):
            raise _Refuse("funds",
                          wallet=self._wallet(tenant, key))
        if not self.economy.contribute_treasury(
                tenant, key, amount, now=now, op_id=op):
            raise _Refuse("funds",
                          wallet=self._wallet(tenant, key))
        if dirty_first:
            record["dirty"] = max(
                0, int(record.get("dirty") or 0) - amount)
        self._dirty(tenant, key, record)

    def _transfer(self, tenant: str, sender: str,
                  sender_rec: dict[str, Any], recipient: str,
                  amount: int, now: float, op: str, *,
                  dirty_first: bool = True) -> None:
        if not self.economy.transfer_taxed(
                tenant, sender, recipient, int(amount), 0,
                note="arena", now=now, op_id=op):
            raise _Refuse("funds",
                          wallet=self._wallet(tenant, sender))
        if dirty_first:
            sender_rec["dirty"] = max(
                0, int(sender_rec.get("dirty") or 0) - int(amount))

    def _tax_rate(self, cfg: dict[str, Any], state: dict[str, Any],
                  record: dict[str, Any] | None, now: float) -> float:
        if float(cfg.get("_tax_holiday_until") or 0) > now:
            return 0.0
        rate = float(cfg["governance"]["tax_rate_pct"])
        citizen = (record or {}).get("citizen") or {}
        region = citizen.get("region")
        if region:
            rate += float(state["governance"]["region_tax"]
                          .get(region, 0) or 0)
        lo = float(cfg["governance"]["tax_min_pct"])
        hi = float(cfg["governance"]["tax_max_pct"])
        return max(lo, min(hi, rate))

    def _withhold_tax(self, tenant: str, key: str,
                      record: dict[str, Any], gross: int,
                      cfg: dict[str, Any], state: dict[str, Any],
                      now: float, op: str) -> int:
        """Tax leg after a gross clean credit; returns tax taken."""
        rate = self._tax_rate(cfg, state, record, now)
        tax = int(gross * rate // 100)
        if tax > 0:
            self._debit_house(tenant, key, record, tax, now,
                              op + ":tax", dirty_first=False)
        return tax

    # ── gates / caps / heat / score / audit ──────────────────────
    def _require_phase(self, cfg: dict[str, Any], now: float,
                       phase: str) -> dict[str, Any]:
        facts = phase_at(cfg, now)
        if cfg.get("enforce_windows", True):
            ok = facts["is_day"] if phase == "day" \
                else facts["is_night"]
            if not ok:
                raise _Refuse(
                    "closed", phase=phase,
                    window=window_label(cfg, phase),
                    local_time=facts["local_time"],
                    timezone=facts["timezone"],
                    next_transition_ts=facts["next_transition_ts"],
                    detail=f"{phase} activities run "
                           f"{window_label(cfg, phase)}")
        return facts

    def _require_free(self, record: dict[str, Any], now: float) -> None:
        if float(record.get("jail_until") or 0) > now:
            raise _Refuse("jailed",
                          jail_until=float(record["jail_until"]))

    def _cooldown(self, record: dict[str, Any], name: str,
                  hours: float, now: float) -> None:
        last = float(record["cooldowns"].get(name) or 0)
        wait = hours * 3600 - (now - last)
        if last and wait > 0:
            raise _Refuse("cooldown", action=name,
                          wait_s=int(wait))

    def _daily(self, cfg: dict[str, Any], record: dict[str, Any],
               now: float) -> dict[str, int]:
        today = local_date(cfg["timezone"], now)
        if record["daily"].get("date") != today:
            record["daily"] = {"date": today, "cats": {}}
        return record["daily"]["cats"]

    def _cap_room(self, cfg: dict[str, Any], record: dict[str, Any],
                  category: str, now: float) -> int | None:
        cap = (cfg.get("daily_caps") or {}).get(category)
        if cap is None:
            return None
        used = int(self._daily(cfg, record, now).get(category) or 0)
        return max(0, int(cap) - used)

    def _cap_add(self, cfg: dict[str, Any], record: dict[str, Any],
                 category: str, amount: int, now: float) -> None:
        cats = self._daily(cfg, record, now)
        cats[category] = int(cats.get(category) or 0) + int(amount)

    def _capped(self, cfg: dict[str, Any], record: dict[str, Any],
                category: str, gross: int,
                now: float) -> tuple[int, bool]:
        room = self._cap_room(cfg, record, category, now)
        if room is None:
            return gross, False
        if room <= 0:
            raise _Refuse("daily_cap", category=category,
                          cap=(cfg.get("daily_caps") or {})
                          .get(category))
        return min(gross, room), gross > room

    def _heat(self, cfg: dict[str, Any], record: dict[str, Any],
              now: float) -> float:
        decay = float(cfg["dirty"]["heat_decay_per_hour"])
        last = float(record.get("heat_at") or 0)
        heat = float(record.get("heat") or 0)
        if last and now > last:
            heat = max(0.0, heat - decay * (now - last) / 3600)
        record["heat"] = round(min(100.0, heat), 2)
        record["heat_at"] = now
        return record["heat"]

    def _add_heat(self, cfg: dict[str, Any], record: dict[str, Any],
                  amount: float, now: float) -> float:
        heat = self._heat(cfg, record, now) + float(amount)
        record["heat"] = round(min(100.0, heat), 2)
        record["heat_at"] = now
        return record["heat"]

    def _score(self, state: dict[str, Any], key: str,
               record: dict[str, Any], points: int) -> None:
        record["score_total"] = int(record.get("score_total") or 0) \
            + int(points)
        season = state.get("season")
        if season and season.get("status") == "active":
            scores = season.setdefault("scores", {})
            scores[key] = int(scores.get(key) or 0) + int(points)

    def _audit(self, state: dict[str, Any], kind: str, actor: str,
               detail: str, now: float) -> None:
        state["audit"].append({
            "kind": kind, "actor": canonical_member_key(actor),
            "detail": str(detail)[:300], "at": now})
        state["audit"] = state["audit"][-1000:]

    def audit_log(self, tenant: str, actor: str, role: str, *,
                  limit: int = 100) -> dict[str, Any]:
        def fn(state, cfg, now):
            self._require_admin(tenant, actor, role)
            return {"ok": True,
                    "audit": state["audit"][-max(1, limit):]}
        try:
            return self._read(tenant, None, fn)
        except _Refuse as refuse:
            return {"ok": False, "reason": refuse.reason,
                    **refuse.extra}

    @staticmethod
    def _notify(member: str, kind: str, text: str,
                event_key: str) -> dict[str, Any]:
        return {"member": member, "kind": kind, "text": text,
                "event_key": event_key}

    # ── status / wallet ──────────────────────────────────────────
    def clock(self, tenant: str, *,
              now: float | None = None) -> dict[str, Any]:
        return self._read(tenant, now, lambda s, c, n: {
            "ok": True, **phase_at(c, n),
            "world": c["theme"]["world_name"]})

    def wallet(self, tenant: str, member: str, *,
               now: float | None = None) -> dict[str, Any]:
        """Wave 281 Treasury Card read: clean/dirty/bank plus
        season, market holdings at live prices, rent property
        value/rent/upkeep, tax rate and one honest net worth.
        Read-only; corrupt holdings/property rows raise named
        through the snapshot builder, never zeroed.  Open
        leveraged BTC positions ride the same card: margin is
        already out of the wallet, so position equity (margin
        + unrealized PnL) is what net worth carries — at the
        fresh quote when one serves, else at the last known
        price with the staleness named, never silently zeroed
        and never a network call when no position is open."""
        btc_quote, btc_price_status = \
            self._btc_quote_for_read(tenant, member, now)
        def fn(state, cfg, moment):
            key, record = self._member(state, member)
            wallet = self._wallet(tenant, key)
            dirty = self._dirty(tenant, key, record)
            bank = self.economy.bank_balance(tenant, key)
            season = state.get("season") or {}
            prices = self._advance_prices(tenant, state, cfg,
                                          moment)
            rows, mkt_value, mkt_cost = [], 0.0, 0.0
            for asset_id, holding in \
                    (record.get("holdings") or {}).items():
                if asset_id not in prices:
                    raise ArenaError(
                        f"arena holdings corrupt for {key}: "
                        f"unknown asset {asset_id!r}; kept, "
                        "wallet refused rather than emptied")
                price = float(prices[asset_id]["price"])
                units = float(holding.get("units") or 0)
                value = price * units
                cost = float(holding.get("avg_cost") or 0) * units
                rows.append({"asset": asset_id, "units": units,
                             "price": price,
                             "value": round(value, 2),
                             "pnl": round(value - cost, 2)})
                mkt_value += value; mkt_cost += cost
            btc_rows, btc_totals = self._btc_view(
                record, btc_quote, btc_price_status)
            if btc_quote and btc_price_status == "fresh":
                self._btc_mark(record, btc_quote, moment)
                self._save(tenant, state)
            prop_value = rent_day = upkeep_day = 0
            for owned in record.get("properties") or []:
                tier = next((t for t in PROPERTIES
                             if t["id"] == owned.get("tier")), None)
                if tier is None:
                    raise ArenaError(
                        f"arena properties corrupt for {key}: "
                        f"unknown tier {owned.get('tier')!r}; "
                        "kept, wallet refused rather than emptied")
                prop_value += int(tier["price"])
                rent_day += int(tier["rent_per_day"])
                upkeep_day += int(tier["upkeep_per_day"])
            base = {
                "ok": True, "member": key, "wallet": wallet,
                "clean": wallet - dirty, "dirty": dirty,
                "bank": bank, "total": wallet + bank,
                "heat": self._heat(cfg, record, moment),
                "heat_name": cfg["theme"]["heat_name"],
                "raid_odds_pct": self._raid_odds(cfg, record,
                                                 dirty, moment),
                "shield_until": float(record.get("shield_until")
                                      or 0),
                "jail_until": float(record.get("jail_until") or 0),
                "season": {k: season.get(k) for k in
                           ("number", "name", "status", "ends_at")},
                "season_score": int((season.get("scores") or {})
                                    .get(key) or 0),
                "holdings": rows,
                "markets_value": round(mkt_value, 2),
                "markets_pnl": round(mkt_value - mkt_cost, 2),
                "leveraged_btc": btc_rows,
                "btc_positions": len(btc_rows),
                "btc_margin": btc_totals["margin"],
                "btc_exposure": btc_totals["exposure"],
                "btc_equity": btc_totals["equity"],
                "btc_unrealized_pnl":
                    btc_totals["unrealized_pnl"],
                "btc_price_status": btc_price_status
                if btc_rows else "no_positions",
                "properties_count": len(
                    record.get("properties") or []),
                "properties_value": prop_value,
                "rent_per_day": rent_day,
                "upkeep_per_day": upkeep_day,
                "tax_rate_pct": self._tax_rate(cfg, state, record,
                                               moment),
                "world": cfg["theme"]["world_name"],
                "display": {
                    "wallet": format_money(cfg, wallet),
                    "clean": format_money(cfg, wallet - dirty),
                    "dirty": format_money(cfg, dirty),
                    "bank": format_money(cfg, bank)},
                "currency": cfg["currency"], "locale": cfg["locale"],
                "disclaimer": CURRENCY_DISCLAIMER}
            from .treasury_card import core_snapshot
            snap = core_snapshot(
                tenant, key, base,
                portfolio={"holdings": rows + btc_rows,
                           "value": round(
                               mkt_value + btc_totals["equity"], 2),
                           "pnl": round(
                               mkt_value - mkt_cost
                               + btc_totals["unrealized_pnl"]
                               - btc_totals["open_fees"], 2)},
                properties_value=prop_value,
                properties_count=base["properties_count"],
                rent_per_day=rent_day, upkeep_per_day=upkeep_day,
                season=base["season"],
                tax_rate_pct=base["tax_rate_pct"])
            base["net_worth"] = snap["net_worth"]
            base["treasury"] = snap
            return base
        return self._read(tenant, now, fn)

    def treasury_packet(self, tenant: str, member: str, *,
                        now: float | None = None,
                        display_name: str = "",
                        readers: Any = None) -> dict[str, Any]:
        """Text + image Treasury Card packet (waves 281-282):
        core snapshot, optional department readers aggregated
        (land/vaults/empire, named unavailable when unbound),
        rotating tenant theme for the tenant-local day."""
        from datetime import date as _date
        moment = float(now if now is not None else time.time())
        wallet = self.wallet(tenant, member, now=moment)
        if not wallet.get("ok"):
            return wallet
        snap = wallet["treasury"]
        # Always aggregate: unbound departments are named
        # unavailable, so a core-only card never claims a
        # complete net worth it did not read.
        from .treasury_card import aggregate_snapshot
        snap = aggregate_snapshot(
            tenant, wallet["member"], core=snap,
            readers=readers or {}, display_name=display_name)
        cfg = (self.config(tenant, now=moment).get("config")
               or {})
        day = _date.fromisoformat(
            local_date(cfg.get("timezone") or "UTC", moment))
        theme, display = "", ""
        try:
            from ..designux.identity import theme_for_day
            decision = theme_for_day(tenant, day)
            theme = decision.theme
            display = decision.to_dict().get("display") or ""
        except Exception:  # noqa: BLE001 - card still renders
            theme, display = "neon", "Neon Empire"
        from .treasury_card import build_treasury_packet
        packet = build_treasury_packet(
            snap, day=day, theme=theme, theme_display=display,
            world_name=wallet.get("world") or "")
        # Surface-bound packet: raw member key (possibly
        # phone-shaped) never rides it — fingerprint only.
        safe_wallet = {k: v for k, v in wallet.items()
                       if k != "member"}
        return {"ok": True,
                "member_fingerprint":
                    snap["member_fingerprint"],
                "wallet": safe_wallet, "treasury_card": packet,
                "net_worth": snap["net_worth"],
                "reply_text": packet["text"]}

    def status(self, tenant: str, member: str, *,
               now: float | None = None) -> dict[str, Any]:
        def fn(state, cfg, moment):
            key, record = self._member(state, member)
            season = state.get("season") or {}
            return {
                "ok": True, "member": key,
                "clock": phase_at(cfg, moment),
                "world": cfg["theme"]["world_name"],
                "wallet": self.wallet(tenant, key, now=moment),
                "checkin": dict(record["checkin"]),
                "work": dict(record["work"]),
                "job": self._current_job(record),
                "prestige": int(record.get("prestige") or 0),
                "season": {k: season.get(k) for k in
                           ("number", "name", "status", "ends_at")},
                "season_score": int((season.get("scores") or {})
                                    .get(key) or 0),
                "citizen": record.get("citizen"),
                "passport": record.get("passport"),
                "tax_rate_pct": self._tax_rate(cfg, state, record,
                                               moment),
                "disclaimer": CURRENCY_DISCLAIMER}
        return self._read(tenant, now, fn)

    # ── daily check-in streak ────────────────────────────────────
    def checkin(self, tenant: str, member: str, *,
                now: float | None = None,
                op_id: str = "") -> dict[str, Any]:
        """Exactly once per TENANT-LOCAL day.  Missed days consume
        streak freezes (earned every N streak days or bought);
        milestone rewards pay on top of the streak-scaled base."""
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            today = local_date(cfg["timezone"], moment)
            book = record["checkin"]
            if book.get("last_day") == today:
                raise _Refuse("already_checked_in", day=today,
                              streak=int(book.get("streak") or 0))
            from datetime import date as _date
            streak = int(book.get("streak") or 0)
            freezes_used = 0
            if book.get("last_day"):
                gap = (_date.fromisoformat(today)
                       - _date.fromisoformat(book["last_day"])).days
                if gap == 1:
                    streak += 1
                elif gap > 1:
                    missed = gap - 1
                    if int(book.get("freezes") or 0) >= missed:
                        book["freezes"] = int(book["freezes"]) - missed
                        freezes_used = missed
                        streak += 1
                    else:
                        streak = 1
                else:  # clock moved backwards across zones
                    raise _Refuse("already_checked_in", day=today,
                                  streak=streak)
            else:
                streak = 1
            conf = cfg["checkin"]
            amount = int(conf["base"]) + int(conf["streak_step"]) \
                * (streak - 1) + int(
                (cfg.get("_event_effects") or {})
                .get("checkin_bonus") or 0)
            milestone = int((conf.get("milestones") or {})
                            .get(str(streak)) or 0)
            gross, capped = self._capped(cfg, record, "checkin",
                                         amount + milestone, moment)
            self._credit_earn(tenant, key, gross, "daily check-in",
                              "arena:checkin", moment,
                              base_op + ":checkin")
            book["last_day"] = today
            book["streak"] = streak
            book["best"] = max(int(book.get("best") or 0), streak)
            book["total"] = int(book.get("total") or 0) + 1
            freeze_earned = False
            every = int(conf.get("freeze_every") or 0)
            if every and streak % every == 0 and \
                    int(book.get("freezes") or 0) < \
                    int(conf.get("max_freezes") or 0):
                book["freezes"] = int(book.get("freezes") or 0) + 1
                freeze_earned = True
            self._cap_add(cfg, record, "checkin", gross, moment)
            self._score(state, key, record, 5 + min(streak, 20))
            self._audit(state, "checkin", key,
                        f"day={today} streak={streak} paid={gross}",
                        moment)
            return {"ok": True, "day": today, "streak": streak,
                    "amount": gross, "milestone": milestone,
                    "capped": capped, "freezes_used": freezes_used,
                    "freeze_earned": freeze_earned,
                    "freezes": int(book.get("freezes") or 0),
                    "balance": self._wallet(tenant, key)}
        return self._run(tenant, op_id, now, fn)

    def buy_freeze(self, tenant: str, member: str, *,
                   now: float | None = None,
                   op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            book = record["checkin"]
            if int(book.get("freezes") or 0) >= \
                    int(cfg["checkin"].get("max_freezes") or 0):
                raise _Refuse("freeze_full")
            price = int(cfg["checkin"]["freeze_price"])
            self._debit_house(tenant, key, record, price, moment,
                              base_op + ":freeze", dirty_first=False,
                              clean_only=True)
            book["freezes"] = int(book.get("freezes") or 0) + 1
            return {"ok": True, "price": price,
                    "freezes": int(book["freezes"])}
        return self._run(tenant, op_id, now, fn)

    # ── jobs / work shifts ───────────────────────────────────────
    def _current_job(self, record: dict[str, Any]) -> dict[str, Any]:
        shifts = int(record["work"].get("shifts") or 0)
        unlocked = [j for j in JOB_LADDER
                    if shifts >= int(j["min_shifts"])]
        chosen = record["work"].get("job_id")
        for job in unlocked:
            if job["id"] == chosen:
                return dict(job)
        return dict(unlocked[-1]) if unlocked else dict(JOB_LADDER[0])

    def jobs(self, tenant: str, member: str, *,
             now: float | None = None) -> dict[str, Any]:
        def fn(state, cfg, moment):
            key, record = self._member(state, member)
            shifts = int(record["work"].get("shifts") or 0)
            return {"ok": True, "shifts": shifts,
                    "xp": int(record["work"].get("xp") or 0),
                    "current": self._current_job(record),
                    "ladder": [{**j, "unlocked":
                                shifts >= int(j["min_shifts"])}
                               for j in JOB_LADDER],
                    "window": window_label(cfg, "day")}
        return self._read(tenant, now, fn)

    def work(self, tenant: str, member: str, job_id: str = "", *,
             now: float | None = None,
             op_id: str = "") -> dict[str, Any]:
        """Day-window shift: clean pay, tax withheld to treasury,
        XP + promotion up the ladder, per-job cooldown, daily cap."""
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            self._require_phase(cfg, moment, "day")
            self._require_free(record, moment)
            shifts = int(record["work"].get("shifts") or 0)
            if job_id:
                job = next((j for j in JOB_LADDER
                            if j["id"] == job_id), None)
                if job is None:
                    raise _Refuse("unknown_job", job=job_id)
                if shifts < int(job["min_shifts"]):
                    raise _Refuse("job_locked", job=job_id,
                                  need_shifts=int(job["min_shifts"]),
                                  shifts=shifts)
                record["work"]["job_id"] = job_id
            else:
                job = self._current_job(record)
            last = float(record["work"].get("last_shift_at") or 0)
            wait = float(job["cooldown_h"]) * 3600 - (moment - last)
            if last and wait > 0:
                raise _Refuse("cooldown", action="work",
                              wait_s=int(wait))
            gross = int(round(int(job["pay"])
                              * float(cfg["work"]["pay_mult"])))
            gross, capped = self._capped(cfg, record, "work",
                                         gross, moment)
            self._credit_earn(tenant, key, gross,
                              f"work shift: {job['title']}",
                              "arena:work", moment, base_op + ":work")
            tax = self._withhold_tax(tenant, key, record, gross,
                                     cfg, state, moment, base_op)
            before = self._current_job(record)["id"]
            record["work"]["shifts"] = shifts + 1
            record["work"]["xp"] = int(record["work"].get("xp")
                                       or 0) + int(
                cfg["work"]["xp_per_shift"])
            record["work"]["last_shift_at"] = moment
            after_job = self._current_job(record)
            promoted = after_job["id"] != before and not job_id
            if promoted:
                record["work"]["promotions"] = int(
                    record["work"].get("promotions") or 0) + 1
            self._cap_add(cfg, record, "work", gross, moment)
            self._score(state, key, record, 10)
            self._audit(state, "work", key,
                        f"job={job['id']} gross={gross} tax={tax}",
                        moment)
            return {"ok": True, "job": job, "gross": gross,
                    "tax": tax, "net": gross - tax, "capped": capped,
                    "shifts": shifts + 1, "promoted": promoted,
                    "new_job": after_job if promoted else None,
                    "balance": self._wallet(tenant, key)}
        return self._run(tenant, op_id, now, fn)

    # ── wallet / bank ────────────────────────────────────────────
    def deposit(self, tenant: str, member: str,
                amount: int | None = None, *,
                now: float | None = None,
                op_id: str = "") -> dict[str, Any]:
        """Wallet -> bank vault.  Clean money only: dirty money
        cannot enter the bank until laundered (the core loop).
        Banked sparks are robbery-safe (canonical economy rule)."""
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            clean = self._clean(tenant, key, record)
            amt = clean if amount is None else int(amount)
            if amt <= 0:
                raise _Refuse("empty", clean=clean)
            if amt > clean:
                raise _Refuse("dirty_money", clean=clean,
                              dirty=self._dirty(tenant, key, record),
                              detail="only clean money can be "
                                     "deposited; launder first")
            self._ensure_verified(tenant, key)
            if not self.economy.bank_deposit(
                    tenant, key, amt, now=moment,
                    op_id=base_op + ":deposit"):
                raise _Refuse("funds")
            self._audit(state, "deposit", key, f"amount={amt}",
                        moment)
            return {"ok": True, "amount": amt,
                    "wallet": self._wallet(tenant, key),
                    "bank": self.economy.bank_balance(tenant, key)}
        return self._run(tenant, op_id, now, fn)

    def withdraw(self, tenant: str, member: str,
                 amount: int | None = None, *,
                 now: float | None = None,
                 op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            bank = self.economy.bank_balance(tenant, key)
            amt = bank if amount is None else int(amount)
            if amt <= 0 or amt > bank:
                raise _Refuse("funds", bank=bank)
            # One bank rule: a council/admin vault freeze
            # binds this door too (hub-wired gate factory).
            factory = getattr(self, "bank_gate_factory", None)
            if factory is not None:
                refusal = factory()(tenant, key, "withdraw",
                                    amt)
                if refusal:
                    raise _Refuse(
                        refusal.get("reason")
                        or "account_frozen", bank=bank,
                        detail=refusal.get("reply") or "")
            if not self.economy.bank_withdraw(
                    tenant, key, amt, now=moment,
                    op_id=base_op + ":withdraw"):
                raise _Refuse("funds", bank=bank)
            self._audit(state, "withdraw", key, f"amount={amt}",
                        moment)
            return {"ok": True, "amount": amt,
                    "wallet": self._wallet(tenant, key),
                    "bank": self.economy.bank_balance(tenant, key)}
        return self._run(tenant, op_id, now, fn)

    def claim_interest(self, tenant: str, member: str, *,
                       now: float | None = None,
                       op_id: str = "") -> dict[str, Any]:
        """Daily interest on the bank vault, exactly once per
        tenant-local day, rate tenant/law configurable."""
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            today = local_date(cfg["timezone"], moment)
            if record.get("interest_last_day") == today:
                raise _Refuse("already_claimed", day=today)
            bank = self.economy.bank_balance(tenant, key)
            rate = float(cfg["bank"]["interest_daily_pct"])
            amount = int(bank * rate // 100)
            cap = cfg["bank"].get("interest_cap")
            if cap is not None:
                amount = min(amount, int(cap))
            if amount > 0:
                self._credit_earn(tenant, key, amount,
                                  "bank interest", "arena:interest",
                                  moment, base_op + ":interest")
            record["interest_last_day"] = today
            self._audit(state, "interest", key,
                        f"bank={bank} paid={amount}", moment)
            return {"ok": True, "amount": amount, "bank": bank,
                    "rate_pct": rate, "day": today,
                    "balance": self._wallet(tenant, key)}
        return self._run(tenant, op_id, now, fn)

    def buy_shield(self, tenant: str, member: str, *,
                   now: float | None = None,
                   op_id: str = "") -> dict[str, Any]:
        """Robbery protection: cuts wallet loot by shield_pct."""
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            price = int(cfg["rob"]["shield_price"])
            self._debit_house(tenant, key, record, price, moment,
                              base_op + ":shield", dirty_first=False,
                              clean_only=True)
            until = max(float(record.get("shield_until") or 0),
                        moment) + float(cfg["rob"]["shield_hours"]) \
                * 3600
            record["shield_until"] = until
            return {"ok": True, "price": price,
                    "shield_until": until,
                    "shield_pct": int(cfg["rob"]["shield_pct"])}
        return self._run(tenant, op_id, now, fn)

    # ── dirty money: launder / heat / raid / snitch / rob ────────
    def launder(self, tenant: str, member: str,
                amount: int | None = None, *,
                now: float | None = None,
                op_id: str = "") -> dict[str, Any]:
        """Dirty -> clean at a fee (to treasury), heat per 100,
        cooldown + daily cap.  The fee leg is a real ledger move;
        the clean remainder is the same sparks, reclassified."""
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            self._require_free(record, moment)
            self._cooldown(record, "launder",
                           float(cfg["dirty"]["launder_cooldown_h"]),
                           moment)
            dirty = self._dirty(tenant, key, record)
            amt = dirty if amount is None else int(amount)
            if amt <= 0 or amt > dirty:
                raise _Refuse("no_dirty", dirty=dirty)
            amt, capped = self._capped(cfg, record, "launder",
                                       amt, moment)
            fee = int(amt * float(cfg["dirty"]["launder_fee_pct"])
                      // 100)
            if fee > 0:
                self._debit_house(tenant, key, record, fee, moment,
                                  base_op + ":launder_fee",
                                  dirty_first=True)
            record["dirty"] = max(
                0, int(record.get("dirty") or 0) - (amt - fee))
            heat = self._add_heat(
                cfg, record,
                amt / 100 * float(
                    cfg["dirty"]["launder_heat_per_100"]), moment)
            record["cooldowns"]["launder"] = moment
            self._cap_add(cfg, record, "launder", amt, moment)
            self._audit(state, "launder", key,
                        f"amount={amt} fee={fee} heat={heat}", moment)
            return {"ok": True, "amount": amt, "fee": fee,
                    "cleaned": amt - fee, "capped": capped,
                    "heat": heat,
                    "dirty": self._dirty(tenant, key, record),
                    "clean": self._clean(tenant, key, record)}
        return self._run(tenant, op_id, now, fn)

    def _raid_odds(self, cfg: dict[str, Any],
                   record: dict[str, Any], dirty: int,
                   now: float, bonus_pct: float = 0.0) -> float:
        heat = self._heat(cfg, record, now)
        odds = float(cfg["dirty"]["raid_base_pct"]) \
            + heat * float(cfg["dirty"]["raid_heat_pct"]) \
            + bonus_pct + float(
                (cfg.get("_event_effects") or {})
                .get("raid_odds_delta_pct") or 0)
        if dirty > 0:
            odds += min(20.0, dirty / 100.0)
        return round(max(0.0, min(95.0, odds)), 2)

    def _raid(self, tenant: str, state: dict[str, Any],
              cfg: dict[str, Any], key: str,
              record: dict[str, Any], now: float, base_op: str,
              *, source: str) -> dict[str, Any]:
        """Enforcement raid: seize dirty %, fine, jail, heat reset.
        Caller decides the roll; this settles it exactly once."""
        dirty = self._dirty(tenant, key, record)
        seized = int(dirty * float(cfg["dirty"]["raid_seize_pct"])
                     // 100)
        fine = int(seized * float(cfg["dirty"]["raid_fine_pct"])
                   // 100)
        fine = min(fine, self._clean(tenant, key, record))
        if seized > 0:
            self._debit_house(tenant, key, record, seized, now,
                              base_op + ":raid_seize",
                              dirty_first=True)
        if fine > 0:
            self._debit_house(tenant, key, record, fine, now,
                              base_op + ":raid_fine",
                              dirty_first=False)
        record["heat"] = round(self._heat(cfg, record, now) * 0.3, 2)
        record["heat_at"] = now
        jail_minutes = int(cfg["dirty"].get("raid_jail_minutes", 30))
        record["jail_until"] = max(
            float(record.get("jail_until") or 0),
            now + jail_minutes * 60)
        agency = cfg["theme"]["enforcement"]
        self._audit(state, "raid", key,
                    f"source={source} seized={seized} fine={fine}",
                    now)
        return {"raided": True, "agency": agency, "seized": seized,
                "fine": fine, "jail_until": record["jail_until"],
                "heat": record["heat"],
                "notify": [self._notify(
                    key, "arena_raid",
                    f"🚨 {agency} raided you: seized {seized} "
                    f"{cfg['theme']['dirty_name']}, fine {fine}.",
                    f"arena:raid:{base_op}")]}

    def raid_roll(self, tenant: str, member: str, *,
                  rng: Any = None, bonus_pct: float = 0.0,
                  now: float | None = None,
                  op_id: str = "") -> dict[str, Any]:
        """One raid-odds roll (tick/snitch/admin driven)."""
        rng = rng or random
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            dirty = self._dirty(tenant, key, record)
            odds = self._raid_odds(cfg, record, dirty, moment,
                                   bonus_pct)
            if rng.random() * 100 >= odds:
                return {"ok": True, "raided": False,
                        "odds_pct": odds,
                        "heat": self._heat(cfg, record, moment)}
            out = self._raid(tenant, state, cfg, key, record,
                             moment, base_op, source="roll")
            return {"ok": True, "odds_pct": odds, **out}
        return self._run(tenant, op_id, now, fn)

    def snitch(self, tenant: str, member: str, target: str, *,
               rng: Any = None, now: float | None = None,
               op_id: str = "") -> dict[str, Any]:
        """Pay the tip fee; enforcement rolls against the target at
        boosted odds; a successful raid pays the snitch a cut of
        the seizure.  Anonymous to the target in notifications."""
        rng = rng or random
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            tkey, trecord = self._member(state, target)
            if key == tkey:
                raise _Refuse("self_target")
            self._cooldown(record, "snitch",
                           float(cfg["dirty"]["snitch_cooldown_h"]),
                           moment)
            fee = int(cfg["dirty"]["snitch_fee"])
            self._debit_house(tenant, key, record, fee, moment,
                              base_op + ":snitch_fee",
                              dirty_first=False, clean_only=True)
            record["cooldowns"]["snitch"] = moment
            dirty = self._dirty(tenant, tkey, trecord)
            odds = self._raid_odds(
                cfg, trecord, dirty, moment,
                float(cfg["dirty"]["snitch_raid_bonus_pct"]))
            self._audit(state, "snitch", key,
                        f"target={tkey} odds={odds}", moment)
            if rng.random() * 100 >= odds:
                return {"ok": True, "raided": False, "fee": fee,
                        "odds_pct": odds, "reward": 0}
            raid = self._raid(tenant, state, cfg, tkey, trecord,
                              moment, base_op, source="snitch")
            reward = int(raid["seized"]
                         * float(cfg["dirty"]["snitch_reward_pct"])
                         // 100)
            if reward > 0:
                self._credit_payout(tenant, key, reward,
                                    "snitch reward", "arena:snitch",
                                    moment, base_op + ":snitch_reward")
            return {"ok": True, "raided": True, "fee": fee,
                    "odds_pct": odds, "reward": reward,
                    "seized": raid["seized"],
                    "notify": raid["notify"]}
        return self._run(tenant, op_id, now, fn)

    def rob(self, tenant: str, member: str, target: str, *,
            rng: Any = None, now: float | None = None,
            op_id: str = "") -> dict[str, Any]:
        """Night robbery of a WALLET (bank safe).  Shield cuts loot;
        loot arrives dirty; failure = fine + heat."""
        rng = rng or random
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            tkey, trecord = self._member(state, target)
            if key == tkey:
                raise _Refuse("self_target")
            self._require_phase(cfg, moment, "night")
            self._require_free(record, moment)
            self._cooldown(record, "rob",
                           float(cfg["rob"]["cooldown_h"]), moment)
            wallet = self._wallet(tenant, tkey)
            if wallet <= 0:
                raise _Refuse("empty_wallet", target=tkey)
            record["cooldowns"]["rob"] = moment
            heat = self._add_heat(cfg, record,
                                  float(cfg["rob"]["heat"]), moment)
            if rng.random() >= float(cfg["rob"]["success"]):
                fine = min(self._clean(tenant, key, record),
                           max(10, wallet // 20))
                if fine > 0:
                    self._debit_house(tenant, key, record, fine,
                                      moment, base_op + ":rob_fine",
                                      dirty_first=False)
                self._audit(state, "rob_failed", key,
                            f"target={tkey} fine={fine}", moment)
                return {"ok": True, "success": False, "fine": fine,
                        "heat": heat}
            lo, hi = cfg["rob"]["loot_pct"]
            loot = max(1, int(wallet * rng.uniform(lo, hi) / 100))
            shielded = float(trecord.get("shield_until") or 0) \
                > moment
            if shielded:
                loot = max(0, loot - int(
                    loot * float(cfg["rob"]["shield_pct"]) // 100))
            if loot <= 0:
                return {"ok": True, "success": True, "loot": 0,
                        "shielded": shielded, "heat": heat}
            # target dirty leaves first, loot lands dirty
            target_dirty_before = self._dirty(tenant, tkey, trecord)
            self._transfer(tenant, tkey, trecord, key, loot, moment,
                           base_op + ":rob_loot", dirty_first=True)
            record["dirty"] = int(record.get("dirty") or 0) + loot
            self._score(state, key, record, 8)
            self._audit(state, "rob", key,
                        f"target={tkey} loot={loot} "
                        f"shielded={shielded}", moment)
            return {"ok": True, "success": True, "loot": loot,
                    "shielded": shielded, "heat": heat,
                    "dirty": self._dirty(tenant, key, record),
                    "notify": [self._notify(
                        tkey, "arena_robbed",
                        f"🦹 You were robbed of {loot} from your "
                        f"wallet (bank untouched).",
                        f"arena:rob:{base_op}")]}
        return self._run(tenant, op_id, now, fn)

    # ── nightlife: club / bottles / party / spray / hustle ───────
    def enter_club(self, tenant: str, member: str, *,
                   now: float | None = None,
                   op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            self._require_phase(cfg, moment, "night")
            self._require_free(record, moment)
            if float(record["club"].get("pass_until") or 0) > moment:
                return {"ok": True, "already_in": True,
                        "club": cfg["theme"]["club_name"],
                        "pass_until": record["club"]["pass_until"]}
            fee = int(round(int(cfg["club"]["entry_fee"]) * float(
                (cfg.get("_event_effects") or {})
                .get("club_entry_mult", 1.0))))
            self._debit_house(tenant, key, record, fee, moment,
                              base_op + ":club_entry",
                              dirty_first=True)
            facts = phase_at(cfg, moment)
            until = facts["next_transition_ts"] or moment + 6 * 3600
            record["club"]["pass_until"] = float(until)
            self._score(state, key, record, 3)
            self._audit(state, "club_entry", key, f"fee={fee}",
                        moment)
            return {"ok": True, "club": cfg["theme"]["club_name"],
                    "fee": fee, "pass_until": float(until)}
        return self._run(tenant, op_id, now, fn)

    def _require_club(self, record: dict[str, Any],
                      now: float) -> None:
        if float(record["club"].get("pass_until") or 0) <= now:
            raise _Refuse("not_in_club",
                          detail="enter the club first")

    def buy_bottle(self, tenant: str, member: str, bottle_id: str, *,
                   now: float | None = None,
                   op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            self._require_phase(cfg, moment, "night")
            self._require_club(record, moment)
            bottle = next((b for b in BOTTLES
                           if b["id"] == bottle_id), None)
            if bottle is None:
                raise _Refuse("unknown_bottle", bottle=bottle_id,
                              bottles=[b["id"] for b in BOTTLES])
            self._debit_house(tenant, key, record,
                              int(bottle["price"]), moment,
                              base_op + ":bottle", dirty_first=True)
            owned = record["club"].setdefault("bottles", {})
            owned[bottle_id] = int(owned.get(bottle_id) or 0) + 1
            record["prestige"] = int(record.get("prestige") or 0) \
                + int(bottle["prestige"])
            self._score(state, key, record,
                        int(bottle["prestige"]))
            self._audit(state, "bottle", key,
                        f"bottle={bottle_id}", moment)
            return {"ok": True, "bottle": bottle,
                    "owned": owned[bottle_id],
                    "prestige": record["prestige"]}
        return self._run(tenant, op_id, now, fn)

    def host_party(self, tenant: str, member: str, *,
                   now: float | None = None,
                   op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            self._require_phase(cfg, moment, "night")
            self._require_club(record, moment)
            fee = int(cfg["club"]["party_fee"])
            self._debit_house(tenant, key, record, fee, moment,
                              base_op + ":party", dirty_first=True)
            party_id = "party-" + uuid.uuid4().hex[:8]
            ends = moment + float(cfg["club"]["party_hours"]) * 3600
            state["parties"][party_id] = {
                "id": party_id, "host": key, "guests": [key],
                "vibe": 10, "created_at": moment, "ends_at": ends,
                "sprayed_total": 0}
            record["club"]["party_id"] = party_id
            self._score(state, key, record, 10)
            self._audit(state, "party_host", key,
                        f"party={party_id}", moment)
            return {"ok": True, "party_id": party_id, "fee": fee,
                    "ends_at": ends,
                    "notify": [self._notify(
                        "group", "arena_party",
                        f"🎉 {key} is hosting a party at "
                        f"{cfg['theme']['club_name']}! Join: "
                        f"{party_id}", f"arena:party:{party_id}")]}
        return self._run(tenant, op_id, now, fn)

    def join_party(self, tenant: str, member: str, party_id: str, *,
                   now: float | None = None,
                   op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            self._require_phase(cfg, moment, "night")
            self._require_club(record, moment)
            party = state["parties"].get(party_id)
            if not party or float(party["ends_at"]) <= moment:
                raise _Refuse("party_over", party=party_id)
            if key not in party["guests"]:
                party["guests"].append(key)
                party["vibe"] = int(party.get("vibe") or 0) + 5
            record["club"]["party_id"] = party_id
            return {"ok": True, "party_id": party_id,
                    "guests": list(party["guests"]),
                    "vibe": party["vibe"]}
        return self._run(tenant, op_id, now, fn)

    def spray(self, tenant: str, member: str, amount: int, *,
              now: float | None = None,
              op_id: str = "") -> dict[str, Any]:
        """Spray money over the party: attendees share it (capped
        per recipient, anti-farm), the rest is house/prestige.
        Bottle ownership boosts prestige.  Sprayed money lands
        clean for recipients — the party wash."""
        def fn(state, cfg, moment, base_op):
            nonlocal amount
            key, record = self._member(state, member)
            self._require_phase(cfg, moment, "night")
            self._require_club(record, moment)
            amount = int(amount)
            if amount <= 0:
                raise _Refuse("bad_amount")
            amount, capped = self._capped(cfg, record, "spray",
                                          amount, moment)
            party = state["parties"].get(
                record["club"].get("party_id") or "")
            guests = []
            if party and float(party["ends_at"]) > moment:
                guests = [g for g in party["guests"] if g != key]
            if amount > self._wallet(tenant, key):
                raise _Refuse("funds",
                              wallet=self._wallet(tenant, key))
            per_cap = int(cfg["club"]["spray_recipient_cap"])
            shares: dict[str, int] = {}
            if guests:
                share = min(per_cap, amount // len(guests))
                if share > 0:
                    shares = {g: share for g in guests}
            distributed = sum(shares.values())
            remainder = amount - distributed
            for guest, share in shares.items():
                _, grec = self._member(state, guest)
                self._transfer(tenant, key, record, guest, share,
                               moment,
                               base_op + f":spray:{guest}",
                               dirty_first=True)
                self._dirty(tenant, guest, grec)
            if remainder > 0:
                self._debit_house(tenant, key, record, remainder,
                                  moment, base_op + ":spray_house",
                                  dirty_first=True)
            bonus_pct = 0
            for bottle in BOTTLES:
                if int((record["club"].get("bottles") or {})
                       .get(bottle["id"]) or 0) > 0:
                    bonus_pct = max(bonus_pct,
                                    int(bottle["spray_bonus_pct"]))
            prestige = int(round(
                amount / max(1, int(cfg["club"]
                                    ["spray_prestige_per"]))
                * (1 + bonus_pct / 100)))
            record["prestige"] = int(record.get("prestige") or 0) \
                + prestige
            if party:
                party["vibe"] = int(party.get("vibe") or 0) \
                    + prestige
                party["sprayed_total"] = int(
                    party.get("sprayed_total") or 0) + amount
            self._cap_add(cfg, record, "spray", amount, moment)
            self._score(state, key, record, prestige)
            self._audit(state, "spray", key,
                        f"amount={amount} guests={len(shares)}",
                        moment)
            return {"ok": True, "amount": amount, "capped": capped,
                    "shares": shares, "to_house": remainder,
                    "prestige_gained": prestige,
                    "prestige": record["prestige"]}
        return self._run(tenant, op_id, now, fn)

    def hustle(self, tenant: str, member: str, *,
               rng: Any = None, now: float | None = None,
               op_id: str = "") -> dict[str, Any]:
        """Night hustle: dirty earnings, heat, bust risk, cap."""
        rng = rng or random
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            self._require_phase(cfg, moment, "night")
            self._require_free(record, moment)
            self._cooldown(record, "hustle",
                           float(cfg["hustle"]["cooldown_h"]),
                           moment)
            record["cooldowns"]["hustle"] = moment
            heat = self._add_heat(cfg, record,
                                  float(cfg["hustle"]["heat"]),
                                  moment)
            gross = int(int(cfg["hustle"]["base"])
                        * rng.uniform(0.7, 1.6) * float(
                            (cfg.get("_event_effects") or {})
                            .get("hustle_mult", 1.0)))
            gross, capped = self._capped(cfg, record, "hustle",
                                         gross, moment)
            if rng.random() < float(cfg["hustle"]["bust_chance"]):
                fine = min(self._clean(tenant, key, record),
                           int(gross * float(
                               cfg["hustle"]["bust_fine_pct"]) // 100))
                if fine > 0:
                    self._debit_house(tenant, key, record, fine,
                                      moment, base_op + ":hustle_fine",
                                      dirty_first=False)
                self._audit(state, "hustle_bust", key,
                            f"fine={fine}", moment)
                return {"ok": True, "busted": True, "fine": fine,
                        "heat": heat, "earned": 0}
            self._credit_earn(tenant, key, gross, "night hustle",
                              "arena:hustle", moment,
                              base_op + ":hustle")
            record["dirty"] = int(record.get("dirty") or 0) + gross
            self._cap_add(cfg, record, "hustle", gross, moment)
            self._score(state, key, record, 6)
            self._audit(state, "hustle", key,
                        f"earned={gross} heat={heat}", moment)
            return {"ok": True, "busted": False, "earned": gross,
                    "capped": capped, "heat": heat,
                    "dirty": self._dirty(tenant, key, record)}
        return self._run(tenant, op_id, now, fn)

    # ── co-op heist ──────────────────────────────────────────────
    def heist_start(self, tenant: str, member: str,
                    target_id: str, role: str = "leader", *,
                    now: float | None = None,
                    op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            self._require_phase(cfg, moment, "night")
            self._require_free(record, moment)
            self._cooldown(record, "heist",
                           float(cfg["heist"]["cooldown_h"]), moment)
            target = next((t for t in HEIST_TARGETS
                           if t["id"] == target_id), None)
            if target is None:
                raise _Refuse("unknown_target", target=target_id,
                              targets=[t["id"]
                                       for t in HEIST_TARGETS])
            if role not in HEIST_ROLES:
                raise _Refuse("unknown_role", role=role,
                              roles=sorted(HEIST_ROLES))
            for lobby in state["heists"].values():
                if lobby.get("status") == "lobby" and \
                        key in lobby.get("crew", {}):
                    raise _Refuse("already_in_heist",
                                  heist=lobby["id"])
            heist_id = "heist-" + uuid.uuid4().hex[:8]
            state["heists"][heist_id] = {
                "id": heist_id, "leader": key, "target": target_id,
                "crew": {key: role}, "status": "lobby",
                "created_at": moment,
                "expires_at": moment
                + float(cfg["heist"]["lobby_hours"]) * 3600}
            self._audit(state, "heist_start", key,
                        f"heist={heist_id} target={target_id}",
                        moment)
            return {"ok": True, "heist_id": heist_id,
                    "target": target, "crew": {key: role},
                    "notify": [self._notify(
                        "group", "arena_heist",
                        f"🦹 {key} is assembling a crew for "
                        f"{target['name']}! Join: {heist_id} "
                        f"(roles: {', '.join(HEIST_ROLES)})",
                        f"arena:heist:{heist_id}")]}
        return self._run(tenant, op_id, now, fn)

    def heist_join(self, tenant: str, member: str, heist_id: str,
                   role: str, *,
                   now: float | None = None,
                   op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            self._require_phase(cfg, moment, "night")
            self._require_free(record, moment)
            if role not in HEIST_ROLES:
                raise _Refuse("unknown_role", role=role,
                              roles=sorted(HEIST_ROLES))
            lobby = state["heists"].get(heist_id)
            if not lobby or lobby.get("status") != "lobby" or \
                    float(lobby["expires_at"]) <= moment:
                raise _Refuse("heist_closed", heist=heist_id)
            if key not in lobby["crew"] and \
                    len(lobby["crew"]) >= int(
                        cfg["heist"]["max_crew"]):
                raise _Refuse("crew_full")
            lobby["crew"][key] = role
            return {"ok": True, "heist_id": heist_id,
                    "crew": dict(lobby["crew"])}
        return self._run(tenant, op_id, now, fn)

    def heist_go(self, tenant: str, member: str, heist_id: str, *,
                 rng: Any = None, now: float | None = None,
                 op_id: str = "") -> dict[str, Any]:
        """Resolve the co-op heist: role-weighted odds + shares,
        dirty loot, heat by role, bust = fine + jail + case note.
        Leader-only; exactly once (status transition + receipts)."""
        rng = rng or random
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            lobby = state["heists"].get(heist_id)
            if not lobby:
                raise _Refuse("unknown_heist", heist=heist_id)
            if lobby.get("status") != "lobby":
                raise _Refuse("heist_closed", heist=heist_id,
                              status=lobby.get("status"))
            if lobby["leader"] != key:
                raise _Refuse("leader_only")
            target = next(t for t in HEIST_TARGETS
                          if t["id"] == lobby["target"])
            crew = dict(lobby["crew"])
            if len(crew) < int(target["min_crew"]):
                raise _Refuse("crew_too_small",
                              need=int(target["min_crew"]),
                              have=len(crew))
            odds = float(target["success"]) + sum(
                float(HEIST_ROLES[r]["success_bonus"])
                for r in crew.values())
            odds = max(0.05, min(0.95, odds))
            lobby["status"] = "resolved"
            lobby["resolved_at"] = moment
            lobby["odds"] = round(odds, 3)
            shares: dict[str, int] = {}
            fines: dict[str, int] = {}
            success = rng.random() < odds
            if success:
                loot = int(int(target["loot"])
                           * rng.uniform(0.8, 1.3))
                weights = {m: int(HEIST_ROLES[r]["share"])
                           for m, r in crew.items()}
                total_w = sum(weights.values())
                for m, w in weights.items():
                    _, mrec = self._member(state, m)
                    share = loot * w // total_w
                    share, _c = self._capped(cfg, mrec, "heist",
                                             share, moment) \
                        if share > 0 else (0, False)
                    if share > 0:
                        self._credit_payout(
                            tenant, m, share,
                            f"heist loot: {target['name']}",
                            "arena:heist", moment,
                            base_op + f":heist:{m}")
                        mrec["dirty"] = int(
                            mrec.get("dirty") or 0) + share
                        self._cap_add(cfg, mrec, "heist", share,
                                      moment)
                    shares[m] = share
                lobby["loot"] = loot
            for m, role in crew.items():
                _, mrec = self._member(state, m)
                self._add_heat(
                    cfg, mrec,
                    float(target["heat"])
                    * float(HEIST_ROLES[role]["heat_mult"]), moment)
                mrec["cooldowns"]["heist"] = moment
                if not success:
                    fine = min(
                        self._clean(tenant, m, mrec),
                        int(int(target["loot"]) * float(
                            cfg["heist"]["bust_fine_pct"]) // 100)
                        // max(1, len(crew)))
                    if fine > 0:
                        self._debit_house(
                            tenant, m, mrec, fine, moment,
                            base_op + f":heist_fine:{m}",
                            dirty_first=False)
                    fines[m] = fine
                    mrec["jail_until"] = max(
                        float(mrec.get("jail_until") or 0),
                        moment + int(cfg["heist"]["jail_minutes"])
                        * 60)
                self._score(state, m, mrec, 25 if success else 5)
            lobby["success"] = success
            lobby["shares"] = shares
            lobby["fines"] = fines
            self._audit(state, "heist_go", key,
                        f"heist={heist_id} success={success} "
                        f"odds={odds:.2f}", moment)
            notify = [self._notify(
                m, "arena_heist_result",
                (f"🦹 Heist on {target['name']} "
                 + (f"succeeded — your dirty cut: {shares.get(m, 0)}"
                    if success else
                    f"busted — fine {fines.get(m, 0)}, jailed.")),
                f"arena:heist_result:{heist_id}:{m}")
                for m in crew]
            return {"ok": True, "heist_id": heist_id,
                    "success": success, "odds": round(odds, 3),
                    "target": target, "crew": crew,
                    "shares": shares, "fines": fines,
                    "notify": notify}
        return self._run(tenant, op_id, now, fn)

    # ── seasons ──────────────────────────────────────────────────
    def start_season(self, tenant: str, actor: str, role: str,
                     name: str = "", *,
                     now: float | None = None,
                     op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            self._require_admin(tenant, actor, role)
            current = state.get("season")
            if current and current.get("status") == "active":
                raise _Refuse("season_active",
                              season=current.get("number"))
            return {"ok": True,
                    "season": self._open_season(state, cfg, moment,
                                                name)}
        return self._run(tenant, op_id, now, fn)

    def _open_season(self, state: dict[str, Any],
                     cfg: dict[str, Any], now: float,
                     name: str = "") -> dict[str, Any]:
        state["season_counter"] = int(
            state.get("season_counter") or 0) + 1
        number = state["season_counter"]
        season = {
            "number": number,
            "name": name or f"Season {number}",
            "status": "active", "started_at": now,
            "ends_at": now + float(cfg["season"]["length_days"])
            * 86400,
            "scores": {}}
        state["season"] = season
        self._audit(state, "season_start", "",
                    f"season={number}", now)
        return {k: season[k] for k in
                ("number", "name", "status", "started_at", "ends_at")}

    def leaderboard(self, tenant: str, *, limit: int = 10,
                    now: float | None = None) -> dict[str, Any]:
        def fn(state, cfg, moment):
            season = state.get("season") or {}
            scores = season.get("scores") or {}
            ranked = sorted(scores.items(), key=lambda kv: -kv[1])
            return {"ok": True,
                    "season": {k: season.get(k) for k in
                               ("number", "name", "status",
                                "ends_at")},
                    "leaderboard": [
                        {"rank": i + 1, "member": m, "score": s}
                        for i, (m, s) in
                        enumerate(ranked[:max(1, limit)])],
                    "archive": state.get("season_archive", [])[-5:]}
        return self._read(tenant, now, fn)

    def close_season(self, tenant: str, actor: str, role: str, *,
                     now: float | None = None,
                     op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            self._require_admin(tenant, actor, role)
            return self._close_season(tenant, state, cfg, moment,
                                      base_op)
        return self._run(tenant, op_id, now, fn)

    def _close_season(self, tenant: str, state: dict[str, Any],
                      cfg: dict[str, Any], now: float,
                      base_op: str) -> dict[str, Any]:
        season = state.get("season")
        if not season or season.get("status") != "active":
            raise _Refuse("no_active_season")
        ranked = sorted((season.get("scores") or {}).items(),
                        key=lambda kv: -kv[1])
        rewards_table = list(cfg["season"].get("rewards") or [])
        top = int(cfg["season"].get("reward_top") or 0)
        rewards: list[dict[str, Any]] = []
        medals = ["Champion", "Runner-up", "Third"]
        for i, (member, score) in enumerate(ranked[:top]):
            amount = int(rewards_table[i]) \
                if i < len(rewards_table) else 0
            _, mrec = self._member(state, member)
            if amount > 0:
                self._credit_earn(
                    tenant, member, amount,
                    f"{season['name']} reward", "arena:season",
                    now, base_op + f":season_reward:{member}")
            badge = f"{season['name']} " + (
                medals[i] if i < len(medals) else f"Top {i + 1}")
            if badge not in mrec["badges"]:
                mrec["badges"].append(badge)
            rewards.append({"rank": i + 1, "member": member,
                            "score": score, "reward": amount,
                            "badge": badge})
        archive = {"number": season["number"],
                   "name": season["name"],
                   "started_at": season["started_at"],
                   "closed_at": now,
                   "leaderboard": [
                       {"rank": i + 1, "member": m, "score": s}
                       for i, (m, s) in enumerate(ranked)],
                   "rewards": rewards}
        state["season_archive"].append(archive)
        season["status"] = "closed"
        season["closed_at"] = now
        self._audit(state, "season_close", "",
                    f"season={season['number']} "
                    f"players={len(ranked)}", now)
        notify = [self._notify(
            r["member"], "arena_season_reward",
            f"🏆 {season['name']} finished — you placed "
            f"#{r['rank']} and earned {r['reward']} + {r['badge']}.",
            f"arena:season:{season['number']}:{r['member']}")
            for r in rewards]
        next_season = None
        if cfg["season"].get("auto_next", True):
            next_season = self._open_season(state, cfg, now)
        return {"ok": True, "archive": archive,
                "next_season": next_season, "notify": notify}

    # ── 24/7 markets + rent property ─────────────────────────────
    def _advance_prices(self, tenant: str, state: dict[str, Any],
                        cfg: dict[str, Any],
                        now: float) -> dict[str, Any]:
        """Hourly seeded random walk, deterministic per tenant +
        asset + hour bucket (every surface agrees on the price),
        with living-world event drift/volatility applied."""
        bucket = int(now // 3600)
        effects = cfg.get("_event_effects") or {}
        out: dict[str, Any] = {}
        for asset in ASSETS:
            book = state["markets"].setdefault(asset["id"], {
                "price": float(asset["base_price"]),
                "bucket": bucket, "history": []})
            steps = min(max(0, bucket - int(book["bucket"])), 24 * 30)
            price = float(book["price"])
            for step in range(1, steps + 1):
                b = int(book["bucket"]) + step
                seed = hashlib.sha256(
                    f"{tenant}|{asset['id']}|{b}".encode()).hexdigest()
                rng = random.Random(int(seed[:16], 16))
                vol = float(asset["volatility"]) * float(
                    effects.get("market_vol_mult", 1.0))
                drift = float(effects.get(
                    f"drift_{asset['market']}_pct", 0.0)) / 100 / 24
                price = max(1.0, price * (1 + rng.gauss(drift, vol)))
            if steps:
                book["price"] = round(price, 2)
                book["bucket"] = int(book["bucket"]) + steps
                book["history"] = (book.get("history") or [])[-47:] \
                    + [{"bucket": book["bucket"],
                        "price": book["price"]}]
            out[asset["id"]] = {**asset, "price": book["price"]}
        return out

    def markets(self, tenant: str, market: str = "", *,
                now: float | None = None) -> dict[str, Any]:
        """24/7 prices; ``market`` filters to one desk
        (crypto / forex / stocks) for the Treasury Card
        quick actions.  Unknown desk = named refusal."""
        desk = str(market or "").strip().lower()
        desk = {"fx": "forex", "stock": "stocks"}.get(desk, desk)
        def fn(state, cfg, moment):
            prices = self._advance_prices(tenant, state, cfg, moment)
            self._save(tenant, state)
            assets = list(prices.values())
            if desk:
                assets = [a for a in assets
                          if a.get("market") == desk]
                if not assets:
                    return {"ok": False,
                            "reason": "unknown_market",
                            "market": desk,
                            "known": ["crypto", "forex",
                                      "stocks"],
                            "detail": "say crypto, fx or stocks"}
            out = {"ok": True, "assets": assets,
                   "market": desk or "all",
                   "fee_pct": cfg["markets"]["fee_pct"],
                   "clock": phase_at(cfg, moment),
                   "note": "24/7 — markets never sleep"}
            if desk in ("", "crypto"):
                mkt = cfg["markets"]
                out["btc_desk"] = {
                    "asset": "BTC", "leveraged": True,
                    "enabled": bool(mkt.get(
                        "btc_leverage_enabled", True)),
                    "default_leverage": mkt.get(
                        "btc_default_leverage"),
                    "max_leverage": mkt.get("btc_max_leverage"),
                    "max_margin": mkt.get("btc_max_margin"),
                    "max_exposure": mkt.get("btc_max_exposure"),
                    "max_positions": mkt.get(
                        "btc_max_positions"),
                    "forms": ["long BTC <margin> <leverage>x",
                              "short BTC <margin> <leverage>x",
                              "close BTC [50%|all]",
                              "btc positions"]}
            return out
        return self._read(tenant, now, fn)

    def _asset(self, asset_id: str) -> dict[str, Any]:
        asset = next((a for a in ASSETS
                      if a["id"] == str(asset_id).upper()), None)
        if asset is None:
            raise _Refuse("unknown_asset", asset=asset_id,
                          assets=[a["id"] for a in ASSETS])
        return asset

    def buy_asset(self, tenant: str, member: str, asset_id: str,
                  units: float, *, now: float | None = None,
                  op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            nonlocal units
            key, record = self._member(state, member)
            self._require_free(record, moment)
            asset = self._asset(asset_id)
            if asset["market"] == "forex" and cfg["markets"].get(
                    "require_passport_for_forex"):
                passport = record.get("passport") or {}
                if float(passport.get("expires_at") or 0) <= moment:
                    raise _Refuse(
                        "passport_required",
                        detail="forex needs a valid "
                               + cfg["theme"]["passport_name"])
            units = float(units)  # noqa: F823
            if units <= 0:
                raise _Refuse("bad_units")
            prices = self._advance_prices(tenant, state, cfg, moment)
            price = float(prices[asset["id"]]["price"])
            cost = int(round(price * units))
            fee = int(cost * float(cfg["markets"]["fee_pct"]) // 100)
            self._debit_house(tenant, key, record, cost + fee,
                              moment, base_op + ":buy",
                              dirty_first=False, clean_only=True)
            holding = record["holdings"].setdefault(
                asset["id"], {"units": 0.0, "avg_cost": 0.0})
            total_units = float(holding["units"]) + units
            # avg_cost is all-in: the buy fee is part of what
            # the units cost, so PnL/profit never overstates.
            holding["avg_cost"] = (
                float(holding["avg_cost"]) * float(holding["units"])
                + cost + fee) / total_units
            holding["units"] = round(total_units, 6)
            self._audit(state, "market_buy", key,
                        f"{asset['id']} units={units} price={price}",
                        moment)
            return {"ok": True, "asset": asset["id"], "units": units,
                    "price": price, "cost": cost, "fee": fee,
                    "holding": dict(holding)}
        return self._run(tenant, op_id, now, fn)

    def sell_asset(self, tenant: str, member: str, asset_id: str,
                   units: float, *, now: float | None = None,
                   op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            nonlocal units
            key, record = self._member(state, member)
            asset = self._asset(asset_id)
            units = float(units)  # noqa: F823
            holding = record["holdings"].get(asset["id"]) or {}
            if units <= 0 or units > float(holding.get("units")
                                           or 0):
                raise _Refuse("insufficient_units",
                              holding=holding)
            prices = self._advance_prices(tenant, state, cfg, moment)
            price = float(prices[asset["id"]]["price"])
            gross = int(round(price * units))
            fee = int(gross * float(cfg["markets"]["fee_pct"]) // 100)
            profit = max(0, int(round(
                (price - float(holding.get("avg_cost") or price))
                * units)) - fee)
            profit, capped = self._capped(cfg, record,
                                          "market_gain", profit,
                                          moment) if profit else \
                (0, False)
            # The fee comes out of the proceeds exactly once:
            # crediting gross-fee and then debiting the fee
            # again charged it twice.
            proceeds = gross - fee
            self._credit_payout(tenant, key, proceeds,
                                f"sell {asset['id']}",
                                "arena:market", moment,
                                base_op + ":sell")
            tax = 0
            if profit > 0:
                tax = self._withhold_tax(
                    tenant, key, record, profit, cfg, state, moment,
                    base_op + ":profit")
                self._cap_add(cfg, record, "market_gain", profit,
                              moment)
            holding["units"] = round(
                float(holding["units"]) - units, 6)
            if holding["units"] <= 0:
                record["holdings"].pop(asset["id"], None)
                holding = {"units": 0.0, "avg_cost": 0.0}
            self._score(state, key, record, 4)
            self._audit(state, "market_sell", key,
                        f"{asset['id']} units={units} "
                        f"proceeds={proceeds} profit={profit}",
                        moment)
            return {"ok": True, "asset": asset["id"],
                    "units": units, "price": price,
                    "proceeds": proceeds, "fee": fee,
                    "profit": profit, "tax": tax, "capped": capped,
                    "holding": dict(holding),
                    "balance": self._wallet(tenant, key)}
        return self._run(tenant, op_id, now, fn)

    def portfolio(self, tenant: str, member: str, *,
                  now: float | None = None) -> dict[str, Any]:
        btc_quote, btc_price_status = \
            self._btc_quote_for_read(tenant, member, now)
        def fn(state, cfg, moment):
            key, record = self._member(state, member)
            prices = self._advance_prices(tenant, state, cfg, moment)
            rows, total, cost_total = [], 0.0, 0.0
            for asset_id, holding in record["holdings"].items():
                price = float(prices[asset_id]["price"])
                value = price * float(holding["units"])
                cost = float(holding["avg_cost"]) \
                    * float(holding["units"])
                rows.append({"asset": asset_id,
                             "units": holding["units"],
                             "avg_cost": round(
                                 float(holding["avg_cost"]), 2),
                             "price": price,
                             "value": round(value, 2),
                             "pnl": round(value - cost, 2)})
                total += value; cost_total += cost
            btc_rows, btc_totals = self._btc_view(
                record, btc_quote, btc_price_status)
            if btc_quote and btc_price_status == "fresh":
                self._btc_mark(record, btc_quote, moment)
                self._save(tenant, state)
            return {"ok": True, "holdings": rows,
                    "value": round(total, 2),
                    "pnl": round(total - cost_total, 2),
                    "leveraged_btc": btc_rows,
                    "btc_positions": len(btc_rows),
                    "btc_margin": btc_totals["margin"],
                    "btc_exposure": btc_totals["exposure"],
                    "btc_equity": btc_totals["equity"],
                    "btc_unrealized_pnl":
                        btc_totals["unrealized_pnl"],
                    "btc_price_status": btc_price_status
                    if btc_rows else "no_positions",
                    "total_value": round(
                        total + btc_totals["equity"], 2),
                    "total_pnl": round(
                        total - cost_total
                        + btc_totals["unrealized_pnl"]
                        - btc_totals["open_fees"], 2),
                    "properties": list(record["properties"])}
        return self._read(tenant, now, fn)

    # ── leveraged BTC desk (crypto desk) ─────────────────────────
    # Isolated-margin long/short BTC on the same sparks ledger:
    # margin (+ open fee) leaves the clean wallet at open,
    # equity (margin + PnL) rides wallet/portfolio/net worth,
    # close returns margin + PnL - close fee - tax on net
    # profit.  Prices come only from a fresh quote (injectable
    # ``price_fn``, default ``market_data.quote``); a stale,
    # unknown-freshness or unavailable quote is a named refusal
    # and moves nothing.  Caps (leverage/margin/exposure/
    # positions) are tenant config, None = uncapped.
    @staticmethod
    def _btc_num(value: Any, default: float | None,
                 field: str) -> float | None:
        if value is None:
            return default
        if isinstance(value, bool):
            raise _Refuse("bad_btc_config", field=field)
        try:
            out = float(value)
        except (TypeError, ValueError):
            raise _Refuse("bad_btc_config", field=field)
        if not math.isfinite(out):
            raise _Refuse("bad_btc_config", field=field)
        return out

    def _fetch_btc_quote(self, cfg: dict[str, Any],
                         now: float) -> dict[str, Any]:
        """One fresh BTC quote or a named _Refuse.  Called
        outside the arena transaction lock (network never
        holds the flock); the caller replays receipts first so
        a duplicate never needs a fresh price to answer."""
        fn = self.price_fn
        if fn is None:
            def fn(symbol: str) -> Any:  # noqa: F811
                from ..integrations import market_data
                return market_data.quote("BTC/USDT",
                                         market="crypto")
        try:
            raw = fn("BTC")
        except Exception as exc:  # noqa: BLE001 - named refusal
            raise _Refuse(
                "btc_price_unavailable", asset="BTC",
                detail=f"{type(exc).__name__}: {exc}"[:200])
        price = ts = age = None
        freshness, source = "", "injected"
        if isinstance(raw, (int, float)) \
                and not isinstance(raw, bool):
            price, ts, freshness = float(raw), now, "fresh"
        elif isinstance(raw, (tuple, list)) and len(raw) == 2:
            price, ts = raw
        elif isinstance(raw, dict):
            price = next((raw[k] for k in
                          ("price", "last", "close")
                          if raw.get(k) is not None), None)
            ts = next((raw[k] for k in
                       ("quote_ts", "ts", "timestamp", "time")
                       if raw.get(k) is not None), None)
            age = next((raw[k] for k in
                        ("quote_age_s", "age_s")
                        if raw.get(k) is not None), None)
            freshness = str(raw.get("freshness") or "").lower()
            source = str(raw.get("source") or source)
        try:
            price = float(price)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            price = float("nan")
        if not math.isfinite(price) or price <= 0:
            raise _Refuse("btc_price_unavailable", asset="BTC",
                          detail="quote carried no usable price")
        if ts is not None:
            try:
                ts = float(ts)
            except (TypeError, ValueError):
                ts = None
        if age is None and ts is not None:
            age = now - ts
        if age is not None:
            try:
                age = float(age)
            except (TypeError, ValueError):
                age = None
        mkt = cfg.get("markets") or {}
        max_age = self._btc_num(mkt.get("btc_max_quote_age_s"),
                                120.0, "btc_max_quote_age_s")
        if age is not None and age < -300:
            raise _Refuse("btc_price_unknown_freshness",
                          asset="BTC",
                          detail="quote timestamp is in the "
                                 "future; refusing to trade on it")
        if max_age is not None:
            if freshness == "stale" or (
                    age is not None and age > max_age):
                raise _Refuse(
                    "btc_price_stale", asset="BTC",
                    quote_age_s=(round(age, 3)
                                 if age is not None else None),
                    max_quote_age_s=max_age, source=source,
                    detail="BTC quote is stale; no trade on a "
                           "stale price")
            if age is None and freshness != "fresh":
                raise _Refuse(
                    "btc_price_unknown_freshness", asset="BTC",
                    source=source,
                    detail="BTC quote carries no timestamp or "
                           "freshness verdict; refusing to "
                           "trade on an undated price")
        return {"asset": "BTC", "price": price,
                "quote_ts": ts,
                "quote_age_s": (round(max(0.0, age), 3)
                                if age is not None else None),
                "freshness": freshness or "fresh",
                "source": source}

    def _btc_quote_for_read(self, tenant: str, member: str,
                            now: float | None
                            ) -> tuple[dict[str, Any] | None, str]:
        """Fresh quote for a wallet/portfolio read, fetched
        outside the read lock and only when a position is
        actually open; (None, named_status) otherwise so the
        read falls back to last known prices, named."""
        tenant = tenant_id_of(tenant)
        moment = float(now if now is not None else time.time())
        with self._lock:
            state = self._load(tenant)
            record = state["members"].get(
                canonical_member_key(member)) or {}
            if not record.get("leveraged_btc"):
                return None, "no_positions"
            cfg = self._effective_cfg(state, moment)
        try:
            return self._fetch_btc_quote(cfg, moment), "fresh"
        except _Refuse as refuse:
            return None, {
                "btc_price_stale": "stale",
                "btc_price_unknown_freshness":
                    "unknown_freshness",
            }.get(refuse.reason, "unavailable")

    @staticmethod
    def _btc_positions_of(record: dict[str, Any]
                          ) -> list[dict[str, Any]]:
        rows = record.setdefault("leveraged_btc", [])
        if not isinstance(rows, list):
            raise ArenaError(
                "arena leveraged BTC corrupt: positions not a "
                "list; kept, refused rather than emptied")
        for pos in rows:
            try:
                ok = isinstance(pos, dict) \
                    and pos.get("side") in ("long", "short") \
                    and float(pos["margin"]) > 0 \
                    and float(pos["units"]) > 0 \
                    and float(pos["entry_price"]) > 0 \
                    and float(pos["leverage"]) > 0
            except (KeyError, TypeError, ValueError):
                ok = False
            if not ok:
                raise ArenaError(
                    "arena leveraged BTC corrupt: bad position "
                    f"row {pos!r:.120}; kept, refused rather "
                    "than emptied")
        return rows

    @staticmethod
    def _btc_liquidation_price(side: str, entry: float,
                               leverage: float,
                               maintenance_pct: float) -> float:
        """Price where equity falls to the maintenance share
        of initial margin.  Long at low leverage floors at 0
        (equity outlives the price)."""
        move = (1.0 - maintenance_pct / 100.0) / leverage
        if side == "long":
            return round(max(0.0, entry * (1.0 - move)), 4)
        return round(entry * (1.0 + move), 4)

    @staticmethod
    def _btc_pnl(pos: dict[str, Any], price: float) -> float:
        direction = 1.0 if pos["side"] == "long" else -1.0
        return direction * float(pos["units"]) * (
            price - float(pos["entry_price"]))

    def _btc_view(self, record: dict[str, Any],
                  quote: dict[str, Any] | None,
                  price_status: str
                  ) -> tuple[list[dict[str, Any]],
                             dict[str, Any]]:
        rows, totals = [], {"margin": 0, "exposure": 0.0,
                            "equity": 0.0,
                            "unrealized_pnl": 0.0,
                            "open_fees": 0.0}
        for pos in self._btc_positions_of(record):
            price = float(quote["price"]) if quote else float(
                pos.get("last_price") or pos["entry_price"])
            pnl = self._btc_pnl(pos, price)
            equity = float(pos["margin"]) + pnl
            liq = float(pos.get("liquidation_price") or 0)
            rows.append({
                **copy.deepcopy(pos),
                "mark_price": price,
                "price_status": price_status,
                "exposure": round(
                    float(pos["units"])
                    * float(pos["entry_price"]), 2),
                "mark_exposure": round(
                    float(pos["units"]) * price, 2),
                "unrealized_pnl": round(pnl, 2) or 0.0,
                "equity": round(equity, 2),
                "distance_to_liquidation_pct": (
                    round(abs(price - liq) / price * 100, 2)
                    if liq > 0 and price > 0 else None),
            })
            totals["margin"] += int(pos["margin"])
            totals["exposure"] += rows[-1]["exposure"]
            totals["equity"] += equity
            totals["unrealized_pnl"] += pnl
            totals["open_fees"] += float(pos.get("open_fee") or 0)
        for key in ("exposure", "equity", "unrealized_pnl",
                    "open_fees"):
            totals[key] = round(totals[key], 2)
        return rows, totals

    @staticmethod
    def _btc_mark(record: dict[str, Any],
                  quote: dict[str, Any], moment: float) -> None:
        for pos in record.get("leveraged_btc") or []:
            if isinstance(pos, dict):
                pos["last_price"] = float(quote["price"])
                pos["last_price_at"] = moment
                pos["price_source"] = quote.get("source")

    def _receipt_replay(self, tenant: str,
                        op_id: str) -> dict[str, Any] | None:
        if not op_id:
            return None
        with self._lock:
            state = self._load(tenant_id_of(tenant))
            if op_id in state["receipts"]:
                replay = copy.deepcopy(state["receipts"][op_id])
                replay["duplicate"] = True
                return replay
        return None

    def _btc_gate(self, tenant: str, op_id: str,
                  now: float | None
                  ) -> tuple[float, dict[str, Any] | None,
                             dict[str, Any] | None]:
        """(moment, fresh_quote, early_result): receipt replay
        and the fresh-price gate run before the transaction,
        so duplicates answer without a quote and a refused
        quote is never receipted (the same op_id may retry
        when a fresh price serves; nothing moved)."""
        moment = float(now if now is not None else time.time())
        replay = self._receipt_replay(tenant, op_id)
        if replay is not None:
            return moment, None, replay
        cfg = self.config(tenant, now=moment).get("config") or {}
        if not cfg.get("enabled", True):
            return moment, None, {"ok": False,
                                  "reason": "disabled"}
        if not (cfg.get("markets") or {}).get(
                "btc_leverage_enabled", True):
            return moment, None, {
                "ok": False, "reason": "btc_desk_disabled",
                "detail": "the tenant turned the leveraged "
                          "BTC desk off"}
        try:
            quote = self._fetch_btc_quote(cfg, moment)
        except _Refuse as refuse:
            return moment, None, {"ok": False,
                                  "reason": refuse.reason,
                                  **refuse.extra}
        return moment, quote, None

    def btc_quote(self, tenant: str, *,
                  now: float | None = None) -> dict[str, Any]:
        """The desk's fresh BTC quote (named refusal when no
        fresh price serves) plus the tenant's desk terms."""
        moment = float(now if now is not None else time.time())
        cfg = self.config(tenant, now=moment).get("config") or {}
        mkt = cfg.get("markets") or {}
        terms = {
            "enabled": bool(mkt.get("btc_leverage_enabled",
                                    True)),
            "default_leverage": mkt.get(
                "btc_default_leverage"),
            "max_leverage": mkt.get("btc_max_leverage"),
            "max_margin": mkt.get("btc_max_margin"),
            "max_exposure": mkt.get("btc_max_exposure"),
            "max_positions": mkt.get("btc_max_positions"),
            "maintenance_margin_pct": mkt.get(
                "btc_maintenance_margin_pct"),
            "forms": ["long BTC <margin> <leverage>x",
                      "short BTC <margin> <leverage>x",
                      "close BTC [50%|all]", "btc positions"]}
        if not terms["enabled"]:
            return {"ok": False, "reason": "btc_desk_disabled",
                    "btc_desk": terms}
        try:
            quote = self._fetch_btc_quote(cfg, moment)
        except _Refuse as refuse:
            return {"ok": False, "reason": refuse.reason,
                    **refuse.extra, "btc_desk": terms}
        return {"ok": True, **quote, "btc_desk": terms}

    def _btc_settle_plan(self, pos: dict[str, Any],
                         fraction: float, price: float,
                         cfg: dict[str, Any],
                         *, liquidated: bool = False
                         ) -> dict[str, Any]:
        """Pure settle math for ``fraction`` of one position:
        payout = margin part + PnL part - close fee, floored
        at 0 with any deficit named.  A partial close is
        strictly proportional — the margin part is
        ``round(margin * fraction)`` capped so a whole spark
        of margin stays behind, never forced up to 1: a
        fraction that rounds to 0 sparks (micro-fraction, or
        any partial of a 1-spark margin) is a named refusal
        before any money or position state moves, as is a
        partial whose remaining units would round away or
        not decrease at the stored precision."""
        mkt = cfg["markets"]
        fee_pct = self._btc_num(mkt.get("btc_fee_pct"),
                                None, "btc_fee_pct")
        if fee_pct is None:
            fee_pct = float(mkt.get("fee_pct") or 0)
        margin_i = int(pos["margin"])
        units = float(pos["units"])
        if fraction >= 1.0:
            margin_part = margin_i
            remaining_units = 0.0
        else:
            margin_part = min(
                int(round(margin_i * fraction)), margin_i - 1)
            remaining_units = round(
                units - units * fraction, 10)
            if margin_part <= 0 \
                    or not 0 < remaining_units < units:
                raise _Refuse(
                    "btc_fraction_too_small",
                    fraction=fraction, margin=margin_i,
                    detail="that fraction rounds to 0 sparks "
                           "of margin; close a larger "
                           "fraction or close BTC all")
        units_part = units * fraction
        pnl = (1.0 if pos["side"] == "long" else -1.0) \
            * units_part * (price - float(pos["entry_price"]))
        close_fee = int(units_part * price * fee_pct // 100)
        open_fee_part = float(pos.get("open_fee") or 0) * fraction
        due = margin_part + pnl - close_fee
        return {
            "margin_part": margin_part,
            "units_part": units_part,
            "remaining_units": remaining_units,
            "pnl": pnl, "close_fee": close_fee,
            "open_fee_part": open_fee_part,
            "payout": max(0, int(round(due))),
            "deficit": max(0, int(round(-due)))
            if due < 0 else 0,
            "realized": int(round(
                pnl - open_fee_part - close_fee)),
            "liquidated": liquidated}

    def _settle_btc(self, tenant: str, key: str,
                    record: dict[str, Any],
                    cfg: dict[str, Any],
                    state: dict[str, Any],
                    pos: dict[str, Any], fraction: float,
                    price: float, moment: float, leg_op: str,
                    *, liquidated: bool = False
                    ) -> dict[str, Any]:
        """Settle ``fraction`` of one position exactly once
        under ``leg_op`` (math: :meth:`_btc_settle_plan`).
        Tax + daily cap ride net profit like a spot sell, and
        the cap check runs BEFORE the payout credit exactly
        like ``sell_asset``: a ``daily_cap`` refusal leaves
        the wallet and the position untouched, never paid
        out and still open."""
        plan = self._btc_settle_plan(
            pos, fraction, price, cfg, liquidated=liquidated)
        margin_part = plan["margin_part"]
        units_part = plan["units_part"]
        pnl = plan["pnl"]
        close_fee = plan["close_fee"]
        open_fee_part = plan["open_fee_part"]
        payout = plan["payout"]
        deficit = plan["deficit"]
        realized = plan["realized"]
        tax, capped, taxable = 0, False, 0
        if not liquidated and realized > 0:
            taxable, capped = self._capped(
                cfg, record, "market_gain", realized, moment)
        self._credit_payout(
            tenant, key, payout,
            f"BTC {pos['side']} "
            f"{'liquidation' if liquidated else 'close'}",
            "arena:btc_desk", moment, leg_op + ":payout")
        if taxable > 0:
            tax = self._withhold_tax(
                tenant, key, record, taxable, cfg, state,
                moment, leg_op)
            self._cap_add(cfg, record, "market_gain", taxable,
                          moment)
        remaining = None
        if fraction >= 1.0:
            record["leveraged_btc"] = [
                p for p in record["leveraged_btc"]
                if p.get("id") != pos["id"]]
        else:
            pos["margin"] = int(pos["margin"]) - margin_part
            pos["units"] = plan["remaining_units"]
            pos["exposure"] = round(
                float(pos["units"])
                * float(pos["entry_price"]), 2)
            pos["open_fee"] = round(
                float(pos.get("open_fee") or 0)
                - open_fee_part, 2)
            pos["realized_pnl"] = int(
                pos.get("realized_pnl") or 0) + realized
            pos["last_price"] = price
            pos["last_price_at"] = moment
            remaining = copy.deepcopy(pos)
        self._audit(state, "btc_liquidation" if liquidated
                    else "btc_close", key,
                    f"{pos['id']} {pos['side']} "
                    f"fraction={fraction} price={price} "
                    f"payout={payout}", moment)
        return {"position_id": pos["id"], "side": pos["side"],
                "asset": "BTC", "fraction": fraction,
                "entry_price": float(pos["entry_price"]),
                "exit_price": price,
                "margin_returned": margin_part,
                "units_closed": round(units_part, 10),
                "pnl": round(pnl, 2) or 0.0,
                "realized_pnl": realized,
                "close_fee": close_fee,
                "open_fee_allocated": round(open_fee_part, 2),
                "payout": payout, "deficit": deficit,
                "tax": tax, "capped": capped,
                "liquidated": liquidated,
                "remaining": remaining}

    def _sweep_btc_liquidations(
            self, tenant: str, state: dict[str, Any],
            cfg: dict[str, Any], price: float, moment: float,
            only_key: str = ""
            ) -> tuple[list[dict[str, Any]],
                       list[dict[str, Any]]]:
        """Liquidate every crossed position at ``price``.
        Leg op_ids derive from the position id alone, so a
        crash/retry or a second sweep can never pay twice."""
        liquidated, notify = [], []
        for key, record in list(state["members"].items()):
            if only_key and key != only_key:
                continue
            if not isinstance(record, dict) \
                    or not record.get("leveraged_btc"):
                continue
            for pos in list(self._btc_positions_of(record)):
                liq = float(pos.get("liquidation_price") or 0)
                crossed = liq > 0 and (
                    price <= liq if pos["side"] == "long"
                    else price >= liq)
                if not crossed:
                    continue
                out = self._settle_btc(
                    tenant, key, record, cfg, state, pos, 1.0,
                    price, moment,
                    f"btc-liquidation:{pos['id']}",
                    liquidated=True)
                liquidated.append(out)
                notify.append(self._notify(
                    key, "arena_btc_liquidation",
                    f"💥 BTC {pos['side']} liquidated at "
                    f"{price:g} (liquidation price {liq:g}); "
                    f"payout {out['payout']}.",
                    f"arena:btc-liquidation:{pos['id']}"))
        return liquidated, notify

    def open_btc_position(self, tenant: str, member: str,
                          side: str, margin: int,
                          leverage: float | None = None, *,
                          now: float | None = None,
                          op_id: str = "") -> dict[str, Any]:
        """Open an isolated-margin leveraged BTC long/short.
        Margin is sparks from the clean wallet; exposure =
        margin x leverage; units = exposure / entry."""
        moment, quote, early = self._btc_gate(tenant, op_id, now)
        if early is not None:
            return early
        side = str(side or "").strip().lower()

        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            self._require_free(record, moment)
            if side not in ("long", "short"):
                raise _Refuse("bad_side", side=side,
                              detail="side is long or short")
            if isinstance(margin, bool) \
                    or not isinstance(margin, (int, float)) \
                    or int(margin) != margin or int(margin) <= 0:
                raise _Refuse("bad_margin", margin=margin,
                              detail="margin is a positive "
                                     "whole number of sparks")
            margin_i = int(margin)
            mkt = cfg["markets"]
            lev = self._btc_num(
                leverage if leverage is not None
                else mkt.get("btc_default_leverage"),
                5.0, "leverage")
            if lev is None or lev <= 0:
                raise _Refuse("bad_leverage", leverage=leverage)
            liquidated, notify = self._sweep_btc_liquidations(
                tenant, state, cfg, quote["price"], moment,
                only_key=key)
            open_rows = self._btc_positions_of(record)
            exposure = margin_i * lev
            caps = (
                ("btc_max_leverage", lev, "btc_leverage_cap"),
                ("btc_max_margin",
                 sum(int(p["margin"]) for p in open_rows)
                 + margin_i, "btc_margin_cap"),
                ("btc_max_exposure",
                 sum(float(p["units"])
                     * float(p["entry_price"])
                     for p in open_rows) + exposure,
                 "btc_exposure_cap"),
                ("btc_max_positions", len(open_rows) + 1,
                 "btc_position_cap"))
            for field, wanted, reason in caps:
                cap = self._btc_num(mkt.get(field), None, field)
                if cap is not None and wanted > cap:
                    raise _Refuse(reason, cap=cap,
                                  requested=wanted,
                                  detail="tenant BTC desk cap; "
                                         "a group admin can "
                                         "raise or clear it")
            fee_pct = self._btc_num(mkt.get("btc_fee_pct"),
                                    None, "btc_fee_pct")
            if fee_pct is None:
                fee_pct = float(mkt.get("fee_pct") or 0)
            fee = int(exposure * fee_pct // 100)
            entry = float(quote["price"])
            units = round(exposure / entry, 10)
            if units <= 0:
                # margin x leverage so tiny the position
                # rounds to 0 units at stored precision:
                # refuse by name BEFORE any debit, never a
                # paid-for corrupt zero-unit row
                raise _Refuse(
                    "btc_units_too_small", margin=margin_i,
                    leverage=lev, exposure=exposure,
                    entry_price=entry,
                    detail="margin x leverage rounds to 0 "
                           "BTC units; raise the margin or "
                           "the leverage")
            self._debit_house(tenant, key, record,
                              margin_i + fee, moment,
                              base_op + ":btc_open",
                              dirty_first=False, clean_only=True)
            maint = self._btc_num(
                mkt.get("btc_maintenance_margin_pct"), 10.0,
                "btc_maintenance_margin_pct") or 0.0
            pos = {
                "id": "btc-" + hashlib.sha256(
                    base_op.encode()).hexdigest()[:10],
                "asset": "BTC", "side": side,
                "margin": margin_i, "leverage": lev,
                "exposure": round(exposure, 2),
                "units": units,
                "entry_price": entry,
                "liquidation_price":
                    self._btc_liquidation_price(
                        side, entry, lev, maint),
                "maintenance_margin_pct": maint,
                "open_fee": fee, "fee_pct": fee_pct,
                "opened_at": moment,
                "last_price": entry, "last_price_at": moment,
                "price_source": quote.get("source"),
                "realized_pnl": 0}
            record["leveraged_btc"].append(pos)
            self._score(state, key, record, 4)
            self._audit(state, "btc_open", key,
                        f"{pos['id']} {side} margin={margin_i} "
                        f"leverage={lev} entry={entry}", moment)
            rows, _ = self._btc_view(record, quote, "fresh")
            view = next(r for r in rows
                        if r["id"] == pos["id"])
            return {"ok": True, "asset": "BTC", "side": side,
                    "position": view, "margin": margin_i,
                    "leverage": lev,
                    "exposure": round(exposure, 2),
                    "units": pos["units"],
                    "entry_price": entry,
                    "liquidation_price":
                        pos["liquidation_price"],
                    "fee": fee, "quote": quote,
                    "liquidated": liquidated, "notify": notify,
                    "balance": self._wallet(tenant, key)}
        return self._run(tenant, op_id, moment, fn)

    def btc_long(self, tenant: str, member: str, margin: int,
                 leverage: float | None = None, *,
                 now: float | None = None,
                 op_id: str = "") -> dict[str, Any]:
        return self.open_btc_position(
            tenant, member, "long", margin, leverage,
            now=now, op_id=op_id)

    def btc_short(self, tenant: str, member: str, margin: int,
                  leverage: float | None = None, *,
                  now: float | None = None,
                  op_id: str = "") -> dict[str, Any]:
        return self.open_btc_position(
            tenant, member, "short", margin, leverage,
            now=now, op_id=op_id)

    def close_btc_position(self, tenant: str, member: str,
                           position_id: str = "", *,
                           side: str = "",
                           fraction: float = 1.0,
                           now: float | None = None,
                           op_id: str = "") -> dict[str, Any]:
        """Close one position, whole or by ``fraction``
        (0 < fraction <= 1).  Selector: position id, else the
        member's only position, else their only position on
        ``side``; ambiguity is a named refusal listing ids.
        A crossed position liquidates whole instead."""
        moment, quote, early = self._btc_gate(tenant, op_id, now)
        if early is not None:
            return early
        try:
            fraction = float(fraction)
        except (TypeError, ValueError):
            fraction = float("nan")

        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            if not math.isfinite(fraction) \
                    or not 0 < fraction <= 1:
                raise _Refuse("bad_fraction",
                              fraction=fraction,
                              detail="fraction is 0-1, e.g. "
                                     "0.5 closes half")
            rows = self._btc_positions_of(record)
            if not rows:
                raise _Refuse("no_btc_positions",
                              detail="no open BTC position; "
                                     "say long BTC <margin> "
                                     "<leverage>x")
            wanted_side = str(side or "").strip().lower()
            if position_id:
                pos = next((p for p in rows
                            if p["id"] == position_id), None)
                if pos is None:
                    raise _Refuse(
                        "unknown_btc_position",
                        position_id=position_id,
                        positions=[p["id"] for p in rows])
            else:
                pool = [p for p in rows
                        if not wanted_side
                        or p["side"] == wanted_side]
                if not pool:
                    raise _Refuse("no_btc_positions",
                                  side=wanted_side)
                if len(pool) > 1:
                    raise _Refuse(
                        "ambiguous_btc_position",
                        positions=[p["id"] for p in pool],
                        detail="name a position id, a side, "
                               "or close BTC all")
                pos = pool[0]
            price = float(quote["price"])
            liq = float(pos.get("liquidation_price") or 0)
            crossed = liq > 0 and (
                price <= liq if pos["side"] == "long"
                else price >= liq)
            if crossed:
                out = self._settle_btc(
                    tenant, key, record, cfg, state, pos, 1.0,
                    price, moment,
                    f"btc-liquidation:{pos['id']}",
                    liquidated=True)
                notify = [self._notify(
                    key, "arena_btc_liquidation",
                    f"💥 BTC {pos['side']} liquidated at "
                    f"{price:g} (liquidation price {liq:g}); "
                    f"payout {out['payout']}.",
                    f"arena:btc-liquidation:{pos['id']}")]
            else:
                out = self._settle_btc(
                    tenant, key, record, cfg, state, pos,
                    fraction, price, moment,
                    base_op + ":btc_close")
                notify = []
                self._score(state, key, record, 4)
            if out["remaining"] is not None:
                view_rows, _ = self._btc_view(
                    record, quote, "fresh")
                out["remaining"] = next(
                    (r for r in view_rows
                     if r["id"] == pos["id"]), out["remaining"])
            return {"ok": True, **out, "quote": quote,
                    "notify": notify,
                    "balance": self._wallet(tenant, key)}
        return self._run(tenant, op_id, moment, fn)

    def close_all_btc_positions(
            self, tenant: str, member: str, *,
            side: str = "", now: float | None = None,
            op_id: str = "") -> dict[str, Any]:
        """Close every open BTC position (or one side) at one
        fresh quote; crossed positions liquidate."""
        moment, quote, early = self._btc_gate(tenant, op_id, now)
        if early is not None:
            return early

        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            wanted_side = str(side or "").strip().lower()
            rows = [p for p in self._btc_positions_of(record)
                    if not wanted_side
                    or p["side"] == wanted_side]
            if not rows:
                raise _Refuse("no_btc_positions",
                              side=wanted_side or None,
                              detail="no open BTC position")
            price = float(quote["price"])
            # Cap preflight over the whole batch, mirroring
            # the per-settle check: if a later position's
            # profit would hit an exhausted daily cap, the
            # refusal lands before ANY payout/close, so a
            # refused close-all leaves money and every
            # position unchanged (no partial settle).
            room = self._cap_room(cfg, record, "market_gain",
                                  moment)
            if room is not None:
                for pos in rows:
                    liq = float(
                        pos.get("liquidation_price") or 0)
                    crossed = liq > 0 and (
                        price <= liq
                        if pos["side"] == "long"
                        else price >= liq)
                    if crossed:
                        continue  # liquidations ride no cap
                    realized = self._btc_settle_plan(
                        pos, 1.0, price, cfg)["realized"]
                    if realized > 0:
                        if room <= 0:
                            raise _Refuse(
                                "daily_cap",
                                category="market_gain",
                                cap=(cfg.get("daily_caps")
                                     or {}).get(
                                         "market_gain"))
                        room -= min(realized, room)
            closed, notify = [], []
            for pos in list(rows):
                liq = float(pos.get("liquidation_price") or 0)
                crossed = liq > 0 and (
                    price <= liq if pos["side"] == "long"
                    else price >= liq)
                if crossed:
                    out = self._settle_btc(
                        tenant, key, record, cfg, state, pos,
                        1.0, price, moment,
                        f"btc-liquidation:{pos['id']}",
                        liquidated=True)
                    notify.append(self._notify(
                        key, "arena_btc_liquidation",
                        f"💥 BTC {pos['side']} liquidated at "
                        f"{price:g} (liquidation price "
                        f"{liq:g}); payout {out['payout']}.",
                        f"arena:btc-liquidation:{pos['id']}"))
                else:
                    out = self._settle_btc(
                        tenant, key, record, cfg, state, pos,
                        1.0, price, moment,
                        f"{base_op}:btc_close:{pos['id']}")
                closed.append(out)
            self._score(state, key, record, 4)
            return {"ok": True, "asset": "BTC",
                    "closed": closed, "count": len(closed),
                    "payout": sum(c["payout"] for c in closed),
                    "realized_pnl": sum(
                        c["realized_pnl"] for c in closed),
                    "close_fees": sum(
                        c["close_fee"] for c in closed),
                    "tax": sum(c["tax"] for c in closed),
                    "quote": quote, "notify": notify,
                    "balance": self._wallet(tenant, key)}
        return self._run(tenant, op_id, moment, fn)

    def btc_positions(self, tenant: str, member: str, *,
                      now: float | None = None,
                      op_id: str = "") -> dict[str, Any]:
        """Open positions marked at a fresh quote, liquidating
        any that crossed; on a stale/unavailable quote the
        rows answer at last known prices with the status
        named and nothing settles."""
        moment = float(now if now is not None else time.time())
        replay = self._receipt_replay(tenant, op_id)
        if replay is not None:
            return replay
        quote, status = self._btc_quote_for_read(
            tenant, member, moment)
        if status == "no_positions":
            return {"ok": True, "asset": "BTC", "positions": [],
                    "count": 0, "margin": 0, "exposure": 0.0,
                    "equity": 0.0, "unrealized_pnl": 0.0,
                    "price_status": status, "liquidated": []}
        if quote is None:
            def read_fn(state, cfg, moment):
                key, record = self._member(state, member)
                rows, totals = self._btc_view(
                    record, None, status)
                return {"ok": True, "asset": "BTC",
                        "positions": rows, "count": len(rows),
                        **totals, "price_status": status,
                        "liquidation_check": "not_run_" + status,
                        "liquidated": []}
            return self._read(tenant, moment, read_fn)

        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            liquidated, notify = self._sweep_btc_liquidations(
                tenant, state, cfg, quote["price"], moment,
                only_key=key)
            self._btc_mark(record, quote, moment)
            rows, totals = self._btc_view(record, quote, "fresh")
            return {"ok": True, "asset": "BTC",
                    "positions": rows, "count": len(rows),
                    **totals, "price_status": "fresh",
                    "quote": quote, "liquidated": liquidated,
                    "notify": notify,
                    "balance": self._wallet(tenant, key)}
        return self._run(tenant, op_id, moment, fn)

    def btc_position_count(self, tenant: str, *,
                           now: float | None = None) -> int:
        """Open leveraged-BTC positions tenant-wide (read-only,
        no quote fetched).  The tick hook's guard: a tenant with
        no open position must not pay a price fetch — or mint
        arena state — on every tick just to sweep nothing."""
        def fn(state, cfg, moment):
            return sum(
                len(record.get("leveraged_btc") or [])
                for record in (state.get("members") or {}).values()
                if isinstance(record, dict))
        return int(self._read(tenant, now, fn))

    def check_btc_liquidations(
            self, tenant: str, member: str = "", *,
            now: float | None = None,
            op_id: str = "") -> dict[str, Any]:
        """Tenant-wide (or one member's) liquidation sweep at
        a fresh quote — the tick/scheduler hook.  Fresh gate
        applies: no liquidation on a stale price."""
        moment, quote, early = self._btc_gate(tenant, op_id, now)
        if early is not None:
            return early

        def fn(state, cfg, moment, base_op):
            only_key = ""
            if member:
                only_key, _ = self._member(state, member)
            liquidated, notify = self._sweep_btc_liquidations(
                tenant, state, cfg, quote["price"], moment,
                only_key=only_key)
            return {"ok": True, "asset": "BTC",
                    "quote": quote, "liquidated": liquidated,
                    "count": len(liquidated), "notify": notify}
        return self._run(tenant, op_id, moment, fn)

    def buy_property(self, tenant: str, member: str,
                     property_id: str, *,
                     now: float | None = None,
                     op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            prop = next((p for p in PROPERTIES
                         if p["id"] == property_id), None)
            if prop is None:
                raise _Refuse("unknown_property",
                              property=property_id,
                              properties=[p["id"]
                                          for p in PROPERTIES])
            self._debit_house(tenant, key, record,
                              int(prop["price"]), moment,
                              base_op + ":property",
                              dirty_first=False, clean_only=True)
            owned = {"id": "prop-" + uuid.uuid4().hex[:8],
                     "tier": prop["id"], "bought_at": moment}
            record["properties"].append(owned)
            self._audit(state, "property_buy", key,
                        f"tier={prop['id']}", moment)
            return {"ok": True, "property": owned, "tier": prop}
        return self._run(tenant, op_id, now, fn)

    def sell_property(self, tenant: str, member: str,
                      owned_id: str, *,
                      now: float | None = None,
                      op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            owned = next((p for p in record["properties"]
                          if p["id"] == owned_id), None)
            if owned is None:
                raise _Refuse("unknown_property", property=owned_id)
            tier = next(p for p in PROPERTIES
                        if p["id"] == owned["tier"])
            proceeds = int(int(tier["price"]) * 0.7)
            self._credit_payout(tenant, key, proceeds,
                                "property sale", "arena:property",
                                moment, base_op + ":property_sell")
            record["properties"] = [
                p for p in record["properties"]
                if p["id"] != owned_id]
            return {"ok": True, "proceeds": proceeds,
                    "balance": self._wallet(tenant, key)}
        return self._run(tenant, op_id, now, fn)

    def claim_rent(self, tenant: str, member: str, *,
                   now: float | None = None,
                   op_id: str = "") -> dict[str, Any]:
        """Daily rent from owned property, exactly once per
        tenant-local day, upkeep + tax withheld."""
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            today = local_date(cfg["timezone"], moment)
            if record.get("rent_last_day") == today:
                raise _Refuse("already_claimed", day=today)
            gross = upkeep = 0
            for owned in record["properties"]:
                tier = next(p for p in PROPERTIES
                            if p["id"] == owned["tier"])
                gross += int(tier["rent_per_day"])
                upkeep += int(tier["upkeep_per_day"])
            gross, capped = self._capped(cfg, record, "rent",
                                         gross, moment) \
                if gross else (0, False)
            if gross > 0:
                self._credit_earn(tenant, key, gross, "rent",
                                  "arena:rent", moment,
                                  base_op + ":rent")
                upkeep = min(upkeep, gross)
                if upkeep > 0:
                    self._debit_house(tenant, key, record, upkeep,
                                      moment, base_op + ":upkeep",
                                      dirty_first=False)
                tax = self._withhold_tax(tenant, key, record,
                                         gross - upkeep, cfg, state,
                                         moment, base_op)
            else:
                tax = upkeep = 0
            record["rent_last_day"] = today
            self._cap_add(cfg, record, "rent", gross, moment)
            return {"ok": True, "gross": gross, "upkeep": upkeep,
                    "tax": tax, "net": gross - upkeep - tax,
                    "capped": capped, "day": today,
                    "properties": len(record["properties"])}
        return self._run(tenant, op_id, now, fn)

    # ── passport / visa (daytime office) ─────────────────────────
    def apply_passport(self, tenant: str, member: str, *,
                       now: float | None = None,
                       op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            self._require_phase(cfg, moment, "day")
            existing = record.get("passport") or {}
            if float(existing.get("expires_at") or 0) > moment:
                return {"ok": True, "already_valid": True,
                        "passport": existing}
            fee = int(cfg["passport"]["fee"])
            self._debit_house(tenant, key, record, fee, moment,
                              base_op + ":passport",
                              dirty_first=False, clean_only=True)
            passport = {
                "number": "P-" + hashlib.sha256(
                    f"{tenant}|{key}".encode()).hexdigest()[:8]
                .upper(),
                "issued_at": moment,
                "expires_at": moment + float(
                    cfg["passport"]["valid_days"]) * 86400,
                "name": cfg["theme"]["passport_name"]}
            record["passport"] = passport
            self._audit(state, "passport", key, "issued", moment)
            return {"ok": True, "fee": fee, "passport": passport}
        return self._run(tenant, op_id, now, fn)

    def apply_visa(self, tenant: str, member: str,
                   destination: str, *,
                   now: float | None = None,
                   op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            self._require_phase(cfg, moment, "day")
            passport = record.get("passport") or {}
            if float(passport.get("expires_at") or 0) <= moment:
                raise _Refuse("passport_required")
            destinations = list(cfg["passport"]["destinations"])
            match = next((d for d in destinations
                          if d.lower() == str(destination).lower()),
                         None)
            if match is None:
                raise _Refuse("unknown_destination",
                              destination=destination,
                              destinations=destinations)
            fee = int(cfg["passport"]["visa_fee"])
            self._debit_house(tenant, key, record, fee, moment,
                              base_op + ":visa", dirty_first=False,
                              clean_only=True)
            visa = {"destination": match, "issued_at": moment,
                    "expires_at": moment + float(
                        cfg["passport"]["visa_valid_days"]) * 86400}
            record["visas"][match] = visa
            self._audit(state, "visa", key,
                        f"destination={match}", moment)
            return {"ok": True, "fee": fee, "visa": visa}
        return self._run(tenant, op_id, now, fn)

    # ── governance: citizens / offices / elections / laws ────────
    def register_citizen(self, tenant: str, member: str,
                         region: str, *,
                         now: float | None = None,
                         op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            match = next((r for r in cfg["regions"]
                          if r.lower() == str(region).lower()), None)
            if match is None:
                raise _Refuse("unknown_region", region=region,
                              regions=list(cfg["regions"]))
            if record.get("citizen"):
                return {"ok": True, "already": True,
                        "citizen": record["citizen"]}
            record["citizen"] = {"region": match, "since": moment}
            self._score(state, key, record, 5)
            self._audit(state, "citizen", key,
                        f"region={match}", moment)
            return {"ok": True, "citizen": record["citizen"],
                    "citizen_name": cfg["theme"]["citizen_name"]}
        return self._run(tenant, op_id, now, fn)

    def _citizens(self, state: dict[str, Any]) -> dict[str, Any]:
        return {m: r["citizen"] for m, r in state["members"].items()
                if r.get("citizen")}

    def _require_citizen(self, cfg: dict[str, Any],
                         record: dict[str, Any],
                         now: float) -> dict[str, Any]:
        citizen = record.get("citizen")
        if not citizen:
            raise _Refuse("not_citizen",
                          detail="register as a "
                                 + cfg["theme"]["citizen_name"]
                                 + " first")
        min_days = float(cfg["governance"].get("min_citizen_days")
                         or 0)
        if now - float(citizen.get("since") or 0) < min_days * 86400:
            raise _Refuse("citizen_too_new", min_days=min_days)
        return citizen

    def _office_ids(self, cfg: dict[str, Any]) -> list[str]:
        return ["president"] + [f"governor:{r}"
                                for r in cfg["regions"]]

    def _office_title(self, cfg: dict[str, Any],
                      office: str) -> str:
        if office == "president":
            return cfg["theme"]["president_title"]
        return f"{cfg['theme']['governor_title']} of " \
               f"{office.split(':', 1)[1]}"

    def offices(self, tenant: str, *,
                now: float | None = None) -> dict[str, Any]:
        def fn(state, cfg, moment):
            gov = state["governance"]
            rows = []
            for office in self._office_ids(cfg):
                held = gov["offices"].get(office) or {}
                rows.append({
                    "office": office,
                    "title": self._office_title(cfg, office),
                    "holder": held.get("holder"),
                    "term_start": held.get("term_start"),
                    "term_end": held.get("term_end"),
                    "terms_served": held.get("terms_served", 0)})
            return {"ok": True, "offices": rows,
                    "citizens": len(self._citizens(state)),
                    "elections": [e for e in gov["elections"]
                                  if e["status"] in
                                  ("nomination", "voting")],
                    "tax_rate_pct": float(
                        cfg["governance"]["tax_rate_pct"]),
                    "tax_holiday_until": float(
                        cfg.get("_tax_holiday_until") or 0),
                    "laws": [law for law in gov["laws"]
                             if law.get("status") == "active"]}
        return self._read(tenant, now, fn)

    def open_election(self, tenant: str, actor: str, role: str,
                      office: str, *,
                      now: float | None = None,
                      op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            self._require_admin(tenant, actor, role)
            election = self._open_election(state, cfg, office,
                                           moment)
            return {"ok": True, "election": election}
        return self._run(tenant, op_id, now, fn)

    def _open_election(self, state: dict[str, Any],
                       cfg: dict[str, Any], office: str,
                       now: float) -> dict[str, Any]:
        if office not in self._office_ids(cfg):
            raise _Refuse("unknown_office", office=office,
                          offices=self._office_ids(cfg))
        for election in state["governance"]["elections"]:
            if election["office"] == office and election["status"] \
                    in ("nomination", "voting"):
                raise _Refuse("election_open",
                              election=election["id"])
        gov = cfg["governance"]
        election = {
            "id": "election-" + uuid.uuid4().hex[:8],
            "office": office, "status": "nomination",
            "candidates": [], "votes": {},
            "nomination_ends": now + float(
                gov["nomination_hours"]) * 3600,
            "voting_ends": now + (float(gov["nomination_hours"])
                                  + float(gov["election_hours"]))
            * 3600,
            "opened_at": now}
        state["governance"]["elections"].append(election)
        self._audit(state, "election_open", "",
                    f"office={office}", now)
        return copy.deepcopy(election)

    def _live_election(self, state: dict[str, Any], office: str,
                       now: float) -> dict[str, Any]:
        for election in state["governance"]["elections"]:
            if election["office"] == office and election["status"] \
                    in ("nomination", "voting"):
                # phase advances lazily by the real clock
                if election["status"] == "nomination" and \
                        now >= float(election["nomination_ends"]):
                    election["status"] = "voting"
                return election
        raise _Refuse("no_election", office=office)

    def nominate(self, tenant: str, member: str, office: str, *,
                 now: float | None = None,
                 op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            citizen = self._require_citizen(cfg, record, moment)
            self._require_free(record, moment)
            if office.startswith("governor:") and \
                    citizen.get("region") != office.split(":", 1)[1]:
                raise _Refuse(
                    "wrong_region",
                    detail="governors stand in their own region")
            election = self._live_election(state, office, moment)
            if election["status"] != "nomination":
                raise _Refuse("nominations_closed",
                              election=election["id"])
            held = state["governance"]["offices"].get(office) or {}
            if held.get("holder") == key and int(
                    held.get("terms_served") or 0) >= int(
                    cfg["governance"]["max_consecutive_terms"]):
                raise _Refuse("term_limit", office=office)
            if key not in election["candidates"]:
                election["candidates"].append(key)
            self._audit(state, "nominate", key,
                        f"office={office}", moment)
            return {"ok": True, "election": election["id"],
                    "office": office,
                    "candidates": list(election["candidates"])}
        return self._run(tenant, op_id, now, fn)

    def vote(self, tenant: str, member: str, office: str,
             candidate: str, *,
             now: float | None = None,
             op_id: str = "") -> dict[str, Any]:
        """One citizen, one vote (changeable until close)."""
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            self._require_citizen(cfg, record, moment)
            election = self._live_election(state, office, moment)
            if election["status"] != "voting":
                raise _Refuse("voting_not_open",
                              election=election["id"],
                              nomination_ends=election
                              ["nomination_ends"])
            if moment >= float(election["voting_ends"]):
                raise _Refuse("voting_closed",
                              election=election["id"])
            cand = canonical_member_key(candidate)
            if cand not in election["candidates"]:
                raise _Refuse("unknown_candidate", candidate=cand,
                              candidates=list(
                                  election["candidates"]))
            election["votes"][key] = cand
            return {"ok": True, "election": election["id"],
                    "office": office, "voted_for": cand,
                    "votes_cast": len(election["votes"])}
        return self._run(tenant, op_id, now, fn)

    def close_election(self, tenant: str, office: str, *,
                       now: float | None = None,
                       op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            election = self._live_election(state, office, moment)
            if moment < float(election["voting_ends"]):
                raise _Refuse("voting_open",
                              voting_ends=election["voting_ends"])
            return self._close_election(state, cfg, election,
                                        moment)
        return self._run(tenant, op_id, now, fn)

    def _close_election(self, state: dict[str, Any],
                        cfg: dict[str, Any],
                        election: dict[str, Any],
                        now: float) -> dict[str, Any]:
        tally: dict[str, int] = {}
        for cand in election["votes"].values():
            tally[cand] = tally.get(cand, 0) + 1
        election["status"] = "closed"
        election["tally"] = tally
        election["closed_at"] = now
        winner = None
        if tally:
            best = max(tally.values())
            # tie: earliest nomination wins, stated plainly
            winner = next(c for c in election["candidates"]
                          if tally.get(c, 0) == best)
        election["winner"] = winner
        notify = []
        if winner:
            gov = state["governance"]
            previous = gov["offices"].get(election["office"]) or {}
            terms = int(previous.get("terms_served") or 0) + 1 \
                if previous.get("holder") == winner else 1
            if previous.get("holder"):
                gov["office_history"].append({
                    **previous, "office": election["office"],
                    "left_at": now})
            gov["offices"][election["office"]] = {
                "holder": winner, "term_start": now,
                "term_end": now + float(
                    cfg["governance"]["term_days"]) * 86400,
                "terms_served": terms}
            title = self._office_title(cfg, election["office"])
            notify.append(self._notify(
                "group", "arena_election",
                f"🏛 {winner} is the new {title} "
                f"({tally[winner]} votes).",
                f"arena:election:{election['id']}"))
            self._audit(state, "election_close", winner,
                        f"office={election['office']} "
                        f"tally={tally}", now)
        return {"ok": True, "election": election["id"],
                "office": election["office"], "winner": winner,
                "tally": tally, "notify": notify}

    # ── referendums + laws ───────────────────────────────────────
    _LAW_KINDS = ("tax_rate", "tax_holiday", "club_hours",
                  "daily_cap", "launder_fee", "interest_rate",
                  "work_pay_mult", "recall")

    def _validate_law(self, cfg: dict[str, Any], kind: str,
                      params: dict[str, Any]) -> dict[str, Any]:
        if kind not in self._LAW_KINDS:
            raise _Refuse("unknown_law", kind=kind,
                          kinds=list(self._LAW_KINDS))
        params = dict(params or {})
        gov = cfg["governance"]
        if kind == "tax_rate":
            rate = float(params.get("rate_pct", -1))
            if not float(gov["tax_min_pct"]) <= rate <= float(
                    gov["tax_max_pct"]):
                raise _Refuse("tax_out_of_bounds", rate_pct=rate,
                              bounds=[gov["tax_min_pct"],
                                      gov["tax_max_pct"]])
            params = {"rate_pct": rate}
        elif kind == "tax_holiday":
            days = float(params.get("days", 0))
            if not 0 < days <= 30:
                raise _Refuse("bad_days", days=days)
            params = {"days": days}
        elif kind == "club_hours":
            from .clock import parse_hhmm
            try:
                parse_hhmm(params["start"]); parse_hhmm(params["end"])
            except (KeyError, ValueError):
                raise _Refuse("bad_hours", params=params)
            params = {"start": str(params["start"]),
                      "end": str(params["end"])}
        elif kind == "daily_cap":
            category = str(params.get("category") or "")
            if category not in cfg["daily_caps"]:
                raise _Refuse("unknown_category", category=category)
            cap = params.get("cap")
            if cap is not None and int(cap) < 0:
                raise _Refuse("bad_cap", cap=cap)
            params = {"category": category,
                      "cap": None if cap is None else int(cap)}
        elif kind in ("launder_fee", "interest_rate"):
            rate = float(params.get("rate_pct", params.get(
                "fee_pct", -1)))
            if not 0 <= rate <= 50:
                raise _Refuse("bad_rate", rate_pct=rate)
            key = "fee_pct" if kind == "launder_fee" else "rate_pct"
            params = {key: rate}
        elif kind == "work_pay_mult":
            mult = float(params.get("mult", 0))
            if not 0.1 <= mult <= 5:
                raise _Refuse("bad_mult", mult=mult)
            params = {"mult": mult}
        elif kind == "recall":
            office = str(params.get("office") or "")
            if office not in self._office_ids(cfg):
                raise _Refuse("unknown_office", office=office)
            params = {"office": office}
        return params

    def propose_referendum(self, tenant: str, member: str,
                           kind: str,
                           params: dict[str, Any] | None = None, *,
                           days: float | None = None,
                           now: float | None = None,
                           op_id: str = "") -> dict[str, Any]:
        """Citizens propose laws; citizens decide them.  Council
        (office holders) may propose but are BARRED from voting
        when the tenant config says so (default: barred)."""
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            self._require_citizen(cfg, record, moment)
            clean = self._validate_law(cfg, kind, params or {})
            referendum = {
                "id": "ref-" + uuid.uuid4().hex[:8],
                "kind": kind, "params": clean, "proposer": key,
                "status": "voting", "votes": {},
                "opened_at": moment,
                "voting_ends": moment + float(
                    cfg["governance"]["referendum_hours"]) * 3600,
                "law_days": float(days) if days else None}
            state["governance"]["referendums"].append(referendum)
            self._audit(state, "referendum_propose", key,
                        f"kind={kind} params={clean}", moment)
            return {"ok": True, "referendum": copy.deepcopy(
                referendum),
                "notify": [self._notify(
                    "group", "arena_referendum",
                    f"🗳 Referendum: {kind} {clean} — "
                    f"{cfg['theme']['citizen_name']}s vote, "
                    f"{cfg['theme']['council_name']} barred.",
                    f"arena:referendum:{referendum['id']}")]}
        return self._run(tenant, op_id, now, fn)

    def _is_council(self, state: dict[str, Any], key: str) -> bool:
        return any((held or {}).get("holder") == key
                   for held in
                   state["governance"]["offices"].values())

    def referendum_vote(self, tenant: str, member: str,
                        referendum_id: str, yes: bool, *,
                        now: float | None = None,
                        op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            self._require_citizen(cfg, record, moment)
            if cfg["governance"].get(
                    "council_barred_from_referendum", True) and \
                    self._is_council(state, key):
                raise _Refuse(
                    "council_barred",
                    detail=cfg["theme"]["council_name"]
                    + " members do not vote in referendums; "
                      "citizens decide")
            referendum = next(
                (r for r in state["governance"]["referendums"]
                 if r["id"] == referendum_id), None)
            if not referendum or referendum["status"] != "voting":
                raise _Refuse("referendum_closed",
                              referendum=referendum_id)
            if moment >= float(referendum["voting_ends"]):
                raise _Refuse("voting_closed",
                              referendum=referendum_id)
            referendum["votes"][key] = bool(yes)
            return {"ok": True, "referendum": referendum_id,
                    "vote": bool(yes),
                    "votes_cast": len(referendum["votes"])}
        return self._run(tenant, op_id, now, fn)

    def close_referendum(self, tenant: str, referendum_id: str, *,
                         now: float | None = None,
                         op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            referendum = next(
                (r for r in state["governance"]["referendums"]
                 if r["id"] == referendum_id), None)
            if not referendum or referendum["status"] != "voting":
                raise _Refuse("referendum_closed",
                              referendum=referendum_id)
            if moment < float(referendum["voting_ends"]):
                raise _Refuse("voting_open",
                              voting_ends=referendum["voting_ends"])
            return self._close_referendum(state, cfg, referendum,
                                          moment)
        return self._run(tenant, op_id, now, fn)

    def _close_referendum(self, state: dict[str, Any],
                          cfg: dict[str, Any],
                          referendum: dict[str, Any],
                          now: float) -> dict[str, Any]:
        votes = referendum["votes"]
        yes = sum(1 for v in votes.values() if v)
        citizens = max(1, len(self._citizens(state)))
        quorum_pct = len(votes) / citizens * 100
        passed = bool(votes) and quorum_pct >= float(
            cfg["governance"]["referendum_quorum_pct"]) and \
            yes / len(votes) * 100 > float(
                cfg["governance"]["referendum_threshold_pct"])
        referendum["status"] = "passed" if passed else "failed"
        referendum["result"] = {"yes": yes,
                                "no": len(votes) - yes,
                                "quorum_pct": round(quorum_pct, 1)}
        referendum["closed_at"] = now
        law = None
        if passed:
            law = self._enact_law(state, cfg, referendum["kind"],
                                  referendum["params"], now,
                                  days=referendum.get("law_days"),
                                  source=referendum["id"])
        self._audit(state, "referendum_close",
                    referendum["proposer"],
                    f"id={referendum['id']} passed={passed}", now)
        return {"ok": True, "referendum": referendum["id"],
                "passed": passed, "result": referendum["result"],
                "law": law,
                "notify": [self._notify(
                    "group", "arena_referendum_result",
                    f"🗳 Referendum {referendum['kind']}: "
                    + ("PASSED — law enacted." if passed
                       else "failed."),
                    f"arena:referendum_result:{referendum['id']}")]}

    def _enact_law(self, state: dict[str, Any],
                   cfg: dict[str, Any], kind: str,
                   params: dict[str, Any], now: float, *,
                   days: float | None = None,
                   source: str = "") -> dict[str, Any]:
        if kind == "recall":
            office = params["office"]
            held = state["governance"]["offices"].pop(office, None)
            if held:
                state["governance"]["office_history"].append({
                    **held, "office": office, "left_at": now,
                    "recalled": True})
            law = {"id": "law-" + uuid.uuid4().hex[:8],
                   "kind": kind, "params": params,
                   "enacted_at": now, "expires_at": now,
                   "status": "active", "source": source,
                   "recalled": (held or {}).get("holder")}
            state["governance"]["laws"].append(law)
            return law
        if days is None:
            days = float(params.get("days") or 30) \
                if kind == "tax_holiday" else 30
        law = {"id": "law-" + uuid.uuid4().hex[:8], "kind": kind,
               "params": params, "enacted_at": now,
               "expires_at": now + float(days) * 86400,
               "status": "active", "source": source}
        state["governance"]["laws"].append(law)
        self._audit(state, "law_enacted", "",
                    f"kind={kind} params={params} days={days}", now)
        return law

    # ── office powers ────────────────────────────────────────────
    def _require_office(self, state: dict[str, Any], key: str,
                        office: str, now: float) -> None:
        held = state["governance"]["offices"].get(office) or {}
        if held.get("holder") != key or \
                float(held.get("term_end") or 0) <= now:
            raise _Refuse("not_office_holder", office=office)

    def president_tax_holiday(self, tenant: str, member: str,
                              days: float, *,
                              now: float | None = None,
                              op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            self._require_office(state, key, "president", moment)
            max_days = float(cfg["governance"]
                             ["president_tax_holiday_max_days"])
            if not 0 < float(days) <= max_days:
                raise _Refuse("bad_days", days=days,
                              max_days=max_days)
            law = self._enact_law(state, cfg, "tax_holiday",
                                  {"days": float(days)}, moment,
                                  days=float(days),
                                  source="president")
            return {"ok": True, "law": law,
                    "notify": [self._notify(
                        "group", "arena_tax_holiday",
                        f"🏛 Tax holiday declared for {days} days!",
                        f"arena:tax_holiday:{law['id']}")]}
        return self._run(tenant, op_id, now, fn)

    def governor_tax(self, tenant: str, member: str,
                     modifier_pct: float, *,
                     now: float | None = None,
                     op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            citizen = self._require_citizen(cfg, record, moment)
            office = f"governor:{citizen['region']}"
            self._require_office(state, key, office, moment)
            band = float(cfg["governance"]
                         ["governor_tax_band_pct"])
            if not -band <= float(modifier_pct) <= band:
                raise _Refuse("tax_out_of_bounds",
                              modifier_pct=modifier_pct,
                              band=band)
            state["governance"]["region_tax"][citizen["region"]] = \
                float(modifier_pct)
            self._audit(state, "governor_tax", key,
                        f"region={citizen['region']} "
                        f"modifier={modifier_pct}", moment)
            return {"ok": True, "region": citizen["region"],
                    "modifier_pct": float(modifier_pct)}
        return self._run(tenant, op_id, now, fn)

    def pardon(self, tenant: str, member: str, target: str, *,
               now: float | None = None,
               op_id: str = "") -> dict[str, Any]:
        """President/governor pardon: clears heat + jail."""
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            offices = [o for o in self._office_ids(cfg)
                       if (state["governance"]["offices"].get(o)
                           or {}).get("holder") == key]
            if not offices:
                raise _Refuse("not_office_holder")
            tkey, trecord = self._member(state, target)
            trecord["heat"] = 0.0
            trecord["heat_at"] = moment
            trecord["jail_until"] = 0.0
            self._audit(state, "pardon", key,
                        f"target={tkey} office={offices[0]}",
                        moment)
            return {"ok": True, "target": tkey, "heat": 0.0,
                    "notify": [self._notify(
                        tkey, "arena_pardon",
                        "🏛 You have been pardoned — heat and jail "
                        "cleared.", f"arena:pardon:{base_op}")]}
        return self._run(tenant, op_id, now, fn)

    # ── board (24/7) ──────────────────────────────────────────
    def board_create(self, tenant: str, member: str, *,
                        now: float | None = None,
                        op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            fee = int(cfg["board"]["entry_fee"])
            self._debit_house(tenant, key, record, fee, moment,
                              base_op + ":mono_entry",
                              dirty_first=False, clean_only=True)
            game_id = "mono-" + uuid.uuid4().hex[:8]
            game = {
                "id": game_id, "status": "lobby", "host": key,
                "order": [key],
                "players": {key: {"cash": int(
                    cfg["board"]["starting_cash"]), "pos": 0,
                    "jail_turns": 0, "bankrupt": False}},
                "owners": {}, "houses": {}, "turn_idx": 0,
                "pending_buy": None, "doubles": 0,
                "prize_pool": fee, "created_at": moment,
                "winner": None, "log": []}
            state["board_games"][game_id] = game
            return {"ok": True, "game_id": game_id,
                    "entry_fee": fee, "prize_pool": fee,
                    "notify": [self._notify(
                        "group", "arena_board",
                        f"🎲 {key} opened a Board game: "
                        f"{game_id}", f"arena:mono:{game_id}")]}
        return self._run(tenant, op_id, now, fn)

    def _game(self, state: dict[str, Any],
              game_id: str) -> dict[str, Any]:
        game = state["board_games"].get(game_id)
        if not game:
            raise _Refuse("unknown_game", game=game_id)
        return game

    def board_join(self, tenant: str, member: str,
                      game_id: str, *,
                      now: float | None = None,
                      op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            game = self._game(state, game_id)
            if game["status"] != "lobby":
                raise _Refuse("game_started", game=game_id)
            if key in game["players"]:
                return {"ok": True, "already": True,
                        "players": list(game["order"])}
            if len(game["order"]) >= int(
                    cfg["board"]["max_players"]):
                raise _Refuse("game_full")
            fee = int(cfg["board"]["entry_fee"])
            self._debit_house(tenant, key, record, fee, moment,
                              base_op + ":mono_entry",
                              dirty_first=False, clean_only=True)
            game["order"].append(key)
            game["players"][key] = {
                "cash": int(cfg["board"]["starting_cash"]),
                "pos": 0, "jail_turns": 0, "bankrupt": False}
            game["prize_pool"] = int(game["prize_pool"]) + fee
            return {"ok": True, "game_id": game_id,
                    "players": list(game["order"]),
                    "prize_pool": game["prize_pool"]}
        return self._run(tenant, op_id, now, fn)

    def board_start(self, tenant: str, member: str,
                       game_id: str, *,
                       now: float | None = None,
                       op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            key, _record = self._member(state, member)
            game = self._game(state, game_id)
            if game["host"] != key:
                raise _Refuse("host_only")
            if game["status"] != "lobby":
                raise _Refuse("game_started")
            if len(game["order"]) < int(
                    cfg["board"]["min_players"]):
                raise _Refuse("not_enough_players",
                              players=len(game["order"]))
            game["status"] = "active"
            return {"ok": True, "game_id": game_id,
                    "turn": game["order"][0],
                    "board": render_board(board_for(cfg),
                                          {**game, "turn":
                                           game["order"][0]})}
        return self._run(tenant, op_id, now, fn)

    def _board_turn(self, game: dict[str, Any]) -> str:
        return game["order"][int(game["turn_idx"])
                             % len(game["order"])]

    def _board_advance(self, game: dict[str, Any]) -> None:
        for _ in range(len(game["order"])):
            game["turn_idx"] = (int(game["turn_idx"]) + 1) \
                % len(game["order"])
            if not game["players"][self._board_turn(game)] \
                    .get("bankrupt"):
                return

    def _board_bankrupt_check(self, tenant: str,
                             state: dict[str, Any],
                             cfg: dict[str, Any],
                             game: dict[str, Any], key: str,
                             now: float, base_op: str) -> dict | None:
        player = game["players"][key]
        if int(player["cash"]) >= 0 or player.get("bankrupt"):
            return None
        player["bankrupt"] = True
        game["owners"] = {i: o for i, o in game["owners"].items()
                          if o != key}
        game["houses"] = {i: h for i, h in game["houses"].items()
                          if game["owners"].get(i)}
        alive = [m for m in game["order"]
                 if not game["players"][m].get("bankrupt")]
        if len(alive) == 1 and game["status"] == "active":
            winner = alive[0]
            game["status"] = "done"
            game["winner"] = winner
            prize = int(game["prize_pool"])
            if prize > 0:
                self._credit_payout(tenant, winner, prize,
                                    "board prize pool",
                                    "arena:monopoly", now,
                                    base_op + ":mono_prize")
            _, wrec = self._member(state, winner)
            self._score(state, winner, wrec, 50)
            return {"winner": winner, "prize": prize,
                    "notify": [self._notify(
                        "group", "arena_board_win",
                        f"🎲 {winner} wins Board and takes "
                        f"{prize}!", f"arena:mono_win:{game['id']}")]}
        return {"bankrupt": key}

    def board_roll(self, tenant: str, member: str,
                      game_id: str, *, rng: Any = None,
                      now: float | None = None,
                      op_id: str = "") -> dict[str, Any]:
        rng = rng or random
        def fn(state, cfg, moment, base_op):
            key, _record = self._member(state, member)
            game = self._game(state, game_id)
            if game["status"] != "active":
                raise _Refuse("game_not_active",
                              status=game["status"])
            if self._board_turn(game) != key:
                raise _Refuse("not_your_turn",
                              turn=self._board_turn(game))
            if game.get("pending_buy") is not None:
                raise _Refuse("pending_buy",
                              tile=game["pending_buy"],
                              detail="buy or decline first")
            board = board_for(cfg)
            player = game["players"][key]
            d1, d2 = rng.randint(1, 6), rng.randint(1, 6)
            total = d1 + d2
            events: list[str] = []
            if int(player.get("jail_turns") or 0) > 0:
                if d1 == d2:
                    player["jail_turns"] = 0
                    events.append("rolled doubles — out of jail")
                else:
                    player["jail_turns"] = int(
                        player["jail_turns"]) - 1
                    events.append("still in jail")
                    self._board_advance(game)
                    return {"ok": True, "dice": [d1, d2],
                            "events": events, "player": dict(player),
                            "turn": self._board_turn(game)}
            old_pos = int(player["pos"])
            pos = (old_pos + total) % len(board)
            if old_pos + total >= len(board):
                salary = int(cfg["board"]["pass_go"])
                player["cash"] = int(player["cash"]) + salary
                events.append(f"passed GO +{salary}")
            player["pos"] = pos
            tile = board[pos]
            events.append(f"landed on {tile['name']}")
            owners = {int(i): o for i, o in game["owners"].items()}
            houses = {int(i): h for i, h in game["houses"].items()}
            if tile["kind"] == "tax":
                player["cash"] = int(player["cash"]) \
                    - int(tile["amount"])
                events.append(f"tax -{tile['amount']}")
            elif tile["kind"] == "chance":
                card = CHANCE_CARDS[rng.randrange(len(CHANCE_CARDS))]
                events.append("chance: " + card["text"])
                if card.get("cash"):
                    player["cash"] = int(player["cash"]) \
                        + int(card["cash"])
                if card.get("jail"):
                    player["pos"] = JAIL_INDEX
                    player["jail_turns"] = 3
                elif card.get("move_to") is not None:
                    if int(card["move_to"]) < pos:
                        player["cash"] = int(player["cash"]) + int(
                            cfg["board"]["pass_go"])
                    player["pos"] = int(card["move_to"])
            elif tile["kind"] == "goto_jail":
                player["pos"] = JAIL_INDEX
                player["jail_turns"] = 3
                events.append("go to jail")
            elif tile["kind"] in ("street", "station", "utility"):
                owner = owners.get(pos)
                if owner is None:
                    game["pending_buy"] = pos
                    events.append(
                        f"for sale: {tile['price']} — buy or decline")
                elif owner != key:
                    rent = rent_for(board, owners, houses, pos, total)
                    player["cash"] = int(player["cash"]) - rent
                    game["players"][owner]["cash"] = int(
                        game["players"][owner]["cash"]) + rent
                    events.append(f"rent {rent} to {owner}")
            outcome = self._board_bankrupt_check(
                tenant, state, cfg, game, key, moment, base_op)
            doubles = d1 == d2 and not player.get("jail_turns")
            if game["status"] == "active" and \
                    game.get("pending_buy") is None and not doubles:
                self._board_advance(game)
            elif doubles:
                events.append("doubles — roll again")
            game["log"] = (game.get("log") or [])[-49:] + [
                {"member": key, "dice": [d1, d2],
                 "events": events, "at": moment}]
            return {"ok": True, "dice": [d1, d2],
                    "tile": board[int(player["pos"])]["name"],
                    "events": events, "player": dict(player),
                    "pending_buy": game.get("pending_buy"),
                    "turn": self._board_turn(game)
                    if game["status"] == "active" else None,
                    "outcome": outcome,
                    "board": render_board(
                        board, {**game,
                                "turn": self._board_turn(game)})}
        return self._run(tenant, op_id, now, fn)

    def board_buy(self, tenant: str, member: str,
                     game_id: str, *, decline: bool = False,
                     now: float | None = None,
                     op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            key, _record = self._member(state, member)
            game = self._game(state, game_id)
            if game["status"] != "active" or \
                    self._board_turn(game) != key:
                raise _Refuse("not_your_turn",
                              turn=self._board_turn(game)
                              if game["order"] else None)
            pos = game.get("pending_buy")
            if pos is None:
                raise _Refuse("nothing_to_buy")
            board = board_for(cfg)
            tile = board[int(pos)]
            player = game["players"][key]
            bought = False
            if not decline:
                if int(player["cash"]) < int(tile["price"]):
                    raise _Refuse("funds", cash=player["cash"],
                                  price=tile["price"])
                player["cash"] = int(player["cash"]) \
                    - int(tile["price"])
                game["owners"][str(pos)] = key
                bought = True
            game["pending_buy"] = None
            self._board_advance(game)
            return {"ok": True, "bought": bought,
                    "tile": tile["name"], "player": dict(player),
                    "turn": self._board_turn(game)}
        return self._run(tenant, op_id, now, fn)

    def board_build(self, tenant: str, member: str,
                       game_id: str,
                       tile_index: int | str | None = None, *,
                       now: float | None = None,
                       op_id: str = "") -> dict[str, Any]:
        """Build one house on a Devon Board street.

        ``tile_index`` may be an index, a street name (tenant
        names included, case-insensitive, unique prefix ok),
        or ``None`` — the button tap: the cheapest buildable
        street in a complete colour set the member owns.
        Exactly-once by ``op_id`` (engine receipts); refusals
        name the gate and the buildable streets, if any."""
        def fn(state, cfg, moment, base_op):
            key, _record = self._member(state, member)
            game = self._game(state, game_id)
            if game["status"] != "active":
                raise _Refuse("game_not_active",
                              status=game["status"],
                              detail="start the game first: "
                                     "/arena board start")
            if key not in game["players"]:
                raise _Refuse("not_a_player", game=game_id)
            board = board_for(cfg)
            owners = {int(i): o for i, o in game["owners"].items()}

            def buildable(i: int) -> bool:
                tile = board[i]
                return tile["kind"] == "street" \
                    and owners.get(i) == key \
                    and owns_set(board, owners, key,
                                 str(tile.get("set"))) \
                    and int(game["houses"].get(str(i)) or 0) < 5

            options = [i for i in range(len(board))
                       if buildable(i)]
            names = [board[i]["name"] for i in options]
            if tile_index is None or (
                    isinstance(tile_index, str)
                    and not tile_index.strip()):
                if not options:
                    raise _Refuse(
                        "nothing_to_build",
                        detail="own a whole colour set first, "
                               "then build: /arena board build "
                               "<street>")
                index = min(
                    options,
                    key=lambda i: (int(board[i]["house"]),
                                   int(game["houses"].get(
                                       str(i)) or 0), i))
            elif isinstance(tile_index, bool):
                raise _Refuse("bad_tile", buildable=names)
            elif isinstance(tile_index, int) or (
                    isinstance(tile_index, str)
                    and tile_index.strip().lstrip("-").isdigit()):
                index = int(tile_index)
                if not 0 <= index < len(board):
                    raise _Refuse("bad_tile", buildable=names)
            else:
                needle = str(tile_index).strip().lower()
                hits = [i for i, tile in enumerate(board)
                        if tile["name"].lower() == needle]
                if not hits:
                    hits = [i for i, tile in enumerate(board)
                            if tile["name"].lower().startswith(
                                needle)]
                if len(hits) != 1:
                    raise _Refuse(
                        "bad_tile", tile=str(tile_index),
                        buildable=names,
                        detail="name one street: /arena board "
                               "build <street>")
                index = hits[0]
            tile = board[index]
            if tile["kind"] != "street" or \
                    owners.get(index) != key:
                raise _Refuse("not_yours", tile=tile["name"],
                              buildable=names)
            if not owns_set(board, owners, key,
                            str(tile.get("set"))):
                raise _Refuse("set_incomplete", tile=tile["name"],
                              buildable=names,
                              detail="own the whole colour set")
            houses = int(game["houses"].get(str(index)) or 0)
            if houses >= 5:
                raise _Refuse("max_houses", tile=tile["name"],
                              buildable=names)
            player = game["players"][key]
            if int(player["cash"]) < int(tile["house"]):
                raise _Refuse("funds", tile=tile["name"],
                              cash=player["cash"],
                              price=int(tile["house"]),
                              shortfall=int(tile["house"])
                              - int(player["cash"]))
            player["cash"] = int(player["cash"]) - int(tile["house"])
            game["houses"][str(index)] = houses + 1
            return {"ok": True, "tile": tile["name"],
                    "tile_index": index,
                    "houses": houses + 1,
                    "cost": int(tile["house"]),
                    "cash": player["cash"],
                    "game_id": game_id,
                    "reply_text": f"🏠 Built on {tile['name']} — "
                             f"{houses + 1} house(s), "
                             f"-{int(tile['house'])} cash "
                             f"({player['cash']} left). Rent "
                             "there just jumped."}
        return self._run(tenant, op_id, now, fn)

    def board_state(self, tenant: str, game_id: str, *,
                       now: float | None = None) -> dict[str, Any]:
        def fn(state, cfg, moment):
            game = self._game(state, game_id)
            board = board_for(cfg)
            return {"ok": True, "game": copy.deepcopy(game),
                    "turn": self._board_turn(game)
                    if game["order"] else None,
                    "board_text": render_board(
                        board, {**game,
                                "turn": self._board_turn(game)
                                if game["order"] else "?"})}
        try:
            return self._read(tenant, now, fn)
        except _Refuse as refuse:
            return {"ok": False, "reason": refuse.reason,
                    **refuse.extra}

    # Wave-50 naming: pre-rename method spellings (hidden).
    monopoly_create = board_create
    monopoly_join = board_join
    monopoly_start = board_start
    monopoly_roll = board_roll
    monopoly_buy = board_buy
    monopoly_build = board_build
    monopoly_state = board_state

    # ── menu sessions ────────────────────────────────────────────
    @staticmethod
    def _menu_page_render(menu, paged, page: int) -> dict[str, Any]:
        """Renders for one menu page.  A menu that fits keeps the
        legacy renders exactly; a wider menu renders only the
        current page (items plus Back/Next inside the 10-action
        ceiling) with global-numbered text, so every action
        stays tappable instead of omitted past the cap."""
        if not paged.paginated:
            return {"numbered": render_numbered(menu),
                    "whatsapp": render_whatsapp(menu),
                    "telegram": render_telegram(menu),
                    "page": 1, "pages": 1,
                    "page_actions": menu.action_ids(),
                    "nav_action_ids": []}
        current = paged.page(page)
        return {"numbered": paged.render_text(page),
                "pagination": {
                    "menu_id": menu.id, "page": current.index,
                    "total": current.total,
                    "action_ids": list(current.action_ids),
                    "nav": dict(current.nav)},
                "menu_actions": [
                    {"id": a.id, "label": a.label,
                     "command": a.command, "args": "",
                     "handler": "command"}
                    for a in current.menu.actions],
                "whatsapp": paged.render_page(
                    page, platform="whatsapp"),
                "telegram": paged.render_page(
                    page, platform="telegram"),
                "page": current.index, "pages": current.total,
                "page_actions": list(current.action_ids),
                "nav_action_ids": list(current.nav)}

    @staticmethod
    def _menu_record(menu, paged, tenant, member, moment):
        """Stored menu session: main page/pages shape plus, for
        wider menus, the schema-v1 pagination session (unknown
        schemas refuse by name on read, never guessed)."""
        record = {"id": menu.id, "opened_at": moment,
                  "expires_at": moment + 1800,
                  "action_ids": menu.action_ids(),
                  "page": 1, "pages": paged.total}
        if paged.paginated:
            from .menu_pagination import PaginatedMenuSession, session_to_dict
            session = PaginatedMenuSession.open(
                menu, tenant=tenant, room=tenant,
                member=member, now=moment)
            record["pagination"] = session_to_dict(session)
        return record

    def open_menu(self, tenant: str, member: str,
                  menu_id: str = "home", *,
                  now: float | None = None,
                  op_id: str = "") -> dict[str, Any]:
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            facts = phase_at(cfg, moment)
            wallet = self._wallet(tenant, key)
            dirty = self._dirty(tenant, key, record)
            season = state.get("season") or {}
            body = (f"{facts['weekday']} {facts['local_time']} "
                    f"{facts['timezone']} · "
                    f"{'/'.join(facts['phases']) or 'closed'} · "
                    f"{season.get('name', 'no season')} · "
                    f"wallet {format_money(cfg, wallet)} "
                    f"({format_money(cfg, dirty)} "
                    f"{cfg['theme']['dirty_name']}) · "
                    f"{cfg['theme']['heat_name']} "
                    f"{self._heat(cfg, record, moment):.0f}%")
            menu = build_menu(menu_id, cfg["theme"], body=body)
            paged = paginate_menu(menu)
            record["menu"] = self._menu_record(
                menu, paged, tenant, member, moment)
            return {"ok": True, "menu": menu.id,
                    **self._menu_page_render(menu, paged, 1),
                    "actions": (paged.page(1).menu.action_ids()
                                if paged.paginated
                                else menu.action_ids()),
                    "clock": facts}
        return self._run(tenant, op_id, now, fn)

    def handle_menu_reply(self, tenant: str, member: str,
                          text: str, *,
                          now: float | None = None,
                          op_id: str = "") -> dict[str, Any]:
        """Resolve a button payload / bare number against the
        member's live menu session.  Menu-to-menu actions open the
        next menu; leaf actions return the declared intent for the
        integrator to dispatch to the engine method."""
        from .menus import MENUS
        def fn(state, cfg, moment, base_op):
            key, record = self._member(state, member)
            session = record.get("menu") or {}
            if float(session.get("expires_at") or 0) <= moment:
                raise _Refuse("menu_expired",
                              detail="open the menu again")
            menu = build_menu(str(session.get("id") or "home"),
                              cfg["theme"])  # legacy id resolves
            pagination = session.get("pagination")
            if isinstance(pagination, dict):
                from .menu_pagination import session_from_dict
                try:
                    session_from_dict(pagination)
                except Exception as exc:  # noqa: BLE001
                    raise _Refuse(
                        "menu_session_invalid",
                        detail=str(exc)[:160]) from exc
            paged = paginate_menu(menu)
            page = int(session.get("page") or 1)
            if not 1 <= page <= paged.total:
                page = 1
            action_id = paged.parse_reply(text, current_page=page)
            if action_id is None and not str(
                    text or "").strip().lstrip("/").isdigit():
                # A tap on an older page message (bound wire id /
                # arena payload / label) still resolves; digits
                # stay scoped to the page that printed them.
                action_id = paged.parse_reply(text)
            if action_id is None:
                raise _Refuse("not_a_menu_reply", text=str(text)[:40])
            nav_target = paged.nav_target(action_id)
            if nav_target is not None:
                # Intercept the nav leaf before dispatch: walk
                # the stored session to that page and re-render
                # it under the same fixed expiry (nav never
                # extends authority, never runs a leaf).
                session["page"] = nav_target
                session["pages"] = paged.total
                if isinstance(session.get("pagination"), dict):
                    stored = dict(session["pagination"])
                    stored["current_page"] = nav_target
                    session["pagination"] = stored
                record["menu"] = session
                return {"ok": True, "action": action_id,
                        "menu": menu.id,
                        "opened_page": nav_target,
                        "menu_page": nav_target,
                        **self._menu_page_render(
                            menu, paged, nav_target),
                        "clock": phase_at(cfg, moment)}
            if action_id in MENUS:
                record["menu"] = None
                # nested open inside the same state transition
                facts = phase_at(cfg, moment)
                next_menu = build_menu(action_id, cfg["theme"])
                next_paged = paginate_menu(next_menu)
                record["menu"] = self._menu_record(
                    next_menu, next_paged, tenant, member, moment)
                return {"ok": True, "action": action_id,
                        "opened_menu": action_id,
                        **self._menu_page_render(
                            next_menu, next_paged, 1),
                        "actions": (
                            next_paged.page(1).menu.action_ids()
                            if next_paged.paginated
                            else next_menu.action_ids()),
                        "clock": facts}
            action = next(a for a in menu.actions
                          if a.id == action_id)
            return {"ok": True, "action": action_id,
                    "command": action.command,
                    "args": list(getattr(action, "args", ()) or ()),
                    "phase": action.phase,
                    "page": page, "pages": paged.total}
        return self._run(tenant, op_id, now, fn)

    def menu_session(self, tenant: str, member: str, *,
                     now: float | None = None) -> dict[str, Any]:
        """Peek (never consume) the member's live menu session —
        the surface binding uses this to decide whether a bare
        number / button payload is an arena menu reply at all,
        without eating ordinary chat or another system's picks."""
        def fn(state, cfg, moment):
            key = canonical_member_key(member)
            record = state["members"].get(key) or {}
            session = record.get("menu") or {}
            live = bool(session) and float(
                session.get("expires_at") or 0) > moment
            page = int(session.get("page") or 1) if live else 1
            pages = int(session.get("pages") or 1) if live else 1
            nav_action_ids: list[str] = []
            pagination = session.get("pagination") if live else None
            pagination_error = ""
            page_action_ids = list(
                session.get("action_ids") or []) if live else []
            if live and isinstance(pagination, dict):
                try:
                    from .menu_pagination import session_from_dict
                    page_session = session_from_dict(pagination)
                    page = page_session.current_page
                    pages = page_session.paginated.total
                    current = page_session.paginated.page(page)
                    nav_action_ids = list(current.nav)
                    page_action_ids = current.menu.action_ids()
                except Exception as exc:  # noqa: BLE001
                    # Peek never raises; binding claims
                    # nav-shaped taps so handle refuses by name.
                    page, pages = 0, 0
                    pagination_error = str(exc)[:160]
            elif live and pages > 1:
                # Pre-serde stored session: derive nav and a
                # schema-v1 projection for the binding peek.
                menu = build_menu(
                    str(session.get("id") or "home"))
                paged = paginate_menu(menu)
                if 1 <= page <= paged.total:
                    nav_action_ids = list(
                        paged.page(page).nav)
                    page_action_ids = \
                        paged.page(page).menu.action_ids()
                    from .menu_pagination import PaginatedMenuSession, session_to_dict
                    projected = PaginatedMenuSession.open(
                        menu, tenant=tenant, room=tenant,
                        member=member,
                        now=float(session.get("opened_at")
                                  or moment))
                    projected.current_page = page
                    pagination = session_to_dict(projected)
            return {"ok": True, "live": live,
                    "menu": session.get("id") if live else None,
                    "page": page, "pages": pages,
                    "total": pages,
                    "nav_ids": nav_action_ids,
                    "nav_action_ids": nav_action_ids,
                    "page_action_ids": page_action_ids,
                    "pagination": pagination
                    if isinstance(pagination, dict) else None,
                    "pagination_error": pagination_error,
                    "action_ids": list(
                        session.get("action_ids") or [])
                    if live else [],
                    "expires_at": float(
                        session.get("expires_at") or 0)
                    if live else 0.0,
                    # legacy sessions derive opened_at from the
                    # fixed TTL; the binding uses it to let the
                    # most recently opened menu (core vs quest)
                    # claim a bare number/button (wave 31)
                    "opened_at": float(
                        session.get("opened_at")
                        or (float(session.get("expires_at") or 0)
                            - 1800.0)) if live else 0.0}
        return self._read(tenant, now, fn)

    # ── tick: the living world advances ──────────────────────────
    def tick(self, tenant: str, *, rng: Any = None,
             generator: Any = None,
             living_generator: Any = None,
             now: float | None = None,
             op_id: str = "",
             slot: int | None = None,
             source: str = "manual",
             interval_s: float | None = None) -> dict[str, Any]:
        """One arena tick, composed (wave 30): department hooks
        first (boss/clash, jail, bunker, departure — see
        .tick_hooks), then the living/season/governance core,
        then the world fresh-restart reset when the core closed
        a season.  Hooks run in their own receipt-idempotent
        transactions under op ids derived from this tick's
        identity (op_id, else slot), never nested inside the
        core transaction (combat shares the arena file lock —
        nesting would deadlock on flock).  A duplicate firing
        replays every receipt: nothing advances, mints or
        notifies twice.  A crash between hooks and core still
        completes on retry — hooks replay, core runs, and fresh
        hook output is reported even when the core slot was
        already claimed.  One department's failure is isolated
        in ``hook_errors``; the rest of the world still ticks."""
        from .tick_hooks import run_department_ticks, tick_base_op, world_season_reset_hook
        moment = float(now if now is not None else time.time())
        base_op = tick_base_op(tenant, op_id, slot)
        # a tenant that disabled the arena disabled its
        # departments too: no hook advances, no money settles
        enabled = bool((self.config(tenant, now=moment)
                        .get("config") or {}).get("enabled", True))
        hooks = run_department_ticks(
            self, tenant, now=moment, base_op=base_op) \
            if enabled else {"events": [], "notify": [],
                             "errors": {}, "hooks": {
                                 "skipped": "arena_disabled"}}
        core = self._tick_core(
            tenant, rng=rng, generator=generator,
            living_generator=living_generator, now=moment,
            op_id=op_id, slot=slot, source=source,
            interval_s=interval_s)
        # a receipt replay of the core carries the ORIGINAL
        # events/notify; the first firing already reported them
        core_duplicate = bool(core.get("duplicate")
                              or core.get("duplicate_tick"))
        events = list(hooks["events"])
        notify = list(hooks["notify"])
        if not core.get("duplicate"):
            events += core.get("events") or []
            notify += core.get("notify") or []
        hook_errors = dict(hooks["errors"])
        hook_report = dict(hooks["hooks"])
        # season close -> world fresh-restart (elders exempt),
        # exactly once per closed season number
        if not core_duplicate:
            for event in core.get("events") or []:
                if event.get("kind") != "season_closed":
                    continue
                number = (event.get("archive") or {}).get(
                    "number")
                try:
                    reset = world_season_reset_hook(
                        self, tenant, now=moment,
                        base_op=base_op, season_number=number)
                except Exception as exc:  # noqa: BLE001
                    hook_errors["world_season"] = \
                        f"{type(exc).__name__}: {exc}"[:300]
                    continue
                hook_report["world_season"] = {
                    "ok": bool(reset.get("ok", True)),
                    "duplicate": bool(reset.get("duplicate")),
                    "skipped": reset.get("skipped"),
                    "events": len(reset.get("events") or []),
                    "notify": len(reset.get("notify") or [])}
                events += reset.get("events") or []
                notify += reset.get("notify") or []
        duplicate_tick = core_duplicate and not events \
            and not notify
        return {**core, "ok": bool(core.get("ok"))
                and not hook_errors,
                "events": events, "notify": notify,
                "duplicate_tick": duplicate_tick,
                "core_duplicate": core_duplicate,
                "hooks": hook_report,
                "hook_errors": hook_errors}

    def _tick_core(self, tenant: str, *, rng: Any = None,
             generator: Any = None,
             living_generator: Any = None,
             now: float | None = None,
             op_id: str = "",
             slot: int | None = None,
             source: str = "manual",
             interval_s: float | None = None) -> dict[str, Any]:
        """Advance the world: generate/announce/activate/resolve
        living events, advance NPCs/factions/news/social dynamics
        (wave 27, exactly-once per tenant-local day), close
        seasons/elections/referendums whose clock ran out, expire
        laws + terms (auto-open elections), raid high-heat
        members, expire lobbies/parties.  Returns notification
        intents for exactly-once delivery.

        With ``slot`` (the scheduler seam, see .scheduling) the
        tick is claimed in the tenant's tick ledger first: a
        duplicate firing for the same slot advances nothing and
        returns ``duplicate_tick=True``.  Catch-up gaps are
        planned (replay small, coalesce large) and recorded.
        Without ``slot`` the manual tick behaves as wave 26."""
        rng = rng or random
        def fn(state, cfg, moment, base_op):
            events_out: list[dict[str, Any]] = []
            notify: list[dict[str, Any]] = []
            catch_up = None
            if slot is not None:
                from .scheduling import DEFAULT_INTERVAL_S, catch_up_plan, claim_tick_slot
                interval = float(interval_s or DEFAULT_INTERVAL_S)
                catch_up = catch_up_plan(state, moment,
                                         interval_s=interval)
                # the claimed slot is the caller's slot; the plan
                # describes what was missed before it
                covered = catch_up["covered_from"] \
                    if catch_up["mode"] in ("replay", "coalesce") \
                    and catch_up["covered_from"] is not None \
                    and int(catch_up["covered_from"]) < int(slot) \
                    else None
                if not claim_tick_slot(state, int(slot), moment,
                                       source=source,
                                       covered_from=covered):
                    return {"ok": True, "duplicate_tick": True,
                            "slot": int(slot), "source": source,
                            "events": [], "notify": [],
                            "catch_up": catch_up,
                            "clock": phase_at(cfg, moment)}
                catch_up = {**catch_up, "slot": int(slot),
                            "source": source}
            # living world people/factions/news (see .living)
            from .living import advance_living
            living = advance_living(
                self, tenant, state, cfg, moment,
                generator=living_generator)
            if living["news"] or living["days_advanced"]:
                events_out.append({
                    "kind": "living_advance",
                    "days_advanced": living["days_advanced"],
                    "compressed_days": living["compressed_days"],
                    "mood": living["mood"],
                    "tension": living["tension"],
                    "news": living["news"],
                    "happenings": living["happenings"][:20],
                    "arc": living["arc"]})
            notify += living["notify"]
            # living-world events (see .events)
            from .events import advance_events
            ev = advance_events(self, tenant, state, cfg, moment,
                                base_op, generator=generator)
            events_out += ev["events"]
            notify += ev["notify"]
            cfg = self._effective_cfg(state, moment)
            season = state.get("season")
            if season and season.get("status") == "active" and \
                    float(season.get("ends_at") or 0) <= moment:
                closed = self._close_season(
                    tenant, state, cfg, moment, base_op + ":tick")
                events_out.append({"kind": "season_closed",
                                   "archive": closed["archive"]})
                notify += closed.get("notify") or []
            gov = state["governance"]
            for election in list(gov["elections"]):
                if election["status"] in ("nomination", "voting"):
                    self._live_election(state, election["office"],
                                        moment)
                    if moment >= float(election["voting_ends"]):
                        closed = self._close_election(
                            state, cfg, election, moment)
                        events_out.append(
                            {"kind": "election_closed", **closed})
                        notify += closed.get("notify") or []
            for referendum in list(gov["referendums"]):
                if referendum["status"] == "voting" and \
                        moment >= float(referendum["voting_ends"]):
                    closed = self._close_referendum(
                        state, cfg, referendum, moment)
                    events_out.append(
                        {"kind": "referendum_closed", **closed})
                    notify += closed.get("notify") or []
            for law in gov["laws"]:
                if law.get("status") == "active" and \
                        float(law.get("expires_at") or 0) <= moment:
                    law["status"] = "expired"
                    events_out.append({"kind": "law_expired",
                                       "law": law["id"],
                                       "law_kind": law["kind"]})
            for office in self._office_ids(cfg):
                held = gov["offices"].get(office)
                if held and float(held.get("term_end") or 0) \
                        <= moment:
                    gov["office_history"].append(
                        {**held, "office": office,
                         "left_at": moment})
                    gov["offices"].pop(office, None)
                    events_out.append({"kind": "term_ended",
                                       "office": office,
                                       "holder": held.get("holder")})
                    held = None
                if not gov["offices"].get(office) and \
                        self._citizens(state):
                    try:
                        election = self._open_election(
                            state, cfg, office, moment)
                        events_out.append(
                            {"kind": "election_opened",
                             "office": office,
                             "election": election["id"]})
                        notify.append(self._notify(
                            "group", "arena_election_open",
                            f"🏛 Election open: "
                            f"{self._office_title(cfg, office)} — "
                            f"nominations open.",
                            f"arena:election_open:{election['id']}"))
                    except _Refuse:
                        pass
            threshold = float(cfg["dirty"].get(
                "raid_tick_heat_threshold", 40))
            for key, record in list(state["members"].items()):
                if self._heat(cfg, record, moment) >= threshold:
                    dirty = self._dirty(tenant, key, record)
                    odds = self._raid_odds(cfg, record, dirty,
                                           moment)
                    if rng.random() * 100 < odds:
                        raid = self._raid(
                            tenant, state, cfg, key, record, moment,
                            base_op + f":tick_raid:{key}",
                            source="tick")
                        events_out.append({"kind": "raid",
                                           "member": key, **raid})
                        notify += raid.get("notify") or []
            for party_id, party in list(state["parties"].items()):
                if float(party["ends_at"]) <= moment:
                    state["parties"].pop(party_id, None)
                    events_out.append({"kind": "party_ended",
                                       "party": party_id})
            for heist_id, lobby in list(state["heists"].items()):
                if lobby.get("status") == "lobby" and \
                        float(lobby["expires_at"]) <= moment:
                    lobby["status"] = "expired"
                    events_out.append({"kind": "heist_expired",
                                       "heist": heist_id})
            return {"ok": True, "events": events_out,
                    "notify": notify, "catch_up": catch_up,
                    "duplicate_tick": False,
                    "clock": phase_at(cfg, moment)}
        return self._run(tenant, op_id, now, fn)

    # ── wave 27 read helpers (command dispatch + living) ────────
    def living_world(self, tenant: str, *,
                     now: float | None = None) -> dict[str, Any]:
        """NPCs/factions/news/arc snapshot (see .living)."""
        def fn(state, cfg, moment):
            from .living import living_snapshot
            return living_snapshot(state, cfg)
        return self._read(tenant, now, fn)

    def news_feed(self, tenant: str, *, limit: int = 10,
                  now: float | None = None) -> dict[str, Any]:
        def fn(state, cfg, moment):
            from .living import news_feed
            return news_feed(state, limit=limit)
        return self._read(tenant, now, fn)

    def tick_status(self, tenant: str, *,
                    now: float | None = None) -> dict[str, Any]:
        """Tick-ledger view: last claimed slot, duplicates
        suppressed, coalesced catch-up accounting."""
        def fn(state, cfg, moment):
            from .scheduling import tick_ledger_view
            return {"ok": True, **tick_ledger_view(state),
                    "clock": phase_at(cfg, moment)}
        return self._read(tenant, now, fn)

    def open_lobbies(self, tenant: str, member: str = "", *,
                     now: float | None = None) -> dict[str, Any]:
        """Resolve implicit ids for command dispatch: the open
        heist lobby, live party, member's board game, and
        latest voting referendum — so ``arena_heist_join <role>``
        needs no id the member was never shown."""
        def fn(state, cfg, moment):
            key = canonical_member_key(member) if member else ""
            heists = [h for h in state["heists"].values()
                      if h.get("status") == "lobby"
                      and float(h.get("expires_at") or 0) > moment]
            heists.sort(key=lambda h: float(
                h.get("created_at") or 0), reverse=True)
            parties = [p for p in state["parties"].values()
                       if float(p.get("ends_at") or 0) > moment]
            games = [g for g in state["board_games"].values()
                     if g.get("status") in ("lobby", "active")
                     and (not key or key in g.get("players", {}))]
            games.sort(key=lambda g: float(
                g.get("created_at") or 0), reverse=True)
            refs = [r for r in state["governance"]["referendums"]
                    if r.get("status") == "voting"]
            return {"ok": True,
                    "heist_id": heists[0]["id"] if heists else None,
                    "party_id": parties[0]["id"]
                    if parties else None,
                    "game_id": games[0]["id"] if games else None,
                    "referendum_id": refs[-1]["id"]
                    if refs else None,
                    "regions": list(cfg.get("regions") or []),
                    "destinations": list(
                        (cfg.get("passport") or {}).get(
                            "destinations") or [])}
        return self._read(tenant, now, fn)

    # ── notification delivery (exactly-once) ─────────────────────
    @staticmethod
    def deliver_notifications(intents: list[dict[str, Any]],
                              ledger: Any, transport: Callable,
                              *, surface: str = "arena",
                              tenant: str = "",
                              now: float | None = None
                              ) -> list[dict[str, Any]]:
        """Deliver intents through the shared notification ledger:
        claim -> send via fake/real transport -> mark.  A replayed
        intent is suppressed by the ledger, never re-sent.

        Wave 28: claims are tenant-scoped.  Event keys are only
        unique inside a tenant (``arena:event:<id>`` in two rooms
        is two events) and member ids repeat across rooms, so an
        unscoped claim let one tenant's delivery suppress
        another's — a cross-tenant exactly-once collision.  The
        tenant rides the intent (tick batches tag it) or the
        ``tenant=`` argument (command dispatch)."""
        results = []
        for intent in intents or []:
            member = str(intent.get("member") or "group")
            scope = str(intent.get("tenant") or tenant or "")
            person = f"{scope}:{member}" if scope else member
            # Wave 63 sibling audit: some producers name the
            # event identity "key" (market news) — ignoring it
            # claimed every such notice under event_key="" and
            # distinct events were dropped after the first.
            raw_key = str(intent.get("event_key")
                          or intent.get("key") or "")
            event_key = (f"{scope}:{raw_key}"
                         if scope and raw_key else raw_key)
            claim = ledger.claim(
                person=person, event_key=event_key,
                notification_class="arena", surface=surface,
                now=now)
            if not claim.claimed:
                results.append({"member": member, "tenant": scope,
                                "person": person,
                                "event_key": event_key,
                                "delivered": False,
                                "suppressed": True,
                                "reason": claim.reason})
                continue
            try:
                text = str(intent.get("text") or "")
                # transports that want routing truth (tenant /
                # member / kind) accept the enriched intent as a
                # third argument; the original (person, text)
                # fake-transport shape keeps working unchanged
                import inspect as _inspect
                try:
                    params = _inspect.signature(
                        transport).parameters
                    wants_intent = len(params) >= 3 or any(
                        p.kind is _inspect.Parameter.VAR_POSITIONAL
                        for p in params.values())
                except (TypeError, ValueError):
                    wants_intent = False
                if wants_intent:
                    message_id = transport(
                        person, text,
                        {**intent, "tenant": scope,
                         "member": member,
                         "event_key": event_key})
                else:
                    message_id = transport(person, text)
            except Exception as exc:  # noqa: BLE001
                if getattr(exc, "delivery_unknown", False) \
                        or getattr(exc, "queued", False):
                    # Wave 81: may already be live / queued once
                    # — claim stays in flight, no failover copy.
                    results.append({
                        "member": member, "tenant": scope,
                        "person": person, "event_key": event_key,
                        "delivered": False, "suppressed": True,
                        "reason": "delivery_unknown",
                        "error": str(exc)})
                    continue
                ledger.mark_failed(claim, error=str(exc), now=now)
                results.append({"member": member, "tenant": scope,
                                "person": person,
                                "event_key": event_key,
                                "delivered": False,
                                "error": str(exc)})
                continue
            ledger.mark_delivered(
                claim, message_id=str(message_id or ""),
                surface=surface, now=now)
            results.append({"member": member, "tenant": scope,
                            "person": person,
                            "event_key": event_key,
                            "delivered": True,
                            "message_id": str(message_id or "")})
        return results

    # ── living-world events API ──────────────────────────────────
    def living_events(self, tenant: str, *,
                      now: float | None = None) -> dict[str, Any]:
        def fn(state, cfg, moment):
            from .events import active_events, calendar_anchors, culture_profile, merged_effects
            today = local_date(cfg["timezone"], moment)
            return {"ok": True,
                    "active": active_events(state, moment),
                    "effects": merged_effects(state, moment),
                    "culture": culture_profile(state, cfg),
                    "anchors_today": [
                        a for a in calendar_anchors(
                            int(today[:4]), cfg["locale"])
                        if a["date"] == today],
                    "history": list(state.get("events") or [])[-10:]}
        return self._read(tenant, now, fn)

    def generate_event_now(self, tenant: str, actor: str,
                           role: str, *, scope: str = "daily",
                           generator: Any = None,
                           now: float | None = None,
                           op_id: str = "") -> dict[str, Any]:
        """Admin-triggered generation (the tick does this daily on
        its own; this is the manual lever + generator test seam)."""
        def fn(state, cfg, moment, base_op):
            self._require_admin(tenant, actor, role)
            from .events import generate_event
            state.setdefault("events", [])
            event = generate_event(
                tenant, state, cfg, moment, scope=scope,
                generator=generator,
                seed_extra=base_op)
            state["events"].append(event)
            self._audit(state, "event_started", actor,
                        event["title"], moment)
            return {"ok": True, "event": event,
                    "notify": [self._notify(
                        "group", "arena_event",
                        f"🌍 {event['title']} — {event['body']}",
                        f"arena:event:{event['id']}")]}
        return self._run(tenant, op_id, now, fn)
