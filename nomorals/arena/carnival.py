"""Arena carnival: the generated seasonal fair members can walk.

The festival calendar (``festival.py``) names the month and the
championship (``tournament.py``) fills a bracket, but until now
the fair itself could not be entered: no stalls to browse, no
games of skill and nerve to play, no acts to cheer, no crowd
whose choices bend the night.  This department is that living
fairground, composed with the departments around it:

* **Generated, never a preset fair.**  Each tenant edition
  composes its own carnival from seeded slots: a seasonal theme
  from the month, a name novelty-checked against the tenant's
  own history, a venue district from the generated world map,
  the month's generated festival as its frame, a weather line
  per slot, stalls (kind x ware x keeper x charm), games
  (form x keeper style x stake band), rival stage acts per
  slot, a generated fairground quest and a finale twist.  A
  saga brief, when the integrator passes one, bends the finale.
  Same tenant + edition reproduces the same fair on every
  surface; a different tenant walks a different fair.
* **Choices bend outcomes.**  A stall charm (luck / score /
  shield) changes the next games; each game is played bold,
  steady or clever against a keeper whose style rotates every
  slot (hinted by trait, never printed); cheering and tipping
  a rival act genuinely moves which act takes the slot and the
  encore crown; the crowd mood, fed by cheers, tips and wins,
  shifts every game's odds a little.  Outcomes are
  deterministic per play (replay reproduces them), so a retry
  can never reroll a loss into a win.
* **A conserved fairground economy.**  Pass fees and game
  stakes flow member -> ``carnival:escrow`` prize pool; the
  sponsor seed is treasury-first (minted remainder labelled
  ``fake`` unbound, never minted bound); stall takings and
  stage tips flow member -> treasury (keepers and performers
  are in-world); game prizes, the quest bonus, finale shares
  and cancellation refunds flow escrow -> member, exact to
  the spark (``allocate_exact``), with the finale remainder
  to treasury.  ``minted - burned`` always equals wallets +
  treasury + escrow (:meth:`CarnivalGrounds.audit_conservation`),
  and every result carries its pure ledger ``legs`` for the
  integrator.  Bound via :meth:`CarnivalGrounds.bind_economy`,
  every leg rides the canonical group ledger under a
  deterministic ``arena:carnival:`` op id, exactly once.
* **Anti-farm by construction.**  A pass gates play; plays are
  capped per edition, per game and per slot; winnings are
  capped per member per edition and diminish as wins stack;
  prizes can never exceed the pool that actually holds them;
  cheers are once per slot, tips capped per slot, the quest
  claims once.  Farming the fair is bounded, disclosed work,
  never an open tap.
* **It learns.**  Plays, wins, stall sell-through, act cheers
  and approach records persist per tenant and bend the next
  edition: popular forms are weighted up (with an exploration
  floor so the fair never freezes), keeper difficulty drifts
  toward a target win rate in bounded steps, and stall price
  bands follow demand within hard clamps.  The learning
  snapshot used is printed in the edition spec, so the bend
  is auditable, never a vibe.
* **Buttons everywhere, public-first.**  Every reply carries a
  WhatsApp render, a Telegram keyboard and a numbered fallback
  from the one menu model, with dynamic actions (buy a pass,
  visit a named stall, pick a game then an approach, cheer a
  named act).  Any member of any group may view, enter and
  play; only group owner/admin may force a slot or cancel
  (with refunds).  Display names are phone/JID-redacted and
  member keys never appear in a reply or view.

Nothing here sends or touches the network; transitions emit
news/saga hooks for the integrator to publish.
"""
from __future__ import annotations

import copy
import hashlib
import random
import time
from datetime import datetime, timezone
from typing import Any

from ..community.group_economy import canonical_member_key
from .empire import format_big, redact_phones, safe_name
from .festival import generate_festival_month, generate_world_map
from .menus import Menu, MenuAction, render_numbered, \
    render_telegram, render_whatsapp
from .tournament import allocate_exact

__all__ = [
    "CarnivalError", "CarnivalGrounds", "APPROACHES",
    "CARNIVAL_COMMAND_INTENTS", "declared_carnival_commands",
    "resolve_carnival_policy", "generate_carnival",
    "learning_weights", "catalog_entries", "control_entries",
    "parity_cells", "carnival_integrator_bundle",
    "audit_carnival",
]

#: How a game is played.  bold beats steady, steady beats
#: clever, clever beats bold -- against the keeper's rotating
#: style, so the right answer moves with the slot.
APPROACHES = ("bold", "steady", "clever")
_BEATS = {"bold": "steady", "steady": "clever",
          "clever": "bold"}
# approach -> (base win bps, prize x100 of stake, score points)
_APPROACH_TABLE = {
    "steady": (5200, 150, 12),
    "clever": (4500, 200, 20),
    "bold": (3400, 280, 30),
}

CARNIVAL_COMMAND_INTENTS: tuple[dict[str, Any], ...] = (
    {"name": "arena_carnival", "aliases": ["carnival", "fair"],
     "args": "", "phase": "any", "menu": "carnival",
     "blurb": "This edition's generated carnival: stalls, "
              "games, stage acts, pool, your pass and score"},
    {"name": "arena_carnival_pass", "aliases": ["fair_pass"],
     "args": "", "phase": "any", "menu": "carnival",
     "blurb": "Buy a carnival pass (fee to the prize pool)"},
    {"name": "arena_carnival_stalls", "aliases": ["fair_stalls"],
     "args": "[stall]", "phase": "any", "menu": "carnival",
     "blurb": "Browse the stalls, or buy a named stall's ware"},
    {"name": "arena_carnival_games", "aliases": ["fair_games"],
     "args": "[game] [bold|steady|clever]", "phase": "any",
     "menu": "carnival",
     "blurb": "Play a fairground game your way"},
    {"name": "arena_carnival_shows", "aliases": ["fair_shows"],
     "args": "[act]", "phase": "any", "menu": "carnival",
     "blurb": "Cheer (and tip) a rival stage act this slot"},
    {"name": "arena_carnival_quest", "aliases": ["fair_quest"],
     "args": "", "phase": "any", "menu": "carnival",
     "blurb": "The generated fairground quest and its bonus"},
    {"name": "arena_carnival_board", "aliases": ["fair_board"],
     "args": "", "phase": "any", "menu": "carnival",
     "blurb": "Carnival scoreboard and past editions"},
    {"name": "arena_carnival_advance",
     "aliases": ["fair_advance"], "args": "[force|cancel]",
     "phase": "any", "menu": "carnival",
     "blurb": "Run due slots (owner/admin may force/cancel)"},
)


def declared_carnival_commands() -> list[dict[str, Any]]:
    return [dict(c) for c in CARNIVAL_COMMAND_INTENTS]


class CarnivalError(ValueError):
    """Refused loudly, never silently defaulted."""


# ── policy ────────────────────────────────────────────────────────

_DEFAULT_POLICY = {
    "pass_fee": 300,            # sparks, member -> prize pool
    "sponsor_seed": 8_000,      # capped sponsor leg to pool
    "stall_count": 6,           # 4..8
    "game_count": 5,            # 3..6
    "duration_hours": 72.0,     # one edition
    "slot_hours": 12.0,         # stage slot cadence
    "rest_hours": 24.0,         # between editions
    "base_stake": 100,          # game stake band centre
    "quest_bonus": 600,         # capped, paid from pool
    "finale_share_bps": 8_000,  # of remaining pool to scorers
    "max_plays_per_edition": 30,
    "max_plays_per_game": 8,
    "max_plays_per_slot": 6,
    "max_earned_per_edition": 20_000,
    "min_tip": 10,
    "max_tip_per_slot": 2_000,
    "default_tip": 100,
    "npc_roster": 28,
}


def resolve_carnival_policy(
        cfg: dict[str, Any] | None) -> dict[str, Any]:
    """Tenant carnival policy, clamped: config tunes, never
    breaks the pool, the caps or the cadence."""
    raw = (cfg or {}).get("carnival") or {}
    if not isinstance(raw, dict):
        raw = {}
    pol = dict(_DEFAULT_POLICY)
    for key in pol:
        if key in raw:
            try:
                pol[key] = type(pol[key])(raw[key])
            except (TypeError, ValueError):
                pass
    pol["pass_fee"] = max(0, min(1_000_000, int(pol["pass_fee"])))
    pol["sponsor_seed"] = max(
        0, min(10_000_000, int(pol["sponsor_seed"])))
    pol["stall_count"] = max(4, min(8, int(pol["stall_count"])))
    pol["game_count"] = max(3, min(6, int(pol["game_count"])))
    for key in ("duration_hours", "slot_hours", "rest_hours"):
        pol[key] = max(0.05, min(24 * 30, float(pol[key])))
    pol["slot_hours"] = min(pol["slot_hours"],
                            pol["duration_hours"])
    pol["base_stake"] = max(1, min(100_000, int(pol["base_stake"])))
    pol["quest_bonus"] = max(0, min(1_000_000,
                                    int(pol["quest_bonus"])))
    pol["finale_share_bps"] = max(
        0, min(10_000, int(pol["finale_share_bps"])))
    for key in ("max_plays_per_edition", "max_plays_per_game",
                "max_plays_per_slot"):
        pol[key] = max(1, min(500, int(pol[key])))
    pol["max_plays_per_game"] = min(
        pol["max_plays_per_game"], pol["max_plays_per_edition"])
    pol["max_plays_per_slot"] = min(
        pol["max_plays_per_slot"], pol["max_plays_per_edition"])
    pol["max_earned_per_edition"] = max(
        0, min(100_000_000, int(pol["max_earned_per_edition"])))
    pol["min_tip"] = max(1, int(pol["min_tip"]))
    pol["max_tip_per_slot"] = max(
        pol["min_tip"], min(10_000_000,
                            int(pol["max_tip_per_slot"])))
    pol["default_tip"] = max(
        pol["min_tip"], min(pol["max_tip_per_slot"],
                            int(pol["default_tip"])))
    pol["npc_roster"] = max(12, min(64, int(pol["npc_roster"])))
    return pol


# ── generation banks (slots, never a preset fair) ────────────────

_SEASONS = {
    12: "winter", 1: "winter", 2: "winter",
    3: "spring", 4: "spring", 5: "spring",
    6: "summer", 7: "summer", 8: "summer",
    9: "autumn", 10: "autumn", 11: "autumn",
}
_THEMES = {
    "winter": ("Frostlight", "Emberhall", "Long-Night",
               "First-Snow"),
    "spring": ("Blossom", "Rainmarket", "New-Leaf", "Riverwake"),
    "summer": ("Solstice", "Golden-Hour", "Harbourlight",
               "Long-Day"),
    "autumn": ("Harvest", "Amberfall", "Lantern-Dusk",
               "Orchard"),
}
_NAME_ADJ = ("Velvet", "Neon", "Golden", "Midnight", "Crimson",
             "Ivory", "Electric", "Royal", "Solar", "Lunar",
             "Amber", "Emerald", "Scarlet", "Onyx", "Copper",
             "Jade", "Crystal", "Roaring", "Hidden", "Lucky")
_NAME_NOUN = ("Lantern", "Drum", "River", "Crown", "Signal",
              "Harvest", "Mirror", "Spark", "Bridge", "Garden",
              "Harbour", "Bell", "Comet", "Carousel", "Ferris",
              "Midway")
# stall kind -> (wares, charm kind, base price x base_stake/100)
_STALL_KINDS = {
    "sweets": (("honey twists", "spiced plums", "sugar glass"),
               "luck", 60),
    "charms": (("thread bracelets", "pocket bells",
                "painted stones"), "luck", 120),
    "masks": (("paper masks", "feather visors", "mirror shades"),
              "score", 100),
    "tonics": (("ginger fizz", "mint cordial", "ember tea"),
               "shield", 80),
    "crafts": (("woven fans", "tin stars", "clay whistles"),
               "score", 90),
    "fortunes": (("sealed fortunes", "coin readings",
                  "star charts"), "luck", 110),
    "snacks": (("grilled corn", "pepper skewers", "sweet buns"),
               "shield", 50),
    "toys": (("wind-up birds", "spinning tops", "kite ribbons"),
             "score", 70),
}
_GAME_FORMS = ("Ring Toss", "Lantern Darts", "Drum Timing",
               "Mirror Maze", "Coin Cascade", "Bell Hammer",
               "Kite Catch", "Puzzle Wheel", "Target Buckets",
               "Rhythm Steps", "Card Ladder", "Hoop Relay")
