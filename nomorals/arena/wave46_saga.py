"""Arena saga: the seasonal story the players actually steer.

Wave 46 (builder C).  The living world (wave 27) generates NPCs,
factions, news and a seasonal arc — but the arc is a title, a
stakes line and a beat counter.  Nobody in the group can touch
it, no NPC remembers a player, and a member who shows up all
season carries nothing out of it but score.  This department is
the missing connective tissue:

* **Generated saga, never a preset script.**  Each season (or,
  between seasons, each era) generates a five-chapter saga seeded
  from the tenant, the season, the tenant's own theme/regions and
  the *actual* living cast — NPCs and factions the world already
  grew.  Chapters cross departments (quests, markets, governance,
  news, nightlife, justice, land, careers): a market panic, a
  council vote, a press scandal, a land dispute.  Dilemmas are
  composed from cast/place/object/motive slots, titles are
  novelty-checked against saga history, and a different tenant
  lives a different story.  Tenant policy (``cfg["saga"]``) tunes
  chapter count/cadence/reward scale; nothing is hardcoded to one
  world.
* **Player stances with consequences.**  Every chapter offers
  three generated stances.  A member picks one, once per chapter
  (state-enforced, replay-safe).  The pick moves their reputation
  axes, is remembered by the chapter's NPC, and joins the chapter
  tally: when the chapter closes, the majority stance bends the
  world's culture weights (bounded, the same clamp the living
  world uses) and makes the news feed.  The finale outcome is the
  aggregate of every stance taken all saga — the group writes
  the ending, then it enters saga history with an epithet.
* **NPC relationships + memory.**  NPCs remember players across
  chapters and across sagas: warmth/trust per member, composed
  memory lines ("stood with me over the harbour deeds"), grudges
  that outlast warmth.  Greetings are composed from that memory —
  a stranger, a friend and a betrayer are greeted differently by
  the same NPC.  Warmth decays slowly per tenant-local day;
  memories are capped, never a surveillance dossier (only saga
  deeds the player chose in public).
* **Reputation + titles progression.**  Four axes (civic, market,
  shadow, heart) accumulate across sagas.  Titles are *generated*
  from the dominant axis, its tier and the tenant's own places
  ("Broker of {region}", "Voice of {world}", infamous variants
  for negative axes), with a visible next-title ladder.  Finale
  regulars earn a commemorative title.  Reputation is standing,
  not currency: it mints nothing and buys nothing by itself.
* **Exactly-once money, no pay-to-win stance.**  Every stance in
  a chapter pays the same generated reward, through the canonical
  ledger binding (``EconomyBinding.credit_earn``) under the
  deterministic op id ``saga:<saga>:<chapter>:<member>`` — a
  crash/retry replays into the same receipt, a stance switch
  after a crash cannot change the amount, and an earn-cap refusal
  parks the leg in ``pending_payouts`` for the tick to retry,
  never a silent mint around the group's cap and never a lost
  reward.  Finale bonuses ride ``saga:<saga>:finale:<member>``.
* **Tick + surface.**  ``advance_saga`` runs from the department
  tick hooks (``tick_hooks.run_department_ticks``, hook
  ``"saga"``) inside the arena's receipt-idempotent ``_run``:
  saga genesis, chapter unlock/close, finale, pending-payout
  retry and daily warmth decay, each transition exactly once.
  ``dispatch_saga`` is the command/menu surface (declared intents
  + button menu with numbered fallback, WA/TG renders from the
  one menu model); the integrator adds one route, as with
  ``today``/``festival``.  Other departments can read
  ``saga_department_brief`` for the current chapter's pressure on
  their domain.

Everything lives in the tenant's own arena state slice
(``state["saga"]``): tenant isolation and persistence come from
the arena store, seeds include the tenant, and no second money
supply exists.  Fake legs only in tests; no network here.
"""
from __future__ import annotations

import hashlib
import random
import re
from typing import Any, Callable

from ..community.group_economy import canonical_member_key
from .clock import local_date
from .menus import Menu, MenuAction, render_numbered

__all__ = [
    "SAGA_COMMAND_INTENTS", "declared_saga_commands",
    "resolve_saga_policy", "ensure_saga_slice", "generate_saga",
    "advance_saga", "choose_stance", "saga_view",
    "reputation_view", "title_for", "npc_greeting",
    "npc_memory_view", "saga_department_brief", "saga_menu",
    "saga_menu_payloads", "dispatch_saga", "AXES",
]

AXES = ("civic", "market", "shadow", "heart")

SAGA_COMMAND_INTENTS: tuple[dict[str, Any], ...] = (
    {"name": "arena_saga", "aliases": ["saga"], "args": "",
     "phase": "any", "menu": "home",
     "blurb": "This season's saga: chapter, dilemma, stances"},
    {"name": "arena_saga_choose", "aliases": ["saga_choose"],
     "args": "<1|2|3>", "phase": "any", "menu": "saga",
     "blurb": "Take a stance in the current saga chapter"},
    {"name": "arena_saga_rep", "aliases": ["saga_rep", "renown"],
     "args": "", "phase": "any", "menu": "saga",
     "blurb": "Your reputation axes, title and next title"},
    {"name": "arena_saga_npc", "aliases": ["saga_npc"],
     "args": "[name]", "phase": "any", "menu": "saga",
     "blurb": "Who remembers you, and what they remember"},
    {"name": "arena_saga_history", "aliases": ["saga_history"],
     "args": "", "phase": "any", "menu": "saga",
     "blurb": "Past sagas and how the group ended them"},
)


def declared_saga_commands() -> list[dict[str, Any]]:
    return [dict(c) for c in SAGA_COMMAND_INTENTS]


# ── policy ───────────────────────────────────────────────────────

_DEFAULT_POLICY = {
    "chapters": 5,          # chapters per saga
    "era_chapter_days": 2.0,  # cadence when no season is active
    "reward_base": 30,      # chapter reward scale (sparks)
    "finale_bonus": 120,    # for finale regulars
    "finale_min_chapters": 3,
}


def resolve_saga_policy(cfg: dict[str, Any] | None) -> dict[str, Any]:
    """Tenant saga policy, clamped: config tunes, never breaks."""
    raw = (cfg or {}).get("saga") or {}
    if not isinstance(raw, dict):
        raw = {}
    pol = dict(_DEFAULT_POLICY)
    for key in pol:
        if key in raw:
            try:
                pol[key] = type(pol[key])(raw[key])
            except (TypeError, ValueError):
                pass
    pol["chapters"] = max(3, min(9, int(pol["chapters"])))
    pol["era_chapter_days"] = max(
        0.25, min(14.0, float(pol["era_chapter_days"])))
    pol["reward_base"] = max(0, min(500, int(pol["reward_base"])))
    pol["finale_bonus"] = max(0, min(2000, int(pol["finale_bonus"])))
    pol["finale_min_chapters"] = max(
        1, min(pol["chapters"], int(pol["finale_min_chapters"])))
    return pol


# ── generation banks (slots, never scripts) ──────────────────────
# A chapter is composed: department x cast x faction x region x
# object x motive x twist.  The banks are ingredients; the seeded
# combination is the story, and it differs per tenant/season/cast.

