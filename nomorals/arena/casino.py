"""Wave 29 casino department: slots, crash, odds betting, secret
win windows — with fair-RNG audit and disclosed house edge.

Standalone beside the wave-26 arena engine (integrator wires the
commands); composes with :mod:`.markets` through the election-book
spec and wealth inputs, imports nothing from it.

* **Slots** — weighted 3-reel machine, published paytable, exact
  theoretical RTP computed from the weights in code (never a
  marketing number), progressive jackpot funded by a disclosed
  slice of every stake and returned to players over time.
* **Crash** — committed rounds: the crash point is derived and
  hash-committed before betting closes, auto-cashout honoured at
  settle even if nobody was watching, manual cashout on the
  multiplier curve, instant-bust probability = the house edge.
* **Odds betting** — books from probabilities with a disclosed
  overround, decimal odds, escrowed stakes, settle/void exactly
  once, and election books opened verbatim from the markets
  department's spec and settled by the governance result.
* **Secret win windows** — every tenant-day hides one seeded
  window (60-120 min) where slots pay double, crash runs at zero
  edge and odds payouts gain 10%.  The *existence, length range
  and boost* are published in the rules; only the timing is
  secret, and the schedule is hash-committed at day start and
  revealed after it ends, so the house cannot move it after
  seeing who played.  Hitting it flags the result — the room
  finding out is the event.
* **Fair RNG audit** — commit-reveal per tenant-day epoch: the
  epoch seed is HMAC-derived from a master secret, its SHA-256
  commitment is publishable before play, every roll is
  HMAC(epoch_seed, tenant|member|game|nonce) with a monotone
  nonce, and after the epoch the seed is revealed so anyone can
  recompute every outcome with :meth:`CasinoEngine.verify_roll`.
  Revealing an epoch seed reveals nothing about future epochs.
  Play in a revealed epoch is refused (no clock-rollback farming).
* **House edge disclosed** — :meth:`rules` states every game's
  edge, RTP, limits and the window terms; menus carry it.
* **Multi-tenant, exactly-once, buttons** — per-tenant state,
  ``op_id`` receipts replay on redelivery, derived op ids into an
  optional external ledger (canonical economy), failed credits
  queue as pending payouts, tenant/member-bound expiring buttons
  single-use for money actions, WA + TG + numbered renders.
* **Member-set limits** — daily wager/loss caps and self-exclusion
  a member sets for themselves; lowering is instant, raising
  takes effect next day, exclusion can only be extended.  The
  house bankroll caps max payout so a win is always payable.

Money is integer sparks, in-game only.  Internal cash + house
accounts make it operable standalone; bind ``ledger=`` /
``balance_fn=`` to settle against the canonical economy instead.
"""
from __future__ import annotations

import copy
import hashlib
import hmac
import math
import secrets
import threading
import time
from typing import Any, Callable

__all__ = [
    "CasinoEngine", "CasinoError", "SLOT_SYMBOLS", "slot_rtp",
    "crash_point_from_u", "odds_from_prob",
]

DAY = 86400
_RECEIPT_CAP = 2000
_AUDIT_CAP = 1000


class CasinoError(RuntimeError):
    """Malformed casino call."""


class _Refuse(Exception):
    def __init__(self, reason: str, **extra: Any) -> None:
        super().__init__(reason)
        self.reason, self.extra = reason, extra


# ── slots math (published, exact) ────────────────────────────────────
# (symbol, weight, triple payout multiple of stake)
SLOT_SYMBOLS: tuple[tuple[str, int, int], ...] = (
    ("🍒", 30, 6), ("🍋", 25, 10), ("🔔", 18, 20),
    ("🍫", 12, 60), ("💎", 8, 200), ("👑", 4, 1000),
)
_PAIR_SYMBOLS = {"🔔", "🍫", "💎", "👑"}   # premium pair returns stake
JACKPOT_CONTRIBUTION_PCT = 2.0             # of every slots stake
JACKPOT_SEED = 5000


def slot_rtp() -> dict[str, float]:
    """Exact RTP from the weights: triples + premium pairs, plus
    the jackpot contribution that returns via the pool."""
    total = sum(w for _, w, _ in SLOT_SYMBOLS)
    triples = sum((w / total) ** 3 * pay
                  for _, w, pay in SLOT_SYMBOLS)
    pairs = sum(3 * (w / total) ** 2 * (1 - w / total)
                for sym, w, _ in SLOT_SYMBOLS
                if sym in _PAIR_SYMBOLS)
    base = triples + pairs
    return {"base_rtp_pct": round(base * 100, 2),
            "jackpot_contribution_pct": JACKPOT_CONTRIBUTION_PCT,
            "total_rtp_pct": round(
                (base + JACKPOT_CONTRIBUTION_PCT / 100) * 100, 2),
            "house_edge_pct": round(
                (1 - base - JACKPOT_CONTRIBUTION_PCT / 100) * 100, 2)}


CRASH_EDGE_PCT = 3.0
CRASH_CAP = 1000.0
CRASH_GROWTH = 0.12          # multiplier = exp(growth * seconds)
DEFAULT_OVERROUND_PCT = 5.0
WINDOW_BOOST = {"slots_payout_mult": 2.0, "crash_edge_pct": 0.0,
                "odds_payout_bonus_pct": 10.0}


def crash_point_from_u(u: float, edge_pct: float = CRASH_EDGE_PCT
                       ) -> float:
    """Standard crash distribution: instant bust with prob=edge,
    else (1-edge)/(1-u), floored to cents, capped."""
    edge = edge_pct / 100.0
    if u < edge:
        return 1.0
    point = (1.0 - edge) / (1.0 - u)
    return min(CRASH_CAP, math.floor(point * 100) / 100.0)


def odds_from_prob(prob: float, overround_pct: float) -> float:
    """Decimal odds carrying the disclosed overround, floored to
    cents (flooring is part of the edge and is stated)."""
    if not 0 < prob < 1:
        raise CasinoError("prob must be in (0,1)")
    raw = 1.0 / (prob * (1 + overround_pct / 100.0))
    return max(1.01, math.floor(raw * 100) / 100.0)


def _check_id(value: Any, what: str) -> str:
    text = str(value or "").strip()
    if not text or len(text) > 200:
        raise CasinoError(f"bad {what}")
    return text


def _check_amount(value: Any) -> int:
    if isinstance(value, bool) or int(value) != value \
            or int(value) <= 0:
        raise CasinoError("amount must be a positive integer")
    return int(value)


_DEFAULT_CFG = {"min_bet": 10, "max_bet": 5000,
                "max_payout_mult_of_house": 0.5,
                "overround_pct": DEFAULT_OVERROUND_PCT,
                "currency": "✦", "enabled": True}
