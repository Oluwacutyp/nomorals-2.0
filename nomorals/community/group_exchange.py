"""The currency exchange (DESIGN §25): one purse, two pockets.

A member's games coins and a group's sparks are two pockets of
one money world.  This organ is the bridge between them — an
EXCHANGE, not a window:

* **Floating rate, weekly pool.**  Coins → sparks converts
  through a per-group weekly pool.  The rate lives in a stated
  band around the group's base rate and moves with the pool:
  a full pool pays the band's top, a drained pool its floor.
  The pool is an issuance CAP (converted sparks are issuance —
  the §17 monetary policy sees them), refilled each ISO week.
* **Limits that grow.**  The weekly conversion allowance is
  progression: base × level × mastery × gang-rank multipliers.
  Unused allowance expires at week end.
* **The reverse door is wide and losing.**  Sparks → coins is
  priced off the same live rate minus the spread, so a round
  trip always loses — no arbitrage loop, by construction.
* **Territory touches the exchange.**  While a gang holds
  power in the group (§23 governance capture), a bounded skim
  on conversions routes to that gang's treasury — out of the
  converted amount, never minted.

Every figure here is derived from the estate ledger (kind
``convert`` entries): pool draw, per-member usage, the lot.
Nothing is cached in a side file, so the exchange can be
rebuilt from the journal alone — the same discipline as the
estate itself.  All arithmetic is integer; every division
floors toward the house, so rounding dust can never mint.
"""
from __future__ import annotations

import time
from typing import Any

from .group_economy import GroupEconomy, _period_key
from ..core.ids import new_short_id

__all__ = [
    "EXCHANGE_DEFAULTS", "GroupExchange",
    "allowance_for", "forward_sparks", "min_coins_for_spark",
    "next_week_start", "rate_for", "reverse_coins",
    # gem purses (B-1): the two 💎 purses, one conversion leg
    "GEM_PURSE_LABELS", "GEM_EXCHANGE_DEFAULTS", "GemExchange",
    "gem_forward_estate", "gem_reverse_game", "render_gem_purses",
]

#: Per-group exchange settings (the ``exchange`` settings block;
#: /gsettings exchange … is the admin grammar).  ``base_rate``
#: is sparks per 100 coins at the band's middle.
EXCHANGE_DEFAULTS: dict[str, Any] = {
    "enabled": True,
    "pool_sparks": 20_000,      # weekly issuance cap for the
                                # forward door; 0 = exchange
                                # closed that week (stated)
    "base_rate": 10,            # sparks per 100 coins (band mid)
    "spread_bps": 1_500,        # the reverse door's discount:
                                # 15% — the round trip's cost
    "skim_pct": 2,              # territory skim while a gang
                                # holds power (hard-bounded 0–10,
                                # the §23 capture range)
    "allowance_base": 400,      # weekly forward allowance at
                                # standing zero (sparks)
    "reverse_mult": 5,          # the reverse door's allowance
                                # is this × the forward one
    # ── gem purses (B-1) ──
    "gem_enabled": True,        # the game 💎 ⇄ estate 💎 leg
    "gem_rate": 10,             # estate gems per 1 game gem
    "gem_spread_bps": 1_500,    # reverse door's discount (15%)
    "gem_max_per_week": 0,      # weekly gem-conversion cap in
                                # game gems; 0 = unlimited
                                # (the default — no hard cap)
}

#: Gem-exchange settings on their own, for callers that only
#: care about the gem leg (same keys as the EXCHANGE_DEFAULTS
#: gem block above).
GEM_EXCHANGE_DEFAULTS: dict[str, Any] = {
    "gem_enabled": True,
    "gem_rate": 10,
    "gem_spread_bps": 1_500,
    "gem_max_per_week": 0,
}

#: The two gem purses, labelled distinctly wherever both appear:
#: game gems live in SQLite ``game_gems`` (achievements, raids,
#: tournaments); estate gems live in the per-group estate JSON
#: (rent, season podium, governance gifts, conflict drops).
#: Both used to render as bare "💎" with no qualifier.
GEM_PURSE_LABELS: dict[str, str] = {
    "game": "game 💎",
    "estate": "estate 💎",
}

#: The rate band, in basis points of the base rate: a full pool
#: pays 140%, a drained one 60%.  Stated, never hidden (§25).
BAND_FLOOR_BPS = 6_000
BAND_TOP_BPS = 14_000

#: Gang-rank steps for the allowance: the member's rank inside
#: their gang — plain member / officer / leader.
GANG_RANK_BPS = {0: 0, 1: 2_500, 2: 5_000, 3: 10_000}


