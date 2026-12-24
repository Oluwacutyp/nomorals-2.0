"""Dice table: the real game behind ``arena_dice``.

The Rich List card declared this intent and its Dice button
opened the casino floor labelled declared-only; this module is
the leaf that button now lands on.  One primary, public-first,
menu-opening, per-tenant (your group's own world):

* **The game** — two dice (2d6).  Picks: ``high`` (total
  8-12), ``low`` (2-6), ``seven`` (exactly 7), ``doubles``,
  or ``total <2-12>`` for an exact total.  Every price is
  computed in code from the 36 equally likely outcomes with a
  disclosed house edge, floored to cents — the rules text
  prints each pick's exact probability, payout multiple and
  resulting RTP, never a marketing number.  The casino's
  secret win window adds its disclosed +10% payout bonus here
  too (same window, same commitment; timing secret, terms
  published in the dice rules).
* **One economy, conserved** — the table composes the casino
  department: same house bankroll (max payout capped against
  it, so every advertised win is payable), same member-set
  daily wager/loss caps and self-exclusion, same stats book,
  same canonical group ledger through the casino's ledger
  seam.  A roll debits the stake and credits the payout under
  derived op ids (``<op>:stake`` / ``<op>:payout``); member
  delta + house delta is zero per settled roll, and a failed
  credit leg queues as a pending payout (conserved in the
  queue) instead of vanishing or minting.  No second money
  supply, no second purse.
* **Exactly once, multi-tenant** — rolls run through the
  casino's per-tenant receipt book: a redelivered message id
  replays the receipt and moves nothing; the same op id in
  another tenant is that tenant's own roll.  Refusals
  (insufficient funds, caps, exclusion, house cap, revealed
  epoch) happen before any debit and never reveal the dice.
* **Fair RNG audit** — the casino's commit-reveal epoch law:
  the daily seed hash is publishable before play
  (``arena_dice audit``), each roll consumes one monotone
  nonce, the two dice are blocks 0 and 1 of
  ``HMAC(epoch_seed, tenant|member|dice|nonce|block)``, and
  after the day the seed reveals (``arena_dice reveal
  <epoch>``) so anyone can recompute every roll with
  :func:`verify_dice`.  Play in a revealed epoch is refused.
* **Buttons** — the home/roll replies carry stake buttons
  (High/Low/Seven/Doubles), rules, audit, casino floor and
  Rich List from one action model; the hub renders WA
  buttons/list + TG keyboard + numbered text and binds the
  session to tenant+member.  Stake taps are session-bound
  money taps: after the session expires the same button id
  lands on the dice leaf with fresh buttons and moves no
  money (departments law).

Fake legs only in tests (injected ledger / internal cash);
nothing here sends.  Live tap proof on WA/TG remains owed and
parity says so.  Domain naming only: dice table.
"""
from __future__ import annotations

import hashlib
import math
import time
from typing import Any, Sequence

__all__ = [
    "DICE_COMMAND_INTENTS", "DICE_KINDS", "DICE_VERBS",
    "DICE_MENU_KINDS", "DICE_EDGE_PCT", "DICE_PICKS",
    "catalog_entries", "control_entries", "parity_cells",
    "dice_integrator_bundle", "parse_dice_args",
    "dice_price", "dice_prices", "pick_wins", "verify_dice",
    "DiceTable",
]

DAY = 86400
#: Disclosed house edge baked into every price (before the
#: cent-floor, whose effect the rules table also prints).
DICE_EDGE_PCT = 3.0
#: Secret-window payout bonus, the casino window's odds leg.
WINDOW_PAYOUT_BONUS_PCT = 10.0

#: pick -> winning outcome count out of 36 (exact, by
#: enumeration in dice_prices; pinned here for the rules text).
_TOTAL_COUNTS = {2: 1, 3: 2, 4: 3, 5: 4, 6: 5, 7: 6, 8: 5,
                 9: 4, 10: 3, 11: 2, 12: 1}
DICE_PICKS: tuple[str, ...] = ("high", "low", "seven", "doubles")
_PICK_COUNTS = {"high": 15, "low": 15, "seven": 6, "doubles": 6}
_PICK_LABELS = {
    "high": "High (8-12)", "low": "Low (2-6)",
    "seven": "Exactly 7", "doubles": "Doubles"}

