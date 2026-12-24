"""Arena masquerade: the living masked ball members can enter.

The carnival (``carnival.py``) is the fairground, the guilds
(``guilds.py``) are the banners, the seasonal engine names the
observance and the championship fills a bracket -- but until now
the world had no room where identity itself is the game.  This
department is that room: a generated masquerade ball where every
member dances behind a generated mask, masked guests carry
hidden houses and wishes, whispered clues accumulate, and the
unmasking finale reveals who was who.  It composes with the
departments around it instead of duplicating them:

* **Generated, never a preset ball.**  Each tenant edition
  composes its own night from seeded slots: the tenant's
  rotating design identity for the day (Neon Empire / Royal
  Ledger / Lagos Pop, via ``designux.identity.theme_for_day``),
  a name novelty-checked against the tenant's own history, a
  venue district from the generated world map, a host and
  orchestra, masked guests (mask x temperament x hidden house
  x secret wish x clue fragments), a generated ball quest and
  a finale twist.  Context briefs bend genesis when the caller
  passes them: the carnival's mood warms the room, the top
  guild's banner becomes one of the hidden houses, the
  seasonal observance frames the night, the championship
  champion arrives as guest of honour, a saga chapter sets
  the finale.  Same tenant + edition reproduces the same ball
  on every surface; a different tenant walks a different ball.
  Tenant locale/timezone from config dates the ball in the
  room's own clock (UTC fallback is labelled, never silent).
* **Masks are real privacy, not decoration.**  Members appear
  in every group-facing reply, board and hook only under their
  generated mask alias; masked guests' real names and houses
  stay out of every public view until the unmasking finale.
  Display names are phone/JID-redacted and member keys never
  appear in a reply or view.
* **Choices bend outcomes.**  Dancing daring / graceful /
  witty against a guest's temperament builds (or cools)
  chemistry; whispers earn clue fragments in a fixed order
  (temperament, house motto, secret wish) so deduction is
  earned, not guessed blind; an unmasking guess that lands
  pays score and favour, a wrong guess cools that guest and
  burns one of a capped number of guesses; gifts of favour
  warm the room, and room warmth bends every dance a little.
  Outcomes are deterministic per attempt, so a retry can
  never reroll a cooled guest into a triumph.
* **A conserved ballroom economy.**  Entry fees flow member ->
  ``masquerade:escrow`` prize pool; the sponsor seed is
  treasury-first (minted remainder labelled ``fake`` unbound,
  never minted bound); favour gifts flow member -> treasury
  (the house keeps them); the quest bonus, finale shares and
  cancellation entry refunds flow escrow -> member, exact to
  the spark (``allocate_exact``), with the finale remainder to
  treasury.  ``minted - burned`` always equals wallets +
  treasury + escrow (:meth:`MasqueradeHall.audit_conservation`),
  and every result carries its pure ledger ``legs``.  Bound via
  :meth:`MasqueradeHall.bind_economy`, every leg rides the
  canonical group ledger under a deterministic
  ``arena:masquerade:`` op id, exactly once.
* **Anti-farm by construction.**  Entry gates play; dances,
  whispers and guesses are capped per round and per edition;
  winnings are capped per member per edition; prizes can never
  exceed the pool that actually holds them; the quest claims
  once.  Farming the ball is bounded, disclosed work.
* **Hidden honours with stages.**  Career counters (correct
  unmaskings, dances, crowns, balls attended) advance secret
  honour lines through named stages; a stage is announced the
  moment it is crossed and only ever shown to its holder --
  the public board carries masks and scores, never secrets.
* **It learns.**  Dance styles, guest temperaments and
  orchestra genres that the room actually chooses are weighted
  up next edition (with an exploration floor so the ball never
  freezes) and entry demand bends the fee inside hard clamps.
  The learning snapshot used is printed in the edition spec,
  so the bend is auditable, never a vibe.
* **Buttons everywhere, public-first, no new primaries.**  The
  ball is reached through the existing carnival door: every
  reply carries a WhatsApp render, a Telegram keyboard and a
  numbered fallback from the one menu model, with dynamic
  actions (enter, pick a masked guest, pick a dance style,
  whisper, guess a house, gift favour) under the
  ``carnival_ball_*`` action namespace the hub already routes.
  Any member of any group may view, enter and play; only group
  owner/admin may force a round or cancel (with refunds).
  The integrator may later promote typed verbs; nothing here
  needs a new registry entry to be reachable today.

Nothing here sends or touches the network; transitions emit
news/saga hooks for the integrator to publish.
"""
from __future__ import annotations

import copy
import hashlib
import random
import re
import time
from datetime import datetime, timezone
from typing import Any

from ..community.group_economy import canonical_member_key
from ..designux.identity import theme_family, theme_for_day
from .empire import format_big, redact_phones, safe_name
from .festival import generate_world_map
from .menus import Menu, MenuAction, render_numbered, \
    render_telegram, render_whatsapp
from .tournament import allocate_exact

__all__ = [
    "MasqueradeError", "MasqueradeHall", "DANCE_STYLES",
    "TEMPERAMENTS", "HONOUR_LINES", "resolve_masquerade_policy",
    "generate_masquerade", "learning_weights",
    "masquerade_integrator_bundle", "audit_masquerade",
]

#: How a dance is led.  Each style answers one temperament:
#: daring thrills the bold, grace melts the graceful, wit
#: delights the witty -- and the room can read the hint trait
#: a whisper reveals, never the temperament itself.
DANCE_STYLES = ("daring", "graceful", "witty")
TEMPERAMENTS = ("bold", "graceful", "witty")
_STYLE_ANSWERS = {"daring": "bold", "graceful": "graceful",
                  "witty": "witty"}
# style -> (base score, chemistry gain on a match)
_STYLE_TABLE = {"daring": (26, 3), "graceful": (18, 2),
                "witty": (22, 2)}

#: Secret honour lines: career counter -> stage thresholds and
#: the title each stage grants.  Stages are announced when
#: crossed and shown only to the holder; nothing lists the
#: un-earned stages anywhere a member can read.
HONOUR_LINES: dict[str, tuple[tuple[int, str], ...]] = {
    "unmaskings": ((1, "First Unmasking"),
                   (3, "Reader of Masks"),
                   (7, "Veil Piercer"),
                   (15, "The One Who Knew")),
    "dances": ((5, "Light Steps"),
               (20, "Floor Favourite"),
               (50, "Midnight Dancer"),
               (120, "Sovereign of the Floor")),
    "crowns": ((1, "Masked Sovereign"),
               (3, "Thrice Crowned Behind the Mask"),
               (7, "The Ballroom Remembers")),
    "balls": ((1, "First Mask"),
              (5, "Ballroom Regular"),
              (15, "Fixture of the Season")),
    "whispers": ((10, "Keeper of Whispers"),
                 (40, "The Walls Confide")),
}


class MasqueradeError(ValueError):
    """Refused loudly, never silently defaulted."""


# ── policy ────────────────────────────────────────────────────────

_DEFAULT_POLICY = {
    "entry_fee": 250,           # sparks, member -> prize pool
    "sponsor_seed": 6_000,      # capped sponsor leg to pool
    "guest_count": 8,           # 6..10 masked guests
    "duration_hours": 48.0,     # one ball
    "round_hours": 8.0,         # dance-card round cadence
    "rest_hours": 24.0,         # between balls
    "quest_bonus": 500,         # capped, paid from pool
    "finale_share_bps": 8_000,  # of remaining pool to scorers
    "max_dances_per_round": 3,
    "max_dances": 18,
    "max_whispers_per_round": 3,
    "max_guesses": 6,
    "max_earned_per_edition": 20_000,
    "min_gift": 10,
    "max_gift_per_round": 2_000,
    "default_gift": 100,
    "npc_roster": 24,
}


def resolve_masquerade_policy(
        cfg: dict[str, Any] | None) -> dict[str, Any]:
    """Tenant ball policy, clamped: config tunes, never breaks
    the pool, the caps or the cadence."""
    raw = (cfg or {}).get("masquerade") or {}
    if not isinstance(raw, dict):
        raw = {}
    pol = dict(_DEFAULT_POLICY)
    for key in pol:
        if key in raw:
            try:
                pol[key] = type(pol[key])(raw[key])
            except (TypeError, ValueError):
                pass
    pol["entry_fee"] = max(0, min(1_000_000, int(pol["entry_fee"])))
    pol["sponsor_seed"] = max(
        0, min(10_000_000, int(pol["sponsor_seed"])))
    pol["guest_count"] = max(6, min(10, int(pol["guest_count"])))
    for key in ("duration_hours", "round_hours", "rest_hours"):
        pol[key] = max(0.05, min(24 * 30, float(pol[key])))
    pol["round_hours"] = min(pol["round_hours"],
                             pol["duration_hours"])
    pol["quest_bonus"] = max(0, min(1_000_000,
                                    int(pol["quest_bonus"])))
    pol["finale_share_bps"] = max(
        0, min(10_000, int(pol["finale_share_bps"])))
    for key in ("max_dances_per_round", "max_dances",
                "max_whispers_per_round", "max_guesses"):
        pol[key] = max(1, min(500, int(pol[key])))
    pol["max_dances_per_round"] = min(
        pol["max_dances_per_round"], pol["max_dances"])
    pol["max_earned_per_edition"] = max(
        0, min(100_000_000, int(pol["max_earned_per_edition"])))
    pol["min_gift"] = max(1, int(pol["min_gift"]))
    pol["max_gift_per_round"] = max(
        pol["min_gift"], min(10_000_000,
                             int(pol["max_gift_per_round"])))
    pol["default_gift"] = max(
        pol["min_gift"], min(pol["max_gift_per_round"],
                             int(pol["default_gift"])))
    pol["npc_roster"] = max(12, min(64, int(pol["npc_roster"])))
    return pol