_ACT_GENRES = ("drum troupe", "aerial silks", "storytellers",
               "fire dancers", "choir", "puppet theatre",
               "brass band", "illusionists", "dance crew",
               "poetry duel")
_ACT_SHAPES = ("The {adj} {noun}s", "{adj} {noun} Society",
               "House of {noun}", "The {noun} {adj} Revue")
_WEATHER = ("clear and glittering", "a warm breeze off the water",
            "lanterns swaying in a soft wind",
            "a brief silver drizzle, then stars",
            "heat shimmer over the midway",
            "cool air, drums carrying far",
            "golden light till late")
_FINALE_TWISTS = ("the encore act closes under a lantern drop",
                  "the top scorer rings the great bell",
                  "every stall gives a free taste at dusk",
                  "the crowd picks the closing song",
                  "fireworks spell the winner's name",
                  "the keepers parade the midway in costume")
_KEEPER_TRAITS = {
    "bold": "all heart, no brakes; dares you to match them",
    "steady": "unhurried and exact; hates being rushed",
    "clever": "smiles like they already know your move",
}
_NAME_A = ("Al", "Be", "Cor", "Da", "El", "Fen", "Gar", "Hal",
           "Is", "Jor", "Ka", "Lu", "Mar", "No", "Or", "Ren",
           "Sel", "Tor", "Val", "Wren", "Yas", "Zel", "Ada",
           "Chi", "Fun", "Tem", "Nia", "Kofi", "Zuri", "Sade")
_NAME_B = ("a", "e", "i", "o", "ia", "ea", "u")
_NAME_C = ("den", "lia", "mar", "nis", "ra", "son", "ta", "ven",
           "wick", "ya", "dor", "lis", "mon", "rey", "mi", "le")
_FAMILY = ("Ash", "Brook", "Cedar", "Dune", "Ember", "Flint",
           "Grove", "Harbor", "Ivy", "Keel", "Lark", "Moss",
           "North", "Onyx", "Pine", "Quill", "Reed", "Stone",
           "Thorn", "Vale", "West", "Zephyr", "Okafor", "Mensah",
           "Diallo", "Njoroge", "Adeyemi", "Boateng")
_FACTIONS = ("Lantern Union", "Drum Square Crew",
             "River Gate Society", "Velvet Arcade Guild",
             "Signal Hill Watch", "Garden Rows Collective",
             "Night Market Circle", "Crown Bridge House")
_BARKER = (
    "🎪 Step right up — {name} is open at {venue}!",
    "🎡 The wheel turns, the drums answer: {name}!",
    "✨ {name} lights {venue} — passes at the gate!",
    "🥁 Hear that? {name} has opened its gates!",
)
_WIN_LINES = (
    "{player} beats the {form} — the keeper tips their hat.",
    "A clean win at {form} for {player}; the crowd roars.",
    "{player} reads the {form} perfectly. Prize paid!",
)
_LOSS_LINES = (
    "The {form} keeps its secret from {player} this time.",
    "So close at {form} — {player} leaves to applause anyway.",
    "The keeper wins this round of {form}; {player} grins.",
)


def _rng(*parts: Any) -> random.Random:
    digest = hashlib.sha256(
        "\x1f".join(str(p) for p in parts).encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


def _fp(*parts: Any) -> str:
    return hashlib.sha256(
        "\x1f".join(str(p) for p in parts).encode()).hexdigest()[:12]


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, int(value)))