def week_key(ts: float) -> str:
    return _period_key("weekly", ts)


def next_week_start(ts: float) -> float:
    """The next ISO-week boundary (Monday 00:00 local) after
    ``ts`` — when pools refill and allowances reset."""
    t = time.localtime(ts)
    days_ahead = (7 - t.tm_wday) % 7
    monday = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0,
                          0, 0, -1)) + days_ahead * 86400
    if monday <= ts:
        monday += 7 * 86400
    return monday


def rate_for(cfg: dict[str, Any], remaining: int,
             capacity: int) -> int:
    """Sparks per 100 coins at the pool's current fill.

    Deterministic in (base rate, remaining, capacity): the fuller
    the pool, the better the rate, inside the stated band."""
    base = max(1, int(cfg.get("base_rate") or 10))
    if capacity <= 0:
        return base
    fill_bps = max(0, min(10_000, int(remaining) * 10_000
                          // int(capacity)))
    mult_bps = BAND_FLOOR_BPS + (
        (BAND_TOP_BPS - BAND_FLOOR_BPS) * fill_bps) // 10_000
    return max(1, base * mult_bps // 10_000)


def forward_sparks(coins: int, rate: int) -> int:
    """Gross sparks a forward conversion pays (before skim)."""
    return int(coins) * int(rate) // 100


def min_coins_for_spark(rate: int) -> int:
    """Smallest coin amount that buys at least one spark."""
    rate = max(1, int(rate))
    return -(-100 // rate)


def reverse_coins(sparks: int, rate: int, cfg: dict[str, Any]) -> int:
    """Coins a reverse conversion pays: the fair amount at the
    SAME live rate, discounted by the spread — so converting
    out and straight back always loses the spread."""
    spread = max(0, min(9_900, int(cfg.get("spread_bps") or 0)))
    return int(sparks) * 100 * (10_000 - spread) // (
        max(1, int(rate)) * 10_000)


def allowance_for(cfg: dict[str, Any], *, level: int = 1,
                  mastery_steps: int = 0, gang_rank: int = 0) -> int:
    """The weekly forward allowance (sparks) for one member's
    standing: base grown by level (+5%/level, capped +100%),
    mastery (+10% per tier step across their games, capped
    +100%) and gang rank (member +25% · officer +50% ·
    leader +100%).  Skill buys a better financial life (§25)."""
    base = max(0, int(cfg.get("allowance_base") or 0))
    mult_bps = 10_000
    mult_bps += min(10_000, max(0, int(level) - 1) * 500)
    mult_bps += min(10_000, max(0, int(mastery_steps)) * 1_000)
    mult_bps += GANG_RANK_BPS.get(int(gang_rank), 0)
    return base * mult_bps // 10_000


class GroupExchange:
    """The exchange over one estate: pool state, quotes, legs.

    Stateless itself — every read derives from the estate
    ledger, every write goes through the estate's convert
    legs, so the journal is the whole truth."""

    def __init__(self, economy: GroupEconomy) -> None:
        self.economy = economy

    # ── derivation: the week's pool + usage from the ledger ──
    def week_state(self, group_id: str, cfg: dict[str, Any], *,
                   member: str = "",
                   now: float | None = None) -> dict[str, Any]:
        """This week's exchange picture from kind=``convert``
        entries: gross sparks issued forward, skim taken,
        sparks returned through the reverse door, and (when
        ``member`` is given) that member's usage both ways.

        Pool accounting: the forward door draws the pool by
        every spark that leaves it (member credits + skim
        legs); the reverse door restores it by the sparks
        paid in minus the skim those conversions routed to
        the territory."""
        now = now if now is not None else time.time()
        wk = week_key(now)
        fwd = skim_fwd = rev_in = skim_rev = 0
        used_fwd = used_rev = 0
        for e in self.economy._ledger(group_id):
            if e.kind != "convert" or week_key(e.ts) != wk:
                continue
            side = (e.ref or "").rsplit(":", 1)[-1]
            if e.member == "" and side == "skim" and e.amount > 0:
                skim_fwd += e.amount
            elif e.member == "" and side == "skimout" and e.amount > 0:
                skim_rev += e.amount
            elif e.amount > 0:
                fwd += e.amount
                if member and e.member == member:
                    used_fwd += e.amount
            elif e.amount < 0 and side == "out":
                rev_in += -e.amount
                if member and e.member == member:
                    used_rev += -e.amount
        drawn = fwd + skim_fwd - max(0, rev_in - skim_rev)
        capacity = max(0, int(cfg.get("pool_sparks") or 0))
        return {
            "week": wk,
            "capacity": capacity,
            "drawn": max(0, drawn),
            "remaining": max(0, capacity - drawn),
            "issued": fwd,
            "skimmed": skim_fwd + skim_rev,
            "returned": rev_in,
            "used_fwd": used_fwd,
            "used_rev": used_rev,
            "resets_at": next_week_start(now),
        }

    def quote(self, group_id: str, cfg: dict[str, Any], *,
              member: str = "", level: int = 1,
              mastery_steps: int = 0, gang_rank: int = 0,
              skim_pct: int = 0,
              now: float | None = None) -> dict[str, Any]:
        """Everything a member sees BEFORE converting: the live
        rate both ways, the pool, their allowances, the skim in
        force.  ``skim_pct`` is the caller's resolved skim (the
        surface decides whether a power gang exists)."""
        state = self.week_state(
            group_id, cfg, member=member, now=now)
        rate = rate_for(cfg, state["remaining"], state["capacity"])
        allow = allowance_for(cfg, level=level,
                              mastery_steps=mastery_steps,
                              gang_rank=gang_rank)
        rev_allow = allow * max(1, int(cfg.get("reverse_mult") or 1))
        return {
            "enabled": bool(cfg.get("enabled", True)),
            "closed": state["capacity"] <= 0,
            "rate": rate,
            "reverse_rate_coins": reverse_coins(100, rate, cfg),
            "spread_bps": int(cfg.get("spread_bps") or 0),
            "pool": state,
            "allowance": allow,
            "allowance_left": max(0, allow - state["used_fwd"]),
            "reverse_allowance": rev_allow,
            "reverse_left": max(0, rev_allow - state["used_rev"]),
            "skim_pct": max(0, min(10, int(skim_pct))),
            "min_coins": min_coins_for_spark(rate),
            "week": state["week"],
            "resets_at": state["resets_at"],
        }


# ── gem purses: game 💎 ⇄ estate 💎 (B-1) ────────────────────────────────
#
# Two purses shared one name and one emoji with no conversion
# between them: game gems (SQLite ``game_gems``) could not buy
# premium-shelf items and estate gems (per-group JSON) could not
# enter the gem shop. This leg converts at a stated, configurable
# rate — 1 game gem = ``gem_rate`` estate gems forward; the
# reverse door pays the same rate minus ``gem_spread_bps``, so a
# round trip always loses (no arbitrage loop, same construction
# as the coins↔sparks spread). The weekly cap
# ``gem_max_per_week`` is 0 = unlimited by default; a group that
# sets it gets a stated cap, never a hidden one.
#
# Conversion is NOT a faucet: no gems are minted on either side
# — value moves between purses, both legs journaled (the game
# side in the game ledger as ``gems:gem_convert:*``, the estate
# side as kind ``convert`` in the estate gems ledger), so it
# deliberately does NOT go through the estate's
# ``credit_gems`` faucet gate (``GEM_SOURCES`` stays exactly the
# rent/season/governance/drop list). Refusal-before-spending:
# every check (enabled, positive, rate, source balance,
# destination >= 1, weekly cap) runs BEFORE anything moves, and
# a failed destination credit refunds the source debit.

def gem_forward_estate(game_gems: int, rate: int) -> int:
    """Estate gems 1 game gem buys forward (before any spread —
    the forward door pays the full stated rate)."""
    return max(0, int(game_gems)) * max(1, int(rate))


def gem_reverse_game(estate_gems: int, rate: int,
                     cfg: dict[str, Any] | None = None) -> int:
    """Game gems N estate gems buy back: the same rate, minus
    the spread — the round trip's cost, floored toward the
    house so rounding dust can never mint."""
    spread = max(0, min(9_900, int((cfg or {}).get(
        "gem_spread_bps") or 0)))
    whole = max(0, int(estate_gems)) // max(1, int(rate))
    return whole * (10_000 - spread) // 10_000


def _gem_cfg(cfg: dict[str, Any] | None) -> dict[str, Any]:
    out = dict(GEM_EXCHANGE_DEFAULTS)
    out.update(cfg or {})
    return out


class GemExchange:
    """The gem leg: game gems ⇄ estate gems for one group.

    ``db`` is the games Database (the ``game_gems`` table);
    ``estate`` is the group's :class:`GroupRealEstate`. The
    game-gems purse belongs to a game profile, so every method
    takes both the group ``member`` id and the game
    ``player_key`` explicitly — the two ids are different
    namespaces and this class never guesses the mapping.
    """

    def __init__(self, db: Any, estate: Any) -> None:
        self.db = db
        self.estate = estate

    # ── reads ──
    def balances(self, group_id: str, member: str,
                 player_key: str) -> dict[str, int]:
        """Both purses, distinctly labelled keys included."""
        from ..games.economy import gem_balance
        return {
            "game": gem_balance(self.db, player_key),
            "estate": self.estate.gems_balance(group_id, member),
        }

    def weekly_used(self, group_id: str, member: str, *,
                    now: float | None = None) -> int:
        """Game gems converted by this member this ISO week
        (both directions, from the estate ``convert`` journal —
        the one ledger both legs write to)."""
        now = now if now is not None else time.time()
        wk = week_key(now)
        used = 0
        for row in self.estate._gems_ledger(group_id):
            if row.get("kind") != "convert":
                continue
            if row.get("member") != member:
                continue
            if week_key(float(row.get("ts") or 0)) != wk:
                continue
            # forward legs credit estate (+rate per game gem);
            # reverse legs debit estate (-rate per game gem
            # before the spread) — either way the game-gem
            # volume is |estate| // rate.
            rate = max(1, int(row.get("rate") or 1))
            used += abs(int(row.get("amount") or 0)) // rate
        return used

    def quote(self, group_id: str, member: str, player_key: str,
              cfg: dict[str, Any] | None = None, *,
              now: float | None = None) -> dict[str, Any]:
        """Everything a member sees BEFORE converting gems."""
        cfg = _gem_cfg(cfg)
        rate = max(1, int(cfg.get("gem_rate") or 10))
        cap = max(0, int(cfg.get("gem_max_per_week") or 0))
        bals = self.balances(group_id, member, player_key)
        used = self.weekly_used(group_id, member, now=now)
        return {
            "enabled": bool(cfg.get("gem_enabled", True)),
            "rate": rate,
            "spread_bps": int(cfg.get("gem_spread_bps") or 0),
            "game_gems": bals["game"],
            "estate_gems": bals["estate"],
            "forward": (f"1 game 💎 → {rate} estate 💎"),
            "reverse": (f"{rate} estate 💎 → "
                        f"{gem_reverse_game(rate, rate, cfg)} game 💎"),
            "cap_per_week": cap,  # 0 = unlimited
            "cap_left": None if cap == 0 else max(0, cap - used),
            "week": week_key(now if now is not None else time.time()),
        }

    # ── legs ──
    def _estate_convert_entry(self, group_id: str, member: str,
                              amount: int, rate: int, *,
                              direction: str,
                              now: float) -> None:
        rows = self.estate._gems_ledger(group_id)
        rows.append({
            "id": "gem_" + new_short_id(), "member": member,
            "kind": "convert", "amount": int(amount),
            "reason": f"gem convert {direction}",
            "ref": f"gem_convert:{direction}", "ts": now,
            "rate": int(rate)})
        self.estate._save_gems(group_id, rows)

    def convert_game_to_estate(
            self, group_id: str, member: str, player_key: str,
            game_gems: int, cfg: dict[str, Any] | None = None, *,
            now: float | None = None) -> dict[str, Any]:
        """Game 💎 → estate 💎. Refuses whole before moving
        anything: disabled, non-positive, too small to buy one
        estate gem, insufficient game gems, or the weekly cap.
        On success returns the new balances on both sides."""
        from ..games.economy import gem_balance, grant_gems, spend_gems
        cfg = _gem_cfg(cfg)
        now = now if now is not None else time.time()
        amount = int(game_gems)
        if not cfg.get("gem_enabled", True):
            return {"ok": False, "error": "gem exchange is off here."}
        if amount <= 0:
            return {"ok": False, "error": "convert a positive number of gems."}
        rate = max(1, int(cfg.get("gem_rate") or 10))
        estate_out = gem_forward_estate(amount, rate)
        if estate_out < 1:
            return {"ok": False,
                    "error": "too small — that buys no estate gems."}
        if gem_balance(self.db, player_key) < amount:
            return {"ok": False,
                    "error": (f"you have "
                              f"{gem_balance(self.db, player_key)} game 💎 — "
                              f"not {amount}.")}
        cap = max(0, int(cfg.get("gem_max_per_week") or 0))
        if cap and self.weekly_used(group_id, member, now=now) + amount > cap:
            return {"ok": False,
                    "error": (f"weekly gem cap is {cap} — "
                              f"that would exceed it.")}
        if not spend_gems(self.db, player_key, amount,
                          reason="gem_convert:game_to_estate"):
            return {"ok": False,
                    "error": "couldn't spend your game gems — nothing moved."}
        try:
            self._estate_convert_entry(
                group_id, member, estate_out, rate,
                direction="game_to_estate", now=now)
        except Exception as exc:  # noqa: BLE001 - refund, never lose gems
            grant_gems(self.db, player_key, amount,
                       reason="gem_convert:refund")
            return {"ok": False,
                    "error": f"estate credit failed ({exc}) — refunded."}
        from ..games.economy import record_ledger
        record_ledger(self.db, player_key, "sink", amount,
                      "gems:gem_convert:game_to_estate")
        bals = self.balances(group_id, member, player_key)
        return {"ok": True, "direction": "game_to_estate",
                "game_spent": amount, "estate_credited": estate_out,
                "rate": rate, "game_gems": bals["game"],
                "estate_gems": bals["estate"]}

    def convert_estate_to_game(
            self, group_id: str, member: str, player_key: str,
            estate_gems: int, cfg: dict[str, Any] | None = None, *,
            now: float | None = None) -> dict[str, Any]:
        """Estate 💎 → game 💎, at the same rate minus the spread.
        Refuses whole before moving anything; a failed game-side
        credit refunds the estate debit via the estate's own
        ``refund_gems`` (its documented purpose: reverse a spend
        the same operation just made)."""
        from ..games.economy import gem_balance, grant_gems
        cfg = _gem_cfg(cfg)
        now = now if now is not None else time.time()
        amount = int(estate_gems)
        if not cfg.get("gem_enabled", True):
            return {"ok": False, "error": "gem exchange is off here."}
        if amount <= 0:
            return {"ok": False, "error": "convert a positive number of gems."}
        rate = max(1, int(cfg.get("gem_rate") or 10))
        game_out = gem_reverse_game(amount, rate, cfg)
        if game_out < 1:
            return {"ok": False,
                    "error": (f"that buys no game gems — {rate} estate 💎 "
                              f"is the minimum for one, before the spread.")}
        if self.estate.gems_balance(group_id, member) < amount:
            return {"ok": False,
                    "error": (f"you have "
                              f"{self.estate.gems_balance(group_id, member)} "
                              f"estate 💎 — not {amount}.")}
        cap = max(0, int(cfg.get("gem_max_per_week") or 0))
        if cap and (self.weekly_used(group_id, member, now=now)
                    + amount // rate > cap):
            return {"ok": False,
                    "error": (f"weekly gem cap is {cap} — "
                              f"that would exceed it.")}
        spent = self.estate._spend_gems(
            group_id, member, amount, kind="convert",
            reason="gem convert estate_to_game", now=now)
        if spent is None:
            return {"ok": False,
                    "error": "couldn't spend your estate gems — nothing moved."}
        try:
            grant_gems(self.db, player_key, game_out,
                       reason="gem_convert:estate_to_game")
        except Exception as exc:  # noqa: BLE001 - refund, never lose gems
            self.estate.refund_gems(
                group_id, member, amount,
                reason="gem convert refund: game credit failed", now=now)
            return {"ok": False,
                    "error": f"game credit failed ({exc}) — refunded."}
        from ..games.economy import record_ledger
        record_ledger(self.db, player_key, "source", game_out,
                      "gems:gem_convert:estate_to_game")
        # The reverse leg's estate journal: the _spend_gems entry
        # above recorded the debit but carries no rate — stamp it
        # so the weekly cap reads the leg back in game gems, not
        # in estate gems.
        try:
            rows = self.estate._gems_ledger(group_id)
            for row in reversed(rows):
                if (row.get("kind") == "convert"
                        and row.get("member") == member
                        and int(row.get("amount") or 0) == -amount
                        and not row.get("rate")):
                    row["rate"] = rate
                    break
            else:
                rows = rows  # no matching leg: nothing to stamp
            self.estate._save_gems(group_id, rows)
        except Exception:  # noqa: BLE001 - cap accounting, never the trade
            pass
        bals = self.balances(group_id, member, player_key)
        return {"ok": True, "direction": "estate_to_game",
                "estate_spent": amount, "game_credited": game_out,
                "rate": rate, "game_gems": bals["game"],
                "estate_gems": bals["estate"]}


def render_gem_purses(db: Any, estate: Any, group_id: str,
                      member: str, player_key: str) -> str:
    """Both gem purses on one card, each distinctly labelled —
    the render every surface that shows gems should use, so the
    two purses never again read as one currency."""
    from ..games.economy import gem_balance
    game = gem_balance(db, player_key)
    est = estate.gems_balance(group_id, member)
    return (f"💎 your gems — game 💎: {game} (gem shop, achievements, "
            f"raids) · estate 💎: {est} (premium shelf, property)\n"
            f"convert: 1 game 💎 → {GEM_EXCHANGE_DEFAULTS['gem_rate']} "
            f"estate 💎 (reverse pays the same rate minus the spread).")