DICE_COMMAND_INTENTS: tuple[dict[str, Any], ...] = (
    {"name": "arena_dice", "verb": "dice",
     "aliases": ["dice_table"],
     "args": "[high|low|seven|doubles <stake>|"
             "total <2-12> <stake>|rules|audit]",
     "phase": "24/7", "menu": "dice_home",
     "blurb": "Dice table: two-dice picks (high/low/seven/"
              "doubles/exact total) at disclosed-edge prices, "
              "fair-RNG audit, stake buttons",
     "department": "arena-casino", "kind": "dice"},
)
DICE_KINDS: tuple[str, ...] = tuple(
    e["name"] for e in DICE_COMMAND_INTENTS)
DICE_VERBS: tuple[str, ...] = tuple(
    e["verb"] for e in DICE_COMMAND_INTENTS)
DICE_MENU_KINDS: frozenset[str] = frozenset(DICE_KINDS)
assert DICE_KINDS == ("arena_dice",)


def catalog_entries() -> list[dict[str, Any]]:
    """The dice primary as integrator catalog data, same shape
    as ``departments.department_catalog_entries``."""
    return [{
        **e, "aliases": list(e["aliases"]),
        "usage": f"/{e['name']} {e['args']}".strip(),
        "verb_usage": f"/arena {e['verb']} {e['args']}".strip(),
        "example": f"/arena {e['verb']}",
        "handler": "nomorals.arena.departments."
                   "DepartmentHub.dispatch",
        "scope": "group", "admin_only": False,
        "mutating": True, "menu_opening": True,
    } for e in DICE_COMMAND_INTENTS]


def control_entries() -> list[dict[str, Any]]:
    return [{
        "kind": e["name"], "control_arity": (0, None),
        "public": True, "admin": False,
        "help": {
            "what": e["blurb"] + ". Casino department, "
                    "per-tenant (your group's own world); "
                    "sparks on the canonical group ledger, "
                    "house edge disclosed, fair-RNG "
                    "commit-reveal audit, buttons + numbered "
                    "text always ride.",
            "usage": f"/{e['name']} {e['args']} · "
                     f"/arena {e['verb']} {e['args']}",
            "example": f"/arena {e['verb']} high 50",
            "related": "/arena_dice · /arena_casino · "
                       "/arena_rich_list_card"},
        "short": f"{e['blurb']} — /{e['name']}"}
        for e in DICE_COMMAND_INTENTS]


def parity_cells() -> list[dict[str, Any]]:
    """Kind x surface, no live-proof claims: buttons are
    code-rendered (``degraded`` on WA/TG) until a real tap is
    probed; numbered text works everywhere."""
    return [{
        "kind": "arena_dice", "surface": surface,
        "status": "works" if surface == "numbered"
                  else "degraded",
        "note": ("numbered picks + stake buttons as numbers"
                 if surface == "numbered" else
                 "dice buttons rendered; live tap not yet "
                 "probed")}
        for surface in ("whatsapp", "telegram", "numbered")]


def dice_integrator_bundle() -> dict[str, Any]:
    return {"catalog": catalog_entries(),
            "control": control_entries(),
            "parity": parity_cells(),
            "prices": dice_prices(),
            "fake_legs": True,
            "live_proof": "owed: dice button taps on WA/TG "
                          "with Stephanie"}


# ── prices (exact, from the 36 outcomes) ─────────────────────

def _win_count(pick: str) -> int:
    if pick in _PICK_COUNTS:
        return _PICK_COUNTS[pick]
    if pick.startswith("total:"):
        return _TOTAL_COUNTS[int(pick.split(":", 1)[1])]
    raise ValueError(f"unknown dice pick {pick!r}")


def dice_price(pick: str) -> dict[str, Any]:
    """Exact price for one pick: probability from the 36
    outcomes, gross payout multiple (stake included) at the
    disclosed edge floored to cents, and the RTP that floor
    actually yields."""
    count = _win_count(pick)
    prob = count / 36.0
    fair = 36.0 / count
    mult = math.floor(fair * (1 - DICE_EDGE_PCT / 100.0)
                      * 100) / 100.0
    return {"pick": pick, "win_outcomes": count,
            "prob_pct": round(prob * 100, 2),
            "fair_mult": round(fair, 4), "payout_mult": mult,
            "rtp_pct": round(prob * mult * 100, 2),
            "house_edge_pct": round(100 - prob * mult * 100, 2)}


def dice_prices() -> list[dict[str, Any]]:
    rows = [dice_price(p) for p in DICE_PICKS]
    rows += [dice_price(f"total:{n}") for n in range(2, 13)]
    return rows