def learning_weights(learning: dict[str, Any] | None,
                     ) -> dict[str, Any]:
    """The auditable bend learning applies to generation.

    Popularity weights carry an exploration floor (every form,
    kind and genre keeps weight >= 100) so the fair keeps
    trying new things; difficulty and price bands are hard
    clamped.  Pure function of the tenant's learning record.
    """
    learn = learning or {}

    def weights(section: str, keys: Any) -> dict[str, int]:
        rows = learn.get(section) or {}
        out = {}
        for key in keys:
            row = rows.get(key) or {}
            plays = int(row.get("plays", row.get("sales",
                              row.get("cheers", 0))) or 0)
            out[key] = 100 + min(400, plays * 10)
        return out

    price_bps = {}
    stall_rows = learn.get("stalls") or {}
    for kind in _STALL_KINDS:
        row = stall_rows.get(kind) or {}
        sales = int(row.get("sales", 0) or 0)
        editions = max(1, int(row.get("editions", 0) or 0))
        # demand per edition bends price 90%..115%, never more
        price_bps[kind] = _clamp(
            10_000 + (sales * 100 // editions) - 200,
            9_000, 11_500) if sales else 10_000
    return {
        "game_weights": weights("games", _GAME_FORMS),
        "stall_weights": weights("stalls", _STALL_KINDS),
        "act_weights": weights("acts", _ACT_GENRES),
        "price_bps": price_bps,
        "difficulty_bps": _clamp(
            int(learn.get("difficulty_bps", 0) or 0), -400, 900),
    }


def _weighted_sample(rng: random.Random, keys: list[str],
                     weights: dict[str, int],
                     count: int) -> list[str]:
    """Sample without replacement, weighted, deterministic."""
    pool = list(keys)
    chosen: list[str] = []
    while pool and len(chosen) < count:
        total = sum(max(1, weights.get(k, 100)) for k in pool)
        roll = rng.randrange(total)
        for key in pool:
            roll -= max(1, weights.get(key, 100))
            if roll < 0:
                chosen.append(key)
                pool.remove(key)
                break
    return chosen


def generate_carnival(tenant: str, edition: int, now: float, *,
                      cfg: dict[str, Any] | None = None,
                      past_names: Any = (),
                      learning: dict[str, Any] | None = None,
                      saga_brief: dict[str, Any] | None = None,
                      ) -> dict[str, Any]:
    """Compose one carnival edition.  Pure function of (tenant,
    edition, month, policy, history, learning, saga pressure):
    replaying genesis reproduces the same fair everywhere.
    Keeper/performer *people* are bound by the grounds from its
    persistent NPC roster; this spec carries the slots."""
    pol = resolve_carnival_policy(cfg)
    rng = _rng("carnival", tenant, edition)
    past = set(past_names or ())
    moment = datetime.fromtimestamp(now, timezone.utc)
    season = _SEASONS[moment.month]
    theme = rng.choice(_THEMES[season])
    name = ""
    for _attempt in range(32):
        name = (f"{theme} {rng.choice(_NAME_ADJ)} "
                f"{rng.choice(_NAME_NOUN)} Carnival")
        if name not in past:
            break
    festival = generate_festival_month(
        tenant, year=moment.year, month=moment.month)
    world_map = generate_world_map(tenant)
    venue = rng.choice(world_map["districts"])
    weights = learning_weights(learning)
    slots_total = max(1, int(pol["duration_hours"]
                             // pol["slot_hours"]))
    stalls = []
    for kind in _weighted_sample(
            rng, list(_STALL_KINDS), weights["stall_weights"],
            pol["stall_count"]):
        wares, charm, base = _STALL_KINDS[kind]
        price = max(1, (pol["base_stake"] * base // 100)
                    * weights["price_bps"][kind] // 10_000)
        stalls.append({
            "id": "stall-" + _fp(tenant, edition, kind),
            "kind": kind,
            "name": f"{rng.choice(_NAME_ADJ)} {kind.title()} Stall",
            "ware": rng.choice(wares), "charm": charm,
            "price": price, "stock": rng.randint(6, 14),
            "sold": 0, "keeper_id": "", "keeper_name": "",
        })
    games = []
    for form in _weighted_sample(
            rng, list(_GAME_FORMS), weights["game_weights"],
            pol["game_count"]):
        games.append({
            "id": "game-" + _fp(tenant, edition, form),
            "form": form,
            "stake": max(1, pol["base_stake"]
                         * rng.choice((80, 100, 100, 125, 150))
                         // 100),
            "keeper_id": "", "keeper_name": "",
            "plays": 0, "wins": 0, "paid": 0,
        })
    shows = []
    for slot in range(slots_total):
        genres = _weighted_sample(
            rng, list(_ACT_GENRES), weights["act_weights"], 2)
        for genre in genres:
            act_name = rng.choice(_ACT_SHAPES).format(
                adj=rng.choice(_NAME_ADJ),
                noun=rng.choice(_NAME_NOUN))
            shows.append({
                "id": "show-" + _fp(tenant, edition, slot, genre),
                "slot": slot, "genre": genre, "act": act_name,
                "performer_id": "", "performer_name": "",
                "rating": rng.randint(880, 1220),
                "cheers": 0, "tips": 0, "score": 0,
                "resolved": False, "won_slot": False,
            })
    quest = {
        "stalls": rng.randint(2, 3), "games": rng.randint(2, 3),
        "cheers": rng.randint(1, 2),
        "bonus": pol["quest_bonus"],
        "title": (f"{rng.choice(_NAME_ADJ)} "
                  f"{rng.choice(_NAME_NOUN)} Wanderer"),
    }
    twist = rng.choice(_FINALE_TWISTS)
    pressure = ""
    if saga_brief and saga_brief.get("active"):
        pressure = (f"The saga's {saga_brief.get('department')} "
                    f"chapter hangs over the fair: "
                    f"{saga_brief.get('title')}.")
        twist = (f"the saga chapter sets the finale — "
                 f"{saga_brief.get('title')}")
    return {
        "id": "carnival-" + _fp(tenant, edition, name),
        "edition": int(edition), "name": name, "theme": theme,
        "season": season,
        "venue": {"district": venue["name"],
                  "kind": venue["kind"]},
        "festival": festival["name"],
        "weather": [rng.choice(_WEATHER)
                    for _ in range(slots_total)],
        "slots_total": slots_total,
        "stalls": stalls, "games": games, "shows": shows,
        "quest": quest, "finale_twist": twist,
        "saga_pressure": pressure, "policy": pol,
        "learning": weights,
        "fingerprint": _fp("carnival", tenant, edition, name,
                           venue["name"], theme),
    }


def _career() -> dict[str, Any]:
    return {"editions": 0, "passes": 0, "plays": 0, "wins": 0,
            "earned": 0, "spent": 0, "cheers": 0, "tips": 0,
            "quests": 0, "crowns": 0, "best_score": 0}


def _npc_career() -> dict[str, Any]:
    return {"editions": 0, "sales": 0, "takings": 0,
            "games_kept": 0, "plays_faced": 0, "wins_faced": 0,
            "shows": 0, "slot_wins": 0, "cheers": 0, "tips": 0,
            "encores": 0}


class CarnivalGrounds:
    """One fairground, many tenants, conserved money,
    exactly-once.  Unbound it keeps its own book (genesis
    grants and the sponsor remainder are labelled ``fake``);
    bound, every leg rides the canonical group ledger."""

    ESCROW_ACCOUNT = "carnival:escrow"
    ADMIN_ROLES = ("owner", "admin", "group_owner",
                   "group_admin")

    def __init__(self, state: dict[str, Any] | None = None,
                 economy: Any = None):
        self.state: dict[str, Any] = state or {}
        self.state.setdefault("version", 1)
        self.state.setdefault("tenants", {})
        self.state.setdefault("minted", 0)
        self.state.setdefault("burned", 0)
        self._economy = economy
        self._open_hooks: dict[str, list[dict[str, Any]]] = {}

    def bind_economy(self, economy: Any) -> "CarnivalGrounds":
        """Bind to the canonical GroupEconomy: from here every
        money leg is a ledger move, never the department's own
        purse.  Idempotent for the same economy; rebinding to a
        different one is refused loudly."""
        if self._economy is not None and economy is not None \
                and self._economy is not economy:
            raise CarnivalError(
                "carnival grounds already bound to another "
                "economy")
        if economy is not None:
            self._economy = economy
        return self

    @property
    def economy(self) -> Any:
        return self._economy

    @property
    def bound(self) -> bool:
        return self._economy is not None

    def has_tenant(self, tenant: str) -> bool:
        return str(tenant) in self.state["tenants"]

    # -- canonical money legs ------------------------------------
    def _leg_op(self, tenant: str, leg: str) -> str:
        return f"arena:carnival:{_fp(tenant)}:{leg}"

    @staticmethod
    def _role(account: str) -> str:
        if account == "":
            return "treasury"
        if account == CarnivalGrounds.ESCROW_ACCOUNT:
            return "escrow"
        return "member"

    def _wallet_of(self, tenant: str, key: str,
                   m: dict) -> int:
        if self.bound:
            return int(self._economy.balance(tenant, key))
        return int(m["wallet"])

    def _escrow_of(self, tenant: str, t: dict) -> int:
        if self.bound:
            return int(self._economy.balance(
                tenant, self.ESCROW_ACCOUNT))
        return int(t["escrow"])

    def _move(self, t: dict, tenant: str, src: str, dst: str,
              amount: int, leg: str, reason: str,
              now: float | None = None) -> bool:
        """One paired money move, mirror + (bound) canonical
        ledger under a deterministic op id, so a crash/retry
        dedupes exactly once.  ``src``/``dst`` are member keys,
        ``""`` (treasury) or ESCROW_ACCOUNT.  The pure leg is
        recorded for the result either way; member keys never
        appear in it, only roles."""
        amount = int(amount)
        if amount <= 0:
            return True
        if self.bound:
            ok = bool(self._economy._move(
                tenant, src, dst, amount, "wager",
                f"arena carnival {reason}"[:300],
                now=now, op_id=self._leg_op(tenant, leg)))
            if not ok:
                return False
        for account, delta in ((src, -amount), (dst, amount)):
            if account == "":
                t["treasury"] += delta
            elif account == self.ESCROW_ACCOUNT:
                t["escrow"] += delta
            else:
                member = t["members"].get(account)
                if member is not None:
                    member["wallet"] += delta
        t.setdefault("_pending_legs", []).append({
            "op_id": self._leg_op(tenant, leg),
            "src": self._role(src), "dst": self._role(dst),
            "amount": amount, "reason": reason,
            "fake": not self.bound})
        return True

    # -- plumbing -------------------------------------------------
    def _tenant(self, tenant: str) -> dict[str, Any]:
        return self.state["tenants"].setdefault(str(tenant), {
            "members": {}, "npcs": {}, "treasury": 0, "escrow": 0,
            "receipts": {}, "edition_no": 0, "current": None,
            "history": [], "hall_of_fame": [], "hooks": [],
            "sessions": {}, "next_open_at": 0.0,
            "learning": {"games": {}, "stalls": {}, "acts": {},
                         "approaches": {}, "difficulty_bps": 0,
                         "editions_learned": 0},
            "stats": {"editions": 0, "passes": 0, "plays": 0,
                      "wins": 0, "paid_out": 0, "cheers": 0,
                      "tips": 0, "quests": 0}})

    def _member(self, t: dict, member: str,
                name: str = "") -> tuple[str, dict[str, Any]]:
        key = canonical_member_key(member)
        if not key:
            raise CarnivalError("member required")
        m = t["members"].setdefault(key, {
            "name": safe_name(name), "wallet": 0, "titles": [],
            "honours": [], "career": _career()})
        if name:
            m["name"] = safe_name(name, m["name"])
        return key, m

    def _once(self, t: dict, op_id: str) -> dict | None:
        if op_id and op_id in t["receipts"]:
            dup = copy.deepcopy(t["receipts"][op_id])
            dup["duplicate"] = True
            return dup
        return None

    def _record(self, t: dict, op_id: str, result: dict) -> dict:
        result.setdefault("duplicate", False)
        if op_id:
            t["receipts"][op_id] = copy.deepcopy(result)
            if len(t["receipts"]) > 5000:
                for k in list(t["receipts"])[:1000]:
                    del t["receipts"][k]
        return result

    def _mint(self, amount: int) -> None:
        self.state["minted"] += int(amount)

    def _hook(self, t: dict, kind: str, headline: str,
              now: float) -> dict[str, Any]:
        hook = {"id": "hook-" + _fp(kind, headline, now),
                "kind": kind,
                "headline": redact_phones(headline),
                "department": "carnival", "at": now,
                "saga_pressure": "carnival"}
        t["hooks"].append(hook)
        t["hooks"] = t["hooks"][-60:]
        return hook

    # -- roster ---------------------------------------------------
    def _ensure_roster(self, t: dict, tenant: str,
                       pol: dict[str, Any]) -> None:
        """The persistent fairground people: keepers and
        performers generated once per tenant, then careers
        evolve edition over edition."""
        if len(t["npcs"]) >= pol["npc_roster"]:
            return
        rng = _rng("carnival-roster", tenant)
        world_map = generate_world_map(tenant)
        districts = [d["name"] for d in world_map["districts"]]
        seen = {n["name"] for n in t["npcs"].values()}
        while len(t["npcs"]) < pol["npc_roster"]:
            name = (rng.choice(_NAME_A) + rng.choice(_NAME_B)
                    + rng.choice(_NAME_C) + " "
                    + rng.choice(_FAMILY))
            if name in seen:
                continue
            seen.add(name)
            npc_id = "npc-" + _fp(tenant, name)
            t["npcs"][npc_id] = {
                "id": npc_id, "name": name,
                "faction": rng.choice(_FACTIONS),
                "district": rng.choice(districts),
                "style": rng.choice(APPROACHES),
                "titles": [], "career": _npc_career()}

    def _staff(self, t: dict, tenant: str, spec: dict) -> None:
        """Bind generated slots to roster people, seeded by
        edition so replay staffs the same fair."""
        rng = _rng("carnival-staff", tenant, spec["edition"])
        npcs = sorted(t["npcs"].values(), key=lambda n: n["id"])
        rng.shuffle(npcs)
        cursor = 0

        def next_npc() -> dict:
            nonlocal cursor
            npc = npcs[cursor % len(npcs)]
            cursor += 1
            return npc

        for stall in spec["stalls"]:
            npc = next_npc()
            stall["keeper_id"] = npc["id"]
            stall["keeper_name"] = npc["name"]
            npc["career"]["editions"] += 1
        for game in spec["games"]:
            npc = next_npc()
            game["keeper_id"] = npc["id"]
            game["keeper_name"] = npc["name"]
            npc["career"]["games_kept"] += 1
            npc["career"]["editions"] += 1
        for show in spec["shows"]:
            npc = next_npc()
            show["performer_id"] = npc["id"]
            show["performer_name"] = npc["name"]
            npc["career"]["shows"] += 1

    # -- menus / results ------------------------------------------
    def _menu_actions(self, t: dict, member_key: str,
                      view: str = "home",
                      focus: str = "") -> list[MenuAction]:
        ed = t["current"]
        actions: list[MenuAction] = []
        if ed and ed["status"] == "open" and view == "stalls":
            for stall in ed["stalls"][:8]:
                actions.append(MenuAction(
                    f"carnival_stall_{stall['id']}",
                    f"🛍 {stall['name']} · {stall['price']:,}",
                    "arena_carnival_stalls", hint=stall["id"]))
            actions.append(MenuAction(
                "carnival_home", "⬅ Carnival",
                "arena_carnival"))
            return actions[:10]
        if ed and ed["status"] == "open" and view == "games":
            for game in ed["games"][:8]:
                actions.append(MenuAction(
                    f"carnival_game_{game['id']}",
                    f"🎯 {game['form']} · {game['stake']:,}",
                    "arena_carnival_games", hint=game["id"]))
            actions.append(MenuAction(
                "carnival_home", "⬅ Carnival",
                "arena_carnival"))
            return actions[:10]
        if ed and ed["status"] == "open" and view == "approach":
            game = self._game_by_ref(ed, focus)
            if game:
                for approach in APPROACHES:
                    actions.append(MenuAction(
                        f"carnival_play_{game['id']}_{approach}",
                        f"{approach.title()} at {game['form']}",
                        "arena_carnival_games", hint=approach))
            actions.append(MenuAction(
                "carnival_games", "⬅ Games",
                "arena_carnival_games"))
            return actions[:10]
        if ed and ed["status"] == "open" and view == "shows":
            for show in self._slot_shows(ed):
                actions.append(MenuAction(
                    f"carnival_cheer_{show['id']}",
                    f"📣 Cheer {show['act']}",
                    "arena_carnival_shows", hint=show["id"]))
                actions.append(MenuAction(
                    f"carnival_tip_{show['id']}_"
                    f"{ed['policy']['default_tip']}",
                    f"💛 Tip {show['act']} · "
                    f"{ed['policy']['default_tip']:,}",
                    "arena_carnival_shows", hint=show["id"]))
            actions.append(MenuAction(
                "carnival_home", "⬅ Carnival",
                "arena_carnival"))
            return actions[:10]
        if ed and ed["status"] == "open":
            player = ed["players"].get(member_key)
            if not player or not player.get("pass"):
                actions.append(MenuAction(
                    "carnival_pass",
                    f"🎟 Pass · {ed['policy']['pass_fee']:,}",
                    "arena_carnival_pass"))
            actions += [
                MenuAction("carnival_stalls", "🛍 Stalls",
                           "arena_carnival_stalls"),
                MenuAction("carnival_games", "🎯 Games",
                           "arena_carnival_games"),
                MenuAction("carnival_shows", "🎭 Stage acts",
                           "arena_carnival_shows"),
                MenuAction("carnival_quest", "🗺 Fair quest",
                           "arena_carnival_quest"),
                MenuAction("carnival_ball", "🎭 Masquerade ball",
                           "arena_carnival"),
            ]
        actions += [
            MenuAction("carnival_board", "🏅 Scoreboard",
                       "arena_carnival_board"),
            MenuAction("carnival_advance", "▶ Run due slots",
                       "arena_carnival_advance"),
            MenuAction("carnival_home", "🎪 Carnival",
                       "arena_carnival"),
        ]
        return actions[:10]

    def _menu(self, t: dict, member_key: str, title: str,
              view: str = "home",
              focus: str = "") -> dict[str, Any]:
        menu = Menu(id="carnival", title=redact_phones(title),
                    body="",
                    actions=self._menu_actions(
                        t, member_key, view, focus))
        if member_key:
            t["sessions"][member_key] = menu.action_ids()
        return {"whatsapp": render_whatsapp(menu),
                "telegram": render_telegram(menu),
                "numbered": render_numbered(menu),
                "actions": [{"id": a.id, "label": a.label,
                             "command": a.command, "hint": a.hint}
                            for a in menu.actions]}

    def _result(self, t: dict, op_id: str, ok: bool, reply: str,
                member_key: str = "", view: str = "home",
                focus: str = "", **extra: Any) -> dict[str, Any]:
        ed = t["current"]
        title = f"🎪 {ed['name']}" if ed else "🎪 Carnival"
        legs = t.pop("_pending_legs", [])
        out = {"ok": ok, "reply": redact_phones(reply),
               "plain": redact_phones(reply),
               "alt_text": redact_phones(
                   f"Carnival update: {reply.splitlines()[0]}"
                   if reply else "Carnival update"),
               "legs": legs, **extra}
        out.update(self._menu(t, member_key, title, view, focus))
        out["menu"] = {"whatsapp": out["whatsapp"],
                       "telegram": out["telegram"],
                       "numbered": out["numbered"],
                       "actions": out["actions"]}
        return self._record(t, op_id, out)

    # -- lookups --------------------------------------------------
    @staticmethod
    def _stall_by_ref(ed: dict, ref: str) -> dict | None:
        ref = str(ref or "").strip()
        low = ref.lower()
        for stall in ed["stalls"]:
            if ref == stall["id"] or low in (
                    stall["kind"], stall["name"].lower()):
                return stall
        hits = [s for s in ed["stalls"]
                if s["name"].lower().startswith(low) and low]
        return hits[0] if len(hits) == 1 else None

    @staticmethod
    def _game_by_ref(ed: dict, ref: str) -> dict | None:
        ref = str(ref or "").strip()
        low = ref.lower()
        for game in ed["games"]:
            if ref == game["id"] or low == game["form"].lower():
                return game
        hits = [g for g in ed["games"]
                if g["form"].lower().startswith(low) and low]
        return hits[0] if len(hits) == 1 else None

    @staticmethod
    def _show_by_ref(ed: dict, ref: str) -> dict | None:
        ref = str(ref or "").strip()
        low = ref.lower()
        for show in ed["shows"]:
            if ref == show["id"] or low in (
                    show["genre"], show["act"].lower()):
                return show
        hits = [s for s in ed["shows"]
                if s["act"].lower().startswith(low) and low]
        return hits[0] if len(hits) == 1 else None

    @staticmethod
    def _slot_shows(ed: dict) -> list[dict]:
        return [s for s in ed["shows"]
                if s["slot"] == ed["slot"] and not s["resolved"]]

    @staticmethod
    def _keeper_style(ed: dict, game: dict) -> str:
        """Rotates every slot, seeded: the hint trait follows
        the style, the style itself is never printed."""
        rng = _rng("keeper-style", ed["id"], game["id"],
                   ed["slot"])
        return rng.choice(APPROACHES)

    # -- genesis / audit ------------------------------------------
    def grant(self, tenant: str, member: str, amount: int, *,
              name: str = "", op_id: str = "",
              now: float | None = None) -> dict[str, Any]:
        """Genesis/onboarding grant — the tracked, labelled fake
        money source until the canonical ledger is bound."""
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        if int(amount) <= 0:
            raise CarnivalError("grant amount must be positive")
        key, m = self._member(t, member, name)
        if self.bound:
            from .tick_hooks import EconomyBinding
            op = op_id or f"grant:{_fp(key)}:{int(amount)}"
            ok = EconomyBinding(self._economy).credit_earn(
                tenant, key, int(amount),
                "arena carnival grant", "arena:carnival",
                float(now if now is not None else time.time()),
                self._leg_op(tenant, op))
            if not ok:
                raise CarnivalError(
                    "canonical grant refused (earn cap or "
                    "pseudo member)")
            m["wallet"] = self._wallet_of(tenant, key, m)
            return self._result(
                t, op_id, True,
                f"Granted {format_big(amount)} sparks.",
                key, wallet=m["wallet"], fake=False)
        m["wallet"] += int(amount)
        self._mint(int(amount))
        return self._result(
            t, op_id, True,
            f"Granted {format_big(amount)} sparks (fake leg).",
            key, wallet=m["wallet"], fake=True)

    def audit_conservation(self) -> dict[str, Any]:
        held = 0
        escrow_detail = {}
        for tid, t in self.state["tenants"].items():
            held += t["treasury"] + t["escrow"]
            held += sum(m["wallet"]
                        for m in t["members"].values())
            ed = t["current"]
            expected = (int(ed["pool"]) if ed and ed["status"]
                        == "open" else 0)
            escrow_detail[tid] = {
                "escrow": t["escrow"], "expected": expected,
                "ok": t["escrow"] == expected}
        expected_total = (self.state["minted"]
                          - self.state["burned"])
        if self.bound:
            for tid, detail in escrow_detail.items():
                detail["escrow"] = int(self._economy.balance(
                    tid, self.ESCROW_ACCOUNT))
                detail["ok"] = detail["escrow"] == \
                    detail["expected"]
            return {"ok": all(d["ok"]
                              for d in escrow_detail.values()),
                    "bound": True,
                    "tenants": len(self.state["tenants"]),
                    "escrow": escrow_detail}
        return {"ok": held == expected_total and all(
                    d["ok"] for d in escrow_detail.values()),
                "bound": False,
                "held": held, "expected": expected_total,
                "minted": self.state["minted"],
                "burned": self.state["burned"],
                "tenants": len(self.state["tenants"]),
                "escrow": escrow_detail}

    def balance(self, tenant: str, member: str) -> dict[str, Any]:
        t = self._tenant(tenant)
        key, m = self._member(t, member)
        return {"name": m["name"],
                "wallet": self._wallet_of(tenant, key, m),
                "titles": list(m["titles"]),
                "honours": list(m["honours"]),
                "career": copy.deepcopy(m["career"])}

    def snapshot(self) -> dict[str, Any]:
        return copy.deepcopy(self.state)

    @classmethod
    def restore(cls, snapshot: dict[str, Any]) -> "CarnivalGrounds":
        return cls(copy.deepcopy(snapshot))


    # -- edition lifecycle ----------------------------------------
    def open_edition(self, tenant: str, *,
                     now: float | None = None,
                     cfg: dict[str, Any] | None = None,
                     saga_brief: dict[str, Any] | None = None,
                     op_id: str = "") -> dict[str, Any]:
        """Open the tenant's next generated carnival.  Idempotent
        while an edition is live: opening twice returns the
        live fair, never a second pool."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        ed = t["current"]
        if ed and ed["status"] == "open":
            return self._result(
                t, op_id, True, self._status_line(t, ed),
                carnival=self._public_edition(t, ed, ""))
        pol = resolve_carnival_policy(cfg)
        self._ensure_roster(t, tenant, pol)
        t["edition_no"] += 1
        spec = generate_carnival(
            tenant, t["edition_no"], now, cfg=cfg,
            past_names=[h["name"] for h in t["history"]],
            learning=t["learning"], saga_brief=saga_brief)
        self._staff(t, tenant, spec)
        ed = {**spec, "status": "open", "opened_at": now,
              "closes_at": now + pol["duration_hours"] * 3600,
              "slot": 0, "mood": 50, "pool": 0,
              "sponsor_seed": 0, "players": {}, "cheers": {},
              "settled": False, "encore": "", "leaderboard": []}
        t["current"] = ed
        # sponsor seed: treasury first; unbound remainder is a
        # labelled fake mint, bound remainder simply does not
        # exist (no mint into the real supply)
        seed = pol["sponsor_seed"]
        if seed:
            if self.bound:
                available = int(self._economy.treasury_balance(
                    tenant))
                seed = min(seed, max(0, available))
                # mirror treasury to the canonical figure so
                # the paired move keeps books aligned
                t["treasury"] = available
            elif t["treasury"] < seed:
                remainder = seed - t["treasury"]
                t["treasury"] += remainder
                self._mint(remainder)
            if seed and self._move(
                    t, tenant, "", self.ESCROW_ACCOUNT, seed,
                    f"seed:{ed['id']}", "sponsor seed", now):
                ed["pool"] += seed
                ed["sponsor_seed"] = seed
        t["stats"]["editions"] += 1
        barker = _rng("barker", ed["id"]).choice(_BARKER).format(
            name=ed["name"], venue=ed["venue"]["district"])
        hook = self._hook(t, "carnival_open", barker, now)
        self._open_hooks.setdefault(str(tenant), []).append(hook)
        return self._result(
            t, op_id, True,
            barker + "\n" + self._status_line(t, ed),
            carnival=self._public_edition(t, ed, ""),
            hooks=[hook])

    def _ensure_open(self, tenant: str, now: float,
                     cfg: dict[str, Any] | None = None,
                     saga_brief: dict[str, Any] | None = None,
                     ) -> dict[str, Any]:
        t = self._tenant(tenant)
        ed = t["current"]
        if ed and ed["status"] == "open":
            if now >= ed["closes_at"]:
                self._run_due_slots(t, tenant, now, force_all=True)
            else:
                self._run_due_slots(t, tenant, now)
            ed = t["current"]
        if (ed is None or ed["status"] != "open") \
                and now >= t["next_open_at"]:
            opened = self.open_edition(
                tenant, now=now, cfg=cfg, saga_brief=saga_brief)
            # surface the opening legs on the outer result so
            # the integrator sees every leg exactly once
            if opened.get("legs"):
                t.setdefault("_pending_legs", []).extend(
                    opened["legs"])
        return t

    def _player(self, ed: dict, key: str, name: str) -> dict:
        return ed["players"].setdefault(key, {
            "name": safe_name(name), "pass": False, "score": 0,
            "plays": 0, "wins": 0, "earned": 0, "spent": 0,
            "stalls_visited": [], "games_played": [],
            "cheered_slots": [], "plays_by_game": {},
            "plays_this_slot": 0, "tips_this_slot": 0,
            "charm": "", "charm_charges": 0,
            "quest_claimed": False})

    def _refuse(self, t: dict, op_id: str, key: str,
                reason: str, reply: str,
                view: str = "home") -> dict[str, Any]:
        ed = t["current"]
        return self._result(
            t, op_id, False, reply, key, view=view,
            reason=reason,
            carnival=self._public_edition(t, ed, key)
            if ed else None)

    def _require_pass(self, t: dict, op_id: str, key: str,
                      name: str, now: float,
                      cfg: Any = None,
                      ) -> tuple[dict | None, dict | None]:
        """(edition, refusal) -- exactly one is not None."""
        t = self._ensure_open_for(t, now, cfg)
        ed = t["current"]
        if not ed or ed["status"] != "open":
            return None, self._refuse(
                t, op_id, key, "no_carnival",
                "🎪 The fairground is resting — the next "
                "edition opens soon. Here is the board "
                "meanwhile.")
        player = self._player(ed, key, name)
        if not player["pass"]:
            return None, self._refuse(
                t, op_id, key, "pass_required",
                f"🎟 {ed['name']} needs a pass first "
                f"({ed['policy']['pass_fee']:,} sparks, into "
                f"the prize pool). Tap Pass below.")
        return ed, None

    def _ensure_open_for(self, t: dict, now: float,
                         cfg: Any = None) -> dict:
        # tenant id is needed for legs; recover it by identity
        tenant = next((tid for tid, row
                       in self.state["tenants"].items()
                       if row is t), "")
        return self._ensure_open(tenant, now, cfg)

    # -- play ------------------------------------------------------
    def buy_pass(self, tenant: str, member: str, *,
                 name: str = "", op_id: str = "",
                 now: float | None = None,
                 cfg: dict[str, Any] | None = None,
                 saga_brief: dict[str, Any] | None = None,
                 ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._ensure_open(tenant, now, cfg, saga_brief)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key, m = self._member(t, member, name)
        ed = t["current"]
        if not ed or ed["status"] != "open":
            return self._refuse(
                t, op_id, key, "no_carnival",
                "🎪 No carnival is open right now — the next "
                "edition is on its way.")
        player = self._player(ed, key, m["name"])
        if player["pass"]:
            return self._result(
                t, op_id, True,
                f"🎟 {m['name']}, your pass to {ed['name']} "
                f"is already in hand — no second charge. "
                f"Score {player['score']}.",
                key, duplicate_pass=True,
                carnival=self._public_edition(t, ed, key))
        fee = ed["policy"]["pass_fee"]
        if self._wallet_of(tenant, key, m) < fee:
            return self._refuse(
                t, op_id, key, "insufficient",
                f"🎟 A pass is {fee:,} sparks and your wallet "
                f"holds {self._wallet_of(tenant, key, m):,}. "
                f"Earn a little, then come back — the fair "
                f"keeps your place.")
        if fee and not self._move(
                t, tenant, key, self.ESCROW_ACCOUNT, fee,
                f"pass:{ed['id']}:{_fp(key)}", "carnival pass", now):
            return self._refuse(
                t, op_id, key, "ledger_refused",
                "🎟 The gate ledger refused that leg — nothing "
                "was charged. Try again.")
        ed["pool"] += fee
        player["pass"] = True
        player["spent"] += fee
        m["career"]["passes"] += 1
        m["career"]["editions"] += 1
        m["career"]["spent"] += fee
        t["stats"]["passes"] += 1
        return self._result(
            t, op_id, True,
            f"🎟 Welcome to {ed['name']}, {m['name']}! Pass "
            f"{fee:,} sparks into the pool (now "
            f"{format_big(ed['pool'])}). Stalls, games and "
            f"stage acts are yours — quest: visit "
            f"{ed['quest']['stalls']} stalls, play "
            f"{ed['quest']['games']} games, cheer "
            f"{ed['quest']['cheers']} act(s).",
            key, wallet=self._wallet_of(tenant, key, m),
            carnival=self._public_edition(t, ed, key))

    def stalls(self, tenant: str, member: str = "", *,
               now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._ensure_open(tenant, now)
        key = canonical_member_key(member) if member else ""
        ed = t["current"]
        if not ed or ed["status"] != "open":
            return self._refuse(
                t, "", key, "no_carnival",
                "🎪 The stalls are shuttered between editions.")
        lines = [f"🛍 Stalls at {ed['name']} "
                 f"({ed['weather'][ed['slot']]})"]
        for stall in ed["stalls"]:
            lines.append(
                f"• {stall['name']} — {stall['ware']} "
                f"({stall['charm']} charm) · "
                f"{stall['price']:,} · kept by "
                f"{stall['keeper_name']} · stock "
                f"{stall['stock']}")
        return self._result(
            t, "", True, "\n".join(lines), key, view="stalls",
            carnival=self._public_edition(t, ed, key))

    def buy_stall(self, tenant: str, member: str, ref: str, *,
                  name: str = "", op_id: str = "",
                  now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key, m = self._member(t, member, name)
        ed, refusal = self._require_pass(t, op_id, key,
                                         m["name"], now)
        if refusal is not None:
            return refusal
        stall = self._stall_by_ref(ed, ref)
        if stall is None:
            return self._refuse(
                t, op_id, key, "unknown_stall",
                "🛍 That stall is not on this midway — here "
                "are the ones that are.", view="stalls")
        if stall["stock"] <= 0:
            return self._refuse(
                t, op_id, key, "sold_out",
                f"🛍 {stall['name']} has sold out of "
                f"{stall['ware']} this slot — stalls restock "
                f"when the stage turns over.", view="stalls")
        price = stall["price"]
        if self._wallet_of(tenant, key, m) < price:
            return self._refuse(
                t, op_id, key, "insufficient",
                f"🛍 {stall['ware']} is {price:,} sparks; "
                f"your wallet holds "
                f"{self._wallet_of(tenant, key, m):,}.",
                view="stalls")
        if price and not self._move(
                t, tenant, key, "", price,
                f"stall:{ed['id']}:{stall['id']}:{_fp(key)}:"
                f"{stall['sold']}", "stall purchase", now):
            return self._refuse(
                t, op_id, key, "ledger_refused",
                "🛍 The stall ledger refused that leg — "
                "nothing was charged.", view="stalls")
        stall["stock"] -= 1
        stall["sold"] += 1
        player = self._player(ed, key, m["name"])
        player["spent"] += price
        player["score"] += 5
        if stall["id"] not in player["stalls_visited"]:
            player["stalls_visited"].append(stall["id"])
        player["charm"] = stall["charm"]
        player["charm_charges"] = 2
        m["career"]["spent"] += price
        keeper = t["npcs"].get(stall["keeper_id"])
        if keeper:
            keeper["career"]["sales"] += 1
            keeper["career"]["takings"] += price
        row = t["learning"]["stalls"].setdefault(
            stall["kind"], {"sales": 0, "editions": 0})
        row["sales"] += 1
        charm_line = {
            "luck": "🍀 Luck charm: +odds on your next 2 games.",
            "score": "⭐ Score charm: bonus points on wins.",
            "shield": "🛡 Shield charm: half your stake back "
                      "on a loss, next 2 games.",
        }[stall["charm"]]
        return self._result(
            t, op_id, True,
            f"🛍 {m['name']} buys {stall['ware']} from "
            f"{stall['keeper_name']} at {stall['name']} for "
            f"{price:,} sparks. {charm_line} "
            f"Score {player['score']}.",
            key, view="stalls",
            wallet=self._wallet_of(tenant, key, m),
            carnival=self._public_edition(t, ed, key))

    def games(self, tenant: str, member: str = "", *,
              now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._ensure_open(tenant, now)
        key = canonical_member_key(member) if member else ""
        ed = t["current"]
        if not ed or ed["status"] != "open":
            return self._refuse(
                t, "", key, "no_carnival",
                "🎪 The games are packed away between "
                "editions.")
        lines = [f"🎯 Games at {ed['name']} — pick one, then "
                 f"play it bold, steady or clever. Keepers "
                 f"change style every slot; their trait is "
                 f"the hint."]
        for game in ed["games"]:
            style = self._keeper_style(ed, game)
            lines.append(
                f"• {game['form']} · stake {game['stake']:,} "
                f"· kept by {game['keeper_name']} "
                f"({_KEEPER_TRAITS[style]}) · played "
                f"{game['plays']}, won {game['wins']}")
        return self._result(
            t, "", True, "\n".join(lines), key, view="games",
            carnival=self._public_edition(t, ed, key))

    def play_game(self, tenant: str, member: str, ref: str,
                  approach: str = "steady", *,
                  name: str = "", op_id: str = "",
                  now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key, m = self._member(t, member, name)
        ed, refusal = self._require_pass(t, op_id, key,
                                         m["name"], now)
        if refusal is not None:
            return refusal
        approach = str(approach or "steady").strip().lower()
        if approach not in APPROACHES:
            return self._refuse(
                t, op_id, key, "bad_approach",
                "🎯 Play it bold, steady or clever — those "
                "are the three ways past a keeper.",
                view="games")
        game = self._game_by_ref(ed, ref)
        if game is None:
            return self._refuse(
                t, op_id, key, "unknown_game",
                "🎯 That game is not on this midway — here "
                "are the ones that are.", view="games")
        pol = ed["policy"]
        player = self._player(ed, key, m["name"])
        caps = (
            (player["plays"] >= pol["max_plays_per_edition"],
             "edition play cap"),
            (player["plays_by_game"].get(game["id"], 0)
             >= pol["max_plays_per_game"], "per-game play cap"),
            (player["plays_this_slot"]
             >= pol["max_plays_per_slot"], "per-slot play cap"),
        )
        for hit, label in caps:
            if hit:
                return self._refuse(
                    t, op_id, key, "anti_farm_cap",
                    f"🎯 Anti-farm {label} reached for this "
                    f"edition — the fair spreads its prizes. "
                    f"Cheer an act, browse a stall, or wait "
                    f"for the next slot.", view="games")
        stake = game["stake"]
        if self._wallet_of(tenant, key, m) < stake:
            return self._refuse(
                t, op_id, key, "insufficient",
                f"🎯 {game['form']} stakes {stake:,} sparks; "
                f"your wallet holds "
                f"{self._wallet_of(tenant, key, m):,}.",
                view="games")
        play_index = player["plays"]
        if not self._move(
                t, tenant, key, self.ESCROW_ACCOUNT, stake,
                f"stake:{ed['id']}:{game['id']}:{_fp(key)}:"
                f"{play_index}", "game stake", now):
            return self._refuse(
                t, op_id, key, "ledger_refused",
                "🎯 The game ledger refused that leg — "
                "nothing was charged.", view="games")
        ed["pool"] += stake
        player["spent"] += stake
        m["career"]["spent"] += stake
        # deterministic outcome: replay reproduces it, a retry
        # can never reroll
        style = self._keeper_style(ed, game)
        base_bps, prize_x100, points = _APPROACH_TABLE[approach]
        edge = 0
        if _BEATS[approach] == style:
            edge = 700
        elif _BEATS[style] == approach:
            edge = -700
        charm = player["charm"] if player["charm_charges"] > 0 \
            else ""
        charm_bps = 400 if charm == "luck" else 0
        mood_bps = _clamp((ed["mood"] - 50) * 4, -200, 200)
        win_bps = _clamp(
            base_bps + edge + charm_bps + mood_bps
            - ed["learning"]["difficulty_bps"], 300, 9_200)
        roll = _rng("play", ed["id"], game["id"], key,
                    play_index, approach).randrange(10_000)
        won = roll < win_bps
        if player["charm_charges"] > 0:
            player["charm_charges"] -= 1
            if player["charm_charges"] == 0:
                player["charm"] = ""
        player["plays"] += 1
        player["plays_this_slot"] += 1
        player["plays_by_game"][game["id"]] = \
            player["plays_by_game"].get(game["id"], 0) + 1
        if game["id"] not in player["games_played"]:
            player["games_played"].append(game["id"])
        game["plays"] += 1
        t["stats"]["plays"] += 1
        m["career"]["plays"] += 1
        keeper = t["npcs"].get(game["keeper_id"])
        if keeper:
            keeper["career"]["plays_faced"] += 1
        grow = t["learning"]["games"].setdefault(
            game["form"], {"plays": 0, "wins": 0, "paid": 0})
        grow["plays"] += 1
        arow = t["learning"]["approaches"].setdefault(
            approach, {"plays": 0, "wins": 0})
        arow["plays"] += 1
        prize = 0
        if won:
            # diminishing returns + earned cap + pool bound:
            # farming is bounded three ways, all disclosed
            diminish_bps = max(4_000,
                               10_000 - 1_200 * player["wins"])
            raw = stake * prize_x100 // 100
            raw = raw * diminish_bps // 10_000
            room = max(0, pol["max_earned_per_edition"]
                       - player["earned"])
            prize = min(raw, room, ed["pool"])
            if prize and self._move(
                    t, tenant, self.ESCROW_ACCOUNT, key, prize,
                    f"prize:{ed['id']}:{game['id']}:{_fp(key)}:"
                    f"{play_index}", "game prize", now):
                ed["pool"] -= prize
                player["earned"] += prize
                m["career"]["earned"] += prize
                game["paid"] += prize
                grow["paid"] += prize
                t["stats"]["paid_out"] += prize
            else:
                prize = 0
            player["wins"] += 1
            game["wins"] += 1
            grow["wins"] += 1
            arow["wins"] += 1
            t["stats"]["wins"] += 1
            m["career"]["wins"] += 1
            if keeper:
                keeper["career"]["wins_faced"] += 1
            gained = points + (10 if charm == "score" else 0)
            player["score"] += gained
            ed["mood"] = _clamp(ed["mood"] + 2, 0, 100)
            line = _rng("win-line", ed["id"], key,
                        play_index).choice(_WIN_LINES).format(
                            player=m["name"],
                            form=game["form"])
            reply = (f"🎯 {line} Played {approach} against "
                     f"{game['keeper_name']}: prize "
                     f"{prize:,} sparks (stake {stake:,}), "
                     f"+{gained} score (now "
                     f"{player['score']}). Pool "
                     f"{format_big(ed['pool'])}.")
            if prize < raw:
                reply += (" Prize trimmed by the edition "
                          "earned cap / pool bound — the "
                          "anti-farm ceiling, disclosed.")
        else:
            refund = stake // 2 if charm == "shield" else 0
            refund = min(refund, ed["pool"])
            if refund and self._move(
                    t, tenant, self.ESCROW_ACCOUNT, key, refund,
                    f"shield:{ed['id']}:{game['id']}:{_fp(key)}:"
                    f"{play_index}", "shield refund", now):
                ed["pool"] -= refund
                player["earned"] += refund
            else:
                refund = 0
            player["score"] += 2
            ed["mood"] = _clamp(ed["mood"] - 1, 0, 100)
            line = _rng("loss-line", ed["id"], key,
                        play_index).choice(_LOSS_LINES).format(
                            player=m["name"],
                            form=game["form"])
            reply = (f"🎯 {line} Played {approach} against "
                     f"{game['keeper_name']}: stake {stake:,} "
                     f"to the pool"
                     + (f", shield returned {refund:,}"
                        if refund else "")
                     + f". +2 score (now {player['score']}). "
                     f"Pool {format_big(ed['pool'])}.")
        return self._result(
            t, op_id, True, reply, key, view="games",
            won=won, prize=prize, stake=stake,
            approach=approach, win_bps=win_bps,
            wallet=self._wallet_of(tenant, key, m),
            carnival=self._public_edition(t, ed, key))


    def shows(self, tenant: str, member: str = "", *,
              now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._ensure_open(tenant, now)
        key = canonical_member_key(member) if member else ""
        ed = t["current"]
        if not ed or ed["status"] != "open":
            return self._refuse(
                t, "", key, "no_carnival",
                "🎭 The stage is dark between editions.")
        lines = [f"🎭 Stage slot {ed['slot'] + 1}/"
                 f"{ed['slots_total']} at {ed['name']} — "
                 f"cheer one rival act; cheers and tips "
                 f"decide who takes the slot. Crowd mood "
                 f"{ed['mood']}/100."]
        for show in self._slot_shows(ed):
            lines.append(
                f"• {show['act']} ({show['genre']}) led by "
                f"{show['performer_name']} · cheers "
                f"{show['cheers']} · tips {show['tips']:,}")
        past = [s for s in ed["shows"] if s["won_slot"]]
        if past:
            lines.append("Slot winners so far: " + ", ".join(
                s["act"] for s in past))
        return self._result(
            t, "", True, "\n".join(lines), key, view="shows",
            carnival=self._public_edition(t, ed, key))

    def cheer(self, tenant: str, member: str, ref: str, *,
              name: str = "", op_id: str = "",
              now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key, m = self._member(t, member, name)
        ed, refusal = self._require_pass(t, op_id, key,
                                         m["name"], now)
        if refusal is not None:
            return refusal
        show = self._show_by_ref(ed, ref)
        if show is None or show["slot"] != ed["slot"] \
                or show["resolved"]:
            return self._refuse(
                t, op_id, key, "unknown_act",
                "🎭 That act is not on stage this slot — "
                "here are the rivals who are.", view="shows")
        player = self._player(ed, key, m["name"])
        slot_cheers = ed["cheers"].setdefault(str(ed["slot"]), {})
        if key in slot_cheers:
            return self._result(
                t, op_id, True,
                f"📣 {m['name']}, your cheer this slot is "
                f"already counted — one voice, counted once, "
                f"exactly. The acts thank you.",
                key, view="shows", duplicate_cheer=True,
                carnival=self._public_edition(t, ed, key))
        slot_cheers[key] = show["id"]
        show["cheers"] += 1
        player["cheered_slots"].append(ed["slot"])
        player["score"] += 4
        m["career"]["cheers"] += 1
        t["stats"]["cheers"] += 1
        ed["mood"] = _clamp(ed["mood"] + 1, 0, 100)
        performer = t["npcs"].get(show["performer_id"])
        if performer:
            performer["career"]["cheers"] += 1
        row = t["learning"]["acts"].setdefault(
            show["genre"], {"cheers": 0, "slot_wins": 0})
        row["cheers"] += 1
        return self._result(
            t, op_id, True,
            f"📣 {m['name']} cheers {show['act']} "
            f"({show['genre']})! Cheers {show['cheers']}, "
            f"crowd mood {ed['mood']}/100, +4 score (now "
            f"{player['score']}). If they take the slot, "
            f"their cheerers score again.",
            key, view="shows",
            carnival=self._public_edition(t, ed, key))

    def tip(self, tenant: str, member: str, ref: str,
            amount: int = 0, *, name: str = "",
            op_id: str = "",
            now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key, m = self._member(t, member, name)
        ed, refusal = self._require_pass(t, op_id, key,
                                         m["name"], now)
        if refusal is not None:
            return refusal
        show = self._show_by_ref(ed, ref)
        if show is None or show["slot"] != ed["slot"] \
                or show["resolved"]:
            return self._refuse(
                t, op_id, key, "unknown_act",
                "🎭 That act is not on stage this slot.",
                view="shows")
        pol = ed["policy"]
        amount = int(amount or pol["default_tip"])
        player = self._player(ed, key, m["name"])
        if amount < pol["min_tip"] or \
                player["tips_this_slot"] + amount \
                > pol["max_tip_per_slot"]:
            return self._refuse(
                t, op_id, key, "tip_cap",
                f"💛 Tips run {pol['min_tip']:,}–"
                f"{pol['max_tip_per_slot']:,} per slot "
                f"(anti-farm: money bends the stage a "
                f"little, never buys it). You have tipped "
                f"{player['tips_this_slot']:,} this slot.",
                view="shows")
        if self._wallet_of(tenant, key, m) < amount:
            return self._refuse(
                t, op_id, key, "insufficient",
                f"💛 A {amount:,} tip needs {amount:,} in "
                f"wallet; yours holds "
                f"{self._wallet_of(tenant, key, m):,}.",
                view="shows")
        if not self._move(
                t, tenant, key, "", amount,
                f"tip:{ed['id']}:{show['id']}:{_fp(key)}:"
                f"{player['tips_this_slot']}", "stage tip",
                now):
            return self._refuse(
                t, op_id, key, "ledger_refused",
                "💛 The stage ledger refused that leg — "
                "nothing was charged.", view="shows")
        show["tips"] += amount
        player["tips_this_slot"] += amount
        player["spent"] += amount
        player["score"] += min(10, amount // 100)
        m["career"]["tips"] += amount
        m["career"]["spent"] += amount
        t["stats"]["tips"] += amount
        ed["mood"] = _clamp(ed["mood"] + 1, 0, 100)
        performer = t["npcs"].get(show["performer_id"])
        if performer:
            performer["career"]["tips"] += amount
            performer["career"]["takings"] += amount
        return self._result(
            t, op_id, True,
            f"💛 {m['name']} tips {amount:,} sparks to "
            f"{show['act']} — their slot score rises, crowd "
            f"mood {ed['mood']}/100. Score "
            f"{player['score']}.",
            key, view="shows",
            wallet=self._wallet_of(tenant, key, m),
            carnival=self._public_edition(t, ed, key))

    def quest(self, tenant: str, member: str, *,
              name: str = "", op_id: str = "",
              now: float | None = None,
              claim: bool = False) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key, m = self._member(t, member, name)
        ed, refusal = self._require_pass(t, op_id, key,
                                         m["name"], now)
        if refusal is not None:
            return refusal
        player = self._player(ed, key, m["name"])
        q = ed["quest"]
        progress = {
            "stalls": len(player["stalls_visited"]),
            "games": len(player["games_played"]),
            "cheers": len(player["cheered_slots"])}
        done = all(progress[k] >= q[k]
                   for k in ("stalls", "games", "cheers"))
        status = (f"🗺 {q['title']} quest: stalls "
                  f"{progress['stalls']}/{q['stalls']}, games "
                  f"{progress['games']}/{q['games']}, cheers "
                  f"{progress['cheers']}/{q['cheers']} — "
                  f"bonus {q['bonus']:,} from the pool.")
        if player["quest_claimed"]:
            return self._result(
                t, op_id, True,
                status + " Already claimed, exactly once.",
                key, quest={**q, "progress": progress,
                            "claimed": True},
                carnival=self._public_edition(t, ed, key))
        if not done:
            return self._result(
                t, op_id, True,
                status + " Wander the fair and it completes "
                "itself.",
                key, quest={**q, "progress": progress,
                            "claimed": False},
                carnival=self._public_edition(t, ed, key))
        # complete: claim now (viewing a finished quest pays;
        # the claim flag makes it exactly-once either way)
        room = max(0, ed["policy"]["max_earned_per_edition"]
                   - player["earned"])
        bonus = min(q["bonus"], room, ed["pool"])
        if bonus and not self._move(
                t, tenant, self.ESCROW_ACCOUNT, key, bonus,
                f"quest:{ed['id']}:{_fp(key)}", "quest bonus", now):
            return self._refuse(
                t, op_id, key, "ledger_refused",
                "🗺 The quest ledger refused that leg — "
                "bonus unclaimed, try again.")
        ed["pool"] -= bonus
        player["earned"] += bonus
        player["quest_claimed"] = True
        player["score"] += 25
        m["career"]["quests"] += 1
        m["career"]["earned"] += bonus
        t["stats"]["quests"] += 1
        t["stats"]["paid_out"] += bonus
        return self._result(
            t, op_id, True,
            status + f" Complete! {m['name']} claims "
            f"{bonus:,} sparks and +25 score (now "
            f"{player['score']}).",
            key, quest={**q, "progress": progress,
                        "claimed": True, "bonus_paid": bonus},
            wallet=self._wallet_of(tenant, key, m),
            carnival=self._public_edition(t, ed, key))

    # -- slot resolution / finale ----------------------------------
    def _resolve_slot(self, t: dict, tenant: str, ed: dict,
                      now: float) -> dict[str, Any]:
        """Resolve the current stage slot exactly once: cheers
        and tips (member choices) plus the seeded NPC crowd
        and performer rating decide the winner; its cheerers
        score; stalls restock; per-slot caps reset; mood and
        weather turn."""
        shows = self._slot_shows(ed)
        for show in shows:
            crowd = _rng("crowd", ed["id"], show["id"]).randint(
                0, 60)
            show["score"] = (show["cheers"] * 10
                             + show["tips"] // 50
                             + crowd
                             + (show["rating"] - 1000) // 10)
            show["resolved"] = True
        winner = max(shows, key=lambda s: (s["score"],
                                           s["cheers"],
                                           s["id"]),
                     default=None)
        headline = ""
        if winner is not None:
            winner["won_slot"] = True
            performer = t["npcs"].get(winner["performer_id"])
            if performer:
                performer["career"]["slot_wins"] += 1
            row = t["learning"]["acts"].setdefault(
                winner["genre"], {"cheers": 0, "slot_wins": 0})
            row["slot_wins"] += 1
            cheerers = [k for k, sid in
                        ed["cheers"].get(str(ed["slot"]),
                                         {}).items()
                        if sid == winner["id"]]
            for key in cheerers:
                player = ed["players"].get(key)
                if player:
                    player["score"] += 15
            headline = (f"🎭 {winner['act']} takes slot "
                        f"{ed['slot'] + 1} at {ed['name']} "
                        f"(score {winner['score']}, cheers "
                        f"{winner['cheers']}) — their "
                        f"{len(cheerers)} cheerer(s) +15.")
            ed["mood"] = _clamp(
                ed["mood"] + 3 + len(cheerers), 0, 100)
        for stall in ed["stalls"]:
            stall["stock"] += 4
        for player in ed["players"].values():
            player["plays_this_slot"] = 0
            player["tips_this_slot"] = 0
        ed["slot"] += 1
        hook = self._hook(t, "carnival_slot", headline, now) \
            if headline else None
        return {"slot": ed["slot"], "headline": headline,
                "winner": winner["act"] if winner else "",
                "hook": hook}

    def _finale(self, t: dict, tenant: str, ed: dict,
                now: float) -> dict[str, Any]:
        """Settle the edition exactly once: encore crown,
        finale pool split to top scorers (exact), remainder
        to treasury, honours, learning update, rest."""
        if ed["settled"]:
            return {"already": True}
        ed["settled"] = True
        # encore: most slot wins, then total stage score
        acts: dict[str, dict[str, Any]] = {}
        for show in ed["shows"]:
            row = acts.setdefault(show["act"], {
                "act": show["act"], "wins": 0, "score": 0,
                "performer_id": show["performer_id"],
                "genre": show["genre"]})
            row["wins"] += 1 if show["won_slot"] else 0
            row["score"] += show["score"]
        encore = max(acts.values(),
                     key=lambda r: (r["wins"], r["score"],
                                    r["act"]), default=None)
        if encore:
            ed["encore"] = encore["act"]
            performer = t["npcs"].get(encore["performer_id"])
            if performer:
                performer["career"]["encores"] += 1
                performer["titles"].append(
                    f"Encore of {ed['name']}")
        board = sorted(
            ((k, p) for k, p in ed["players"].items()
             if p["pass"]),
            key=lambda kv: (-kv[1]["score"], kv[1]["name"]))
        ed["leaderboard"] = [
            {"name": p["name"], "score": p["score"],
             "plays": p["plays"], "wins": p["wins"],
             "earned": p["earned"]}
            for _k, p in board[:10]]
        pool = ed["pool"]
        finale_pool = pool * ed["policy"]["finale_share_bps"] \
            // 10_000
        top = board[:5]
        weights = {k: max(1, p["score"]) for k, p in top
                   if p["score"] > 0}
        shares = allocate_exact(finale_pool, weights) \
            if weights else {}
        paid = 0
        payouts = []
        for key, amount in shares.items():
            if amount <= 0:
                continue
            player = ed["players"][key]
            room = max(0, ed["policy"]
                       ["max_earned_per_edition"]
                       - player["earned"])
            amount = min(amount, room)
            if amount and self._move(
                    t, tenant, self.ESCROW_ACCOUNT, key, amount,
                    f"finale:{ed['id']}:{_fp(key)}",
                    "finale share", now):
                paid += amount
                player["earned"] += amount
                member = t["members"].get(key)
                if member:
                    member["career"]["earned"] += amount
                payouts.append({"name": player["name"],
                                "amount": amount,
                                "score": player["score"]})
        remainder = ed["pool"] - paid
        if remainder and self._move(
                t, tenant, self.ESCROW_ACCOUNT, "", remainder,
                f"finale-remainder:{ed['id']}",
                "finale remainder to treasury", now):
            pass
        else:
            remainder = ed["pool"] - paid
        ed["pool"] = 0
        ed["status"] = "finished"
        champion = board[0][1] if board and \
            board[0][1]["score"] > 0 else None
        if champion:
            key = board[0][0]
            member = t["members"].get(key)
            title = (f"{ed['theme']} Carnival Crown, edition "
                     f"{ed['edition']}")
            if member:
                member["titles"].append(title)
                member["honours"].append(
                    f"Top scorer, {ed['name']}")
                member["career"]["crowns"] += 1
        for _key, player in board:
            member = t["members"].get(_key)
            if member:
                member["career"]["best_score"] = max(
                    member["career"]["best_score"],
                    player["score"])
        t["stats"]["paid_out"] += paid
        record = {
            "edition": ed["edition"], "name": ed["name"],
            "theme": ed["theme"], "season": ed["season"],
            "venue": ed["venue"]["district"],
            "encore": ed["encore"],
            "champion": champion["name"] if champion else "",
            "pool_paid": paid, "finale_twist":
            ed["finale_twist"], "at": now}
        t["history"].append(record)
        t["history"] = t["history"][-24:]
        t["hall_of_fame"].append(record)
        t["hall_of_fame"] = t["hall_of_fame"][-24:]
        self._learn_from_edition(t, ed)
        t["next_open_at"] = (ed["closes_at"]
                             + ed["policy"]["rest_hours"]
                             * 3600)
        headline = (
            f"🎆 {ed['name']} finale: {ed['finale_twist']}. "
            f"Encore crown to {ed['encore'] or 'the crowd'}; "
            + (f"{champion['name']} tops the board with "
               f"{champion['score']}." if champion else
               "the board rests this edition.")
            + f" Finale paid {format_big(paid)} sparks.")
        hook = self._hook(t, "carnival_finale", headline, now)
        return {"headline": headline, "payouts": payouts,
                "paid": paid, "encore": ed["encore"],
                "champion": champion["name"] if champion
                else "", "hook": hook}

    def _learn_from_edition(self, t: dict, ed: dict) -> None:
        """Bounded learning: difficulty drifts toward a 45%
        win rate in capped steps; stall editions counted so
        price bands read demand per edition."""
        learn = t["learning"]
        plays = sum(g["plays"] for g in ed["games"])
        wins = sum(g["wins"] for g in ed["games"])
        if plays >= 10:
            rate_bps = wins * 10_000 // plays
            step = _clamp((rate_bps - 4_500) // 10, -150, 150)
            learn["difficulty_bps"] = _clamp(
                int(learn.get("difficulty_bps", 0)) + step,
                -400, 900)
        for stall in ed["stalls"]:
            row = learn["stalls"].setdefault(
                stall["kind"], {"sales": 0, "editions": 0})
            row["editions"] += 1
        learn["editions_learned"] = int(
            learn.get("editions_learned", 0)) + 1

    def _run_due_slots(self, t: dict, tenant: str, now: float,
                       force_all: bool = False,
                       ) -> list[dict[str, Any]]:
        ed = t["current"]
        events: list[dict[str, Any]] = []
        if not ed or ed["status"] != "open":
            return events
        slot_len = ed["policy"]["slot_hours"] * 3600
        while ed["slot"] < ed["slots_total"]:
            due_at = ed["opened_at"] + (ed["slot"] + 1) * slot_len
            if not force_all and now < due_at:
                break
            events.append(self._resolve_slot(t, tenant, ed, now))
        if ed["slot"] >= ed["slots_total"] \
                or now >= ed["closes_at"]:
            events.append({"finale": self._finale(
                t, tenant, ed, now)})
        return events

    def advance(self, tenant: str, *, now: float | None = None,
                force: bool = False, role: str = "member",
                member: str = "", op_id: str = "",
                cfg: dict[str, Any] | None = None,
                saga_brief: dict[str, Any] | None = None,
                ) -> dict[str, Any]:
        """Tick: resolve due slots, settle the finale, rest,
        open the next edition.  Forcing a slot early is
        owner/admin only; the schedule itself is for anyone
        to nudge (a late tick catches up on schedule)."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key = canonical_member_key(member) if member else ""
        ed = t["current"]
        if force and role not in self.ADMIN_ROLES:
            return self._refuse(
                t, op_id, key, "admin_only",
                "🎪 Forcing the stage early is for the group "
                "owner/admin — the schedule runs itself "
                "meanwhile.")
        events: list[dict[str, Any]] = []
        if ed and ed["status"] == "open":
            if force:
                events.append(self._resolve_slot(
                    t, tenant, ed, now))
                if ed["slot"] >= ed["slots_total"]:
                    events.append({"finale": self._finale(
                        t, tenant, ed, now)})
            else:
                events = self._run_due_slots(t, tenant, now)
        t = self._ensure_open(tenant, now, cfg, saga_brief) \
            if not force else t
        ed = t["current"]
        headlines = [e["headline"] for e in events
                     if e.get("headline")]
        finale = next((e["finale"] for e in events
                       if e.get("finale")), None)
        if finale and finale.get("headline"):
            headlines.append(finale["headline"])
        reply = "\n".join(headlines) if headlines else (
            self._status_line(t, ed) if ed else
            "🎪 The fairground rests; the next edition opens "
            "after its rest.")
        hooks = [e["hook"] for e in events if e.get("hook")]
        if finale and finale.get("hook"):
            hooks.append(finale["hook"])
        return self._result(
            t, op_id, True, reply, key, hooks=hooks,
            events=[{k: v for k, v in e.items()
                     if k != "hook"} for e in events],
            carnival=self._public_edition(t, ed, key)
            if ed else None)

    def tick(self, tenant: str, *, now: float | None = None,
             cfg: dict[str, Any] | None = None,
             saga_brief: dict[str, Any] | None = None,
             ) -> dict[str, Any]:
        return self.advance(tenant, now=now, cfg=cfg,
                            saga_brief=saga_brief)

    def cancel(self, tenant: str, *, role: str = "member",
               member: str = "", op_id: str = "",
               now: float | None = None) -> dict[str, Any]:
        """Owner/admin cancel: pass fees refunded from the
        pool (pro-rata exact if prizes already thinned it),
        remainder to treasury, edition closed."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key = canonical_member_key(member) if member else ""
        ed = t["current"]
        if role not in self.ADMIN_ROLES:
            return self._refuse(
                t, op_id, key, "admin_only",
                "🎪 Cancelling the carnival is for the group "
                "owner/admin.")
        if not ed or ed["status"] != "open":
            return self._refuse(
                t, op_id, key, "no_carnival",
                "🎪 No open carnival to cancel.")
        fee = ed["policy"]["pass_fee"]
        holders = [k for k, p in ed["players"].items()
                   if p["pass"]]
        refund_total = min(ed["pool"], fee * len(holders))
        shares = allocate_exact(
            refund_total, {k: fee for k in holders}) \
            if holders and fee else {}
        refunded = 0
        for holder, amount in shares.items():
            if amount and self._move(
                    t, tenant, self.ESCROW_ACCOUNT, holder,
                    amount, f"cancel-refund:{ed['id']}:{_fp(holder)}",
                    "cancel pass refund", now):
                refunded += amount
        remainder = ed["pool"] - refunded
        if remainder:
            self._move(t, tenant, self.ESCROW_ACCOUNT, "",
                       remainder,
                       f"cancel-remainder:{ed['id']}",
                       "cancel remainder to treasury", now)
        ed["pool"] = 0
        ed["status"] = "cancelled"
        ed["settled"] = True
        t["next_open_at"] = now + ed["policy"]["rest_hours"] \
            * 3600
        headline = (f"🎪 {ed['name']} is cancelled by the "
                    f"group admin: {refunded:,} sparks of "
                    f"passes refunded, the fair will return.")
        hook = self._hook(t, "carnival_cancel", headline, now)
        return self._result(
            t, op_id, True, headline, key, hooks=[hook],
            refunded=refunded,
            carnival=self._public_edition(t, ed, key))


    # -- public views ----------------------------------------------
    def _public_edition(self, t: dict, ed: dict | None,
                        member_key: str) -> dict[str, Any] | None:
        if ed is None:
            return None
        board = sorted(
            (p for p in ed["players"].values() if p["pass"]),
            key=lambda p: (-p["score"], p["name"]))
        mine = None
        player = ed["players"].get(member_key) \
            if member_key else None
        if player:
            mine = {
                "pass": player["pass"], "score": player["score"],
                "plays": player["plays"], "wins": player["wins"],
                "earned": player["earned"],
                "spent": player["spent"],
                "charm": player["charm"],
                "charm_charges": player["charm_charges"],
                "quest_claimed": player["quest_claimed"],
                "quest_progress": {
                    "stalls": len(player["stalls_visited"]),
                    "games": len(player["games_played"]),
                    "cheers": len(player["cheered_slots"])}}
        return {
            "id": ed["id"], "edition": ed["edition"],
            "name": ed["name"], "theme": ed["theme"],
            "season": ed["season"], "status": ed["status"],
            "venue": dict(ed["venue"]),
            "festival": ed["festival"],
            "weather": ed["weather"][min(
                ed["slot"], len(ed["weather"]) - 1)]
            if ed["weather"] else "",
            "slot": ed["slot"], "slots_total": ed["slots_total"],
            "mood": ed["mood"], "pool": ed["pool"],
            "sponsor_seed": ed["sponsor_seed"],
            "pass_fee": ed["policy"]["pass_fee"],
            "opened_at": ed["opened_at"],
            "closes_at": ed["closes_at"],
            "finale_twist": ed["finale_twist"],
            "encore": ed["encore"],
            "quest": dict(ed["quest"]),
            "stalls": [{
                "id": s["id"], "kind": s["kind"],
                "name": s["name"], "ware": s["ware"],
                "charm": s["charm"], "price": s["price"],
                "stock": s["stock"], "sold": s["sold"],
                "keeper_name": s["keeper_name"]}
                for s in ed["stalls"]],
            "games": [{
                "id": g["id"], "form": g["form"],
                "stake": g["stake"],
                "keeper_name": g["keeper_name"],
                "keeper_hint": _KEEPER_TRAITS[
                    self._keeper_style(ed, g)],
                "plays": g["plays"], "wins": g["wins"]}
                for g in ed["games"]],
            "shows": [{
                "id": s["id"], "slot": s["slot"],
                "genre": s["genre"], "act": s["act"],
                "performer_name": s["performer_name"],
                "cheers": s["cheers"], "tips": s["tips"],
                "score": s["score"],
                "resolved": s["resolved"],
                "won_slot": s["won_slot"]}
                for s in ed["shows"]],
            "leaderboard": [
                {"name": p["name"], "score": p["score"],
                 "plays": p["plays"], "wins": p["wins"]}
                for p in board[:10]],
            "me": mine,
            "learning": copy.deepcopy(ed["learning"]),
            "fingerprint": ed["fingerprint"],
        }

    def _status_line(self, t: dict, ed: dict | None) -> str:
        if ed is None:
            return ("🎪 No carnival yet — the first edition "
                    "opens on the next tick.")
        if ed["status"] != "open":
            return (f"🎪 {ed['name']} has closed "
                    f"({ed['status']}). Encore: "
                    f"{ed['encore'] or '—'}. The next edition "
                    f"follows its rest.")
        shows = self._slot_shows(ed)
        acts = " vs ".join(s["act"] for s in shows)
        return (
            f"🎪 {ed['name']} — {ed['season']} edition "
            f"{ed['edition']} at {ed['venue']['district']}, "
            f"inside {ed['festival']}. Weather: "
            f"{ed['weather'][ed['slot']]}. Slot "
            f"{ed['slot'] + 1}/{ed['slots_total']}, crowd "
            f"mood {ed['mood']}/100, prize pool "
            f"{format_big(ed['pool'])} sparks. On stage: "
            f"{acts}. Pass {ed['policy']['pass_fee']:,}; "
            f"finale: {ed['finale_twist']}"
            + (f" {ed['saga_pressure']}"
               if ed["saga_pressure"] else ""))

    def view(self, tenant: str, member: str = "", *,
             now: float | None = None,
             cfg: dict[str, Any] | None = None,
             saga_brief: dict[str, Any] | None = None,
             ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._ensure_open(tenant, now, cfg, saga_brief)
        key = canonical_member_key(member) if member else ""
        if key:
            self._member(t, member)
        ed = t["current"]
        return self._result(
            t, "", True, self._status_line(t, ed), key,
            hooks=self._open_hooks.pop(str(tenant), []),
            carnival=self._public_edition(t, ed, key))

    def board(self, tenant: str, member: str = "", *,
              now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._ensure_open(tenant, now)
        key = canonical_member_key(member) if member else ""
        ed = t["current"]
        lines = ["🏅 Carnival scoreboard"]
        if ed:
            public = self._public_edition(t, ed, key)
            for i, row in enumerate(public["leaderboard"], 1):
                lines.append(
                    f"{i}. {row['name']} — {row['score']} "
                    f"({row['wins']}W/{row['plays']} plays)")
            if not public["leaderboard"]:
                lines.append("No passes yet — the board is "
                             "waiting for its first name.")
        for record in reversed(t["hall_of_fame"][-5:]):
            lines.append(
                f"🎆 E{record['edition']} {record['name']}: "
                f"champion {record['champion'] or '—'}, "
                f"encore {record['encore'] or '—'} "
                f"(paid {format_big(record['pool_paid'])})")
        mine = None
        if key:
            _k, m = self._member(t, member)
            mine = {"name": m["name"],
                    "wallet": self._wallet_of(tenant, key, m),
                    "titles": list(m["titles"]),
                    "honours": list(m["honours"]),
                    "career": copy.deepcopy(m["career"])}
        return self._result(
            t, "", True, "\n".join(lines), key, me=mine,
            hall_of_fame=copy.deepcopy(t["hall_of_fame"]),
            stats=dict(t["stats"]),
            learning=copy.deepcopy(t["learning"]),
            carnival=self._public_edition(t, ed, key)
            if ed else None)

    def department_brief(self, tenant: str) -> dict[str, Any]:
        """Read seam for saga/news/other departments."""
        t = self._tenant(tenant)
        ed = t["current"]
        if ed is None or ed["status"] != "open":
            return {"active": False, "department": "carnival"}
        board = sorted(
            (p for p in ed["players"].values() if p["pass"]),
            key=lambda p: -p["score"])
        return {"active": True, "department": "carnival",
                "carnival": ed["id"], "name": ed["name"],
                "edition": ed["edition"], "slot": ed["slot"],
                "mood": ed["mood"], "pool": ed["pool"],
                "leader": board[0]["name"] if board else "",
                "masquerade": self.masquerade_hall(
                    tenant).department_brief(tenant)
                if t.get("masquerade") else
                {"active": False, "department": "masquerade"},
                "hooks": copy.deepcopy(t["hooks"][-5:])}

    # -- masquerade ball (composed department) -------------------
    def masquerade_hall(self, tenant: str):
        """The tenant's masquerade hall, state nested inside
        the carnival tenant record so the existing persisted
        carnival snapshot carries the ball with it -- no new
        store, no new primary.  Bound grounds hand the hall
        the same canonical ledger."""
        from .masquerade import MasqueradeHall
        t = self._tenant(tenant)
        state = t.setdefault("masquerade", {})
        hall = MasqueradeHall(state)
        if self.bound:
            hall.bind_economy(self._economy)
        return hall

    def _masquerade(self, tenant, member, action, args, *,
                    op_id, now, name, role, cfg, saga_brief):
        """Delegate a ``ball*`` verb / ``carnival_ball_*`` tap
        to the masquerade hall with the carnival brief as
        context (mood warms the room, saga bends the finale).
        Unbound, the member purse is mirrored in and out with
        minted adjusted by the mirror delta, so both books
        conserve exactly; bound, both ride the one canonical
        ledger and no mirror exists."""
        t = self._tenant(tenant)
        hall = self.masquerade_hall(tenant)
        key = canonical_member_key(member)
        context = {"carnival": self.department_brief(tenant),
                   "saga": saga_brief or {}}
        mirrored = False
        if not self.bound and key:
            _k, m = self._member(t, member, name)
            ht = hall._tenant(tenant)
            _hk, hm = hall._member(ht, member, name)
            delta = int(m["wallet"]) - int(hm["wallet"])
            if delta:
                hm["wallet"] += delta
                hall.state["minted"] += delta
            mirrored = True
        result = hall.dispatch(
            tenant, member, action, args, op_id=op_id, now=now,
            name=name, role=role, cfg=cfg, context=context)
        if mirrored:
            ht = hall._tenant(tenant)
            hm = ht["members"].get(key)
            if hm is not None:
                delta = int(hm["wallet"]) - int(m["wallet"])
                if delta:
                    m["wallet"] += delta
                    self.state["minted"] += delta
        # ball hooks join the carnival hook log so the hub's
        # living-news publish sees them (department stays
        # "masquerade" on the hook; dedupe by hook id)
        known = {h.get("id") for h in t["hooks"]}
        for hook in result.get("hooks") or []:
            if hook.get("id") not in known:
                t["hooks"].append(copy.deepcopy(hook))
        t["hooks"] = t["hooks"][-60:]
        # bare numbered picks against the carnival session
        # must resolve the ball menu just shown
        if key and result.get("actions"):
            t["sessions"][key] = [
                a["id"] for a in result["actions"]]
        return result

    # -- dispatch: verbs, button ids, numbered picks ----------------
    def dispatch(self, tenant: str, member: str, action: str,
                 args: dict[str, Any] | None = None, *,
                 op_id: str = "", now: float | None = None,
                 name: str = "", role: str = "member",
                 cfg: dict[str, Any] | None = None,
                 saga_brief: dict[str, Any] | None = None,
                 ) -> dict[str, Any]:
        """One entry for command verbs, ``arena:carnival_*``
        button payloads and bare numbered picks against the
        member's live menu session."""
        args = dict(args or {})
        now = time.time() if now is None else now
        a = str(action or "").strip().lower().lstrip("/")
        a = a.removeprefix("arena:")
        t = self._tenant(tenant)
        key = canonical_member_key(member)
        if a.isdigit():
            session = t["sessions"].get(key) or []
            idx = int(a) - 1
            if 0 <= idx < len(session):
                a = session[idx]
            else:
                return self._result(
                    t, "", False,
                    "That number is not on your carnival "
                    "menu — here it is again.", key,
                    reason="bad_pick")
        for prefix in ("arena_carnival_", "arena_carnival",
                       "carnival_", "fair_"):
            if a.startswith(prefix):
                a = a[len(prefix):] or "home"
                break
        if a in ("", "home", "status", "carnival", "fair"):
            return self.view(tenant, member, now=now, cfg=cfg,
                             saga_brief=saga_brief)
        if a == "pass":
            return self.buy_pass(tenant, member, name=name,
                                 op_id=op_id, now=now, cfg=cfg,
                                 saga_brief=saga_brief)
        if a == "stalls":
            if args.get("stall"):
                return self.buy_stall(
                    tenant, member, str(args["stall"]),
                    name=name, op_id=op_id, now=now)
            return self.stalls(tenant, member, now=now)
        if a.startswith("stall_"):
            return self.buy_stall(tenant, member, a[6:],
                                  name=name, op_id=op_id,
                                  now=now)
        if a == "games":
            if args.get("game"):
                return self.play_game(
                    tenant, member, str(args["game"]),
                    str(args.get("approach", "steady")),
                    name=name, op_id=op_id, now=now)
            return self.games(tenant, member, now=now)
        if a.startswith("game_"):
            # button: choose a game, then an approach menu
            t2 = self._ensure_open(tenant, now, cfg)
            ed = t2["current"]
            game = self._game_by_ref(ed, a[5:]) if ed else None
            if game is None:
                return self.games(tenant, member, now=now)
            style = self._keeper_style(ed, game)
            return self._result(
                t2, "", True,
                f"🎯 {game['form']} · stake "
                f"{game['stake']:,} · kept by "
                f"{game['keeper_name']} "
                f"({_KEEPER_TRAITS[style]}). Play it bold "
                f"(big prize, long odds), steady (short "
                f"odds) or clever (in between)?",
                key, view="approach", focus=game["id"],
                carnival=self._public_edition(t2, ed, key))
        if a.startswith("play_"):
            rest = a[5:]
            game_ref, _, approach = rest.rpartition("_")
            return self.play_game(tenant, member, game_ref,
                                  approach or "steady",
                                  name=name, op_id=op_id,
                                  now=now)
        if a == "shows":
            if args.get("act"):
                return self.cheer(tenant, member,
                                  str(args["act"]), name=name,
                                  op_id=op_id, now=now)
            return self.shows(tenant, member, now=now)
        if a.startswith("cheer_"):
            return self.cheer(tenant, member, a[6:],
                              name=name, op_id=op_id, now=now)
        if a.startswith("tip_"):
            rest = a[4:]
            show_ref, _, amount = rest.rpartition("_")
            return self.tip(
                tenant, member, show_ref,
                int(amount) if amount.isdigit() else 0,
                name=name, op_id=op_id, now=now)
        if a == "tip":
            return self.tip(tenant, member,
                            str(args.get("act", "")),
                            int(args.get("amount", 0)),
                            name=name, op_id=op_id, now=now)
        if a == "quest":
            return self.quest(tenant, member, name=name,
                              op_id=op_id, now=now,
                              claim=True)
        if a in ("board", "scoreboard", "honours", "history"):
            return self.board(tenant, member, now=now)
        if a == "advance":
            return self.advance(
                tenant, now=now, force=bool(args.get("force")),
                role=role, member=member, op_id=op_id, cfg=cfg,
                saga_brief=saga_brief)
        if a == "cancel":
            return self.cancel(tenant, role=role,
                               member=member, op_id=op_id,
                               now=now)
        if a == "ball" or a.startswith("ball_") \
                or a == "masquerade" \
                or a.startswith("masquerade_"):
            return self._masquerade(
                tenant, member, a, args, op_id=op_id, now=now,
                name=name, role=role, cfg=cfg,
                saga_brief=saga_brief)
        return self._result(
            t, "", False,
            "Carnival verbs: (status) · pass · stalls · "
            "games · shows · quest · board · advance · "
            "ball (masquerade).",
            key, reason="bad_verb")


# -- integrator surface ---------------------------------------------
def catalog_entries() -> list[dict[str, Any]]:
    return [{"command": c["name"], "what": c["blurb"],
             "usage": f"/{c['name']} {c['args']}".strip(),
             "example": f"/{c['name']}", "group": "carnival"}
            for c in CARNIVAL_COMMAND_INTENTS]


def control_entries() -> list[dict[str, Any]]:
    return [{"command": c["name"], "arity": (0, None),
             "admin": False, "public": True,
             "help": {"what": c["blurb"],
                      "usage": f"/{c['name']} {c['args']}".strip(),
                      "example": f"/{c['name']}",
                      "related": ["arena_carnival"]}}
            for c in CARNIVAL_COMMAND_INTENTS]


def parity_cells() -> list[dict[str, Any]]:
    cells = []
    for intent in CARNIVAL_COMMAND_INTENTS:
        for surface in ("wa-whatsmeow", "wa-cloud", "telegram",
                        "numbered"):
            cells.append({
                "command": intent["name"], "surface": surface,
                "status": "works" if surface == "numbered"
                else "degraded",
                "note": "buttons code-rendered, live tap not "
                        "probed" if surface != "numbered"
                else "numbered fallback always works"})
    return cells


def carnival_integrator_bundle() -> dict[str, Any]:
    return {"catalog": catalog_entries(),
            "control": control_entries(),
            "parity": parity_cells(),
            "intents": declared_carnival_commands(),
            "grounds_factory": CarnivalGrounds,
            "fake_legs": "unbound only; bound grounds ride "
                         "the canonical group ledger",
            "note": "Integrator wires: binding/control/parity/"
                    "WA route arena_carnival* + "
                    "arena:carnival_*, one persisted grounds "
                    "per arena store, tick beside department "
                    "ticks, hooks into living news + saga "
                    "brief in, EconomyBinding canonical legs "
                    "via bind_economy, legs[] on every result. "
                    "Masquerade ball composed behind the "
                    "carnival_ball door (masquerade.py, zero "
                    "new primaries)."}


def audit_carnival(grounds: CarnivalGrounds | None = None,
                   ) -> dict[str, Any]:
    grounds = grounds or CarnivalGrounds()
    ids_ok = True
    for t in grounds.state["tenants"].values():
        ed = t["current"]
        if not ed:
            continue
        for section in ("stalls", "games", "shows"):
            ids = [row["id"] for row in ed[section]]
            ids_ok = ids_ok and len(ids) == len(set(ids))
        ids_ok = ids_ok and ed["pool"] >= 0
    return {"conservation": grounds.audit_conservation(),
            "ids_ok": ids_ok,
            "commands": len(CARNIVAL_COMMAND_INTENTS),
            "approaches": list(APPROACHES), "fake_legs": True,
            "surfaces": ["edition", "pass", "stalls", "games",
                         "approaches", "charms", "stage",
                         "cheers", "tips", "quest", "mood",
                         "finale", "encore", "learning",
                         "masquerade", "hooks", "cancel"]}