def _tenant_clock(cfg: dict[str, Any] | None,
                  now: float) -> dict[str, Any]:
    """The room's own date line: tenant locale/timezone from
    config (flat or nested profile), UTC fallback labelled."""
    cfg = cfg or {}
    profile = cfg.get("profile") or {}
    if not isinstance(profile, dict):
        profile = {}

    def pick(key: str, default: str) -> str:
        value = cfg.get(key, profile.get(key, default))
        return str(value or default)

    locale = pick("locale", "en").replace("_", "-")
    if not re.fullmatch(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*",
                        locale):
        locale = "en"
    tz_name = pick("timezone", "UTC")
    fallback = False
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(tz_name)
    except Exception:  # noqa: BLE001 - labelled fallback
        tz, tz_name, fallback = timezone.utc, "UTC", True
    moment = datetime.fromtimestamp(now, tz)
    return {"locale": locale, "timezone": tz_name,
            "timezone_fallback": fallback,
            "local_date": moment.date().isoformat(),
            # display form survives phone redaction (an ISO
            # date + time reads as a phone number to it)
            "local_date_display": moment.strftime("%d %b %Y"),
            "local_time": moment.strftime("%H:%M")}


# ── generation banks (slots, never a preset ball) ────────────────

_THEME_FLAVOUR = {
    # design-identity family -> (name adjectives, orchestra
    # genres, room dressing lines)
    "neon": (("Neon", "Electric", "Midnight", "Chrome"),
             ("synth waltz", "laser strings", "pulse brass"),
             "laser ribbons over a mirrored floor"),
    "royal": (("Velvet", "Ivory", "Gilded", "Crimson"),
              ("string quartet", "harpsichord trio",
               "court brass"),
              "candlelight on marble and gold leaf"),
    "lagos_pop": (("Golden", "Scarlet", "Emerald", "Solar"),
                  ("highlife horns", "talking-drum ensemble",
                   "afrobeats strings"),
                  "ankara banners and warm lantern light"),
}
_NAME_NOUN = ("Mirror", "Lantern", "Comet", "Garden", "Crown",
              "River", "Bell", "Signal", "Harbour", "Bridge")
_MASK_ADJ = ("Velvet", "Scarlet", "Ivory", "Onyx", "Golden",
             "Silver", "Emerald", "Crimson", "Midnight", "Amber",
             "Jade", "Crystal")
_MASK_NOUN = ("Fox", "Owl", "Peacock", "Violin", "Comet",
              "Lantern", "Mirror", "Raven", "Orchid", "Falcon",
              "Marigold", "Cipher")
_HOUSE_SHAPES = ("House {noun}", "{adj} {noun} Circle",
                 "The {noun} Society", "{adj} {noun} Guild")
_HOUSE_MOTTOS = ("we arrive unseen, we leave remembered",
                 "every ledger balances at midnight",
                 "the drum decides, the feet obey",
                 "no door is locked to a friend",
                 "we keep our word and our secrets",
                 "gold is quiet, loyalty is loud",
                 "the river remembers every crossing",
                 "we dance first and bargain after")
_WISHES = ("to be guessed correctly before midnight",
           "one dance that nobody photographs",
           "to hear their house motto spoken aloud",
           "a partner who leads without counting steps",
           "to leave with a secret still intact",
           "the last dance, whoever asks",
           "to be surprised by someone new",
           "a toast in their honour, mask on")