def pick_wins(pick: str, dice: Sequence[int]) -> bool:
    total = sum(dice)
    if pick == "high":
        return total >= 8
    if pick == "low":
        return total <= 6
    if pick == "seven":
        return total == 7
    if pick == "doubles":
        return len(dice) == 2 and dice[0] == dice[1]
    if pick.startswith("total:"):
        return total == int(pick.split(":", 1)[1])
    raise ValueError(f"unknown dice pick {pick!r}")


def pick_label(pick: str) -> str:
    if pick in _PICK_LABELS:
        return _PICK_LABELS[pick]
    return f"Total {pick.split(':', 1)[1]}"


def verify_dice(seed: str, tenant: str, member: str,
                nonce: int) -> list[int]:
    """Recompute a roll's two dice from a revealed epoch seed.
    Pure: any auditor can run this without the engine (the
    casino's ``verify_roll`` is the one uniform law)."""
    from .casino import CasinoEngine
    return [1 + int(CasinoEngine.verify_roll(
                seed, tenant, member, "dice", nonce, block) * 6)
            for block in (0, 1)]


# ── argument parsing ─────────────────────────────────────────

def parse_dice_args(argv: Sequence[str]) -> dict[str, Any]:
    """Dice argv -> {action, pick, stake, epoch, unknown}.

    Unknown words are named so the caller answers usage in
    words — never a silent drop, never a guessed stake."""
    words = [str(a).strip() for a in (argv or [])
             if str(a).strip()]
    out: dict[str, Any] = {"action": "home", "pick": "",
                           "stake": None, "epoch": None,
                           "unknown": []}
    if not words:
        return out
    head = words[0].lower()
    rest = words[1:]
    if head in ("home", "menu", "table"):
        out["unknown"] = rest
    elif head in ("rules", "odds", "prices"):
        out.update(action="rules", unknown=rest)
    elif head in ("audit", "fair", "commitment"):
        out.update(action="audit", unknown=rest)
    elif head == "stats":
        out.update(action="stats", unknown=rest)
    elif head == "reveal":
        out["action"] = "reveal"
        if len(rest) == 1 and rest[0].isdigit():
            out["epoch"] = int(rest[0])
        else:
            out["unknown"] = rest or ["<epoch>"]
    elif head == "roll":
        sub = parse_dice_args(rest)
        if sub["action"] == "roll":
            return sub
        out["unknown"] = words
    elif head in DICE_PICKS:
        out.update(action="roll", pick=head)
        if len(rest) == 1:
            out["stake"] = rest[0]
        else:
            out["unknown"] = rest or ["<stake>"]
    elif head == "total":
        if len(rest) == 2 and rest[0].isdigit() \
                and 2 <= int(rest[0]) <= 12:
            out.update(action="roll",
                       pick=f"total:{int(rest[0])}",
                       stake=rest[1])
        else:
            out["unknown"] = words
    else:
        out["unknown"] = words
    return out


def dice_actions(stake: int = 50) -> list[dict[str, Any]]:
    """Hub menu actions under a dice reply: stake taps for the
    four named picks, then rules/audit/floor/Rich List.  Every
    tap lands on a routed primary; stake ids are session-bound
    money taps (departments law)."""
    actions = [{
        "id": f"dice_{pick}_{stake}",
        "label": f"🎲 {pick_label(pick)} · {stake}",
        "command": "arena_dice", "args": f"{pick} {stake}",
        "handler": "command"} for pick in DICE_PICKS]
    actions += [
        {"id": "dice_rules", "label": "📜 Dice rules & prices",
         "command": "arena_dice", "args": "rules",
         "handler": "command"},
        {"id": "dice_audit", "label": "🔎 Fair-RNG audit",
         "command": "arena_dice", "args": "audit",
         "handler": "command"},
        {"id": "casino", "label": "🎰 Casino floor",
         "command": "arena_casino", "args": "",
         "handler": "command"},
        {"id": "rich_list_card", "label": "💰 Rich List card",
         "command": "arena_rich_list_card", "args": "",
         "handler": "command"},
    ]
    return actions[:10]


# ── the table (composes the casino department) ───────────────

_FACES = ("⚀", "⚁", "⚂", "⚃", "⚄", "⚅")