_DEPARTMENTS: dict[str, dict[str, Any]] = {
    "quests": {
        "label": "🗺️ Quests", "culture": ("innovation", "derby"),
        "objects": ("the old {region} trail map", "a sealed quest "
                    "ledger", "the {club} trophy", "a courier's "
                    "satchel"),
        "motives": ("someone is faking completions", "a route "
                    "nobody has finished in years just opened",
                    "the reward chest was found empty"),
        "stances": (
            ("champion", "Lead the expedition yourself",
             {"heart": 3, "civic": 1}),
            ("broker", "Sell the route to the highest bidder",
             {"market": 3, "shadow": 1}),
            ("guardian", "Hand it to {enforcement} for safekeeping",
             {"civic": 3, "heart": 1})),
    },
    "markets": {
        "label": "📈 Markets", "culture": ("boom", "slump"),
        "objects": ("a warehouse of {region} grain futures",
                    "the {world} index", "a rumoured buyout",
                    "the night-market stalls"),
        "motives": ("prices moved before the news did", "a whale "
                    "is quietly cornering supply", "the exchange "
                    "bell rang twice"),
        "stances": (
            ("bull", "Back the surge in public",
             {"market": 3, "heart": 1}),
            ("short", "Bet against the crowd",
             {"market": 2, "shadow": 2}),
            ("stabilise", "Call for a cooling-off pact",
             {"civic": 3, "market": 1})),
    },
    "governance": {
        "label": "🏛 Governance", "culture": ("celebration",
                                             "investigation"),
        "objects": ("the {council} charter", "a vacant {region} "
                    "seat", "the tax ledger", "an unsigned decree"),
        "motives": ("the vote is tied and the room is loud",
                    "a clause nobody remembers writing surfaced",
                    "the {president} wants an answer by dawn"),
        "stances": (
            ("reform", "Push the reform through",
             {"civic": 3, "heart": 1}),
            ("deal", "Broker a back-room compromise",
             {"market": 2, "shadow": 2}),
            ("people", "Take it to the street for a verdict",
             {"heart": 3, "civic": 1})),
    },
    "news": {
        "label": "📰 News", "culture": ("scandal", "festival"),
        "objects": ("tomorrow's front page", "a leaked recording",
                    "the {region} rumour mill", "an anonymous letter"),
        "motives": ("the story names half the {council}",
                    "two versions of the truth are both trending",
                    "the source will only talk to one person"),
        "stances": (
            ("publish", "Publish it all, names and all",
             {"heart": 2, "shadow": 2}),
            ("verify", "Hold it until it's proven",
             {"civic": 3, "market": 1}),
            ("spin", "Shape the story before it shapes you",
             {"shadow": 3, "market": 1})),
    },
    "nightlife": {
        "label": "🌙 Nightlife", "culture": ("festival",
                                             "crackdown"),
        "objects": ("the {club} residency", "a legendary bottle",
                    "the {region} after-hours circuit",
                    "the door list"),
        "motives": ("two crews claim the same night", "the "
                    "{enforcement} is watching the door",
                    "a stranger is spraying money like weather"),
        "stances": (
            ("host", "Host the night that settles it",
             {"heart": 3, "market": 1}),
            ("hustle", "Work the room for profit",
             {"market": 3, "shadow": 1}),
            ("peace", "Broker peace between the crews",
             {"civic": 2, "heart": 2})),
    },
    "justice": {
        "label": "⚖️ Justice", "culture": ("amnesty",
                                           "investigation"),
        "objects": ("a {region} court file", "the evidence locker",
                    "a witness who vanished", "the bail fund"),
        "motives": ("the accused is beloved and probably guilty",
                    "the key witness owes everyone money",
                    "an old verdict is about to be reopened"),
        "stances": (
            ("defend", "Stand with the accused",
             {"heart": 3, "shadow": 1}),
            ("prosecute", "Demand the full weight of the law",
             {"civic": 3, "shadow": 1}),
            ("settle", "Arrange restitution, no trial",
             {"market": 2, "civic": 2})),
    },
    "land": {
        "label": "🏘 Land", "culture": ("migration", "harvest"),
        "objects": ("the {region} corner plot", "a disputed deed",
                    "the old market square", "a row of empty shops"),
        "motives": ("three deeds claim the same ground",
                    "a developer is circling with cash",
                    "the tenants have nowhere else to go"),
        "stances": (
            ("develop", "Back the development",
             {"market": 3, "civic": 1}),
            ("protect", "Defend the tenants",
             {"heart": 3, "civic": 1}),
            ("flip", "Quietly buy the claim yourself",
             {"shadow": 3, "market": 1})),
    },
    "careers": {
        "label": "💼 Careers", "culture": ("innovation",
                                            "shortage"),
        "objects": ("the {region} apprenticeship board",
                    "a corner-office vacancy", "the guild seal",
                    "a strike fund"),
        "motives": ("the best candidate has no papers and all "
                    "the talent", "the old guard refuses to retire",
                    "wages are late for the third month"),
        "stances": (
            ("mentor", "Champion the newcomer",
             {"heart": 3, "civic": 1}),
            ("climb", "Take the opening yourself",
             {"market": 3, "shadow": 1}),
            ("organise", "Organise the workers",
             {"civic": 3, "heart": 1})),
    },
}

_TITLE_SHAPES = (
    "The {adj} {noun} of {place}", "{place} and the {adj} {noun}",
    "The {noun} {place} Kept", "When the {noun} Came to {place}",
    "The {adj} Season of {place}",
)
_TITLE_ADJ = ("Golden", "Velvet", "Iron", "Scarlet", "Midnight",
              "Solar", "Hidden", "Roaring", "Crystal", "Ember",
              "Lunar", "Copper", "Patient", "Sudden", "Paper",
              "Glass", "Amber", "Onyx", "Ivory", "Jade", "Restless",
              "Honest", "Crooked", "Lucky")
_TITLE_NOUN = ("Ledger", "Harbour", "Bell", "Crown", "Market",
               "Promise", "Debt", "Festival", "Verdict", "Key",
               "Map", "Throne", "Garden", "Signal", "Mirror",
               "Bridge", "Vault", "Choir", "Storm", "Lantern")
_CHAPTER_SHAPES = (
    "{npc} and the {object_short}", "The {region} {noun}",
    "What {npc} Asked", "A {adj} Turn in {region}",
    "{faction} Makes Its Move", "The Night {region} Decided",
)
# composed fallback cast when the living world has not grown yet
_NAME_A = ("Al", "Be", "Cor", "Da", "El", "Fen", "Gar", "Hal",
           "Is", "Jor", "Ka", "Lu", "Mar", "No", "Or", "Ren",
           "Sel", "Tor", "Val", "Wren", "Yas", "Zel")
_NAME_B = ("a", "e", "i", "o", "ia", "ea")
_NAME_C = ("den", "lia", "mar", "nis", "ra", "son", "ta", "ven",
           "wick", "ya", "dor", "lis", "mon", "rey")
_FAMILY = ("Ash", "Brook", "Cedar", "Dune", "Ember", "Flint",
           "Grove", "Harbor", "Ivy", "Keel", "Lark", "Moss",
           "North", "Onyx", "Pine", "Quill", "Reed", "Stone",
           "Thorn", "Vale", "West", "Zephyr")
_ROLES = ("market trader", "journalist", "promoter", "elder",
          "fixer", "street artist", "bank clerk", "civic activist",
          "landlord", "clinic healer", "grid engineer", "teacher",
          "night-market chef", "harbour sailor", "poet", "mechanic")

# reputation title tiers: (min axis points, positive, negative)
_TITLE_TIERS = (
    (4, "Known Face", "Watched Face"),
    (10, "{axis_title} of {place}", "{axis_dark} of {place}"),
    (20, "Renowned {axis_title} of {place}",
     "Infamous {axis_dark} of {place}"),
    (36, "Legendary {axis_title} of {world}",
     "Dreaded {axis_dark} of {world}"),
)
_AXIS_TITLES = {
    "civic": ("Voice", "Warden"), "market": ("Broker", "Baron"),
    "shadow": ("Whisper", "Ghost"), "heart": ("Heart", "Champion"),
}
_AXIS_DARK = {
    "civic": ("Puppet", "Tyrant"), "market": ("Shark", "Vulture"),
    "shadow": ("Knife", "Phantom"), "heart": ("Rabble-Rouser",
                                              "Firebrand"),
}