_CFG_BOUNDS = {"min_bet": (1, 100000), "max_bet": (10, 10_000_000),
               "overround_pct": (0.0, 25.0),
               "max_payout_mult_of_house": (0.05, 1.0)}


class CasinoEngine:
    """One casino over many tenants.  ``seed`` is the master
    secret: pass a fixed seed for replayable tests/audits, omit it
    and a random master is generated (persist it via the
    integrator's secret store — losing it loses verifiability of
    unrevealed epochs, never player money)."""

    def __init__(self, *, seed: str | None = None,
                 ledger: Callable[..., bool] | None = None,
                 balance_fn: Callable[..., int] | None = None
                 ) -> None:
        self._master = str(seed) if seed is not None \
            else secrets.token_hex(32)
        self._ledger = ledger
        self._balance_fn = balance_fn
        self._tenants: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()

    # ── state / receipts ─────────────────────────────────────────
    def _state(self, tenant: str) -> dict[str, Any]:
        tenant = _check_id(tenant, "tenant")
        state = self._tenants.get(tenant)
        if state is None:
            state = {
                "tenant": tenant, "config": {}, "cash": {},
                "house": 0, "jackpot": JACKPOT_SEED,
                "jackpot_frac": 0.0,
                "nonce": 0, "revealed_epochs": [],
                "books": {}, "crash_rounds": {},
                "stats": {}, "limits": {}, "excluded_until": {},
                "receipts": {}, "audit": [], "rolls": [],
                "sessions": {}, "pending_payouts": [],
                "counters": {"round": 0, "session": 0},
                "house_stats": {"wagered": 0, "paid": 0,
                                "games": 0},
            }
            self._tenants[tenant] = state
        return state

    def _cfg(self, state):
        cfg = dict(_DEFAULT_CFG)
        cfg.update(state["config"])
        return cfg

    def export_state(self, tenant: str) -> dict[str, Any]:
        """JSON-safe tenant state.  Contains no master secret and
        no unrevealed epoch seed (those are derived on demand)."""
        with self._lock:
            state = self._tenants.get(_check_id(tenant, "tenant"))
            return copy.deepcopy(state) if state else {}

    def import_state(self, tenant: str, state: dict[str, Any]):
        tenant = _check_id(tenant, "tenant")
        if not isinstance(state, dict) or \
                state.get("tenant") not in (None, tenant):
            raise CasinoError("state tenant mismatch")
        with self._lock:
            self._tenants[tenant] = copy.deepcopy(state)

    def known_tenants(self) -> list[str]:
        return sorted(self._tenants)

    def _audit(self, state, kind, actor, detail, now):
        state["audit"].append({"at": now, "kind": kind,
                               "actor": actor, "detail": detail})
        del state["audit"][:-_AUDIT_CAP]

    def _run(self, tenant, op_id, now, fn):
        tenant = _check_id(tenant, "tenant")
        moment = float(now if now is not None else time.time())
        with self._lock:
            state = self._state(tenant)
            if op_id and op_id in state["receipts"]:
                replay = copy.deepcopy(state["receipts"][op_id])
                replay["duplicate"] = True
                return replay
            try:
                if not self._cfg(state)["enabled"]:
                    raise _Refuse("casino_disabled")
                result = fn(state, self._cfg(state), moment,
                            str(op_id or f"auto-{moment}"))
            except _Refuse as refuse:
                result = {"ok": False, "reason": refuse.reason,
                          **refuse.extra}
            result.setdefault("ok", True)
            if op_id:
                state["receipts"][op_id] = copy.deepcopy(result)
                while len(state["receipts"]) > _RECEIPT_CAP:
                    state["receipts"].pop(
                        next(iter(state["receipts"])))
            return result

    # ── money ────────────────────────────────────────────────────
    def balance(self, tenant, member) -> int:
        member = _check_id(member, "member")
        if self._balance_fn is not None:
            return int(self._balance_fn(tenant, member))
        with self._lock:
            state = self._tenants.get(_check_id(tenant, "tenant"))
            return int((state or {}).get("cash", {}).get(member, 0))

    def _debit(self, state, member, amount, op, reason):
        if amount <= 0:
            return
        if self._ledger is not None:
            if not self._ledger(state["tenant"], member, -amount,
                                op, reason):
                raise _Refuse("insufficient_funds",
                              balance=self.balance(state["tenant"],
                                                   member),
                              needed=amount)
            return
        cash = int(state["cash"].get(member, 0))
        if amount > cash:
            raise _Refuse("insufficient_funds", balance=cash,
                          needed=amount)
        state["cash"][member] = cash - amount

    def _credit(self, state, member, amount, op, reason, now):
        if amount <= 0:
            return True
        if self._ledger is not None:
            if self._ledger(state["tenant"], member, amount, op,
                            reason):
                return True
            state["pending_payouts"].append(
                {"member": member, "amount": amount, "op_id": op,
                 "reason": reason, "queued_at": now})
            self._audit(state, "payout_pending", member,
                        f"amount={amount} op={op}", now)
            return False
        state["cash"][member] = int(
            state["cash"].get(member, 0)) + amount
        return True

    def retry_pending(self, tenant, *, now=None, op_id=""):
        def fn(state, cfg, moment, base_op):
            paid, still = [], []
            for item in state["pending_payouts"]:
                ok = self._ledger is None or self._ledger(
                    state["tenant"], item["member"], item["amount"],
                    item["op_id"], item["reason"])
                (paid if ok else still).append(item)
            state["pending_payouts"] = still
            return {"ok": True, "paid": paid, "pending": still}
        return self._run(tenant, op_id, now, fn)

    def fund(self, tenant, member, amount, *, now=None, op_id=""):
        member = _check_id(member, "member")
        amount = _check_amount(amount)
        if self._ledger is not None:
            raise CasinoError("external ledger bound: fund via "
                              "the economy, never a second supply")

        def fn(state, cfg, moment, base_op):
            self._credit(state, member, amount, base_op + ":fund",
                         "casino deposit", moment)
            return {"ok": True, "member": member,
                    "balance": self.balance(tenant, member)}
        return self._run(tenant, op_id, now, fn)

    def fund_house(self, tenant, amount, *, role="group_admin",
                   now=None, op_id=""):
        """Tenant admins bankroll the house; max payout is capped
        against it so every advertised win is payable."""
        if role not in ("group_owner", "group_admin"):
            return {"ok": False, "reason": "not_tenant_admin"}
        amount = _check_amount(amount)

        def fn(state, cfg, moment, base_op):
            state["house"] += amount
            return {"ok": True, "house": state["house"],
                    "jackpot": state["jackpot"]}
        return self._run(tenant, op_id, now, fn)

    def configure(self, tenant, actor, role, patch, *, now=None,
                  op_id=""):
        if role not in ("group_owner", "group_admin"):
            return {"ok": False, "reason": "not_tenant_admin"}
        clean = {}
        for key, value in (patch or {}).items():
            if key in _CFG_BOUNDS:
                lo, hi = _CFG_BOUNDS[key]
                if not lo <= float(value) <= hi:
                    return {"ok": False, "reason": "config_bounds",
                            "key": key, "bounds": [lo, hi]}
                clean[key] = float(value) if "." in key or \
                    key.endswith("_pct") or "mult" in key \
                    else int(value)
            elif key == "enabled":
                clean[key] = bool(value)
            elif key == "currency":
                clean[key] = str(value)[:8] or "✦"
            else:
                return {"ok": False, "reason": "unknown_config",
                        "key": key}

        def fn(state, cfg, moment, base_op):
            state["config"].update(clean)
            self._audit(state, "configure", actor, str(clean),
                        moment)
            return {"ok": True, "config": self._cfg(state)}
        return self._run(tenant, op_id, now, fn)

    # ── fair RNG: commit-reveal epochs ───────────────────────────
    def _epoch_seed(self, tenant: str, epoch: int) -> str:
        return hmac.new(self._master.encode(),
                        f"epoch|{tenant}|{epoch}".encode(),
                        hashlib.sha256).hexdigest()

    def commitment(self, tenant, *, now=None) -> dict[str, Any]:
        """Publish before play: hash of today's epoch seed + the
        secret-window schedule commitment for today."""
        moment = float(now if now is not None else time.time())
        epoch = int(moment // DAY)
        seed = self._epoch_seed(tenant, epoch)
        return {"ok": True, "tenant": tenant, "epoch": epoch,
                "seed_commitment": hashlib.sha256(
                    seed.encode()).hexdigest(),
                "window_commitment":
                    self._window_commitment(tenant, epoch),
                "revealed": epoch in self._state(tenant)
                ["revealed_epochs"]}

    def reveal_epoch(self, tenant, epoch, *, now=None, op_id=""):
        """Reveal a *past* epoch seed so every roll verifies."""
        moment = float(now if now is not None else time.time())
        if int(epoch) >= int(moment // DAY):
            return {"ok": False, "reason": "epoch_not_over",
                    "epoch": int(epoch)}

        def fn(state, cfg, moment_, base_op):
            if int(epoch) not in state["revealed_epochs"]:
                state["revealed_epochs"].append(int(epoch))
            return {"ok": True, "epoch": int(epoch),
                    "seed": self._epoch_seed(tenant, int(epoch)),
                    "window": self._window_schedule(tenant,
                                                    int(epoch)),
                    "window_salt": self._window_salt(tenant,
                                                     int(epoch))}
        return self._run(tenant, op_id, moment, fn)

    def _roll_u(self, tenant, epoch, member, game, nonce,
                block=0) -> float:
        digest = hmac.new(
            self._epoch_seed(tenant, epoch).encode(),
            f"{tenant}|{member}|{game}|{nonce}|{block}".encode(),
            hashlib.sha256).digest()
        return int.from_bytes(digest[:8], "big") / 2 ** 64

    @staticmethod
    def verify_roll(seed: str, tenant: str, member: str, game: str,
                    nonce: int, block: int = 0) -> float:
        """Recompute a roll's uniform from a revealed epoch seed.
        Pure: any auditor can run this without the engine."""
        digest = hmac.new(
            seed.encode(),
            f"{tenant}|{member}|{game}|{nonce}|{block}".encode(),
            hashlib.sha256).digest()
        return int.from_bytes(digest[:8], "big") / 2 ** 64

    def _next_nonce(self, state, epoch):
        if epoch in state["revealed_epochs"]:
            raise _Refuse("epoch_revealed",
                          detail="that day's seed is public; "
                                 "play is closed for it")
        state["nonce"] += 1
        return state["nonce"]

    def _record_roll(self, state, *, epoch, member, game, nonce,
                     outcome, stake, payout, now, window):
        entry = {"epoch": epoch, "member": member, "game": game,
                 "nonce": nonce, "outcome": outcome,
                 "stake": stake, "payout": payout, "at": now,
                 "secret_window": window,
                 "seed_commitment": hashlib.sha256(
                     self._epoch_seed(state["tenant"], epoch)
                     .encode()).hexdigest()}
        state["rolls"].append(entry)
        del state["rolls"][:-_AUDIT_CAP]
        return entry

    def audit_log(self, tenant, *, limit=50):
        with self._lock:
            state = self._state(tenant)
            return {"ok": True,
                    "rolls": copy.deepcopy(state["rolls"][-limit:]),
                    "audit": copy.deepcopy(state["audit"][-limit:]),
                    "house_stats": dict(state["house_stats"]),
                    "jackpot": state["jackpot"],
                    "house": state["house"]}

    # ── secret win window ────────────────────────────────────────
    def _window_salt(self, tenant, epoch) -> str:
        return hmac.new(self._master.encode(),
                        f"window-salt|{tenant}|{epoch}".encode(),
                        hashlib.sha256).hexdigest()

    def _window_schedule(self, tenant, epoch) -> dict[str, int]:
        digest = hmac.new(self._master.encode(),
                          f"window|{tenant}|{epoch}".encode(),
                          hashlib.sha256).digest()
        start_minute = int.from_bytes(digest[:4], "big") % (24 * 60
                                                            - 120)
        length = 60 + int.from_bytes(digest[4:6], "big") % 61
        return {"start_minute": start_minute,
                "length_minutes": length}

    def _window_commitment(self, tenant, epoch) -> str:
        schedule = self._window_schedule(tenant, epoch)
        return hashlib.sha256(
            f"{tenant}|{epoch}|{schedule['start_minute']}|"
            f"{schedule['length_minutes']}|"
            f"{self._window_salt(tenant, epoch)}".encode()
        ).hexdigest()

    @staticmethod
    def verify_window(tenant, epoch, schedule, salt,
                      commitment) -> bool:
        return hashlib.sha256(
            f"{tenant}|{epoch}|{schedule['start_minute']}|"
            f"{schedule['length_minutes']}|{salt}".encode()
        ).hexdigest() == commitment

    def _window_active(self, tenant, now) -> bool:
        epoch = int(now // DAY)
        schedule = self._window_schedule(tenant, epoch)
        minute = int((now % DAY) // 60)
        return schedule["start_minute"] <= minute < \
            schedule["start_minute"] + schedule["length_minutes"]

    # ── limits / exclusion / stats ───────────────────────────────
    def _member_stats(self, state, member, now):
        stats = state["stats"].setdefault(member, {
            "wagered": 0, "paid": 0, "games": 0, "biggest_win": 0,
            "day": int(now // DAY), "wagered_today": 0,
            "lost_today": 0})
        if stats["day"] != int(now // DAY):
            stats.update(day=int(now // DAY), wagered_today=0,
                         lost_today=0)
            pending = (state["limits"].get(member) or {}).get(
                "pending_raise")
            if pending:
                state["limits"][member].update(pending)
                state["limits"][member].pop("pending_raise", None)
        return stats

    def set_limits(self, tenant, member, *, daily_wager_cap=None,
                   daily_loss_cap=None, now=None, op_id=""):
        """Member-set caps.  Lowering is instant; raising applies
        tomorrow, so a hot streak cannot talk you out of it."""
        member = _check_id(member, "member")

        def fn(state, cfg, moment, base_op):
            self._member_stats(state, member, moment)
            limits = state["limits"].setdefault(member, {})
            applied, pending = {}, {}
            for key, value in (("daily_wager_cap", daily_wager_cap),
                               ("daily_loss_cap", daily_loss_cap)):
                if value is None:
                    continue
                value = _check_amount(value)
                current = limits.get(key)
                if current is None or value <= current:
                    limits[key] = value
                    applied[key] = value
                else:
                    pending[key] = value
            if pending:
                limits["pending_raise"] = pending
            return {"ok": True, "limits": copy.deepcopy(limits),
                    "applied_now": applied,
                    "applies_tomorrow": pending}
        return self._run(tenant, op_id, now, fn)

    def self_exclude(self, tenant, member, days, *, now=None,
                     op_id=""):
        member = _check_id(member, "member")
        days = float(days)
        if not 0 < days <= 365:
            return {"ok": False, "reason": "bad_days"}

        def fn(state, cfg, moment, base_op):
            until = moment + days * DAY
            current = float(state["excluded_until"].get(member, 0))
            state["excluded_until"][member] = max(current, until)
            return {"ok": True, "member": member,
                    "excluded_until":
                        state["excluded_until"][member],
                    "note": "exclusion can be extended, "
                            "never shortened"}
        return self._run(tenant, op_id, now, fn)

    def _check_playable(self, state, cfg, member, stake, now,
                        max_payout=None):
        if float(state["excluded_until"].get(member, 0)) > now:
            raise _Refuse("self_excluded",
                          until=state["excluded_until"][member])
        if stake < int(cfg["min_bet"]):
            raise _Refuse("below_min_bet", min_bet=cfg["min_bet"])
        if stake > int(cfg["max_bet"]):
            raise _Refuse("above_max_bet", max_bet=cfg["max_bet"])
        stats = self._member_stats(state, member, now)
        limits = state["limits"].get(member) or {}
        if limits.get("daily_wager_cap") and \
                stats["wagered_today"] + stake > \
                limits["daily_wager_cap"]:
            raise _Refuse("daily_wager_cap",
                          cap=limits["daily_wager_cap"],
                          wagered_today=stats["wagered_today"])
        if limits.get("daily_loss_cap") and \
                stats["lost_today"] >= limits["daily_loss_cap"]:
            raise _Refuse("daily_loss_cap",
                          cap=limits["daily_loss_cap"],
                          lost_today=stats["lost_today"])
        if max_payout is not None:
            cap = int(state["house"]
                      * float(cfg["max_payout_mult_of_house"]))
            if max_payout > cap + stake:
                raise _Refuse("payout_exceeds_house_cap",
                              max_payout=max_payout, cap=cap,
                              detail="house bankroll caps the "
                                     "advertised win; lower stake")

    def _settle_stats(self, state, member, stake, payout, now):
        stats = self._member_stats(state, member, now)
        stats["wagered"] += stake
        stats["paid"] += payout
        stats["games"] += 1
        stats["wagered_today"] += stake
        stats["lost_today"] += max(0, stake - payout)
        stats["biggest_win"] = max(stats["biggest_win"], payout)
        house = state["house_stats"]
        house["wagered"] += stake
        house["paid"] += payout
        house["games"] += 1
        state["house"] += stake - payout

    def stats(self, tenant, member=None, *, now=None):
        moment = float(now if now is not None else time.time())
        with self._lock:
            state = self._state(tenant)
            if member:
                member = _check_id(member, "member")
                row = copy.deepcopy(self._member_stats(
                    state, member, moment))
                row["net"] = row["paid"] - row["wagered"]
                row["rtp_pct"] = round(row["paid"] / row["wagered"]
                                       * 100, 1) if row["wagered"] \
                    else None
                return {"ok": True, "member": member, "stats": row,
                        "limits": copy.deepcopy(
                            state["limits"].get(member) or {}),
                        "excluded_until": state["excluded_until"]
                        .get(member)}
            board = sorted(
                ({"member": m, **{k: s[k] for k in
                                  ("wagered", "paid", "games",
                                   "biggest_win")},
                  "net": s["paid"] - s["wagered"]}
                 for m, s in state["stats"].items()),
                key=lambda r: -r["net"])
            house = state["house_stats"]
            return {"ok": True, "leaderboard": board[:20],
                    "house_stats": {**house, "rtp_pct": round(
                        house["paid"] / house["wagered"] * 100, 1)
                        if house["wagered"] else None},
                    "jackpot": state["jackpot"],
                    "house": state["house"]}

    def rules(self, tenant, *, now=None) -> dict[str, Any]:
        """Every edge, published.  Menus render this verbatim."""
        cfg = self._cfg(self._state(tenant))
        rtp = slot_rtp()
        text = (
            f"🎰 House rules — edges disclosed, no fine print\n"
            f"Slots: RTP {rtp['total_rtp_pct']}% "
            f"(base {rtp['base_rtp_pct']}% + "
            f"{rtp['jackpot_contribution_pct']}% jackpot pool), "
            f"house edge {rtp['house_edge_pct']}%.\n"
            f"Crash: house edge {CRASH_EDGE_PCT}% "
            f"(instant bust {CRASH_EDGE_PCT}% of rounds).\n"
            f"Odds: {cfg['overround_pct']}% overround built into "
            f"every price.\n"
            f"Secret win window: one hidden 60-120 min window "
            f"daily — slots pay x{WINDOW_BOOST['slots_payout_mult']:.0f}, "
            f"crash edge 0%, odds payouts +"
            f"{WINDOW_BOOST['odds_payout_bonus_pct']:.0f}%. Timing "
            f"secret, schedule hash-committed each day and "
            f"revealed after.\n"
            f"Fair RNG: daily seed hash committed before play, "
            f"revealed next day; every roll recomputable.\n"
            f"Bets {cfg['min_bet']}-{cfg['max_bet']} "
            f"{cfg['currency']}. In-game sparks only.")
        return {"ok": True, "text": text, "slots": rtp,
                "crash_edge_pct": CRASH_EDGE_PCT,
                "overround_pct": cfg["overround_pct"],
                "window_boost": dict(WINDOW_BOOST),
                "commitment": self.commitment(tenant, now=now)}

    # ── slots ────────────────────────────────────────────────────
    def spin_slots(self, tenant, member, stake, *, now=None,
                   op_id=""):
        member = _check_id(member, "member")
        stake = _check_amount(stake)

        def fn(state, cfg, moment, base_op):
            epoch = int(moment // DAY)
            window = self._window_active(tenant, moment)
            mult = WINDOW_BOOST["slots_payout_mult"] if window \
                else 1.0
            if epoch in state["revealed_epochs"]:
                raise _Refuse("epoch_revealed")
            # jackpot part is pool-funded; house cap covers the rest
            self._check_playable(
                state, cfg, member, stake, moment,
                max_payout=int(stake * 1000 * mult))
            nonce = state["nonce"] + 1     # peek; consume on debit
            total_weight = sum(w for _, w, _ in SLOT_SYMBOLS)
            reels = []
            for block in range(3):
                u = self._roll_u(tenant, epoch, member, "slots",
                                 nonce, block)
                pick, acc = u * total_weight, 0
                for sym, weight, _pay in SLOT_SYMBOLS:
                    acc += weight
                    if pick < acc:
                        reels.append(sym)
                        break
            self._debit(state, member, stake, base_op + ":stake",
                        "slots stake")
            nonce = self._next_nonce(state, epoch)
            # fractional contribution accumulates so even a
            # 10-spark stake really contributes its 2%
            frac = float(state.get("jackpot_frac") or 0.0) \
                + stake * JACKPOT_CONTRIBUTION_PCT / 100.0
            contribution = int(frac)
            state["jackpot_frac"] = frac - contribution
            state["jackpot"] += contribution
            payout, kind = 0, "lose"
            jackpot_won = 0
            if reels[0] == reels[1] == reels[2]:
                pay = next(p for s, _, p in SLOT_SYMBOLS
                           if s == reels[0])
                payout = int(stake * pay * mult)
                kind = f"triple {reels[0]}"
                if reels[0] == "👑":
                    jackpot_won = state["jackpot"]
                    payout += jackpot_won
                    state["jackpot"] = JACKPOT_SEED
                    kind = "jackpot 👑👑👑"
            elif len(set(reels)) == 2 and \
                    max(set(reels), key=reels.count) in _PAIR_SYMBOLS:
                payout = int(stake * mult)
                kind = "premium pair"
            paid = self._credit(state, member, payout,
                                base_op + ":payout", "slots payout",
                                moment)
            self._settle_stats(state, member, stake, payout, moment)
            # pool-funded part must not drain the house account;
            # the contribution is earmarked out of the house, and
            # reseeding the pool after a win is a house cost
            state["house"] += jackpot_won - contribution
            if jackpot_won:
                state["house"] -= JACKPOT_SEED
            entry = self._record_roll(
                state, epoch=epoch, member=member, game="slots",
                nonce=nonce, outcome=reels, stake=stake,
                payout=payout, now=moment, window=window)
            return {"ok": True, "reels": reels, "kind": kind,
                    "stake": stake, "payout": payout,
                    "jackpot_won": jackpot_won,
                    "jackpot_pool": state["jackpot"],
                    "secret_window": window,
                    "payout_pending": not paid and payout > 0,
                    "balance": self.balance(tenant, member),
                    "audit": entry,
                    "house_edge_pct": slot_rtp()["house_edge_pct"]}
        return self._run(tenant, op_id, now, fn)

    # ── crash ────────────────────────────────────────────────────
    def open_crash_round(self, tenant, *, betting_seconds=30,
                         now=None, op_id=""):
        def fn(state, cfg, moment, base_op):
            epoch = int(moment // DAY)
            if epoch in state["revealed_epochs"]:
                raise _Refuse("epoch_revealed")
            window = self._window_active(tenant, moment)
            edge = WINDOW_BOOST["crash_edge_pct"] if window \
                else CRASH_EDGE_PCT
            state["counters"]["round"] += 1
            round_id = f"crash-{state['counters']['round']}"
            nonce = self._next_nonce(state, epoch)
            u = self._roll_u(tenant, epoch, "house", "crash", nonce)
            point = crash_point_from_u(u, edge)
            commitment = hashlib.sha256(
                f"{tenant}|{round_id}|{point}|{nonce}|{epoch}"
                .encode()).hexdigest()
            state["crash_rounds"][round_id] = {
                "id": round_id, "epoch": epoch, "nonce": nonce,
                "crash_point": point, "edge_pct": edge,
                "secret_window": window, "status": "betting",
                "opened_at": moment,
                "starts_at": moment + float(betting_seconds),
                "commitment": commitment, "bets": {}}
            return {"ok": True, "round": round_id,
                    "commitment": commitment, "edge_pct": edge,
                    "starts_at": moment + float(betting_seconds),
                    "secret_window": window}
        return self._run(tenant, op_id, now, fn)

    def _round(self, state, round_id):
        round_ = state["crash_rounds"].get(str(round_id))
        if round_ is None:
            raise _Refuse("unknown_round", round=round_id)
        return round_

    def bet_crash(self, tenant, member, round_id, stake, *,
                  auto_cashout=None, now=None, op_id=""):
        member = _check_id(member, "member")
        stake = _check_amount(stake)
        if auto_cashout is not None and \
                not 1.01 <= float(auto_cashout) <= CRASH_CAP:
            return {"ok": False, "reason": "bad_auto_cashout"}

        def fn(state, cfg, moment, base_op):
            round_ = self._round(state, round_id)
            if round_["status"] != "betting" or \
                    moment >= round_["starts_at"]:
                raise _Refuse("betting_closed", round=round_id)
            if member in round_["bets"]:
                raise _Refuse("already_bet", round=round_id)
            cap_mult = float(auto_cashout) if auto_cashout else 10.0
            self._check_playable(state, cfg, member, stake, moment,
                                 max_payout=int(stake * cap_mult))
            self._debit(state, member, stake, base_op + ":stake",
                        "crash stake")
            house_cap = int(state["house"] * float(
                cfg["max_payout_mult_of_house"]))
            max_mult = min(CRASH_CAP, math.floor(
                (house_cap + stake) / stake * 100) / 100.0)
            round_["bets"][member] = {
                "stake": stake, "auto_cashout": auto_cashout,
                "status": "open", "payout": 0,
                "max_mult": max_mult}
            return {"ok": True, "round": round_id, "stake": stake,
                    "auto_cashout": auto_cashout,
                    "max_cashout_mult": max_mult,
                    "balance": self.balance(tenant, member)}
        return self._run(tenant, op_id, now, fn)

    @staticmethod
    def _multiplier_at(round_, moment) -> float:
        elapsed = max(0.0, moment - round_["starts_at"])
        return math.floor(math.exp(CRASH_GROWTH * elapsed)
                          * 100) / 100.0

    def cash_out_crash(self, tenant, member, round_id, *, now=None,
                       op_id=""):
        member = _check_id(member, "member")

        def fn(state, cfg, moment, base_op):
            round_ = self._round(state, round_id)
            bet = round_["bets"].get(member)
            if bet is None or bet["status"] != "open":
                raise _Refuse("no_open_bet", round=round_id)
            if moment < round_["starts_at"]:
                raise _Refuse("not_flying_yet",
                              starts_at=round_["starts_at"])
            multiplier = self._multiplier_at(round_, moment)
            auto = bet.get("auto_cashout")
            if auto and float(auto) < round_["crash_point"] and \
                    multiplier >= float(auto):
                multiplier = float(auto)   # honoured at its price
            multiplier = min(multiplier,
                             float(bet.get("max_mult") or multiplier))
            if multiplier >= round_["crash_point"]:
                bet.update(status="busted", payout=0)
                self._settle_stats(state, member, bet["stake"], 0,
                                   moment)
                return {"ok": True, "round": round_id,
                        "busted": True,
                        "crash_point": round_["crash_point"],
                        "payout": 0}
            payout = int(bet["stake"] * multiplier)
            bet.update(status="cashed", payout=payout,
                       cashed_at_mult=multiplier)
            paid = self._credit(state, member, payout,
                                base_op + ":payout", "crash payout",
                                moment)
            self._settle_stats(state, member, bet["stake"], payout,
                               moment)
            return {"ok": True, "round": round_id, "busted": False,
                    "multiplier": multiplier, "payout": payout,
                    "payout_pending": not paid,
                    "balance": self.balance(tenant, member)}
        return self._run(tenant, op_id, now, fn)

    def settle_crash_round(self, tenant, round_id, *, now=None,
                           op_id=""):
        """Close a round: auto-cashouts at/below the crash point
        pay even if absent; everyone else busts.  Reveals proof."""
        def fn(state, cfg, moment, base_op):
            round_ = self._round(state, round_id)
            if round_["status"] == "settled":
                return {"ok": True, "round": round_id,
                        "already_settled": True,
                        "crash_point": round_["crash_point"]}
            if moment < round_["starts_at"]:
                raise _Refuse("not_flying_yet")
            results = []
            for member, bet in round_["bets"].items():
                if bet["status"] != "open":
                    results.append({"member": member,
                                    "status": bet["status"],
                                    "payout": bet["payout"]})
                    continue
                auto = bet.get("auto_cashout")
                if auto and float(auto) < round_["crash_point"]:
                    payout = int(bet["stake"] * float(auto))
                    bet.update(status="cashed", payout=payout,
                               cashed_at_mult=float(auto))
                    self._credit(
                        state, member, payout,
                        f"crash-settle:{tenant}:{round_id}:{member}",
                        "crash auto-cashout", moment)
                else:
                    payout = 0
                    bet.update(status="busted", payout=0)
                self._settle_stats(state, member, bet["stake"],
                                   payout, moment)
                results.append({"member": member,
                                "status": bet["status"],
                                "payout": payout})
            round_["status"] = "settled"
            entry = self._record_roll(
                state, epoch=round_["epoch"], member="house",
                game="crash", nonce=round_["nonce"],
                outcome=round_["crash_point"],
                stake=sum(b["stake"] for b in round_["bets"].values()),
                payout=sum(b["payout"]
                           for b in round_["bets"].values()),
                now=moment, window=round_["secret_window"])
            return {"ok": True, "round": round_id,
                    "crash_point": round_["crash_point"],
                    "commitment": round_["commitment"],
                    "nonce": round_["nonce"],
                    "epoch": round_["epoch"], "results": results,
                    "audit": entry,
                    "notify": [{"member": r["member"],
                                "kind": "casino_crash",
                                "text": f"💥 Crash @ "
                                        f"{round_['crash_point']}x — "
                                        f"you {r['status']}, "
                                        f"payout {r['payout']}",
                                "key": f"casino:crash:{round_id}"
                                       f":{r['member']}"}
                               for r in results]}
        return self._run(tenant, op_id, now, fn)

    # ── odds betting ─────────────────────────────────────────────
    def create_book(self, tenant, book_id, title, outcomes, *,
                    category="custom", closes_at=None,
                    overround_pct=None, role="group_admin",
                    now=None, op_id=""):
        if role not in ("group_owner", "group_admin", "system"):
            return {"ok": False, "reason": "not_tenant_admin"}
        book_id = _check_id(book_id, "book_id")
        outcomes = list(outcomes or [])
        if len(outcomes) < 2:
            return {"ok": False, "reason": "need_two_outcomes"}

        def fn(state, cfg, moment, base_op):
            if book_id in state["books"] and \
                    state["books"][book_id]["status"] == "open":
                raise _Refuse("book_exists", book=book_id)
            overround = float(cfg["overround_pct"]
                              if overround_pct is None
                              else overround_pct)
            if not 0 <= overround <= 25:
                raise _Refuse("bad_overround")
            total_prob = sum(float(o["prob"]) for o in outcomes)
            if total_prob <= 0:
                raise _Refuse("bad_probabilities")
            rows = []
            for outcome in outcomes:
                if ":" in str(outcome.get("id") or ""):
                    raise _Refuse("bad_outcome_id",
                                  detail="outcome ids carry no ':' "
                                         "(button payloads)")
                prob = float(outcome["prob"]) / total_prob
                rows.append({
                    "id": _check_id(outcome["id"], "outcome"),
                    "label": str(outcome.get("label")
                                 or outcome["id"])[:80],
                    "prob": round(prob, 4),
                    "odds": odds_from_prob(prob, overround)})
            book = {"id": book_id, "title": str(title)[:120],
                    "category": category, "status": "open",
                    "overround_pct": overround, "outcomes": rows,
                    "closes_at": closes_at, "bets": [],
                    "created_at": moment, "winner": None}
            state["books"][book_id] = book
            return {"ok": True, "book": self._book_view(book)}
        return self._run(tenant, op_id, now, fn)

    @staticmethod
    def _book_view(book):
        return {k: copy.deepcopy(book[k]) for k in
                ("id", "title", "category", "status",
                 "overround_pct", "outcomes", "closes_at", "winner")}

    def books(self, tenant, *, status="open", now=None):
        with self._lock:
            state = self._state(tenant)
            return {"ok": True, "books": [
                self._book_view(b) for b in state["books"].values()
                if status is None or b["status"] == status]}

    def bet_odds(self, tenant, member, book_id, outcome_id, stake,
                 *, now=None, op_id=""):
        member = _check_id(member, "member")
        stake = _check_amount(stake)

        def fn(state, cfg, moment, base_op):
            book = state["books"].get(str(book_id))
            if book is None or book["status"] != "open":
                raise _Refuse("book_closed", book=book_id)
            if book["closes_at"] and moment >= book["closes_at"]:
                raise _Refuse("book_closed", book=book_id,
                              closes_at=book["closes_at"])
            outcome = next((o for o in book["outcomes"]
                            if o["id"] == str(outcome_id)), None)
            if outcome is None:
                raise _Refuse("unknown_outcome",
                              outcomes=[o["id"]
                                        for o in book["outcomes"]])
            window = self._window_active(tenant, moment)
            bonus = WINDOW_BOOST["odds_payout_bonus_pct"] \
                if window else 0.0
            potential = int(stake * outcome["odds"]
                            * (1 + bonus / 100))
            self._check_playable(state, cfg, member, stake, moment,
                                 max_payout=potential)
            self._debit(state, member, stake, base_op + ":stake",
                        f"bet {book_id}")
            bet = {"member": member, "outcome": outcome["id"],
                   "stake": stake, "odds": outcome["odds"],
                   "potential": potential, "status": "open",
                   "secret_window": window, "at": moment,
                   "op_id": base_op}
            book["bets"].append(bet)
            return {"ok": True, "book": book_id,
                    "outcome": outcome["id"], "odds": outcome["odds"],
                    "stake": stake, "potential": potential,
                    "secret_window": window,
                    "overround_pct": book["overround_pct"],
                    "balance": self.balance(tenant, member)}
        return self._run(tenant, op_id, now, fn)

    def settle_book(self, tenant, book_id, winning_outcome, *,
                    role="group_admin", now=None, op_id=""):
        if role not in ("group_owner", "group_admin", "system"):
            return {"ok": False, "reason": "not_tenant_admin"}

        def fn(state, cfg, moment, base_op):
            book = state["books"].get(str(book_id))
            if book is None:
                raise _Refuse("unknown_book", book=book_id)
            if book["status"] == "settled":
                return {"ok": True, "book": book_id,
                        "already_settled": True,
                        "winner": book["winner"]}
            if book["status"] != "open":
                raise _Refuse("book_closed", book=book_id)
            if winning_outcome not in [o["id"]
                                       for o in book["outcomes"]]:
                raise _Refuse("unknown_outcome",
                              outcome=winning_outcome)
            book["status"] = "settled"
            book["winner"] = winning_outcome
            results = []
            for i, bet in enumerate(book["bets"]):
                won = bet["outcome"] == winning_outcome
                payout = bet["potential"] if won else 0
                bet.update(status="won" if won else "lost",
                           payout=payout)
                if payout:
                    self._credit(
                        state, bet["member"], payout,
                        f"book-settle:{tenant}:{book_id}:{i}",
                        f"won {book['title']}", moment)
                self._settle_stats(state, bet["member"],
                                   bet["stake"], payout, moment)
                results.append({"member": bet["member"],
                                "outcome": bet["outcome"],
                                "stake": bet["stake"],
                                "payout": payout})
            self._audit(state, "book_settle", "",
                        f"{book_id} winner={winning_outcome}",
                        moment)
            return {"ok": True, "book": book_id,
                    "winner": winning_outcome, "results": results,
                    "notify": [{"member": r["member"],
                                "kind": "casino_book",
                                "text": f"🎲 {book['title']} settled: "
                                        f"{winning_outcome} — "
                                        f"payout {r['payout']}",
                                "key": f"casino:book:{book_id}"
                                       f":{i}"}
                               for i, r in enumerate(results)]}
        return self._run(tenant, op_id, now, fn)

    def void_book(self, tenant, book_id, *, role="group_admin",
                  now=None, op_id=""):
        """Void = every stake back, exactly once."""
        if role not in ("group_owner", "group_admin", "system"):
            return {"ok": False, "reason": "not_tenant_admin"}

        def fn(state, cfg, moment, base_op):
            book = state["books"].get(str(book_id))
            if book is None or book["status"] != "open":
                raise _Refuse("book_closed", book=book_id)
            book["status"] = "void"
            refunded = 0
            for i, bet in enumerate(book["bets"]):
                bet.update(status="void", payout=bet["stake"])
                self._credit(state, bet["member"], bet["stake"],
                             f"book-void:{tenant}:{book_id}:{i}",
                             f"void {book['title']}", moment)
                refunded += bet["stake"]
            return {"ok": True, "book": book_id,
                    "refunded": refunded,
                    "bets": len(book["bets"])}
        return self._run(tenant, op_id, now, fn)

    # election composition with the markets department
    def open_election_book(self, tenant, spec, *, now=None,
                           op_id=""):
        """Consume ``MarketEngine.apply_election_event``'s
        betting_spec verbatim."""
        spec = dict(spec or {})
        return self.create_book(
            tenant, spec.get("book_id") or "election:unknown",
            spec.get("title") or "Election", spec.get("outcomes"),
            category="election", closes_at=spec.get("closes_at"),
            role="system", now=now, op_id=op_id)

    def settle_election_book(self, tenant, election_id, winner, *,
                             now=None, op_id=""):
        book_id = election_id if str(election_id).startswith(
            "election:") else f"election:{election_id}"
        return self.settle_book(tenant, book_id, winner,
                                role="system", now=now, op_id=op_id)

    def wealth_inputs(self, tenant) -> dict[str, dict[str, int]]:
        """Casino leg for markets net-worth: cash + escrowed
        open stakes (money at risk is still the member's)."""
        with self._lock:
            state = self._state(tenant)
            out: dict[str, dict[str, int]] = {}
            for member, cash in state["cash"].items():
                out.setdefault(member, {"casino": 0})["casino"] \
                    += int(cash)
            for book in state["books"].values():
                for bet in book["bets"]:
                    if bet["status"] == "open":
                        out.setdefault(bet["member"],
                                       {"casino": 0})["casino"] \
                            += bet["stake"]
            for round_ in state["crash_rounds"].values():
                for member, bet in round_["bets"].items():
                    if bet["status"] == "open":
                        out.setdefault(member, {"casino": 0})[
                            "casino"] += bet["stake"]
            return out

    # ── buttons ──────────────────────────────────────────────────
    def menu(self, tenant, member, view="home", *, now=None):
        member = _check_id(member, "member")
        moment = float(now if now is not None else time.time())
        with self._lock:
            state = self._state(tenant)
            cfg = self._cfg(state)
            actions, lines = self._menu_content(
                state, cfg, tenant, member, view, moment)
            state["counters"]["session"] += 1
            token = hashlib.sha256(
                f"{self._master[:16]}|{tenant}|{member}|{view}|"
                f"{state['counters']['session']}".encode()
            ).hexdigest()[:24]
            state["sessions"][token] = {
                "member": member, "view": view,
                "expires_at": moment + 1800,
                "actions": [a["id"] for a in actions],
                "consumed": []}
            while len(state["sessions"]) > 500:
                state["sessions"].pop(next(iter(state["sessions"])))
            for action in actions:
                action["payload"] = f"casino:{token}:{action['id']}"
            numbered = "\n".join(
                [f"🎰 Casino — {view}"] + lines + [""] +
                [f"{i + 1}. {a['label']}"
                 for i, a in enumerate(actions)])
            wa = ({"kind": "buttons", "buttons": [
                      {"id": a["payload"], "title": a["label"][:20]}
                      for a in actions]}
                  if len(actions) <= 3 else
                  {"kind": "list", "button_text": "Casino",
                   "rows": [{"id": a["payload"],
                             "title": a["label"][:24]}
                            for a in actions[:10]]})
            keyboard, row = [], []
            for action in actions:
                if len(action["payload"].encode()) > 64:
                    continue
                row.append({"text": action["label"],
                            "callback_data": action["payload"]})
                if len(row) == 2:
                    keyboard.append(row)
                    row = []
            if row:
                keyboard.append(row)
            return {"ok": True, "view": view, "token": token,
                    "text": numbered, "actions": actions,
                    "whatsapp": {**wa, "text": numbered},
                    "telegram": {"kind": "inline_keyboard",
                                 "text": numbered,
                                 "keyboard": keyboard},
                    "expires_at": moment + 1800}

    def _menu_content(self, state, cfg, tenant, member, view,
                      moment):
        cur = cfg["currency"]
        if view == "slots":
            rtp = slot_rtp()
            lines = [f"Jackpot pool {cur}{state['jackpot']:,}",
                     f"RTP {rtp['total_rtp_pct']}% · edge "
                     f"{rtp['house_edge_pct']}% (disclosed)",
                     "👑👑👑 wins the pool"]
            return ([{"id": f"spin:{n}", "label": f"Spin {cur}{n}",
                      "mutating": True} for n in (10, 50, 100)]
                    + [{"id": "view:home", "label": "⬅ Casino"}],
                    lines)
        if view == "odds":
            open_books = [b for b in state["books"].values()
                          if b["status"] == "open"]
            lines, actions = [], []
            for book in open_books[:3]:
                lines.append(f"{book['title']} "
                             f"(overround {book['overround_pct']}%)")
                for outcome in book["outcomes"][:3]:
                    lines.append(f"  {outcome['label']} @ "
                                 f"{outcome['odds']}")
                    actions.append({
                        "id": f"bet:{book['id']}:{outcome['id']}:50",
                        "label": f"{outcome['label'][:14]} "
                                 f"{cur}50",
                        "mutating": True})
            if not open_books:
                lines = ["No open books"]
            actions.append({"id": "view:home", "label": "⬅ Casino"})
            return actions[:10], lines
        if view == "rules":
            return ([{"id": "view:home", "label": "⬅ Casino"}],
                    self.rules(tenant, now=moment)["text"]
                    .split("\n"))
        if view == "stats":
            row = self.stats(tenant, member, now=moment)["stats"]
            return ([{"id": "view:home", "label": "⬅ Casino"}],
                    [f"Wagered {cur}{row['wagered']:,} · paid "
                     f"{cur}{row['paid']:,} · net {row['net']:+,}",
                     f"Games {row['games']} · biggest win "
                     f"{cur}{row['biggest_win']:,}"])
        lines = [f"Balance {cur}{self.balance(tenant, member):,}",
                 f"Jackpot {cur}{state['jackpot']:,}",
                 f"Edges disclosed — tap Rules"]
        return ([{"id": "view:slots", "label": "🎰 Slots"},
                 {"id": "view:odds", "label": "🎲 Odds betting"},
                 {"id": "view:stats", "label": "My stats"},
                 {"id": "view:rules", "label": "Rules & edges"}],
                lines)

    def handle_button(self, tenant, member, payload, *, now=None,
                      op_id=""):
        member = _check_id(member, "member")
        parts = str(payload or "").split(":", 2)
        if len(parts) != 3 or parts[0] != "casino":
            return {"ok": False, "reason": "not_casino_button"}
        _, token, action = parts
        moment = float(now if now is not None else time.time())

        def fn(state, cfg, moment_, base_op):
            session = state["sessions"].get(token)
            if session is None:
                raise _Refuse("unknown_button")
            if session["member"] != member:
                raise _Refuse("button_not_yours")
            if moment_ > session["expires_at"]:
                raise _Refuse("button_expired")
            if action not in session["actions"]:
                raise _Refuse("unknown_action", action=action)
            mutating = action.startswith(("spin:", "bet:"))
            if mutating and action in session["consumed"]:
                raise _Refuse("button_already_used", action=action)
            if action.startswith("view:"):
                return {"ok": True, "action": action,
                        "menu": self.menu(tenant, member,
                                          action[5:], now=moment_)}
            if action.startswith("spin:"):
                result = self.spin_slots(
                    tenant, member, int(action.split(":")[1]),
                    now=moment_, op_id=base_op + ":btn-spin")
            elif action.startswith("bet:"):
                # bet:<book_id>:<outcome>:<stake>; book ids may
                # contain ':' (election:...) — stake/outcome last
                rest = action[4:].rsplit(":", 2)
                result = self.bet_odds(
                    tenant, member, rest[0], rest[1], int(rest[2]),
                    now=moment_, op_id=base_op + ":btn-bet")
            else:
                raise _Refuse("unknown_action", action=action)
            if result.get("ok"):
                session["consumed"].append(action)
            return {"ok": result.get("ok", False), "action": action,
                    "result": result}
        return self._run(tenant, op_id, moment, fn)

    def handle_numbered(self, tenant, member, token, number, *,
                        now=None, op_id=""):
        moment = float(now if now is not None else time.time())
        with self._lock:
            state = self._state(tenant)
            session = state["sessions"].get(str(token))
            if session is None or session["member"] != member:
                return {"ok": False, "reason": "unknown_button"}
            idx = int(number) - 1
            if not 0 <= idx < len(session["actions"]):
                return {"ok": False, "reason": "bad_number"}
            payload = f"casino:{token}:{session['actions'][idx]}"
        return self.handle_button(tenant, member, payload, now=now,
                                  op_id=op_id)