class DiceTable:
    """One dice table over the tenant casino.  The casino owns
    state, receipts, house, limits and the RNG epoch; the
    table owns picks, prices and settlement order (refuse
    before debit, consume the nonce only on a paid stake)."""

    def __init__(self, casino: Any) -> None:
        self.casino = casino

    # -- reads -------------------------------------------------
    def home(self, tenant, member, *, now=None):
        moment = float(now if now is not None else time.time())
        casino = self.casino
        with casino._lock:
            state = casino._state(tenant)
            cfg = casino._cfg(state)
            balance = casino.balance(tenant, member)
            house = int(state["house"])
            commitment = casino.commitment(tenant, now=moment)
            excluded = float(
                state["excluded_until"].get(member, 0)) > moment
        lines = [
            "🎲 Dice table — two dice, pick your side",
            f"Balance {cfg['currency']}{balance:,} · "
            f"house {cfg['currency']}{house:,} · bets "
            f"{cfg['min_bet']}-{cfg['max_bet']} "
            f"{cfg['currency']}",
        ]
        for pick in DICE_PICKS:
            price = dice_price(pick)
            lines.append(
                f"• {pick_label(pick)} — pays "
                f"x{price['payout_mult']:.2f} "
                f"({price['prob_pct']}% · RTP "
                f"{price['rtp_pct']}%)")
        lines.append(
            "• Exact total 2-12 — /arena dice total <n> "
            "<stake> (prices in rules)")
        lines.append(
            f"House edge {DICE_EDGE_PCT}% disclosed, baked "
            "into every price; fair-RNG seed committed "
            f"({commitment['seed_commitment'][:12]}…, epoch "
            f"{commitment['epoch']}) — /arena dice audit")
        if excluded:
            lines.append("⛔ You are self-excluded from the "
                         "casino; dice stays closed until it "
                         "lifts.")
        if house <= 0:
            lines.append("🏦 The house bankroll is empty — "
                         "rolls refuse until a group admin "
                         "funds it (/arena casino fund_house "
                         "<amount>), so no win is ever "
                         "advertised unpaid.")
        return {"ok": True, "view": "dice_home",
                "balance": balance, "house": house,
                "min_bet": cfg["min_bet"],
                "max_bet": cfg["max_bet"],
                "currency": cfg["currency"],
                "prices": [dice_price(p) for p in DICE_PICKS],
                "commitment": commitment,
                "self_excluded": excluded,
                "text": "\n".join(lines),
                "actions": dice_actions()}

    def rules(self, tenant, *, now=None):
        moment = float(now if now is not None else time.time())
        casino = self.casino
        with casino._lock:
            cfg = casino._cfg(casino._state(tenant))
        lines = [
            "🎲 Dice rules — every price from the 36 outcomes, "
            "edge disclosed",
            f"House edge {DICE_EDGE_PCT}% baked in, payout "
            "multiple floored to cents (the floor is part of "
            "the edge and the RTP below already counts it).",
        ]
        for pick in DICE_PICKS:
            price = dice_price(pick)
            lines.append(
                f"• {pick_label(pick)}: {price['win_outcomes']}"
                f"/36 ({price['prob_pct']}%) pays "
                f"x{price['payout_mult']:.2f} · RTP "
                f"{price['rtp_pct']}%")
        totals = " · ".join(
            f"{n}:x{dice_price(f'total:{n}')['payout_mult']:.2f}"
            for n in range(2, 13))
        lines.append(f"• Exact total pays — {totals}")
        lines.append(
            "Secret win window: the casino's one hidden "
            "60-120 min daily window adds "
            f"+{WINDOW_PAYOUT_BONUS_PCT:.0f}% to dice payouts "
            "too; timing secret, schedule hash-committed each "
            "day and revealed after.")
        lines.append(
            "Fair RNG: daily seed hash committed before play "
            "(/arena dice audit), revealed next day; every "
            "roll recomputable from epoch/member/nonce.")
        lines.append(
            f"Bets {cfg['min_bet']}-{cfg['max_bet']} "
            f"{cfg['currency']}; max payout capped against "
            "the house bankroll. Your casino daily caps and "
            "self-exclusion apply here. In-game sparks only.")
        return {"ok": True, "view": "dice_rules",
                "prices": dice_prices(),
                "edge_pct": DICE_EDGE_PCT,
                "text": "\n".join(lines),
                "actions": dice_actions()}

    def audit(self, tenant, member, *, now=None, limit=10):
        moment = float(now if now is not None else time.time())
        casino = self.casino
        commitment = casino.commitment(tenant, now=moment)
        with casino._lock:
            state = casino._state(tenant)
            rolls = [dict(r) for r in state["rolls"]
                     if r.get("game") == "dice"][-limit:]
            revealed = list(state["revealed_epochs"])
        lines = [
            "🔎 Dice fair-RNG audit",
            f"Epoch {commitment['epoch']} seed commitment "
            f"{commitment['seed_commitment']}",
            "Each roll: dice = blocks 0/1 of HMAC(epoch_seed, "
            "tenant|member|dice|nonce|block), face = "
            "1+floor(u*6). After the day, /arena dice reveal "
            "<epoch> publishes the seed and every roll "
            "recomputes exactly.",
        ]
        if rolls:
            lines.append("Recent dice rolls:")
            for roll in rolls:
                outcome = roll.get("outcome") or {}
                dice = outcome.get("dice") or []
                lines.append(
                    f"• epoch {roll['epoch']} nonce "
                    f"{roll['nonce']} {outcome.get('pick', '')} "
                    f"rolled {dice} stake {roll['stake']} "
                    f"payout {roll['payout']}")
        else:
            lines.append("No dice rolls yet this tenant.")
        if revealed:
            lines.append(f"Revealed epochs: {revealed}")
        return {"ok": True, "view": "dice_audit",
                "commitment": commitment, "rolls": rolls,
                "revealed_epochs": revealed,
                "text": "\n".join(lines),
                "actions": dice_actions()}

    # -- the roll ----------------------------------------------
    def roll(self, tenant, member, pick, stake, *, now=None,
             op_id=""):
        casino = self.casino
        price = dice_price(pick)  # ValueError on a bad pick

        def fn(state, cfg, moment, base_op):
            epoch = int(moment // DAY)
            if epoch in state["revealed_epochs"]:
                from .casino import _Refuse
                raise _Refuse(
                    "epoch_revealed",
                    detail="that day's seed is public; play "
                           "is closed for it")
            window = casino._window_active(tenant, moment)
            mult = price["payout_mult"] * (
                1 + WINDOW_PAYOUT_BONUS_PCT / 100.0
                if window else 1.0)
            potential = int(stake * mult)
            # every refusal before money moves; the dice are
            # derived from the peeked nonce and a refused roll
            # consumes nothing and reveals nothing
            casino._check_playable(
                state, cfg, member, stake, moment,
                max_payout=potential)
            nonce = state["nonce"] + 1
            dice = [1 + int(casino._roll_u(
                        tenant, epoch, member, "dice", nonce,
                        block) * 6)
                    for block in (0, 1)]
            casino._debit(state, member, stake,
                          base_op + ":stake",
                          f"dice stake {pick}")
            nonce = casino._next_nonce(state, epoch)
            won = pick_wins(pick, dice)
            payout = potential if won else 0
            paid = casino._credit(
                state, member, payout, base_op + ":payout",
                f"dice payout {pick}", moment)
            casino._settle_stats(state, member, stake, payout,
                                 moment)
            entry = casino._record_roll(
                state, epoch=epoch, member=member, game="dice",
                nonce=nonce,
                outcome={"dice": dice, "total": sum(dice),
                         "pick": pick, "won": won},
                stake=stake, payout=payout, now=moment,
                window=window)
            faces = " ".join(_FACES[d - 1] for d in dice)
            net = payout - stake
            text = (
                f"🎲 {faces} {dice[0]}+{dice[1]}="
                f"{sum(dice)} — {pick_label(pick)} "
                + (f"wins x{price['payout_mult']:.2f}"
                   + (f" +{WINDOW_PAYOUT_BONUS_PCT:.0f}% "
                      "secret window" if window else "")
                   + f": payout {payout} (net {net:+})"
                   if won else
                   f"loses: stake {stake} to the house")
                + f"\nBalance {cfg['currency']}"
                  f"{casino.balance(tenant, member):,} · "
                  f"epoch {epoch} nonce {nonce} · seed "
                  f"committed {entry['seed_commitment'][:12]}…"
                + ("\n⏳ Payout queued (credit leg pending) — "
                   "it settles exactly once on retry."
                   if payout and not paid else ""))
            return {"ok": True, "game": "dice", "pick": pick,
                    "dice": dice, "total": sum(dice),
                    "won": won, "stake": stake,
                    "payout": payout, "net": net,
                    "payout_mult": price["payout_mult"],
                    "rtp_pct": price["rtp_pct"],
                    "secret_window": window,
                    "payout_pending": bool(payout and not paid),
                    "balance": casino.balance(tenant, member),
                    "house": int(state["house"]),
                    "epoch": epoch, "nonce": nonce,
                    "audit": entry, "text": text,
                    "actions": dice_actions(stake)}
        return casino._run(tenant, op_id, now, fn)