_TRAITS = {
    "bold": "laughs loud, steps first, dares the room",
    "graceful": "moves like the music is following them",
    "witty": "every sentence lands like a punchline",
}
_FINALE_TWISTS = ("every mask comes off at the final bell",
                  "the host reads the guesses aloud, mask by mask",
                  "the orchestra plays the sovereign's choice",
                  "lanterns dim and the houses are named",
                  "the last dance is danced unmasked",
                  "confetti spells the winning mask")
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
_BARKER = (
    "🎭 Masks on — {name} opens at {venue}!",
    "🪩 The orchestra tunes: {name} has begun!",
    "✨ {name} lights {venue} — who is behind the masks?",
    "🎻 Hear that waltz? {name} is open!",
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

    Popularity weights carry an exploration floor (every style,
    temperament and genre keeps weight >= 100) so the ball
    keeps trying new things; the entry-fee demand bend is hard
    clamped.  Pure function of the tenant's learning record."""
    learn = learning or {}

    def weights(section: str, keys: Any) -> dict[str, int]:
        rows = learn.get(section) or {}
        out = {}
        for key in keys:
            row = rows.get(key) or {}
            plays = int(row.get("plays", 0) or 0)
            out[key] = 100 + min(400, plays * 10)
        return out

    genres = sorted({g for _a, gs, _d in _THEME_FLAVOUR.values()
                     for g in gs})
    entries = int(learn.get("entries", 0) or 0)
    editions = max(1, int(learn.get("editions_learned", 0) or 0))
    fee_bps = _clamp(10_000 + (entries * 100 // editions) - 300,
                     9_000, 11_500) if entries else 10_000
    return {
        "style_weights": weights("styles", DANCE_STYLES),
        "temperament_weights": weights("temperaments",
                                       TEMPERAMENTS),
        "genre_weights": weights("genres", genres),
        "fee_bps": fee_bps,
    }


def _weighted_choice(rng: random.Random, keys: list[str],
                     weights: dict[str, int]) -> str:
    total = sum(max(1, weights.get(k, 100)) for k in keys)
    roll = rng.randrange(total)
    for key in keys:
        roll -= max(1, weights.get(key, 100))
        if roll < 0:
            return key
    return keys[-1]


def generate_masquerade(tenant: str, edition: int, now: float, *,
                        cfg: dict[str, Any] | None = None,
                        past_names: Any = (),
                        learning: dict[str, Any] | None = None,
                        context: dict[str, Any] | None = None,
                        ) -> dict[str, Any]:
    """Compose one ball edition.  Pure function of (tenant,
    edition, tenant-local day, policy, history, learning,
    context briefs): replaying genesis reproduces the same
    ball everywhere.  Guest *people* are bound by the hall
    from its persistent NPC roster; this spec carries the
    masked slots, houses and secrets."""
    pol = resolve_masquerade_policy(cfg)
    clock = _tenant_clock(cfg, now)
    rng = _rng("masquerade", tenant, edition)
    ctx = context or {}
    # the tenant's rotating design identity for its own day:
    # Neon Empire / Royal Ledger / Lagos Pop take their turns
    local_day = datetime.fromisoformat(clock["local_date"]).date()
    decision = theme_for_day(str(tenant), local_day)
    family = theme_family(decision.theme)
    flavour = _THEME_FLAVOUR.get(
        family.name, _THEME_FLAVOUR["royal"])
    adjs, genres, dressing = flavour
    past = set(past_names or ())
    name = ""
    for _attempt in range(32):
        name = (f"The {rng.choice(adjs)} {rng.choice(_NAME_NOUN)} "
                f"Masquerade")
        if name not in past:
            break
    world_map = generate_world_map(tenant)
    venue = rng.choice(world_map["districts"])
    weights = learning_weights(learning)
    entry_fee = max(0, pol["entry_fee"] * weights["fee_bps"]
                    // 10_000)
    rounds_total = max(1, int(pol["duration_hours"]
                              // pol["round_hours"]))
    orchestra = _weighted_choice(rng, list(genres),
                                 weights["genre_weights"])
    # hidden houses: generated banners, with the top guild's
    # banner seated among them when the guild brief names one
    houses: list[dict[str, Any]] = []
    guild = ctx.get("guild") or {}
    top_guild = safe_name(str(guild.get("top_guild") or ""), "")
    if top_guild:
        houses.append({"name": top_guild,
                       "motto": rng.choice(_HOUSE_MOTTOS),
                       "guild_banner": True})
    seen_houses = {h["name"].lower() for h in houses}
    while len(houses) < 4:
        house_name = rng.choice(_HOUSE_SHAPES).format(
            adj=rng.choice(_MASK_ADJ), noun=rng.choice(_NAME_NOUN))
        if house_name.lower() in seen_houses:
            continue
        seen_houses.add(house_name.lower())
        houses.append({"name": house_name,
                       "motto": rng.choice(_HOUSE_MOTTOS),
                       "guild_banner": False})
    for house in houses:
        house["id"] = "house-" + _fp(tenant, edition,
                                     house["name"])
    tournament = ctx.get("tournament") or {}
    champion = safe_name(str(tournament.get("champion") or ""), "")
    seasonal = ctx.get("seasonal") or {}
    observance = safe_name(
        str(seasonal.get("observance") or seasonal.get("name")
            or ""), "")
    carnival = ctx.get("carnival") or {}
    warmth = _clamp(int(carnival.get("mood", 50) or 50), 0, 100) \
        if carnival else 50
    guests = []
    used_masks: set[str] = set()
    for index in range(pol["guest_count"]):
        mask = ""
        for _attempt in range(32):
            mask = (f"the {rng.choice(_MASK_ADJ)} "
                    f"{rng.choice(_MASK_NOUN)}")
            if mask not in used_masks:
                break
        used_masks.add(mask)
        house = rng.choice(houses)
        guests.append({
            "id": "guest-" + _fp(tenant, edition, index, mask),
            "mask": mask,
            "temperament": _weighted_choice(
                rng, list(TEMPERAMENTS),
                weights["temperament_weights"]),
            "house_id": house["id"],
            "wish": rng.choice(_WISHES),
            "guest_of_honour": bool(champion and index == 0),
            "npc_id": "", "npc_name": "",
            "chemistry": {}, "dances": 0, "gifts": 0,
            "unmasked_by": "",
        })
    quest = {
        "dances": rng.randint(3, 5),
        "whispers": rng.randint(2, 4),
        "unmaskings": 1,
        "bonus": pol["quest_bonus"],
        "title": (f"{rng.choice(_MASK_ADJ)} "
                  f"{rng.choice(_MASK_NOUN)} Confidant"),
    }
    twist = rng.choice(_FINALE_TWISTS)
    frame = ""
    if observance:
        frame = (f"The ball is held inside {observance}; "
                 f"the room dresses for it.")
    saga = ctx.get("saga") or {}
    if saga.get("active") and saga.get("title"):
        twist = (f"the saga chapter sets the finale — "
                 f"{safe_name(str(saga['title']))}")
    return {
        "id": "ball-" + _fp(tenant, edition, name),
        "edition": int(edition), "name": name,
        "theme": family.display, "theme_family": family.name,
        "theme_source": decision.source,
        "venue": {"district": venue["name"],
                  "kind": venue["kind"]},
        "dressing": dressing, "orchestra": orchestra,
        "clock": clock, "frame": frame,
        "champion_guest": champion,
        "rounds_total": rounds_total,
        "entry_fee": entry_fee,
        "houses": houses, "guests": guests, "quest": quest,
        "finale_twist": twist, "starting_warmth": warmth,
        "policy": pol, "learning": weights,
        "fingerprint": _fp("masquerade", tenant, edition, name,
                           venue["name"], family.name),
    }


def _career() -> dict[str, Any]:
    return {"balls": 0, "entries": 0, "dances": 0, "whispers": 0,
            "guesses": 0, "unmaskings": 0, "gifts": 0,
            "quests": 0, "crowns": 0, "earned": 0, "spent": 0,
            "best_score": 0}


def _npc_career() -> dict[str, Any]:
    return {"balls": 0, "dances": 0, "gifts": 0,
            "times_unmasked": 0, "hosted": 0, "played": 0}


class MasqueradeHall:
    """One ballroom, many tenants, conserved money,
    exactly-once.  Unbound it keeps its own book (genesis
    grants and the sponsor remainder are labelled ``fake``);
    bound, every leg rides the canonical group ledger."""

    ESCROW_ACCOUNT = "masquerade:escrow"
    ADMIN_ROLES = ("owner", "admin", "group_owner",
                   "group_admin")

    def __init__(self, state: dict[str, Any] | None = None,
                 economy: Any = None):
        self.state: dict[str, Any] = state if state is not None \
            else {}
        self.state.setdefault("version", 1)
        self.state.setdefault("tenants", {})
        self.state.setdefault("minted", 0)
        self.state.setdefault("burned", 0)
        self._economy = economy
        self._open_hooks: dict[str, list[dict[str, Any]]] = {}

    def bind_economy(self, economy: Any) -> "MasqueradeHall":
        """Bind to the canonical GroupEconomy: from here every
        money leg is a ledger move, never the department's own
        purse.  Idempotent for the same economy; rebinding to a
        different one is refused loudly."""
        if self._economy is not None and economy is not None \
                and self._economy is not economy:
            raise MasqueradeError(
                "masquerade hall already bound to another "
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
        return f"arena:masquerade:{_fp(tenant)}:{leg}"

    @staticmethod
    def _role(account: str) -> str:
        if account == "":
            return "treasury"
        if account == MasqueradeHall.ESCROW_ACCOUNT:
            return "escrow"
        return "member"

    def _wallet_of(self, tenant: str, key: str,
                   m: dict) -> int:
        if self.bound:
            return int(self._economy.balance(tenant, key))
        return int(m["wallet"])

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
                f"arena masquerade {reason}"[:300],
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
            "learning": {"styles": {}, "temperaments": {},
                         "genres": {}, "entries": 0,
                         "editions_learned": 0},
            "stats": {"balls": 0, "entries": 0, "dances": 0,
                      "whispers": 0, "guesses": 0,
                      "unmaskings": 0, "gifts": 0,
                      "paid_out": 0, "quests": 0}})

    def _member(self, t: dict, member: str,
                name: str = "") -> tuple[str, dict[str, Any]]:
        key = canonical_member_key(member)
        if not key:
            raise MasqueradeError("member required")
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
                "department": "masquerade", "at": now,
                "saga_pressure": "masquerade"}
        t["hooks"].append(hook)
        t["hooks"] = t["hooks"][-60:]
        return hook

    def _award_honours(self, m: dict) -> list[str]:
        """Advance secret honour lines from career counters;
        returns stage titles newly crossed (announced once,
        shown only to the holder)."""
        fresh = []
        held = {h["title"] for h in m["honours"]}
        for counter, stages in HONOUR_LINES.items():
            value = int(m["career"].get(counter, 0) or 0)
            for stage_no, (threshold, title) in enumerate(
                    stages, 1):
                if value >= threshold and title not in held:
                    m["honours"].append({
                        "line": counter, "stage": stage_no,
                        "title": title})
                    if title not in m["titles"]:
                        m["titles"].append(title)
                    fresh.append(title)
        return fresh

    # -- roster ---------------------------------------------------
    def _ensure_roster(self, t: dict, tenant: str,
                       pol: dict[str, Any]) -> None:
        """The persistent ballroom people: hosts, orchestra and
        masked guests generated once per tenant, then careers
        evolve ball over ball."""
        if len(t["npcs"]) >= pol["npc_roster"]:
            return
        rng = _rng("masquerade-roster", tenant)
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
                "district": rng.choice(districts),
                "titles": [], "career": _npc_career()}

    def _staff(self, t: dict, tenant: str, spec: dict) -> None:
        """Bind masked slots to roster people, seeded by edition
        so replay staffs the same ball.  The champion guest of
        honour keeps the champion's name behind the mask."""
        rng = _rng("masquerade-staff", tenant, spec["edition"])
        npcs = sorted(t["npcs"].values(), key=lambda n: n["id"])
        rng.shuffle(npcs)
        cursor = 0

        def next_npc() -> dict:
            nonlocal cursor
            npc = npcs[cursor % len(npcs)]
            cursor += 1
            return npc

        host = next_npc()
        spec["host_name"] = host["name"]
        host["career"]["hosted"] += 1
        host["career"]["balls"] += 1
        for guest in spec["guests"]:
            npc = next_npc()
            guest["npc_id"] = npc["id"]
            guest["npc_name"] = spec["champion_guest"] \
                if guest["guest_of_honour"] \
                and spec["champion_guest"] else npc["name"]
            npc["career"]["balls"] += 1

    # -- menus / results ------------------------------------------
    def _menu_actions(self, t: dict, member_key: str,
                      view: str = "home",
                      focus: str = "") -> list[MenuAction]:
        ed = t["current"]
        actions: list[MenuAction] = []
        if ed and ed["status"] == "open" and view in (
                "guests", "whisper", "guess", "gift"):
            verb = {"guests": "dance", "whisper": "whisper",
                    "guess": "guess", "gift": "gift"}[view]
            icon = {"dance": "💃", "whisper": "🤫",
                    "guess": "🎭", "gift": "💛"}[verb]
            for guest in ed["guests"][:8]:
                actions.append(MenuAction(
                    f"carnival_ball_{verb}_{guest['id']}",
                    f"{icon} {guest['mask']}",
                    "arena_carnival", hint=guest["id"]))
            actions.append(MenuAction(
                "carnival_ball", "⬅ Masquerade",
                "arena_carnival"))
            return actions[:10]
        if ed and ed["status"] == "open" and view == "style":
            guest = self._guest_by_ref(ed, focus)
            if guest:
                for style in DANCE_STYLES:
                    actions.append(MenuAction(
                        f"carnival_ball_dance_{guest['id']}"
                        f"_{style}",
                        f"{style.title()} with {guest['mask']}",
                        "arena_carnival", hint=style))
            actions.append(MenuAction(
                "carnival_ball_guests", "⬅ Guests",
                "arena_carnival"))
            return actions[:10]
        if ed and ed["status"] == "open" and view == "house":
            guest = self._guest_by_ref(ed, focus)
            if guest:
                for index, house in enumerate(ed["houses"]):
                    actions.append(MenuAction(
                        f"carnival_ball_guess_{guest['id']}"
                        f"_{index}",
                        f"🎭 {guest['mask']} is {house['name']}",
                        "arena_carnival", hint=str(index)))
            actions.append(MenuAction(
                "carnival_ball_guess", "⬅ Guests",
                "arena_carnival"))
            return actions[:10]
        if ed and ed["status"] == "open":
            player = ed["players"].get(member_key)
            if not player or not player.get("entered"):
                actions.append(MenuAction(
                    "carnival_ball_enter",
                    f"🎭 Enter · {ed['entry_fee']:,}",
                    "arena_carnival"))
            actions += [
                MenuAction("carnival_ball_guests",
                           "💃 Dance card", "arena_carnival"),
                MenuAction("carnival_ball_whisper",
                           "🤫 Whisper for clues",
                           "arena_carnival"),
                MenuAction("carnival_ball_guess",
                           "🎭 Unmask a guest",
                           "arena_carnival"),
                MenuAction("carnival_ball_gift",
                           "💛 Gift favour", "arena_carnival"),
                MenuAction("carnival_ball_quest",
                           "🗝 Ball quest", "arena_carnival"),
            ]
        actions += [
            MenuAction("carnival_ball_board", "🏅 Ball board",
                       "arena_carnival"),
            MenuAction("carnival_ball_advance",
                       "▶ Run due rounds", "arena_carnival"),
            MenuAction("carnival_home", "🎪 Carnival",
                       "arena_carnival"),
        ]
        return actions[:10]

    def _menu(self, t: dict, member_key: str, title: str,
              view: str = "home",
              focus: str = "") -> dict[str, Any]:
        menu = Menu(id="masquerade", title=redact_phones(title),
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
        title = f"🎭 {ed['name']}" if ed else "🎭 Masquerade"
        legs = t.pop("_pending_legs", [])
        out = {"ok": ok, "reply": redact_phones(reply),
               "plain": redact_phones(reply),
               "alt_text": redact_phones(
                   f"Masquerade update: {reply.splitlines()[0]}"
                   if reply else "Masquerade update"),
               "legs": legs, **extra}
        out.update(self._menu(t, member_key, title, view, focus))
        out["menu"] = {"whatsapp": out["whatsapp"],
                       "telegram": out["telegram"],
                       "numbered": out["numbered"],
                       "actions": out["actions"]}
        return self._record(t, op_id, out)

    # -- lookups --------------------------------------------------
    @staticmethod
    def _guest_by_ref(ed: dict, ref: str) -> dict | None:
        ref = str(ref or "").strip()
        low = ref.lower()
        for guest in ed["guests"]:
            if ref == guest["id"] or low in (
                    guest["mask"], guest["mask"].removeprefix(
                        "the ")):
                return guest
        hits = [g for g in ed["guests"]
                if g["mask"].lower().startswith(low) and low]
        return hits[0] if len(hits) == 1 else None

    @staticmethod
    def _house_by_ref(ed: dict, ref: str) -> dict | None:
        ref = str(ref or "").strip()
        if ref.isdigit() and int(ref) < len(ed["houses"]):
            return ed["houses"][int(ref)]
        low = ref.lower()
        for house in ed["houses"]:
            if ref == house["id"] or low == house["name"].lower():
                return house
        hits = [h for h in ed["houses"]
                if h["name"].lower().startswith(low) and low]
        return hits[0] if len(hits) == 1 else None

    @staticmethod
    def _mask_for(ed: dict, member_key: str) -> str:
        rng = _rng("member-mask", ed["id"], member_key)
        return (f"the {rng.choice(_MASK_ADJ)} "
                f"{rng.choice(_MASK_NOUN)}")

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
            raise MasqueradeError("grant amount must be positive")
        key, m = self._member(t, member, name)
        if self.bound:
            from .tick_hooks import EconomyBinding
            op = op_id or f"grant:{_fp(key)}:{int(amount)}"
            ok = EconomyBinding(self._economy).credit_earn(
                tenant, key, int(amount),
                "arena masquerade grant", "arena:masquerade",
                float(now if now is not None else time.time()),
                self._leg_op(tenant, op))
            if not ok:
                raise MasqueradeError(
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
                "honours": copy.deepcopy(m["honours"]),
                "career": copy.deepcopy(m["career"])}

    def snapshot(self) -> dict[str, Any]:
        return copy.deepcopy(self.state)

    @classmethod
    def restore(cls, snapshot: dict[str, Any]) -> "MasqueradeHall":
        return cls(copy.deepcopy(snapshot))

    # -- edition lifecycle ----------------------------------------
    def open_edition(self, tenant: str, *,
                     now: float | None = None,
                     cfg: dict[str, Any] | None = None,
                     context: dict[str, Any] | None = None,
                     op_id: str = "") -> dict[str, Any]:
        """Open the tenant's next generated ball.  Idempotent
        while a ball is live: opening twice returns the live
        ball, never a second pool."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        ed = t["current"]
        if ed and ed["status"] == "open":
            return self._result(
                t, op_id, True, self._status_line(t, ed),
                ball=self._public_edition(t, ed, ""))
        pol = resolve_masquerade_policy(cfg)
        self._ensure_roster(t, tenant, pol)
        t["edition_no"] += 1
        spec = generate_masquerade(
            tenant, t["edition_no"], now, cfg=cfg,
            past_names=[h["name"] for h in t["history"]],
            learning=t["learning"], context=context)
        self._staff(t, tenant, spec)
        ed = {**spec, "status": "open", "opened_at": now,
              "closes_at": now + pol["duration_hours"] * 3600,
              "round": 0, "warmth": spec["starting_warmth"],
              "pool": 0, "sponsor_seed": 0, "players": {},
              "settled": False, "sovereign": "",
              "leaderboard": []}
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
        t["stats"]["balls"] += 1
        barker = _rng("ball-barker", ed["id"]).choice(
            _BARKER).format(name=ed["name"],
                            venue=ed["venue"]["district"])
        hook = self._hook(t, "masquerade_open", barker, now)
        self._open_hooks.setdefault(str(tenant), []).append(hook)
        return self._result(
            t, op_id, True,
            barker + "\n" + self._status_line(t, ed),
            ball=self._public_edition(t, ed, ""), hooks=[hook])

    def _ensure_open(self, tenant: str, now: float,
                     cfg: dict[str, Any] | None = None,
                     context: dict[str, Any] | None = None,
                     ) -> dict[str, Any]:
        t = self._tenant(tenant)
        ed = t["current"]
        if ed and ed["status"] == "open":
            if now >= ed["closes_at"]:
                self._run_due_rounds(t, tenant, now,
                                     force_all=True)
            else:
                self._run_due_rounds(t, tenant, now)
            ed = t["current"]
        if (ed is None or ed["status"] != "open") \
                and now >= t["next_open_at"]:
            opened = self.open_edition(
                tenant, now=now, cfg=cfg, context=context)
            if opened.get("legs"):
                t.setdefault("_pending_legs", []).extend(
                    opened["legs"])
        return t

    def _player(self, ed: dict, key: str, name: str) -> dict:
        return ed["players"].setdefault(key, {
            "name": safe_name(name),
            "mask": self._mask_for(ed, key),
            "entered": False, "score": 0, "dances": 0,
            "whispers": 0, "guesses": 0, "unmaskings": 0,
            "gifts": 0, "earned": 0, "spent": 0,
            "clues": {}, "dances_this_round": 0,
            "whispers_this_round": 0, "gifts_this_round": 0,
            "quest_claimed": False})

    def _refuse(self, t: dict, op_id: str, key: str,
                reason: str, reply: str,
                view: str = "home",
                focus: str = "") -> dict[str, Any]:
        ed = t["current"]
        return self._result(
            t, op_id, False, reply, key, view=view,
            focus=focus,
            reason=reason,
            ball=self._public_edition(t, ed, key) if ed else None)

    def _require_entry(self, t: dict, op_id: str, key: str,
                       name: str, now: float,
                       cfg: Any = None,
                       context: Any = None,
                       ) -> tuple[dict | None, dict | None]:
        """(edition, refusal): play is gated on entry, and the
        refusal itself carries the enter button."""
        t = self._ensure_open_from(t, now, cfg, context)
        ed = t["current"]
        if ed is None or ed["status"] != "open":
            return None, self._refuse(
                t, op_id, key, "ball_closed",
                "🎭 The ballroom is dark just now — the next "
                "masquerade follows its rest. The board still "
                "remembers the last one.")
        player = self._player(ed, key, name)
        if not player["entered"]:
            return None, self._refuse(
                t, op_id, key, "entry_required",
                f"🎭 Masks first: entry to {ed['name']} is "
                f"{ed['entry_fee']:,} sparks to the prize "
                f"pool. Tap Enter and take your mask.")
        return ed, None

    def _ensure_open_from(self, t: dict, now: float,
                          cfg: Any, context: Any) -> dict:
        # _ensure_open keys by tenant; recover it from state
        for tid, tenant_state in self.state["tenants"].items():
            if tenant_state is t:
                return self._ensure_open(tid, now, cfg, context)
        return t

    # -- play ------------------------------------------------------
    def enter(self, tenant: str, member: str, *,
              name: str = "", op_id: str = "",
              now: float | None = None,
              cfg: dict[str, Any] | None = None,
              context: dict[str, Any] | None = None,
              ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._ensure_open(tenant, now, cfg, context)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key, m = self._member(t, member, name)
        ed = t["current"]
        if ed is None or ed["status"] != "open":
            return self._refuse(
                t, op_id, key, "ball_closed",
                "🎭 The ballroom is dark just now — the next "
                "masquerade follows its rest.")
        player = self._player(ed, key, name)
        if player["entered"]:
            return self._result(
                t, op_id, True,
                f"🎭 You are already {player['mask']} tonight. "
                f"Score {player['score']}; the dance card "
                f"awaits.", key,
                ball=self._public_edition(t, ed, key))
        fee = int(ed["entry_fee"])
        if self._wallet_of(tenant, key, m) < fee:
            return self._refuse(
                t, op_id, key, "insufficient",
                f"🎭 Entry is {fee:,} sparks and your purse "
                f"holds {self._wallet_of(tenant, key, m):,}. "
                f"Earn a little, then take your mask.")
        if fee and not self._move(
                t, tenant, key, self.ESCROW_ACCOUNT, fee,
                f"entry:{ed['id']}:{_fp(key)}", "entry fee",
                now):
            return self._refuse(
                t, op_id, key, "insufficient",
                "🎭 The ledger refused the entry fee — "
                "nothing was taken.")
        ed["pool"] += fee
        player["entered"] = True
        player["spent"] += fee
        m["career"]["entries"] += 1
        m["career"]["balls"] += 1
        m["career"]["spent"] += fee
        t["stats"]["entries"] += 1
        fresh = self._award_honours(m)
        honour_line = (f"\n🏅 A secret honour stirs: "
                       f"{', '.join(fresh)}." if fresh else "")
        return self._result(
            t, op_id, True,
            f"🎭 Mask on. Tonight you are {player['mask']} — "
            f"that is all the room will ever see. Entry "
            f"{fee:,} sparks to the pool "
            f"({format_big(ed['pool'])}). "
            f"{len(ed['guests'])} masked guests are dancing; "
            f"whisper for clues, dance for chemistry, guess "
            f"their houses to unmask them.{honour_line}",
            key, mask=player["mask"], honours=fresh,
            ball=self._public_edition(t, ed, key))

    def guests(self, tenant: str, member: str = "", *,
               now: float | None = None,
               view: str = "guests") -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._ensure_open(tenant, now)
        key = canonical_member_key(member) if member else ""
        if key:
            self._member(t, member)
        ed = t["current"]
        if ed is None or ed["status"] != "open":
            return self._refuse(
                t, "", key, "ball_closed",
                "🎭 No ball is dancing just now.")
        player = ed["players"].get(key) if key else None
        lines = [f"🎭 The masked guests of {ed['name']} "
                 f"(round {ed['round'] + 1}/"
                 f"{ed['rounds_total']}, warmth "
                 f"{ed['warmth']}/100):"]
        for guest in ed["guests"]:
            chem = int(guest["chemistry"].get(key, 0)) \
                if key else 0
            clues = len((player or {}).get("clues", {}).get(
                guest["id"], []))
            state = ("unmasked" if guest["unmasked_by"]
                     else f"chemistry {chem}, clues {clues}/3")
            lines.append(f"• {guest['mask']} — {state}"
                         + (" · guest of honour"
                            if guest["guest_of_honour"]
                            else ""))
        houses = ", ".join(h["name"] for h in ed["houses"])
        lines.append(f"Houses in the room (who wears which "
                     f"is the secret): {houses}.")
        return self._result(
            t, "", True, "\n".join(lines), key, view=view,
            ball=self._public_edition(t, ed, key))

    def dance(self, tenant: str, member: str, ref: str,
              style: str = "graceful", *,
              name: str = "", op_id: str = "",
              now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key, m = self._member(t, member, name)
        style = str(style or "").strip().lower()
        if style not in DANCE_STYLES:
            return self._refuse(
                t, op_id, key, "bad_style",
                "💃 Lead it daring, graceful or witty — pick "
                "a style from the dance card.", view="guests")
        ed, refusal = self._require_entry(t, op_id, key, name,
                                          now)
        if refusal is not None:
            return refusal
        assert ed is not None
        guest = self._guest_by_ref(ed, ref)
        if guest is None:
            return self._refuse(
                t, op_id, key, "unknown_guest",
                "💃 That mask is not on tonight's dance card "
                "— here is who is.", view="guests")
        player = self._player(ed, key, name)
        pol = ed["policy"]
        if player["dances_this_round"] >= \
                pol["max_dances_per_round"] or \
                player["dances"] >= pol["max_dances"]:
            return self._refuse(
                t, op_id, key, "dance_cap",
                f"💃 Your dance card is full "
                f"({player['dances_this_round']} this round, "
                f"{player['dances']} tonight). Whisper, "
                f"guess, or wait for the next round.")
        matched = _STYLE_ANSWERS[style] == guest["temperament"]
        base, chem_gain = _STYLE_TABLE[style]
        attempt = player["dances"] + 1
        roll = _rng("dance", ed["id"], key, guest["id"],
                    ed["round"], attempt).randint(-4, 6)
        chem_before = int(guest["chemistry"].get(key, 0))
        if matched:
            score = base + chem_before * 2 + roll \
                + ed["warmth"] // 20
            chem_after = min(10, chem_before + chem_gain)
            line = (f"💃 {player['mask']} leads {style} and "
                    f"{guest['mask']} answers in kind — the "
                    f"floor notices. +{score} score, "
                    f"chemistry {chem_after}/10.")
        else:
            score = max(2, base // 3 + roll)
            chem_after = max(0, chem_before - 1)
            line = (f"💃 {player['mask']} leads {style}; "
                    f"{guest['mask']} is polite, distant. "
                    f"+{score} score, chemistry "
                    f"{chem_after}/10. A whisper might tell "
                    f"you what they answer to.")
        guest["chemistry"][key] = chem_after
        guest["dances"] += 1
        npc = t["npcs"].get(guest["npc_id"])
        if npc:
            npc["career"]["dances"] += 1
        player["score"] += score
        player["dances"] += 1
        player["dances_this_round"] += 1
        m["career"]["dances"] += 1
        t["stats"]["dances"] += 1
        ed["warmth"] = _clamp(ed["warmth"] + (2 if matched
                                              else 0), 0, 100)
        learn = t["learning"]
        learn["styles"].setdefault(style, {"plays": 0})
        learn["styles"][style]["plays"] += 1
        learn["temperaments"].setdefault(
            guest["temperament"], {"plays": 0})
        if matched:
            learn["temperaments"][guest["temperament"]][
                "plays"] += 1
        fresh = self._award_honours(m)
        if fresh:
            line += (f"\n🏅 A secret honour stirs: "
                     f"{', '.join(fresh)}.")
        return self._result(
            t, op_id, True, line, key, view="guests",
            score=player["score"], chemistry=chem_after,
            matched=matched, honours=fresh,
            ball=self._public_edition(t, ed, key))

    def whisper(self, tenant: str, member: str, ref: str, *,
                name: str = "", op_id: str = "",
                now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key, m = self._member(t, member, name)
        ed, refusal = self._require_entry(t, op_id, key, name,
                                          now)
        if refusal is not None:
            return refusal
        assert ed is not None
        guest = self._guest_by_ref(ed, ref)
        if guest is None:
            return self._refuse(
                t, op_id, key, "unknown_guest",
                "🤫 That mask is not in the room tonight — "
                "here is who is.", view="whisper")
        player = self._player(ed, key, name)
        pol = ed["policy"]
        if player["whispers_this_round"] >= \
                pol["max_whispers_per_round"]:
            return self._refuse(
                t, op_id, key, "whisper_cap",
                "🤫 You have whispered enough this round — "
                "the room would notice. Dance, guess, or "
                "wait for the next round.", view="whisper")
        clues = player["clues"].setdefault(guest["id"], [])
        house = next(h for h in ed["houses"]
                     if h["id"] == guest["house_id"])
        fragments = [
            f"{guest['mask']} {_TRAITS[guest['temperament']]}.",
            f"their house lives by: “{house['motto']}”",
            f"their secret wish is {guest['wish']}.",
        ]
        if len(clues) >= len(fragments):
            return self._result(
                t, op_id, True,
                f"🤫 {guest['mask']} has told you all a mask "
                f"can: " + " ".join(clues), key,
                view="whisper", clues=list(clues),
                ball=self._public_edition(t, ed, key))
        fragment = fragments[len(clues)]
        clues.append(fragment)
        player["whispers"] += 1
        player["whispers_this_round"] += 1
        player["score"] += 4
        m["career"]["whispers"] += 1
        t["stats"]["whispers"] += 1
        fresh = self._award_honours(m)
        line = (f"🤫 Behind a pillar, {guest['mask']} "
                f"confides: {fragment} "
                f"(clue {len(clues)}/3, +4 score)")
        if fresh:
            line += (f"\n🏅 A secret honour stirs: "
                     f"{', '.join(fresh)}.")
        return self._result(
            t, op_id, True, line, key, view="whisper",
            clues=list(clues), honours=fresh,
            ball=self._public_edition(t, ed, key))

    def guess(self, tenant: str, member: str, ref: str,
              house_ref: str, *,
              name: str = "", op_id: str = "",
              now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key, m = self._member(t, member, name)
        ed, refusal = self._require_entry(t, op_id, key, name,
                                          now)
        if refusal is not None:
            return refusal
        assert ed is not None
        guest = self._guest_by_ref(ed, ref)
        if guest is None:
            return self._refuse(
                t, op_id, key, "unknown_guest",
                "🎭 That mask is not in the room tonight — "
                "here is who is.", view="guess")
        house = self._house_by_ref(ed, house_ref)
        if house is None:
            return self._refuse(
                t, op_id, key, "unknown_house",
                "🎭 Name one of tonight's houses: "
                + ", ".join(h["name"] for h in ed["houses"])
                + ".", view="house", focus=guest["id"])
        player = self._player(ed, key, name)
        pol = ed["policy"]
        if guest["unmasked_by"]:
            return self._refuse(
                t, op_id, key, "already_unmasked",
                f"🎭 {guest['mask']} was already unmasked "
                f"tonight — the room knows. Pick another "
                f"mask.", view="guess")
        if player["guesses"] >= pol["max_guesses"]:
            return self._refuse(
                t, op_id, key, "guess_cap",
                f"🎭 You have spent your {pol['max_guesses']} "
                f"unmasking guesses tonight. Dance and "
                f"whisper; the finale reveals the rest.",
                view="guess")
        player["guesses"] += 1
        m["career"]["guesses"] += 1
        t["stats"]["guesses"] += 1
        if house["id"] == guest["house_id"]:
            chem = int(guest["chemistry"].get(key, 0))
            score = 60 + chem * 5
            guest["unmasked_by"] = key
            player["unmaskings"] += 1
            player["score"] += score
            m["career"]["unmaskings"] += 1
            t["stats"]["unmaskings"] += 1
            ed["warmth"] = _clamp(ed["warmth"] + 5, 0, 100)
            npc = t["npcs"].get(guest["npc_id"])
            if npc:
                npc["career"]["times_unmasked"] += 1
            fresh = self._award_honours(m)
            hook = self._hook(
                t, "masquerade_unmasking",
                f"🎭 {player['mask']} unmasked {guest['mask']} "
                f"of {house['name']} at {ed['name']}!",
                now)
            line = (f"🎭 Correct! {guest['mask']} bows to "
                    f"{player['mask']}: {house['name']}, "
                    f"exactly as whispered. +{score} score. "
                    f"Their name stays behind the mask until "
                    f"the finale — the house is yours to "
                    f"know.")
            if fresh:
                line += (f"\n🏅 A secret honour stirs: "
                         f"{', '.join(fresh)}.")
            return self._result(
                t, op_id, True, line, key, view="guess",
                correct=True, score=player["score"],
                honours=fresh, hooks=[hook],
                ball=self._public_edition(t, ed, key))
        guest["chemistry"][key] = 0
        ed["warmth"] = _clamp(ed["warmth"] - 2, 0, 100)
        return self._result(
            t, op_id, True,
            f"🎭 {guest['mask']} shakes their head slowly: "
            f"not {house['name']}. The chemistry cools to "
            f"zero; {pol['max_guesses'] - player['guesses']} "
            f"guesses remain. Whisper before you guess "
            f"again.", key, view="guess", correct=False,
            score=player["score"],
            ball=self._public_edition(t, ed, key))

    def gift(self, tenant: str, member: str, ref: str,
             amount: int = 0, *,
             name: str = "", op_id: str = "",
             now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key, m = self._member(t, member, name)
        ed, refusal = self._require_entry(t, op_id, key, name,
                                          now)
        if refusal is not None:
            return refusal
        assert ed is not None
        guest = self._guest_by_ref(ed, ref)
        if guest is None:
            return self._refuse(
                t, op_id, key, "unknown_guest",
                "💛 That mask is not in the room tonight — "
                "here is who is.", view="gift")
        player = self._player(ed, key, name)
        pol = ed["policy"]
        amount = int(amount or pol["default_gift"])
        if amount < pol["min_gift"]:
            return self._refuse(
                t, op_id, key, "gift_too_small",
                f"💛 Favour starts at {pol['min_gift']:,} "
                f"sparks.", view="gift")
        if player["gifts_this_round"] + amount > \
                pol["max_gift_per_round"]:
            return self._refuse(
                t, op_id, key, "gift_cap",
                f"💛 Favour is capped at "
                f"{pol['max_gift_per_round']:,} sparks a "
                f"round; you have given "
                f"{player['gifts_this_round']:,}.",
                view="gift")
        if self._wallet_of(tenant, key, m) < amount:
            return self._refuse(
                t, op_id, key, "insufficient",
                f"💛 Your purse holds "
                f"{self._wallet_of(tenant, key, m):,} sparks; "
                f"that gift is {amount:,}.", view="gift")
        if not self._move(
                t, tenant, key, "", amount,
                f"gift:{ed['id']}:{_fp(key)}:"
                f"{player['gifts'] + amount}",
                "favour gift", now):
            return self._refuse(
                t, op_id, key, "insufficient",
                "💛 The ledger refused the gift — nothing "
                "was taken.", view="gift")
        player["gifts"] += amount
        player["gifts_this_round"] += amount
        player["spent"] += amount
        guest["gifts"] += amount
        chem = min(10, int(guest["chemistry"].get(key, 0)) + 1)
        guest["chemistry"][key] = chem
        player["score"] += max(1, amount // 50)
        m["career"]["gifts"] += amount
        m["career"]["spent"] += amount
        t["stats"]["gifts"] += amount
        ed["warmth"] = _clamp(ed["warmth"] + 3, 0, 100)
        npc = t["npcs"].get(guest["npc_id"])
        if npc:
            npc["career"]["gifts"] += amount
        return self._result(
            t, op_id, True,
            f"💛 {player['mask']} gifts {amount:,} sparks of "
            f"favour to {guest['mask']} (the house keeps "
            f"favour; it is not refunded). Chemistry "
            f"{chem}/10, room warmth {ed['warmth']}/100.",
            key, view="gift", chemistry=chem,
            ball=self._public_edition(t, ed, key))

    def quest(self, tenant: str, member: str, *,
              name: str = "", op_id: str = "",
              now: float | None = None,
              claim: bool = True) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key, m = self._member(t, member, name)
        ed, refusal = self._require_entry(t, op_id, key, name,
                                          now)
        if refusal is not None:
            return refusal
        assert ed is not None
        player = self._player(ed, key, name)
        q = ed["quest"]
        progress = {"dances": player["dances"],
                    "whispers": player["whispers"],
                    "unmaskings": player["unmaskings"]}
        done = (progress["dances"] >= q["dances"]
                and progress["whispers"] >= q["whispers"]
                and progress["unmaskings"] >= q["unmaskings"])
        head = (f"🗝 Ball quest — {q['title']}: dance "
                f"{q['dances']} ({progress['dances']}), "
                f"whisper {q['whispers']} "
                f"({progress['whispers']}), unmask "
                f"{q['unmaskings']} ({progress['unmaskings']}) "
                f"for {q['bonus']:,} sparks from the pool.")
        if player["quest_claimed"]:
            return self._result(
                t, op_id, True,
                head + " Already claimed tonight.", key,
                quest=dict(q), progress=progress,
                ball=self._public_edition(t, ed, key))
        if not done or not claim:
            return self._result(
                t, op_id, True, head, key, quest=dict(q),
                progress=progress,
                ball=self._public_edition(t, ed, key))
        pol = ed["policy"]
        room = max(0, pol["max_earned_per_edition"]
                   - player["earned"])
        bonus = min(int(q["bonus"]), int(ed["pool"]), room)
        player["quest_claimed"] = True
        if bonus and self._move(
                t, tenant, self.ESCROW_ACCOUNT, key, bonus,
                f"quest:{ed['id']}:{_fp(key)}", "quest bonus",
                now):
            ed["pool"] -= bonus
            player["earned"] += bonus
            m["career"]["earned"] += bonus
            t["stats"]["paid_out"] += bonus
        m["career"]["quests"] += 1
        t["stats"]["quests"] += 1
        if q["title"] not in m["titles"]:
            m["titles"].append(q["title"])
        return self._result(
            t, op_id, True,
            head + f" Complete — {bonus:,} sparks paid and "
                   f"the title {q['title']} is yours.",
            key, quest=dict(q), progress=progress,
            bonus=bonus, ball=self._public_edition(t, ed, key))

    # -- rounds / finale -------------------------------------------
    def _finale(self, t: dict, tenant: str, ed: dict,
                now: float) -> dict[str, Any]:
        """The unmasking: masks come off, scorers share the
        pool exact to the spark, remainder to treasury, the
        sovereign is crowned, learning is recorded."""
        if ed["settled"]:
            return {"paid": 0, "sovereign": ed["sovereign"]}
        ed["settled"] = True
        ed["status"] = "closed"
        pol = ed["policy"]
        board = sorted(
            ((k, p) for k, p in ed["players"].items()
             if p["entered"]),
            key=lambda kv: (-kv[1]["score"], kv[1]["mask"]))
        ed["leaderboard"] = [
            {"mask": p["mask"], "score": p["score"],
             "dances": p["dances"],
             "unmaskings": p["unmaskings"]}
            for _k, p in board[:10]]
        share_pool = int(ed["pool"]) * \
            pol["finale_share_bps"] // 10_000
        weights = {k: p["score"] for k, p in board
                   if p["score"] > 0}
        shares = allocate_exact(share_pool, weights) \
            if weights else {}
        paid = 0
        for key, amount in shares.items():
            player = ed["players"][key]
            room = max(0, pol["max_earned_per_edition"]
                       - player["earned"])
            amount = min(int(amount), room, int(ed["pool"]))
            if amount and self._move(
                    t, tenant, self.ESCROW_ACCOUNT, key, amount,
                    f"finale:{ed['id']}:{_fp(key)}",
                    "finale share", now):
                ed["pool"] -= amount
                player["earned"] += amount
                member = t["members"].get(key)
                if member:
                    member["career"]["earned"] += amount
                paid += amount
        if ed["pool"]:
            remainder = int(ed["pool"])
            if self._move(t, tenant, self.ESCROW_ACCOUNT, "",
                          remainder, f"remainder:{ed['id']}",
                          "finale remainder", now):
                ed["pool"] = 0
        t["stats"]["paid_out"] += paid
        sovereign_mask = ""
        if board and board[0][1]["score"] > 0:
            key, player = board[0]
            sovereign_mask = player["mask"]
            member = t["members"].get(key)
            if member:
                member["career"]["crowns"] += 1
                member["career"]["best_score"] = max(
                    member["career"]["best_score"],
                    player["score"])
                self._award_honours(member)
        for key, player in board:
            member = t["members"].get(key)
            if member:
                member["career"]["best_score"] = max(
                    member["career"]["best_score"],
                    player["score"])
        ed["sovereign"] = sovereign_mask
        houses = {h["id"]: h["name"] for h in ed["houses"]}
        revealed = [
            {"mask": g["mask"], "name": g["npc_name"],
             "house": houses[g["house_id"]],
             "wish": g["wish"],
             "unmasked": bool(g["unmasked_by"])}
            for g in ed["guests"]]
        ed["revealed"] = revealed
        record = {"edition": ed["edition"], "name": ed["name"],
                  "theme": ed["theme"],
                  "sovereign": sovereign_mask,
                  "pool_paid": paid, "revealed": revealed,
                  "closed_at": now}
        t["history"].append(record)
        t["hall_of_fame"].append(record)
        t["history"] = t["history"][-40:]
        t["hall_of_fame"] = t["hall_of_fame"][-40:]
        t["next_open_at"] = now + pol["rest_hours"] * 3600
        self._learn_from_edition(t, ed)
        reveal_line = "; ".join(
            f"{r['mask']} was {r['name']} of {r['house']}"
            for r in revealed[:4])
        hook = self._hook(
            t, "masquerade_finale",
            f"🎭 {ed['name']} unmasked: sovereign "
            f"{sovereign_mask or '—'}, {format_big(paid)} "
            f"sparks shared. {reveal_line}.", now)
        return {"paid": paid, "sovereign": sovereign_mask,
                "revealed": revealed, "hook": hook}

    def _learn_from_edition(self, t: dict, ed: dict) -> None:
        learn = t["learning"]
        learn["genres"].setdefault(ed["orchestra"],
                                   {"plays": 0})
        entrants = sum(1 for p in ed["players"].values()
                       if p["entered"])
        learn["genres"][ed["orchestra"]]["plays"] += entrants
        learn["entries"] += entrants
        learn["editions_learned"] += 1

    def _run_due_rounds(self, t: dict, tenant: str, now: float,
                        force_all: bool = False) -> list[dict]:
        ed = t["current"]
        hooks: list[dict] = []
        if ed is None or ed["status"] != "open":
            return hooks
        pol = ed["policy"]
        due = ed["rounds_total"] if force_all else min(
            ed["rounds_total"],
            int((now - ed["opened_at"])
                // (pol["round_hours"] * 3600)))
        while ed["round"] < due:
            ed["round"] += 1
            for player in ed["players"].values():
                player["dances_this_round"] = 0
                player["whispers_this_round"] = 0
                player["gifts_this_round"] = 0
            if ed["round"] >= ed["rounds_total"]:
                outcome = self._finale(t, tenant, ed, now)
                if outcome.get("hook"):
                    hooks.append(outcome["hook"])
                break
            hooks.append(self._hook(
                t, "masquerade_round",
                f"🎭 Round {ed['round'] + 1} of {ed['name']}: "
                f"the {ed['orchestra']} strikes up again, "
                f"warmth {ed['warmth']}/100.", now))
        return hooks

    def advance(self, tenant: str, *,
                now: float | None = None, force: bool = False,
                role: str = "member", member: str = "",
                op_id: str = "",
                cfg: dict[str, Any] | None = None,
                context: dict[str, Any] | None = None,
                ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key = canonical_member_key(member) if member else ""
        if force and role not in self.ADMIN_ROLES:
            return self._refuse(
                t, op_id, key, "admin_only",
                "🎭 Only this room's owner/admin may force "
                "the ball's rounds. Anyone may run due "
                "rounds.")
        t = self._ensure_open(tenant, now, cfg, context)
        ed = t["current"]
        hooks = []
        if ed and ed["status"] == "open" and force:
            hooks = self._run_due_rounds(
                t, tenant, now, force_all=False) or hooks
            # force one round beyond the clock
            pol = ed["policy"]
            hooks += self._run_due_rounds(
                t, tenant,
                ed["opened_at"]
                + (ed["round"] + 1) * pol["round_hours"] * 3600)
            ed = t["current"]
        return self._result(
            t, op_id, True, self._status_line(t, ed), key,
            hooks=hooks,
            ball=self._public_edition(t, ed, key) if ed else None)

    def tick(self, tenant: str, *,
             now: float | None = None,
             cfg: dict[str, Any] | None = None,
             context: dict[str, Any] | None = None,
             ) -> dict[str, Any]:
        return self.advance(tenant, now=now, cfg=cfg,
                            context=context)

    def cancel(self, tenant: str, *, role: str = "member",
               member: str = "", op_id: str = "",
               now: float | None = None) -> dict[str, Any]:
        """Owner/admin cancel: entry fees refunded from the
        pool exact, the rest of the pool to treasury, favour
        gifts stay with the house (disclosed at gift time)."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key = canonical_member_key(member) if member else ""
        if role not in self.ADMIN_ROLES:
            return self._refuse(
                t, op_id, key, "admin_only",
                "🎭 Only this room's owner/admin may cancel "
                "the ball.")
        ed = t["current"]
        if ed is None or ed["status"] != "open":
            return self._refuse(
                t, op_id, key, "ball_closed",
                "🎭 No live ball to cancel.")
        refunded = 0
        for member_key, player in ed["players"].items():
            if not player["entered"]:
                continue
            amount = min(int(ed["entry_fee"]), int(ed["pool"]))
            if amount and self._move(
                    t, tenant, self.ESCROW_ACCOUNT, member_key,
                    amount,
                    f"refund:{ed['id']}:{_fp(member_key)}",
                    "cancel entry refund", now):
                ed["pool"] -= amount
                refunded += amount
        if ed["pool"]:
            remainder = int(ed["pool"])
            if self._move(t, tenant, self.ESCROW_ACCOUNT, "",
                          remainder, f"cancel:{ed['id']}",
                          "cancel remainder", now):
                ed["pool"] = 0
        ed["status"] = "cancelled"
        ed["settled"] = True
        t["next_open_at"] = now + \
            ed["policy"]["rest_hours"] * 3600
        t["history"].append({
            "edition": ed["edition"], "name": ed["name"],
            "theme": ed["theme"], "sovereign": "",
            "pool_paid": refunded, "revealed": [],
            "closed_at": now})
        hook = self._hook(
            t, "masquerade_cancel",
            f"🎭 {ed['name']} was cancelled; entry fees "
            f"refunded ({format_big(refunded)} sparks).", now)
        return self._result(
            t, op_id, True,
            f"🎭 {ed['name']} cancelled. Entry fees refunded "
            f"({format_big(refunded)} sparks); favour gifts "
            f"stay with the house, as disclosed.", key,
            hooks=[hook], refunded=refunded,
            ball=self._public_edition(t, ed, key))

    # -- views ------------------------------------------------------
    def _public_edition(self, t: dict, ed: dict | None,
                        member_key: str) -> dict[str, Any] | None:
        """Group-safe view: masks and scores only.  Guest real
        names/houses appear solely after the finale reveal;
        the caller's own clues/honours are theirs alone."""
        if ed is None:
            return None
        board = sorted(
            (p for p in ed["players"].values() if p["entered"]),
            key=lambda p: (-p["score"], p["mask"]))
        mine = None
        player = ed["players"].get(member_key) \
            if member_key else None
        if player:
            member = t["members"].get(member_key) or {}
            mine = {
                "mask": player["mask"],
                "entered": player["entered"],
                "score": player["score"],
                "dances": player["dances"],
                "whispers": player["whispers"],
                "guesses": player["guesses"],
                "unmaskings": player["unmaskings"],
                "earned": player["earned"],
                "spent": player["spent"],
                "clues": {gid: list(c) for gid, c
                          in player["clues"].items()},
                "quest_claimed": player["quest_claimed"],
                "honours": copy.deepcopy(
                    member.get("honours", [])),
                "titles": list(member.get("titles", [])),
            }
        closed = ed["status"] != "open"
        return {
            "id": ed["id"], "edition": ed["edition"],
            "name": ed["name"], "theme": ed["theme"],
            "theme_family": ed["theme_family"],
            "venue": dict(ed["venue"]),
            "dressing": ed["dressing"],
            "orchestra": ed["orchestra"],
            "host_name": ed.get("host_name", ""),
            "clock": dict(ed["clock"]), "frame": ed["frame"],
            "status": ed["status"],
            "round": ed["round"],
            "rounds_total": ed["rounds_total"],
            "warmth": ed["warmth"], "pool": ed["pool"],
            "sponsor_seed": ed["sponsor_seed"],
            "entry_fee": ed["entry_fee"],
            "opened_at": ed["opened_at"],
            "closes_at": ed["closes_at"],
            "finale_twist": ed["finale_twist"],
            "sovereign": ed["sovereign"],
            "quest": dict(ed["quest"]),
            "houses": [h["name"] for h in ed["houses"]],
            "guests": [{
                "id": g["id"], "mask": g["mask"],
                "guest_of_honour": g["guest_of_honour"],
                "dances": g["dances"], "gifts": g["gifts"],
                "unmasked": bool(g["unmasked_by"]),
                "chemistry": int(g["chemistry"].get(
                    member_key, 0)) if member_key else 0,
                **({"name": g["npc_name"],
                    "house": next(
                        h["name"] for h in ed["houses"]
                        if h["id"] == g["house_id"]),
                    "wish": g["wish"]} if closed else {}),
            } for g in ed["guests"]],
            "leaderboard": [
                {"mask": p["mask"], "score": p["score"],
                 "dances": p["dances"],
                 "unmaskings": p["unmaskings"]}
                for p in board[:10]],
            "me": mine,
            "learning": copy.deepcopy(ed["learning"]),
            "fingerprint": ed["fingerprint"],
        }

    def _status_line(self, t: dict, ed: dict | None) -> str:
        if ed is None:
            return ("🎭 No masquerade yet — the first ball "
                    "opens on the next tick.")
        if ed["status"] != "open":
            return (f"🎭 {ed['name']} has closed "
                    f"({ed['status']}). Sovereign: "
                    f"{ed['sovereign'] or '—'}. The next ball "
                    f"follows its rest.")
        clock = ed["clock"]
        tz_note = " (UTC fallback)" \
            if clock["timezone_fallback"] else ""
        return (
            f"🎭 {ed['name']} — {ed['theme']} night at "
            f"{ed['venue']['district']}, {ed['dressing']}. "
            f"Host {ed.get('host_name', '—')}, orchestra: "
            f"{ed['orchestra']}. "
            f"{clock.get('local_date_display', '')}, "
            f"{clock['local_time']} {clock['timezone']}"
            f"{tz_note}. Round {ed['round'] + 1}/"
            f"{ed['rounds_total']}, warmth {ed['warmth']}/100, "
            f"prize pool {format_big(ed['pool'])} sparks. "
            f"Entry {ed['entry_fee']:,}; finale: "
            f"{ed['finale_twist']}."
            + (f" {ed['frame']}" if ed["frame"] else ""))

    def view(self, tenant: str, member: str = "", *,
             now: float | None = None,
             cfg: dict[str, Any] | None = None,
             context: dict[str, Any] | None = None,
             ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._ensure_open(tenant, now, cfg, context)
        key = canonical_member_key(member) if member else ""
        if key:
            self._member(t, member)
        ed = t["current"]
        return self._result(
            t, "", True, self._status_line(t, ed), key,
            hooks=self._open_hooks.pop(str(tenant), []),
            ball=self._public_edition(t, ed, key))

    def board(self, tenant: str, member: str = "", *,
              now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._ensure_open(tenant, now)
        key = canonical_member_key(member) if member else ""
        ed = t["current"]
        lines = ["🏅 Masquerade board (masks only — names "
                 "stay behind them)"]
        if ed:
            public = self._public_edition(t, ed, key)
            for i, row in enumerate(public["leaderboard"], 1):
                lines.append(
                    f"{i}. {row['mask']} — {row['score']} "
                    f"({row['dances']} dances, "
                    f"{row['unmaskings']} unmasked)")
            if not public["leaderboard"]:
                lines.append("No masks yet — the floor is "
                             "waiting for its first entrant.")
        for record in reversed(t["hall_of_fame"][-5:]):
            lines.append(
                f"🎭 E{record['edition']} {record['name']} "
                f"({record['theme']}): sovereign "
                f"{record['sovereign'] or '—'} (paid "
                f"{format_big(record['pool_paid'])})")
        mine = None
        if key:
            _k, m = self._member(t, member)
            mine = {"wallet": self._wallet_of(tenant, key, m),
                    "titles": list(m["titles"]),
                    "honours": copy.deepcopy(m["honours"]),
                    "career": copy.deepcopy(m["career"])}
            if m["honours"]:
                lines.append(
                    "Your secret honours: " + ", ".join(
                        h["title"] for h in m["honours"]) + ".")
        return self._result(
            t, "", True, "\n".join(lines), key, me=mine,
            hall_of_fame=copy.deepcopy(t["hall_of_fame"]),
            stats=dict(t["stats"]),
            learning=copy.deepcopy(t["learning"]),
            ball=self._public_edition(t, ed, key) if ed else None)

    def department_brief(self, tenant: str) -> dict[str, Any]:
        """Read seam for saga/news/other departments.  Masks
        only; no member identity crosses this seam."""
        t = self._tenant(tenant)
        ed = t["current"]
        if ed is None or ed["status"] != "open":
            return {"active": False, "department": "masquerade"}
        board = sorted(
            (p for p in ed["players"].values() if p["entered"]),
            key=lambda p: -p["score"])
        return {"active": True, "department": "masquerade",
                "ball": ed["id"], "name": ed["name"],
                "edition": ed["edition"], "theme": ed["theme"],
                "round": ed["round"], "warmth": ed["warmth"],
                "pool": ed["pool"],
                "leader_mask": board[0]["mask"] if board else "",
                "unmaskings": t["stats"]["unmaskings"],
                "hooks": copy.deepcopy(t["hooks"][-5:])}

    # -- dispatch: verbs, button ids, numbered picks ----------------
    def dispatch(self, tenant: str, member: str, action: str,
                 args: dict[str, Any] | None = None, *,
                 op_id: str = "", now: float | None = None,
                 name: str = "", role: str = "member",
                 cfg: dict[str, Any] | None = None,
                 context: dict[str, Any] | None = None,
                 ) -> dict[str, Any]:
        """One entry for ball verbs, ``carnival_ball_*`` button
        payloads and bare numbered picks against the member's
        live menu session."""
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
                    "That number is not on your masquerade "
                    "menu — here it is again.", key,
                    reason="bad_pick")
        for prefix in ("arena_carnival_", "carnival_"):
            if a.startswith(prefix):
                a = a[len(prefix):]
                break
        if a.startswith("masquerade"):
            a = "ball" + a[len("masquerade"):]
        if a in ("", "ball", "ball_home", "ball_status"):
            return self.view(tenant, member, now=now, cfg=cfg,
                             context=context)
        if a == "ball_enter":
            return self.enter(tenant, member, name=name,
                              op_id=op_id, now=now, cfg=cfg,
                              context=context)
        if a in ("ball_guests", "ball_dance"):
            if args.get("guest"):
                return self.dance(
                    tenant, member, str(args["guest"]),
                    str(args.get("style", "graceful")),
                    name=name, op_id=op_id, now=now)
            return self.guests(tenant, member, now=now,
                               view="guests")
        if a == "ball_whisper":
            if args.get("guest"):
                return self.whisper(
                    tenant, member, str(args["guest"]),
                    name=name, op_id=op_id, now=now)
            return self.guests(tenant, member, now=now,
                               view="whisper")
        if a == "ball_guess":
            if args.get("guest") and args.get("house"):
                return self.guess(
                    tenant, member, str(args["guest"]),
                    str(args["house"]), name=name,
                    op_id=op_id, now=now)
            return self.guests(tenant, member, now=now,
                               view="guess")
        if a == "ball_gift":
            if args.get("guest"):
                return self.gift(
                    tenant, member, str(args["guest"]),
                    int(args.get("amount", 0) or 0), name=name,
                    op_id=op_id, now=now)
            return self.guests(tenant, member, now=now,
                               view="gift")
        if a.startswith("ball_dance_"):
            rest = a[len("ball_dance_"):]
            guest_ref, _, style = rest.rpartition("_")
            if style in DANCE_STYLES and guest_ref:
                return self.dance(tenant, member, guest_ref,
                                  style, name=name,
                                  op_id=op_id, now=now)
            # guest pick first, then the style menu
            t2 = self._ensure_open(tenant, now, cfg, context)
            ed = t2["current"]
            guest = self._guest_by_ref(ed, rest) if ed else None
            if guest is None:
                return self.guests(tenant, member, now=now,
                                   view="guests")
            return self._result(
                t2, "", True,
                f"💃 {guest['mask']} waits. Lead daring, "
                f"graceful or witty? A whisper first might "
                f"tell you what they answer to.", key,
                view="style", focus=guest["id"],
                ball=self._public_edition(t2, ed, key))
        if a.startswith("ball_whisper_"):
            return self.whisper(tenant, member,
                                a[len("ball_whisper_"):],
                                name=name, op_id=op_id, now=now)
        if a.startswith("ball_gift_"):
            return self.gift(tenant, member,
                             a[len("ball_gift_"):], 0,
                             name=name, op_id=op_id, now=now)
        if a.startswith("ball_guess_"):
            rest = a[len("ball_guess_"):]
            guest_ref, _, house_ref = rest.rpartition("_")
            t2 = self._ensure_open(tenant, now, cfg, context)
            ed = t2["current"]
            if ed and house_ref.isdigit() and guest_ref and \
                    self._guest_by_ref(ed, guest_ref):
                return self.guess(tenant, member, guest_ref,
                                  house_ref, name=name,
                                  op_id=op_id, now=now)
            guest = self._guest_by_ref(ed, rest) if ed else None
            if guest is None:
                return self.guests(tenant, member, now=now,
                                   view="guess")
            return self._result(
                t2, "", True,
                f"🎭 Whose house does {guest['mask']} wear? "
                f"Guess right for score and favour; guess "
                f"wrong and the chemistry cools.", key,
                view="house", focus=guest["id"],
                ball=self._public_edition(t2, ed, key))
        if a == "ball_quest":
            return self.quest(tenant, member, name=name,
                              op_id=op_id, now=now, claim=True)
        if a in ("ball_board", "ball_honours", "ball_history"):
            return self.board(tenant, member, now=now)
        if a == "ball_advance":
            return self.advance(
                tenant, now=now, force=bool(args.get("force")),
                role=role, member=member, op_id=op_id,
                cfg=cfg, context=context)
        if a == "ball_cancel":
            return self.cancel(tenant, role=role,
                               member=member, op_id=op_id,
                               now=now)
        return self._result(
            t, "", False,
            "Masquerade verbs: ball · ball_enter · "
            "ball_guests · ball_whisper · ball_guess · "
            "ball_gift · ball_quest · ball_board · "
            "ball_advance.", key, reason="bad_verb")


# -- integrator surface ---------------------------------------------
def masquerade_integrator_bundle() -> dict[str, Any]:
    """No new primaries: the ball rides the existing carnival
    door (``carnival_ball_*`` dynamic actions, command
    ``arena_carnival``), so registry/control/parity/WA counts
    are unchanged.  Optional integrator follow-ups are named
    in the note, none required for reachability."""
    return {"primaries_added": 0,
            "action_namespace": "carnival_ball_*",
            "command": "arena_carnival",
            "hall_factory": MasqueradeHall,
            "fake_legs": "unbound only; bound hall rides the "
                         "canonical group ledger",
            "note": "Wired in carnival.py: menu door + dispatch "
                    "delegation + purse mirror unbound + "
                    "carnival brief context in.  Optional: "
                    "typed '/arena carnival ball ...' args in "
                    "DepartmentHub._carnival home verb, guild/"
                    "seasonal/tournament briefs into context, "
                    "tick beside carnival tick (advance is "
                    "also member-runnable), hooks into living "
                    "news (department=masquerade)."}


def audit_masquerade(hall: MasqueradeHall | None = None,
                     ) -> dict[str, Any]:
    hall = hall or MasqueradeHall()
    ids_ok = True
    privacy_ok = True
    for tid, t in hall.state["tenants"].items():
        ed = t["current"]
        if not ed:
            continue
        guest_ids = [g["id"] for g in ed["guests"]]
        house_ids = [h["id"] for h in ed["houses"]]
        ids_ok = ids_ok and len(guest_ids) == len(set(guest_ids))
        ids_ok = ids_ok and len(house_ids) == len(set(house_ids))
        ids_ok = ids_ok and ed["pool"] >= 0
        if ed["status"] == "open":
            public = hall._public_edition(t, ed, "")
            for guest in public["guests"]:
                privacy_ok = privacy_ok and \
                    "name" not in guest and \
                    "house" not in guest
    return {"conservation": hall.audit_conservation(),
            "ids_ok": ids_ok, "privacy_ok": privacy_ok,
            "primaries_added": 0,
            "styles": list(DANCE_STYLES),
            "honour_lines": {k: len(v) for k, v
                             in HONOUR_LINES.items()},
            "fake_legs": True,
            "surfaces": ["edition", "entry", "masks", "dance",
                         "chemistry", "whisper", "clues",
                         "unmasking", "gifts", "warmth",
                         "quest", "finale", "reveal",
                         "honours", "learning", "hooks",
                         "cancel"]}