def _rng(*parts: Any) -> random.Random:
    digest = hashlib.sha256(
        "\x1f".join(str(p) for p in parts).encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


def _fp(*parts: Any) -> str:
    return hashlib.sha256(
        "\x1f".join(str(p) for p in parts).encode()).hexdigest()[:12]


def _theme(cfg: dict[str, Any]) -> dict[str, str]:
    theme = cfg.get("theme") or {}
    return {
        "world": str(theme.get("world_name") or "The Arena"),
        "club": str(theme.get("club_name") or "the club"),
        "enforcement": str(theme.get("enforcement") or "City Watch"),
        "council": str(theme.get("council_name") or "Council"),
        "president": str(theme.get("president_title") or "President"),
    }


def _regions(cfg: dict[str, Any]) -> list[str]:
    regions = [str(r) for r in (cfg.get("regions") or []) if str(r)]
    return regions or ["the city"]


def ensure_saga_slice(state: dict[str, Any]) -> dict[str, Any]:
    saga = state.get("saga")
    if not isinstance(saga, dict):
        saga = {}
        state["saga"] = saga
    saga.setdefault("version", 1)
    saga.setdefault("current", None)
    saga.setdefault("history", [])
    saga.setdefault("reputation", {})
    saga.setdefault("npc_memory", {})
    saga.setdefault("pending_payouts", [])
    # wave 47: per-member saga menu sessions (button/number
    # routing, chapter-bound; see wave47_saga_routing)
    saga.setdefault("menu_sessions", {})
    saga.setdefault("era_counter", 0)
    saga.setdefault("last_decay_day", "")
    saga.setdefault("stats", {"sagas": 0, "chapters": 0,
                              "stances": 0, "finales": 0})
    return saga


def _cast(state: dict[str, Any], rng: random.Random,
          count: int) -> list[dict[str, Any]]:
    """The saga cast: the living world's real NPCs first (the
    story stars people the world already grew), composed names
    only when genesis has not happened yet."""
    living = state.get("living") or {}
    npcs = [n for n in (living.get("npcs") or {}).values()
            if isinstance(n, dict) and n.get("status") == "active"
            and n.get("id") and n.get("name")]
    factions = {f["id"]: f.get("name") for f in
                (living.get("factions") or {}).values()
                if isinstance(f, dict) and f.get("id")}
    rng.shuffle(npcs)
    cast = []
    for npc in npcs[:count]:
        cast.append({
            "id": str(npc["id"]), "name": str(npc["name"]),
            "role": str(npc.get("role_label") or npc.get("role")
                        or "citizen"),
            "faction": factions.get(npc.get("faction") or ""),
            "faction_id": npc.get("faction"),
            "source": "living",
        })
    seen = {c["name"] for c in cast}
    while len(cast) < count:
        name = (rng.choice(_NAME_A) + rng.choice(_NAME_B)
                + rng.choice(_NAME_C) + " " + rng.choice(_FAMILY))
        if name in seen:
            continue
        seen.add(name)
        cast.append({
            "id": "saga-npc-" + _fp(name, rng.random())[:8],
            "name": name, "role": rng.choice(_ROLES),
            "faction": None, "faction_id": None,
            "source": "composed",
        })
    return cast


def generate_saga(tenant: str, cfg: dict[str, Any],
                  state: dict[str, Any], now: float, *,
                  season: dict[str, Any] | None = None,
                  era: int = 0) -> dict[str, Any]:
    """Compose one saga.  Pure function of (tenant, season/era,
    theme, regions, living cast, history titles): replaying the
    same genesis reproduces the same story on every surface."""
    pol = resolve_saga_policy(cfg)
    theme = _theme(cfg)
    regions = _regions(cfg)
    season_number = (season or {}).get("number")
    key = (f"season:{season_number}" if season_number is not None
           else f"era:{era}")
    slice_ = ensure_saga_slice(state)
    past_titles = {h.get("title") for h in slice_["history"]}
    rng = _rng("arena-saga", tenant, key, theme["world"])
    title = ""
    for attempt in range(24):
        title = rng.choice(_TITLE_SHAPES).format(
            adj=rng.choice(_TITLE_ADJ), noun=rng.choice(_TITLE_NOUN),
            place=rng.choice([theme["world"]] + regions))
        if title not in past_titles:
            break
    saga_id = "saga-" + _fp(tenant, key, title)
    cast = _cast(state, rng, pol["chapters"] + 2)
    # department sequence: sampled, no immediate repeat, the
    # finale chapter always crosses back to governance/news so
    # the ending is public
    depts = list(_DEPARTMENTS)
    rng.shuffle(depts)
    sequence: list[str] = []
    while len(sequence) < pol["chapters"]:
        for dept in depts:
            if sequence and sequence[-1] == dept:
                continue
            sequence.append(dept)
            if len(sequence) >= pol["chapters"]:
                break
        rng.shuffle(depts)
    if pol["chapters"] >= 3 and sequence[-1] not in (
            "governance", "news"):
        finale_depts = [d for d in ("governance", "news")
                        if d != sequence[-2]]
        sequence[-1] = rng.choice(finale_depts)
    if season and season.get("ends_at"):
        starts = float(season.get("started_at") or now)
        ends = float(season["ends_at"])
        # genesis late in a season compresses into the time left
        # — chapters are playable, never insta-closed catch-up
        anchor = max(starts, min(now, ends - 3600.0))
        span = max(3600.0, ends - anchor)
        unlocks = [anchor + span * (i / pol["chapters"])
                   for i in range(pol["chapters"])]
        finale_at = ends
    else:
        step = pol["era_chapter_days"] * 86400.0
        unlocks = [now + step * i for i in range(pol["chapters"])]
        finale_at = now + step * pol["chapters"]
    chapters = []
    for i, dept in enumerate(sequence):
        spec = _DEPARTMENTS[dept]
        npc = cast[i % len(cast)]
        region = rng.choice(regions)
        fill = {**theme, "region": region, "npc": npc["name"],
                "faction": npc.get("faction") or theme["council"]}
        obj = rng.choice(spec["objects"]).format(**fill)
        motive = rng.choice(spec["motives"]).format(**fill)
        chapter_title = ""
        for _attempt in range(16):
            chapter_title = rng.choice(_CHAPTER_SHAPES).format(
                npc=npc["name"].split()[0], region=region,
                adj=rng.choice(_TITLE_ADJ),
                noun=rng.choice(_TITLE_NOUN),
                faction=fill["faction"],
                object_short=obj.replace("the ", "", 1)[:28])
            if chapter_title not in {c["title"] for c in chapters}:
                break
        stances = []
        for stance_id, label, deltas in spec["stances"]:
            stances.append({
                "id": stance_id,
                "label": label.format(**fill),
                "deltas": dict(deltas),
                # the NPC's private leaning: siding with it warms
                # the relationship, crossing it cools it — shown
                # only as a hint, learned by playing
                "npc_warmth": 0,
            })
        favoured = rng.randrange(len(stances))
        for j, stance in enumerate(stances):
            stance["npc_warmth"] = (3 if j == favoured
                                    else -1 if j == (favoured + 1)
                                    % len(stances) else 1)
        chapters.append({
            "id": f"{saga_id}:ch{i + 1}",
            "index": i, "department": dept,
            "department_label": spec["label"],
            "title": chapter_title, "region": region,
            "npc_id": npc["id"], "npc_name": npc["name"],
            "npc_role": npc["role"],
            "faction": npc.get("faction"),
            "dilemma": (f"{npc['name']} ({npc['role']}) brings "
                        f"word from {region}: {obj} — {motive}. "
                        f"{theme['world']} is watching what you "
                        f"do."),
            "stances": stances,
            "unlock_at": unlocks[i],
            "closes_at": (unlocks[i + 1]
                          if i + 1 < len(unlocks) else finale_at),
            "reward": int(pol["reward_base"] * (1 + 0.25 * i)
                          * rng.uniform(0.9, 1.1)) or 0,
            "status": "locked", "choices": {}, "tally": {},
            "outcome": None,
        })
    return {
        "id": saga_id, "key": key, "title": title,
        "season_number": season_number,
        "season_name": (season or {}).get("name"),
        "world": theme["world"], "status": "active",
        "started_at": now, "finale_at": finale_at,
        "cast": cast, "chapters": chapters,
        "chronicle": [{"at": now, "kind": "saga_started",
                       "text": f"📖 {title} begins in "
                               f"{theme['world']}."}],
        "participants": {},
    }


# ── reputation + titles ──────────────────────────────────────────

def _rep(slice_: dict[str, Any], member_key: str) -> dict[str, Any]:
    rep = slice_["reputation"].get(member_key)
    if not isinstance(rep, dict):
        rep = {"axes": {axis: 0 for axis in AXES}, "stances": 0,
               "sagas": 0, "titles_earned": [], "commemorative": []}
        slice_["reputation"][member_key] = rep
    rep.setdefault("axes", {axis: 0 for axis in AXES})
    for axis in AXES:
        rep["axes"].setdefault(axis, 0)
    rep.setdefault("titles_earned", [])
    rep.setdefault("commemorative", [])
    return rep


def title_for(axes: dict[str, Any], cfg: dict[str, Any],
              region: str = "") -> dict[str, Any]:
    """Generated title from the dominant axis + tier + place.
    Returns current title and the next rung (points still needed),
    so progression is visible, never a mystery box."""
    theme = _theme(cfg)
    place = region or (_regions(cfg)[0])
    dominant = max(AXES, key=lambda a: abs(int(axes.get(a) or 0)))
    points = int(axes.get(dominant) or 0)
    magnitude = abs(points)
    current = "Newcomer"
    tier_index = -1
    for i, (need, pos, neg) in enumerate(_TITLE_TIERS):
        if magnitude >= need:
            tier_index = i
            shape = pos if points >= 0 else neg
            current = shape.format(
                axis_title=_AXIS_TITLES[dominant][
                    0 if magnitude < 36 else 1],
                axis_dark=_AXIS_DARK[dominant][
                    0 if magnitude < 36 else 1],
                place=place, world=theme["world"])
    nxt = None
    if tier_index + 1 < len(_TITLE_TIERS):
        need, pos, neg = _TITLE_TIERS[tier_index + 1]
        shape = pos if points >= 0 else neg
        nxt = {"title": shape.format(
                   axis_title=_AXIS_TITLES[dominant][
                       0 if need < 36 else 1],
                   axis_dark=_AXIS_DARK[dominant][
                       0 if need < 36 else 1],
                   place=place, world=theme["world"]),
               "axis": dominant, "points_needed": need - magnitude}
    return {"title": current, "axis": dominant, "points": points,
            "renown": sum(abs(int(axes.get(a) or 0)) for a in AXES),
            "next": nxt}


def reputation_view(state: dict[str, Any], cfg: dict[str, Any],
                    member: str) -> dict[str, Any]:
    slice_ = ensure_saga_slice(state)
    key = canonical_member_key(member)
    rep = slice_["reputation"].get(key) or {
        "axes": {axis: 0 for axis in AXES}, "stances": 0,
        "sagas": 0, "titles_earned": [], "commemorative": []}
    region = ""
    current = slice_.get("current") or {}
    for chapter in current.get("chapters") or []:
        if chapter.get("status") == "open":
            region = chapter.get("region") or ""
    title = title_for(rep["axes"], cfg, region)
    ranked = sorted(
        slice_["reputation"].items(),
        key=lambda kv: -sum(abs(int(v)) for v in
                            (kv[1].get("axes") or {}).values()))
    rank = next((i + 1 for i, (k, _) in enumerate(ranked)
                 if k == key), None)
    return {"ok": True, "member": key, "axes": dict(rep["axes"]),
            **title, "stances": int(rep.get("stances") or 0),
            "sagas": int(rep.get("sagas") or 0),
            "titles_earned": list(rep.get("titles_earned") or []),
            "commemorative": list(rep.get("commemorative") or []),
            "rank": rank, "ranked_members": len(ranked)}


# ── NPC memory ───────────────────────────────────────────────────

def _npc_mem(slice_: dict[str, Any], npc_id: str,
             npc_name: str) -> dict[str, Any]:
    mem = slice_["npc_memory"].get(npc_id)
    if not isinstance(mem, dict):
        mem = {"name": npc_name, "bonds": {}}
        slice_["npc_memory"][npc_id] = mem
    mem["name"] = npc_name or mem.get("name")
    mem.setdefault("bonds", {})
    return mem


def _bond(mem: dict[str, Any], member_key: str) -> dict[str, Any]:
    bond = mem["bonds"].get(member_key)
    if not isinstance(bond, dict):
        bond = {"warmth": 0, "trust": 0, "grudges": 0,
                "memories": [], "last_day": ""}
        mem["bonds"][member_key] = bond
    return bond


def npc_greeting(state: dict[str, Any], npc_id: str, npc_name: str,
                 member: str) -> str:
    """Composed from memory: stranger / friend / betrayer."""
    slice_ = ensure_saga_slice(state)
    key = canonical_member_key(member)
    mem = slice_["npc_memory"].get(npc_id) or {}
    bond = (mem.get("bonds") or {}).get(key)
    first = npc_name.split()[0] if npc_name else "They"
    if not bond or not bond.get("memories"):
        return (f"{first} sizes you up — a new face in the "
                f"story. \"Let's see what you're made of.\"")
    last = bond["memories"][-1]["text"]
    if bond.get("grudges", 0) > 0 and bond.get("warmth", 0) < 0:
        return (f"{first}'s smile doesn't reach their eyes. "
                f"\"I remember: {last}. So do you.\"")
    if bond.get("warmth", 0) >= 6:
        return (f"{first} lights up. \"My friend! I still tell "
                f"people: {last}.\"")
    if bond.get("warmth", 0) >= 2:
        return (f"{first} nods with respect. \"Good to see you — "
                f"{last}, I haven't forgotten.\"")
    return (f"{first} is polite, distant. \"{last}. "
            f"We'll see.\"")


def npc_memory_view(state: dict[str, Any], member: str,
                    name_query: str = "") -> dict[str, Any]:
    slice_ = ensure_saga_slice(state)
    key = canonical_member_key(member)
    query = str(name_query or "").strip().lower()
    people = []
    for npc_id, mem in slice_["npc_memory"].items():
        if query and query not in str(mem.get("name") or "").lower():
            continue
        bond = (mem.get("bonds") or {}).get(key)
        people.append({
            "npc_id": npc_id, "name": mem.get("name"),
            "warmth": (bond or {}).get("warmth", 0),
            "trust": (bond or {}).get("trust", 0),
            "grudges": (bond or {}).get("grudges", 0),
            "memories": list((bond or {}).get("memories") or []),
            "greeting": npc_greeting(state, npc_id,
                                     str(mem.get("name") or ""),
                                     member),
        })
    people.sort(key=lambda p: -abs(p["warmth"]))
    return {"ok": True, "member": key, "people": people[:20]}


# ── money legs (exactly-once, pending-retry) ─────────────────────

def _pay(slice_: dict[str, Any], tenant: str, member_key: str,
         amount: int, op_id: str, reason: str, now: float,
         credit: Callable | None) -> str:
    """One reward leg.  Returns paid|pending|unbound|zero.
    Deterministic op id: any replay dedupes in the ledger."""
    if amount <= 0:
        return "zero"
    if credit is None:
        return "unbound"
    ok = credit(tenant, member_key, int(amount), reason,
                "arena:saga", now, op_id)
    if ok:
        slice_["pending_payouts"] = [
            p for p in slice_["pending_payouts"]
            if p.get("op_id") != op_id]
        return "paid"
    if not any(p.get("op_id") == op_id
               for p in slice_["pending_payouts"]):
        slice_["pending_payouts"].append({
            "member": member_key, "amount": int(amount),
            "op_id": op_id, "reason": reason, "since": now})
    return "pending"


def _retry_pending(slice_: dict[str, Any], tenant: str, now: float,
                   credit: Callable | None) -> list[dict[str, Any]]:
    if credit is None:
        return []
    settled = []
    for pending in list(slice_["pending_payouts"]):
        if credit(tenant, pending["member"], int(pending["amount"]),
                  pending["reason"], "arena:saga", now,
                  pending["op_id"]):
            slice_["pending_payouts"].remove(pending)
            settled.append({**pending, "payout_status": "paid"})
    return settled


# ── chapter lifecycle ────────────────────────────────────────────

def _notify(member: str, kind: str, text: str,
            event_key: str) -> dict[str, Any]:
    return {"member": member, "kind": kind, "text": text,
            "event_key": event_key}


def _publish_news(state: dict[str, Any], cfg: dict[str, Any],
                  now: float, headline: str, body: str,
                  region: str) -> bool:
    """Cross into the living news feed when it exists (never mint
    a living slice from here — genesis is living's own job)."""
    living = state.get("living")
    if not isinstance(living, dict) or not isinstance(
            living.get("news"), list):
        return False
    day = local_date(cfg.get("timezone") or "UTC", now)
    fp = _fp(headline, day)
    if any(n.get("fingerprint") == fp for n in living["news"]
           if isinstance(n, dict)):
        return False
    living["news"].append({
        "id": "news-" + fp[:10], "day": day,
        "headline": headline[:120], "body": body[:500],
        "kind": "saga", "actors": [], "faction": None,
        "region": region, "source": "saga", "novelty": 1.0,
        "fingerprint": fp})
    living["news"] = living["news"][-120:]
    stats = living.get("stats")
    if isinstance(stats, dict):
        stats["news_published"] = int(
            stats.get("news_published") or 0) + 1
    return True


def _bend_culture(state: dict[str, Any], kind: str,
                  delta: float) -> None:
    """Bounded culture bend, same clamp as the living world."""
    culture = state.setdefault("culture", {"weights": {},
                                           "resolved": 0})
    weights = culture.setdefault("weights", {})
    weights[kind] = round(max(0.2, min(3.0,
                                       float(weights.get(kind, 1.0))
                                       + delta)), 3)


def _close_chapter(state: dict[str, Any], cfg: dict[str, Any],
                   saga: dict[str, Any], chapter: dict[str, Any],
                   now: float, events: list, notify: list) -> None:
    tally: dict[str, int] = {}
    for choice in chapter["choices"].values():
        tally[choice["stance"]] = tally.get(choice["stance"], 0) + 1
    chapter["tally"] = tally
    chapter["status"] = "closed"
    theme = _theme(cfg)
    if tally:
        winner_id = max(sorted(tally), key=lambda s: tally[s])
        winner = next(s for s in chapter["stances"]
                      if s["id"] == winner_id)
        total = sum(tally.values())
        share = tally[winner_id] / total
        outcome = (f"{theme['world']} chose: {winner['label']} "
                   f"({tally[winner_id]}/{total} stances).")
        # majority bends the world, bounded; a split room bends
        # it less — the tally is the lever, not one loud member
        kinds = _DEPARTMENTS[chapter["department"]]["culture"]
        kind = kinds[0] if winner["deltas"].get("shadow", 0) < 3 \
            else kinds[1]
        _bend_culture(state, kind, 0.04 + 0.08 * share)
    else:
        winner_id, outcome = None, (
            f"Nobody stepped forward in {chapter['region']} — "
            f"the moment passed {theme['world']} by.")
    chapter["outcome"] = {"winner": winner_id, "text": outcome,
                          "closed_at": now}
    saga["chronicle"].append({
        "at": now, "kind": "chapter_closed",
        "text": f"📖 {chapter['title']}: {outcome}"})
    _publish_news(state, cfg, now,
                  f"Saga: {chapter['title']}", outcome,
                  chapter["region"])
    events.append({"kind": "saga_chapter_closed",
                   "saga": saga["id"], "chapter": chapter["id"],
                   "chapter_department": chapter["department"],
                   "tally": tally, "winner": winner_id})
    notify.append(_notify(
        "group", "arena_saga",
        f"📖 {saga['title']} — {chapter['title']} resolves. "
        f"{outcome}",
        f"arena:saga:closed:{chapter['id']}"))


def _finale(state: dict[str, Any], cfg: dict[str, Any],
            tenant: str, slice_: dict[str, Any],
            saga: dict[str, Any], now: float,
            credit: Callable | None, events: list,
            notify: list) -> dict[str, Any]:
    pol = resolve_saga_policy(cfg)
    theme = _theme(cfg)
    axis_totals = {axis: 0 for axis in AXES}
    for chapter in saga["chapters"]:
        stances = {s["id"]: s for s in chapter["stances"]}
        for choice in chapter["choices"].values():
            for axis, delta in stances[choice["stance"]][
                    "deltas"].items():
                axis_totals[axis] += int(delta)
    participation = sum(len(c["choices"])
                        for c in saga["chapters"])
    if participation == 0:
        outcome_kind = "quiet"
        epithet = (f"{theme['world']} let {saga['title']} pass "
                   f"in silence — the story nobody claimed.")
    else:
        dominant = max(AXES, key=lambda a: axis_totals[a])
        outcome_kind = {"civic": "reform", "market": "prosperity",
                        "shadow": "shadow_ascendancy",
                        "heart": "peoples_triumph"}[dominant]
        epithet = {
            "reform": f"{theme['world']} chose the charter: "
                      f"{saga['title']} ends in reform.",
            "prosperity": f"{theme['world']} chose the deal: "
                          f"{saga['title']} ends in prosperity.",
            "shadow_ascendancy": f"{theme['world']} chose the "
                                 f"whisper: {saga['title']} ends "
                                 f"with {theme['enforcement']} "
                                 f"looking the other way.",
            "peoples_triumph": f"{theme['world']} chose its "
                               f"people: {saga['title']} ends in "
                               f"the street, singing.",
        }[outcome_kind]
        kinds = {"civic": "celebration", "market": "boom",
                 "shadow": "scandal", "heart": "festival"}
        _bend_culture(state, kinds[dominant], 0.12)
    saga["status"] = "resolved"
    saga["resolved_at"] = now
    saga["outcome"] = {"kind": outcome_kind, "epithet": epithet,
                       "axis_totals": axis_totals,
                       "participation": participation}
    # finale regulars: commemorative title + bonus, exactly once
    honoured = []
    for member_key, chapters_taken in saga["participants"].items():
        rep = _rep(slice_, member_key)
        rep["sagas"] = int(rep.get("sagas") or 0) + 1
        if chapters_taken >= pol["finale_min_chapters"]:
            title = f"Saga-touched of {saga['title']}"
            if title not in rep["commemorative"]:
                rep["commemorative"].append(title)
            status = _pay(
                slice_, tenant, member_key, pol["finale_bonus"],
                f"saga:{saga['id']}:finale:{member_key}",
                f"saga finale: {saga['title']}", now, credit)
            honoured.append({"member": member_key,
                             "chapters": chapters_taken,
                             "bonus": pol["finale_bonus"],
                             "payout_status": status})
            notify.append(_notify(
                member_key, "arena_saga_finale",
                f"🏆 {epithet} You stood in {chapters_taken} "
                f"chapters — {title}.",
                f"arena:saga:finale:{saga['id']}:{member_key}"))
    slice_["history"] = (slice_["history"] + [{
        "id": saga["id"], "title": saga["title"],
        "season_number": saga.get("season_number"),
        "outcome": saga["outcome"], "resolved_at": now,
        "honoured": [h["member"] for h in honoured],
        "chronicle": saga["chronicle"][-12:],
    }])[-12:]
    slice_["stats"]["finales"] += 1
    _publish_news(state, cfg, now, f"Saga finale: {saga['title']}",
                  epithet, _regions(cfg)[0])
    events.append({"kind": "saga_finale", "saga": saga["id"],
                   "outcome": outcome_kind,
                   "participation": participation,
                   "honoured": honoured})
    notify.append(_notify(
        "group", "arena_saga",
        f"📖🏁 {epithet}",
        f"arena:saga:finale:{saga['id']}"))
    return saga["outcome"]


def advance_saga(state: dict[str, Any], tenant: str,
                 cfg: dict[str, Any], now: float, *,
                 credit: Callable | None = None) -> dict[str, Any]:
    """One saga advance: genesis / unlock / close / finale /
    payout retry / warmth decay.  Every transition is guarded by
    stored status, so replays (duplicate tick, command + tick
    racing) advance nothing twice.  Called by the tick hook and
    by the command surface (so a player opening the saga between
    ticks sees the current chapter, not last tick's)."""
    slice_ = ensure_saga_slice(state)
    events: list[dict[str, Any]] = []
    notify: list[dict[str, Any]] = []
    settled = _retry_pending(slice_, tenant, now, credit)
    if settled:
        events.append({"kind": "saga_payouts_settled",
                       "settled": settled})
    # warmth decay, once per tenant-local day
    today = local_date(cfg.get("timezone") or "UTC", now)
    if slice_["last_decay_day"] and slice_["last_decay_day"] != today:
        from datetime import date as _date
        try:
            gap = (_date.fromisoformat(today)
                   - _date.fromisoformat(
                       slice_["last_decay_day"])).days
        except ValueError:
            gap = 1
        gap = max(1, min(30, gap))
        for mem in slice_["npc_memory"].values():
            for bond in (mem.get("bonds") or {}).values():
                warmth = int(bond.get("warmth") or 0)
                if warmth > 0:
                    bond["warmth"] = max(0, warmth - gap)
                elif warmth < 0 and not bond.get("grudges"):
                    bond["warmth"] = min(0, warmth + gap)
                # grudges do not decay on their own — repair is
                # a deed, not a timer
    slice_["last_decay_day"] = today

    season = state.get("season") or {}
    season_active = season.get("status") == "active"
    current = slice_.get("current")
    # season moved on under a season saga -> finale, then genesis
    if current and current.get("status") == "active" and \
            current.get("season_number") is not None and \
            (not season_active or season.get("number")
             != current.get("season_number")):
        for chapter in current["chapters"]:
            if chapter["status"] == "open":
                _close_chapter(state, cfg, current, chapter, now,
                               events, notify)
        _finale(state, cfg, tenant, slice_, current, now, credit,
                events, notify)
        current = None
        slice_["current"] = None
    if not current or current.get("status") != "active":
        if season_active:
            current = generate_saga(tenant, cfg, state, now,
                                    season=season)
        else:
            slice_["era_counter"] = int(
                slice_.get("era_counter") or 0) + 1
            current = generate_saga(
                tenant, cfg, state, now,
                era=slice_["era_counter"])
        slice_["current"] = current
        slice_["stats"]["sagas"] += 1
        events.append({"kind": "saga_started", "saga": current["id"],
                       "title": current["title"],
                       "season_number": current["season_number"]})
        notify.append(_notify(
            "group", "arena_saga",
            f"📖 A new saga begins: {current['title']} — "
            f"{len(current['chapters'])} chapters across "
            f"{current['world']}. Take your stance: /saga",
            f"arena:saga:started:{current['id']}"))
    # chapter transitions
    for chapter in current["chapters"]:
        if chapter["status"] == "locked" and \
                now >= float(chapter["unlock_at"]):
            chapter["status"] = "open"
            chapter["opened_at"] = now
            slice_["stats"]["chapters"] += 1
            current["chronicle"].append({
                "at": now, "kind": "chapter_opened",
                "text": f"📖 Chapter {chapter['index'] + 1}: "
                        f"{chapter['title']} "
                        f"({chapter['department_label']})"})
            events.append({"kind": "saga_chapter_opened",
                           "saga": current["id"],
                           "chapter": chapter["id"],
                           "chapter_department": chapter["department"]})
            notify.append(_notify(
                "group", "arena_saga",
                f"📖 {current['title']} — chapter "
                f"{chapter['index'] + 1}: {chapter['title']}. "
                f"{chapter['dilemma']} Take a stance: /saga",
                f"arena:saga:opened:{chapter['id']}"))
        if chapter["status"] == "open" and \
                now >= float(chapter["closes_at"]):
            _close_chapter(state, cfg, current, chapter, now,
                           events, notify)
    if current.get("status") == "active" and \
            now >= float(current["finale_at"]) and \
            all(c["status"] == "closed"
                for c in current["chapters"]):
        _finale(state, cfg, tenant, slice_, current, now, credit,
                events, notify)
        slice_["current"] = None
    # catch-up coalescing (living-world law): a tenant returning
    # after a gap gets ONE digest, not a chapter-by-chapter flood;
    # the events list keeps the full detail for the record
    chapter_notes = [n for n in notify
                     if ":opened:" in n["event_key"]
                     or ":closed:" in n["event_key"]]
    if len(chapter_notes) > 3:
        notify = [n for n in notify if n not in chapter_notes]
        digest_key = "arena:saga:digest:" + _fp(
            *(n["event_key"] for n in chapter_notes))
        notify.append(_notify(
            "group", "arena_saga",
            f"📖 While you were away, the saga moved on: "
            f"{len(chapter_notes)} chapter beats in "
            f"{_theme(cfg)['world']}. "
            + " ".join(n["text"].split(". ")[-1]
                       for n in chapter_notes[-2:])
            + " Catch up: /saga_history",
            digest_key))
    return {"ok": True, "events": events, "notify": notify,
            "saga": (slice_.get("current") or {}).get("id"),
            "settled_payouts": settled}


# ── taking a stance ──────────────────────────────────────────────

def choose_stance(state: dict[str, Any], tenant: str,
                  cfg: dict[str, Any], member: str,
                  stance_ref: Any, now: float, *,
                  credit: Callable | None = None,
                  expected_chapter: str = "") -> dict[str, Any]:
    """One member, one stance, one chapter — exactly once.
    Replays return the recorded choice; a different stance after
    the fact is refused by name, never silently swapped (the NPC
    remembers what you actually did)."""
    slice_ = ensure_saga_slice(state)
    key = canonical_member_key(member)
    if not key or key in ("group", "system"):
        return {"ok": False, "reason": "bad_member",
                "plain": "The saga needs a real member, not the "
                         "room itself."}
    advanced = advance_saga(state, tenant, cfg, now, credit=credit)
    saga = slice_.get("current")
    if not saga:
        return {"ok": False, "reason": "no_saga",
                "plain": "No saga is running right now — the next "
                         "one begins with the tick."}
    chapter = next((c for c in saga["chapters"]
                    if c["status"] == "open"), None)
    if expected_chapter and (chapter is None or
                             chapter["id"] != expected_chapter):
        # wave 47 button law: a tap minted for an older chapter
        # must never land as a stance in the chapter that
        # replaced it — checked here, inside the same state
        # transition that advanced the saga, so tick/command
        # races cannot slip a stale tap through
        return {"ok": False, "reason": "stale_chapter",
                "expected_chapter": expected_chapter,
                "chapter": chapter["id"] if chapter else None,
                "saga": saga["id"],
                "plain": "That chapter has already resolved — "
                         "here is where the saga stands now.",
                "events": advanced["events"],
                "notify": advanced["notify"]}
    if chapter is None:
        nxt = next((c for c in saga["chapters"]
                    if c["status"] == "locked"), None)
        return {"ok": False, "reason": "no_open_chapter",
                "plain": ("Between chapters — "
                          + (f"\"{nxt['title']}\" opens soon."
                             if nxt else "the finale is near.")),
                "saga": saga["id"]}
    stance = None
    ref = str(stance_ref or "").strip().lower()
    if ref.isdigit() and 1 <= int(ref) <= len(chapter["stances"]):
        stance = chapter["stances"][int(ref) - 1]
    else:
        stance = next((s for s in chapter["stances"]
                       if s["id"] == ref), None)
    if stance is None:
        return {"ok": False, "reason": "bad_stance",
                "plain": "Pick a stance: " + " · ".join(
                    f"{i + 1}. {s['label']}"
                    for i, s in enumerate(chapter["stances"])),
                "chapter": chapter["id"]}
    existing = chapter["choices"].get(key)
    if existing:
        return {"ok": True, "duplicate": True,
                "stance": existing["stance"],
                "chapter": chapter["id"], "saga": saga["id"],
                "plain": (f"You already stood here: "
                          f"{existing['label']}. "
                          f"{chapter['npc_name'].split()[0]} "
                          f"remembers.")}
    rep = _rep(slice_, key)
    before = title_for(rep["axes"], cfg, chapter["region"])
    for axis, delta in stance["deltas"].items():
        rep["axes"][axis] = int(rep["axes"].get(axis) or 0) \
            + int(delta)
    rep["stances"] = int(rep.get("stances") or 0) + 1
    after = title_for(rep["axes"], cfg, chapter["region"])
    if after["title"] != before["title"] and \
            after["title"] not in rep["titles_earned"]:
        rep["titles_earned"].append(after["title"])
    # NPC memory: the deed, in words, with feeling attached
    mem = _npc_mem(slice_, chapter["npc_id"], chapter["npc_name"])
    bond = _bond(mem, key)
    warmth_delta = int(stance.get("npc_warmth") or 0)
    bond["warmth"] = max(-12, min(12, int(bond["warmth"])
                                  + warmth_delta))
    bond["trust"] = max(-12, min(12, int(bond["trust"])
                                 + (2 if warmth_delta > 0 else
                                    -2 if warmth_delta < 0 else 0)))
    if warmth_delta < 0:
        bond["grudges"] = int(bond.get("grudges") or 0) + 1
    elif warmth_delta >= 3 and bond.get("grudges"):
        bond["grudges"] -= 1  # a real deed repairs a grudge
    deed = (f"you chose to {stance['label'].lower()} over "
            f"{chapter['title'].lower()}")
    bond["memories"] = (bond["memories"] + [{
        "day": local_date(cfg.get("timezone") or "UTC", now),
        "text": deed, "chapter": chapter["id"],
        "warmth_delta": warmth_delta}])[-8:]
    bond["last_day"] = local_date(cfg.get("timezone") or "UTC", now)
    chapter["choices"][key] = {
        "stance": stance["id"], "label": stance["label"],
        "at": now, "title_after": after["title"]}
    saga["participants"][key] = int(
        saga["participants"].get(key) or 0) + 1
    slice_["stats"]["stances"] += 1
    payout = _pay(slice_, tenant, key, int(chapter["reward"]),
                  f"saga:{saga['id']}:{chapter['id']}:{key}",
                  f"saga chapter: {chapter['title']}", now, credit)
    chapter["choices"][key]["payout_status"] = payout
    tally: dict[str, int] = {}
    for choice in chapter["choices"].values():
        tally[choice["stance"]] = tally.get(choice["stance"], 0) + 1
    plain = (f"📖 {chapter['title']}: you chose — "
             f"{stance['label']}. "
             f"{npc_greeting(state, chapter['npc_id'], chapter['npc_name'], key)} "
             f"Standing: {after['title']} "
             f"({', '.join('{} {:+d}'.format(a, rep['axes'][a]) for a in AXES)}). "
             + (f"+{chapter['reward']} sparks."
                if payout == "paid" else
                f"{chapter['reward']} sparks pending (earn cap) — "
                f"they land on a later tick, never twice."
                if payout == "pending" else ""))
    return {"ok": True, "duplicate": False, "saga": saga["id"],
            "chapter": chapter["id"], "stance": stance["id"],
            "label": stance["label"], "axes": dict(rep["axes"]),
            "title": after["title"],
            "title_changed": after["title"] != before["title"],
            "reward": int(chapter["reward"]),
            "payout_status": payout, "tally": tally,
            "npc": {"id": chapter["npc_id"],
                    "name": chapter["npc_name"],
                    "warmth": bond["warmth"],
                    "trust": bond["trust"],
                    "grudges": bond["grudges"]},
            "plain": plain.strip(),
            "events": advanced["events"],
            "notify": advanced["notify"]}


# ── views + brief ────────────────────────────────────────────────

def saga_view(state: dict[str, Any], cfg: dict[str, Any],
              member: str, now: float) -> dict[str, Any]:
    """Read-only view (no mutation): current saga, open chapter,
    the member's stance/title, NPC greeting, chronicle tail."""
    slice_ = state.get("saga") or {}
    saga = slice_.get("current")
    key = canonical_member_key(member)
    if not saga:
        return {"ok": True, "running": False,
                "history": list(slice_.get("history") or [])[-3:],
                "plain": "No saga is running yet — it begins "
                         "with the next world tick."}
    chapter = next((c for c in saga["chapters"]
                    if c["status"] == "open"), None)
    view: dict[str, Any] = {
        "ok": True, "running": True, "saga": saga["id"],
        "title": saga["title"], "world": saga["world"],
        "season_number": saga.get("season_number"),
        "finale_at": saga["finale_at"],
        "chapters": [{"index": c["index"], "title": c["title"],
                      "department": c["department"],
                      "status": c["status"],
                      "tally": c.get("tally") or {},
                      "outcome": (c.get("outcome") or {}).get(
                          "text")}
                     for c in saga["chapters"]],
        "chronicle": saga["chronicle"][-6:],
        "participants": len(saga["participants"]),
        "reputation": reputation_view(state, cfg, member),
    }
    if chapter:
        mine = chapter["choices"].get(key)
        view["chapter"] = {
            "id": chapter["id"], "index": chapter["index"],
            "title": chapter["title"],
            "department": chapter["department"],
            "department_label": chapter["department_label"],
            "region": chapter["region"],
            "npc_name": chapter["npc_name"],
            "npc_role": chapter["npc_role"],
            "dilemma": chapter["dilemma"],
            "reward": chapter["reward"],
            "closes_at": chapter["closes_at"],
            "stances": [{"n": i + 1, "id": s["id"],
                         "label": s["label"],
                         "deltas": s["deltas"]}
                        for i, s in enumerate(chapter["stances"])],
            "my_stance": (mine or {}).get("stance"),
            "greeting": npc_greeting(state, chapter["npc_id"],
                                     chapter["npc_name"], member),
            "stances_taken": len(chapter["choices"]),
        }
        lines = [f"📖 {saga['title']} — chapter "
                 f"{chapter['index'] + 1}/{len(saga['chapters'])}: "
                 f"{chapter['title']} "
                 f"({chapter['department_label']}, "
                 f"{chapter['region']})",
                 chapter["dilemma"],
                 view["chapter"]["greeting"]]
        if mine:
            lines.append(f"✅ Your stance: {mine['label']} — "
                         f"{chapter['npc_name'].split()[0]} "
                         f"remembers.")
        else:
            lines += [f"{i + 1}. {s['label']} "
                      f"({', '.join(f'{a} {d:+d}' for a, d in s['deltas'].items())})"
                      for i, s in enumerate(chapter["stances"])]
            lines.append(f"Reply /saga_choose <1-3> — "
                         f"+{chapter['reward']} sparks either "
                         f"way; the choice is about who you "
                         f"become.")
        view["plain"] = "\n".join(lines)
    else:
        view["chapter"] = None
        view["plain"] = (f"📖 {saga['title']} — between chapters. "
                         f"The finale approaches in "
                         f"{saga['world']}.")
    return view


def saga_department_brief(state: dict[str, Any],
                          department: str) -> dict[str, Any]:
    """Read seam for other departments: is the saga currently
    pressuring your domain, and which way is the room leaning?"""
    saga = (state.get("saga") or {}).get("current") or {}
    chapter = next((c for c in saga.get("chapters") or []
                    if c["status"] == "open"), None)
    if not chapter or chapter["department"] != department:
        return {"active": False, "department": department}
    tally: dict[str, int] = {}
    for choice in chapter["choices"].values():
        tally[choice["stance"]] = tally.get(choice["stance"], 0) + 1
    leaning = max(sorted(tally), key=lambda s: tally[s]) \
        if tally else None
    return {"active": True, "department": department,
            "saga": saga["id"], "chapter": chapter["id"],
            "title": chapter["title"], "region": chapter["region"],
            "tally": tally, "leaning": leaning,
            "stances_taken": len(chapter["choices"]),
            "closes_at": chapter["closes_at"]}


# ── menu + command surface ───────────────────────────────────────

def saga_menu(view: dict[str, Any]) -> Menu:
    chapter = view.get("chapter")
    actions: list[MenuAction] = []
    if chapter and not chapter.get("my_stance"):
        for stance in chapter["stances"]:
            actions.append(MenuAction(
                id=f"saga_choose_{stance['n']}",
                label=f"{stance['n']}. {stance['label']}"[:64],
                command="arena_saga_choose", phase="any",
                hint=str(stance["n"])))
    actions += [
        MenuAction("saga_rep", "🏅 My reputation & title",
                   "arena_saga_rep"),
        MenuAction("saga_npc", "🧠 Who remembers me",
                   "arena_saga_npc"),
        MenuAction("saga_history", "📜 Past sagas",
                   "arena_saga_history"),
        MenuAction("home", "⬅ Back", "arena_home"),
    ]
    return Menu(id="saga",
                title=f"📖 {view.get('title') or 'Saga'}",
                body=str(view.get("plain") or ""),
                actions=actions[:10])


def saga_menu_payloads(view: dict[str, Any]) -> dict[str, Any]:
    from .menus import render_telegram, render_whatsapp
    menu = saga_menu(view)
    return {"menu": menu.id, "numbered": render_numbered(menu),
            "whatsapp": render_whatsapp(menu),
            "telegram": render_telegram(menu),
            "actions": [{"id": a.id, "label": a.label,
                         "command": a.command, "hint": a.hint}
                        for a in menu.actions]}


def _credit_for(arena: Any) -> Callable | None:
    economy = getattr(arena, "economy", None)
    if economy is None:
        return None
    from .tick_hooks import EconomyBinding
    return EconomyBinding(economy).credit_earn


def dispatch_saga(arena: Any, tenant: str, member: str,
                  verb: str = "", argv: list[str] | None = None,
                  *, op_id: str = "", now: float | None = None,
                  expected_chapter: str = "") -> dict[str, Any]:
    """Command surface over the arena store.  Mutations ride
    ``arena._run`` (receipt-idempotent); the stance itself is
    once-per-chapter in state, so even a fresh op id cannot
    double-choose or double-pay.  Integrator adds one route:
    ``arena_saga*`` -> here."""
    argv = list(argv or [])
    verb = str(verb or "").strip().lower()
    if verb in ("arena_saga", "saga"):
        verb = ""
    elif verb.startswith("arena_saga_"):
        verb = verb[len("arena_saga_"):]
    elif verb.startswith("saga_"):
        verb = verb[len("saga_"):]
    credit = _credit_for(arena)

    def with_menu(result: dict[str, Any], state, cfg, moment):
        view = saga_view(state, cfg, member, moment)
        return {**result, "view": view,
                "menu": saga_menu_payloads(view)}

    if verb in ("", "status", "chapter"):
        def fn(state, cfg, moment, base_op):
            advanced = advance_saga(state, tenant, cfg, moment,
                                    credit=credit)
            view = saga_view(state, cfg, member, moment)
            return {"ok": True, "reply": view["plain"],
                    "plain": view["plain"], "view": view,
                    "events": advanced["events"],
                    "notify": advanced["notify"],
                    "menu": saga_menu_payloads(view)}
        return arena._run(tenant, op_id, now, fn)
    if verb in ("choose", "stance", "pick"):
        ref = argv[0] if argv else ""
        def fn(state, cfg, moment, base_op):
            result = choose_stance(
                state, tenant, cfg, member, ref, moment,
                credit=credit, expected_chapter=expected_chapter)
            return with_menu(
                {**result, "reply": result.get("plain", "")},
                state, cfg, moment)
        return arena._run(tenant, op_id, now, fn)
    if verb in ("rep", "reputation", "renown", "titles"):
        def fn(state, cfg, moment):
            rep = reputation_view(state, cfg, member)
            nxt = rep.get("next") or {}
            plain = (f"🏅 {rep['title']} — renown {rep['renown']} "
                     f"({', '.join('{} {:+d}'.format(a, rep['axes'][a]) for a in AXES)}). "
                     f"Stances taken: {rep['stances']}, sagas: "
                     f"{rep['sagas']}"
                     + (f", rank #{rep['rank']} of "
                        f"{rep['ranked_members']}"
                        if rep.get("rank") else "")
                     + (f". Next: {nxt['title']} "
                        f"({nxt['points_needed']} more "
                        f"{nxt['axis']})." if nxt else ".")
                     + (f" Commemorative: "
                        f"{'; '.join(rep['commemorative'])}."
                        if rep["commemorative"] else ""))
            return {"ok": True, "reply": plain, "plain": plain,
                    "result": rep}
        return arena._read(tenant, now, fn)
    if verb in ("npc", "memory", "people"):
        query = " ".join(argv)
        def fn(state, cfg, moment):
            view = npc_memory_view(state, member, query)
            if not view["people"]:
                plain = ("Nobody in the saga knows you yet — take "
                         "a stance and they will remember.")
            else:
                plain = "\n".join(
                    f"🧠 {p['name']} (warmth {p['warmth']:+d}, "
                    f"trust {p['trust']:+d}"
                    + (f", grudges {p['grudges']}"
                       if p["grudges"] else "")
                    + f"): {p['greeting']}"
                    for p in view["people"][:6])
            return {"ok": True, "reply": plain, "plain": plain,
                    "result": view}
        return arena._read(tenant, now, fn)
    if verb in ("history", "past"):
        def fn(state, cfg, moment):
            history = list((state.get("saga") or {}).get(
                "history") or [])
            plain = ("\n".join(
                f"📜 {h['title']} — "
                f"{(h.get('outcome') or {}).get('epithet', '')}"
                for h in reversed(history[-6:]))
                or "No finished sagas yet — this season writes "
                   "the first.")
            return {"ok": True, "reply": plain, "plain": plain,
                    "result": {"history": history}}
        return arena._read(tenant, now, fn)
    return {"ok": False, "reason": "bad_verb",
            "reply": "Saga verbs: (status) · choose <1-3> · rep · "
                     "npc [name] · history",
            "plain": "Saga verbs: (status) · choose <1-3> · rep · "
                     "npc [name] · history"}
