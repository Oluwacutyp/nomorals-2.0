"""Living world, deeper: NPCs, factions, news, social dynamics.

Wave 27 (builder A).  Wave 26 generated daily/seasonal *events*;
the world still had no people in it.  This module populates it:

* **NPCs** — a generated citizenry per tenant: combinatorial
  names (phoneme banks by locale, never a preset cast list),
  roles drawn from the tenant's own institutions (club,
  enforcement, markets, government, regions), traits, goals,
  moods, wealth/influence walks, arrivals, retirements, and
  promotions.  Population scales with the real member count.
* **Factions** — generated houses/circles/unions per region with
  ideology axes, leaders, power, and a pairwise tension matrix
  that escalates and cools from what actually happens.
* **Social dynamics** — every tenant-local day, NPCs form and
  break alliances, feud, mentor, rival, bond, betray, venture
  and scandal; relations persist and shape who interacts next.
* **News** — headlines composed from the day's real state
  changes (actors, factions, places, causes, consequences),
  novelty-checked against headline history; an injectable
  generator (LLM/anticipation hook) may write the lead story,
  validated and novelty-gated, seeded fallback guaranteed.
* **Seasonal arcs** — each season generates a story arc
  (protagonist faction, stakes, phases emergence -> escalation
  -> climax -> resolution) that beats daily and resolves with
  the season.  Daily happenings are generated, never presets.
* **Seeded reproducibility + novelty** — a day's dynamics are a
  pure function of (tenant, local date, culture, prior state):
  replaying the same days from the same state reproduces the
  same world on every surface; different tenant/culture/day
  lives a different world, and headlines never repeat.
* **Exactly-once per local day + catch-up** — hourly ticks do
  not re-run a day; a tenant returning after a gap simulates the
  missed days (bounded) and gets ONE "while you were away"
  digest instead of a news flood.  Beyond the bound, time
  compresses with scaled drift and the digest says so.
* **Tenant isolation** — everything lives in the tenant's own
  arena state; seeds include the tenant; NPCs are generated
  people, never member ids, and no money moves here (influence
  is not sparks — the economy ledger stays the only money).

Feedback loop: the world's mood gently bends the culture
weights the event generator reads, so a tense week really does
make crackdowns likelier and a joyful one festivals — bounded,
slow, and documented, never a hidden economy lever.
"""
from __future__ import annotations

import hashlib
import math
import random
import re
from datetime import date, timedelta
from typing import Any, Callable

from .clock import local_date
from .events import culture_profile

__all__ = [
    "MAX_CATCHUP_DAYS", "advance_living", "living_snapshot",
    "news_feed", "living_effects", "validate_news_candidate",
    "headline_novelty",
]

MAX_CATCHUP_DAYS = 14
_POP_MIN, _POP_MAX = 12, 40
_NPC_CAP = 60
_NEWS_KEEP = 120
_REL_KEEP = 400

# Phoneme banks: names are COMPOSED, never picked from a cast
# list.  Locale selects a bank; unknown locales use the global
# bank.  Banks are sound palettes, not claims about real people.
_BANKS: dict[str, dict[str, tuple[str, ...]]] = {
    "global": {
        "onset": ("Al", "Be", "Cor", "Da", "El", "Fen", "Gar",
                   "Hal", "Is", "Jor", "Ka", "Lu", "Mar", "No",
                   "Or", "Pal", "Quin", "Ren", "Sel", "Tor",
                   "Ul", "Val", "Wren", "Yas", "Zel"),
        "mid": ("a", "e", "i", "o", "ia", "ea", "ou"),
        "coda": ("den", "lia", "mar", "nis", "ra", "son", "ta",
                 "ven", "wick", "ya", "dor", "lis", "mon", "rey"),
        "family": ("Ash", "Brook", "Cedar", "Dune", "Ember",
                   "Flint", "Grove", "Harbor", "Ivy", "Juniper",
                   "Keel", "Lark", "Moss", "North", "Onyx",
                   "Pine", "Quill", "Reed", "Stone", "Thorn",
                   "Vale", "West", "Yard", "Zephyr"),
    },
    "en-NG": {
        "onset": ("Ad", "Ay", "Ch", "Eb", "Fun", "Gb", "Ife",
                   "Keh", "Mor", "Ngo", "Ob", "Olu", "Seg", "Tem",
                   "Tol", "Yet", "Zain"),
        "mid": ("a", "e", "i", "o", "u"),
        "coda": ("de", "fun", "ke", "le", "mi", "na", "ola",
                 "rayo", "se", "tola", "wa", "yemi"),
        "family": ("Ade", "Bala", "Chuk", "Dara", "Eze", "Fala",
                   "Gbad", "Ibra", "Kola", "Law", "Musa", "Nwa",
                   "Oka", "Ola", "Sani", "Tij", "Ume", "Yus"),
    },
    "ja-JP": {
        "onset": ("Ak", "Har", "Hik", "Kae", "Ken", "Mar", "Ren",
                   "Rin", "Sak", "Sor", "Tak", "Yuk", "Yum"),
        "mid": ("a", "i", "u", "e", "o"),
        "coda": ("ari", "ena", "iko", "iro", "ka", "mi", "na",
                 "ra", "shi", "ta", "ya", "yo"),
        "family": ("Aoki", "Hara", "Ishi", "Kawa", "Mori",
                   "Naka", "Sato", "Taka", "Ueda", "Yama"),
    },
    "pt-BR": {
        "onset": ("Al", "Beat", "Cai", "Clar", "Dieg", "Fern",
                   "Gab", "Hel", "Ig", "Jul", "Lar", "Mar",
                   "Pedr", "Raf", "Thiag", "Vin"),
        "mid": ("a", "e", "i", "o"),
        "coda": ("ana", "ardo", "ela", "ena", "ia", "ina",
                 "o", "osa", "son", "ta"),
        "family": ("Alme", "Barb", "Card", "Dias", "Ferr",
                   "Gome", "Lima", "Melo", "Nasc", "Pint",
                   "Roch", "Sant", "Teix", "Viei"),
    },
    "ar-AE": {
        "onset": ("Ah", "Am", "Fat", "Ham", "Khal", "Lay",
                   "Mar", "Noor", "Om", "Rash", "Sal", "Tar",
                   "Yas", "Zay"),
        "mid": ("a", "i", "u"),
        "coda": ("ad", "ah", "an", "ar", "eed", "im", "in",
                 "ir", "ood", "ur"),
        "family": ("AlAm", "AlFal", "AlHar", "AlMan", "AlQas",
                   "AlRash", "AlSab", "AlShar", "AlSuwa"),
    },
    "en-IN": {
        "onset": ("Aar", "An", "Arj", "Dev", "Ish", "Kav",
                   "Meh", "Nikh", "Priy", "Raj", "Roh", "Sanj",
                   "Vik", "Zoy"),
        "mid": ("a", "i", "u", "e"),
        "coda": ("a", "an", "av", "ika", "in", "ita", "iv",
                 "ya"),
        "family": ("Agar", "Bose", "Chop", "Desai", "Iyer",
                   "Khan", "Meht", "Nair", "Patel", "Rao",
                   "Sharm", "Singh", "Verm"),
    },
}

_ROLES = (
    ("trader", "market trader"), ("journalist", "journalist"),
    ("promoter", "{club} promoter"), ("officer", "{enforcement} officer"),
    ("elder", "neighbourhood elder"), ("fixer", "fixer"),
    ("artist", "street artist"), ("athlete", "derby athlete"),
    ("banker", "bank clerk"), ("activist", "civic activist"),
    ("landlord", "landlord"), ("healer", "clinic healer"),
    ("engineer", "grid engineer"), ("teacher", "school teacher"),
    ("chef", "night-market chef"), ("sailor", "harbour sailor"),
    ("poet", "spoken-word poet"), ("mechanic", "mechanic"),
)
_EPITHETS = ("the Patient", "the Loud", "the Quiet", "the Lucky",
             "the Stubborn", "the Generous", "the Sharp",
             "the Restless", "the Steady", "the Curious",
             "the Bold", "the Careful", "the Merry", "the Stern")
_GOALS = (
    "open a stall in {region}", "win a seat on the council",
    "get {club} to book their act", "clear a family debt",
    "map every alley in {region}", "found a tenants' union",
    "retire to a quiet street", "become {world}'s best fixer",
    "fund a clinic wing", "win the derby cup",
    "write the history of {region}", "buy the old corner shop",
    "teach fifty kids to read", "sail beyond the harbour",
)
_COLLECTIVES = ("Circle", "Union", "House", "League", "Assembly",
                "Crew", "Order", "Syndicate", "Guild", "Council")
_FACTION_EPITHETS = ("Golden", "Velvet", "Iron", "Scarlet",
                     "Midnight", "Solar", "Hidden", "Roaring",
                     "Crystal", "Ember", "Lunar", "Copper",
                     "Patient", "Sudden", "Paper", "Glass",
                     "Amber", "Onyx", "Ivory", "Jade")
_EMBLEMS = ("🦁", "🦅", "🐺", "🌙", "☀️", "🔥", "🌊", "⚡", "🌿",
            "🗝️", "🎭", "🏮", "🧭", "⚓", "🦉", "🐎")
_ARC_KINDS = ("succession", "rivalry", "renaissance", "reckoning",
              "migration", "gold_rush", "reform", "festival_war",
              "drought", "awakening")
_INTERACTIONS = (
    "alliance", "feud", "mentorship", "rivalry", "bond",
    "betrayal", "venture", "public_argument", "rescue",
    "collaboration", "challenge", "reconciliation",
)


def _seed(*parts: Any) -> random.Random:
    material = "|".join(str(p) for p in parts)
    digest = hashlib.sha256(material.encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


def _bank(locale: str) -> dict[str, tuple[str, ...]]:
    return _BANKS.get(str(locale)) or _BANKS["global"]


def _living(state: dict[str, Any]) -> dict[str, Any]:
    return state.setdefault("living", {
        "version": 1, "npcs": {}, "factions": {}, "news": [],
        "relations": {}, "headline_fps": [], "last_day": "",
        "day_counter": 0, "mood": 0.0, "tension": 0.2,
        "arc": None, "arc_history": [],
        "stats": {"spawned": 0, "retired": 0, "interactions": 0,
                  "news_published": 0, "digests": 0,
                  "compressed_days": 0},
    })


def _compose_name(rng: random.Random, locale: str,
                  taken: set[str]) -> str:
    bank = _bank(locale)
    for _ in range(64):
        first = (rng.choice(bank["onset"]) + rng.choice(bank["mid"])
                 + rng.choice(bank["coda"]))
        family = rng.choice(bank["family"]) + rng.choice(
            ("", "a", "e", "i", "o", "s", "n", "r", "ta", "de"))
        name = f"{first} {family}"
        if name not in taken:
            return name
    return f"{first} {family} {rng.randint(2, 99)}"


def _spawn_faction(living: dict[str, Any], rng: random.Random,
                   culture: dict[str, Any], region: str,
                   day: str) -> dict[str, Any]:
    taken = {f["name"] for f in living["factions"].values()}
    for _ in range(64):
        name = (f"The {rng.choice(_FACTION_EPITHETS)} "
                f"{rng.choice(_COLLECTIVES)} of {region}")
        if name not in taken:
            break
    fid = "faction-" + hashlib.sha256(
        f"{name}|{day}|{len(living['factions'])}".encode()
    ).hexdigest()[:10]
    faction = {
        "id": fid, "name": name, "region": region,
        "emblem": rng.choice(_EMBLEMS),
        "ideology": {"tradition": round(rng.uniform(-1, 1), 2),
                     "order": round(rng.uniform(-1, 1), 2)},
        "power": round(rng.uniform(20, 60), 1),
        "treasury_influence": rng.randint(50, 500),
        "leader": None, "founded_day": day, "members": 0,
    }
    living["factions"][fid] = faction
    return faction


def _spawn_npc(living: dict[str, Any], rng: random.Random,
               culture: dict[str, Any], day: str,
               *, faction: dict[str, Any] | None = None,
               ) -> dict[str, Any]:
    taken = {n["name"] for n in living["npcs"].values()}
    name = _compose_name(rng, culture["locale"], taken)
    role_id, role_label = rng.choice(_ROLES)
    role = role_label.format(
        club=culture["club"], enforcement=culture["enforcement"],
        world=culture["world"])
    region = (faction or {}).get("region") or (
        rng.choice(culture["regions"]) if culture["regions"]
        else culture["world"])
    living["stats"]["spawned"] += 1
    npc_id = "npc-" + hashlib.sha256(
        f"{name}|{day}|{living['stats']['spawned']}".encode()
    ).hexdigest()[:10]
    npc = {
        "id": npc_id, "name": name,
        "epithet": rng.choice(_EPITHETS),
        "role": role, "role_id": role_id, "region": region,
        "faction": (faction or {}).get("id"),
        "traits": {k: round(rng.uniform(0, 1), 2) for k in
                   ("ambition", "loyalty", "greed", "charisma",
                    "temper", "kindness")},
        "goal": rng.choice(_GOALS).format(
            region=region, club=culture["club"],
            world=culture["world"]),
        "mood": round(rng.uniform(-0.4, 0.6), 2),
        "wealth": rng.randint(20, 800),
        "influence": round(rng.uniform(1, 40), 1),
        "age_years": rng.randint(18, 72),
        "arrived_day": day, "days_active": 0,
        "status": "active",
    }
    living["npcs"][npc_id] = npc
    return npc


def _genesis(living: dict[str, Any], tenant: str,
             culture: dict[str, Any], day: str,
             member_count: int) -> list[dict[str, Any]]:
    rng = _seed("arena-living-genesis", tenant, culture["world"],
                culture["locale"])
    regions = culture["regions"] or [culture["world"]]
    faction_count = max(3, min(5, len(regions) + 2))
    factions = [_spawn_faction(living, rng, culture,
                               regions[i % len(regions)], day)
                for i in range(faction_count)]
    target = _population_target(member_count)
    for i in range(target):
        faction = factions[i % len(factions)] \
            if rng.random() < 0.75 else None
        _spawn_npc(living, rng, culture, day, faction=faction)
    for faction in factions:
        members = [n for n in living["npcs"].values()
                   if n["faction"] == faction["id"]]
        faction["members"] = len(members)
        if members:
            leader = max(members, key=lambda n: n["influence"])
            faction["leader"] = leader["id"]
    # pairwise tension seeds
    for i, a in enumerate(factions):
        for b in factions[i + 1:]:
            key = "|".join(sorted((a["id"], b["id"])))
            living["relations"][f"faction:{key}"] = round(
                rng.uniform(-40, 40), 1)
    headline = (f"{culture['world']} wakes: "
                f"{len(factions)} factions, "
                f"{len(living['npcs'])} citizens take the stage")
    return [_publish(living, day, headline,
                     "A living world begins — factions form, "
                     "neighbours meet, and the story is now "
                     "generated daily, never scripted.",
                     kind="genesis", actors=[], faction=None,
                     region=regions[0], source="seeded")]


def _population_target(member_count: int) -> int:
    return max(_POP_MIN, min(_POP_MAX, 10 + int(member_count)))


def _fingerprint(headline: str) -> str:
    return hashlib.sha256(
        re.sub(r"\s+", " ", headline.lower()).encode()
    ).hexdigest()[:16]


def headline_novelty(headline: str,
                     history: list[str]) -> float:
    """1.0 novel, 0.0 exact repeat (token Jaccard vs history)."""
    tokens = set(re.findall(r"[a-z0-9]+", headline.lower()))
    worst = 0.0
    for past in history[-60:]:
        past_tokens = set(re.findall(r"[a-z0-9]+", past.lower()))
        union = tokens | past_tokens
        if union:
            worst = max(worst,
                        len(tokens & past_tokens) / len(union))
    return round(max(0.0, 1.0 - worst), 3)


def _publish(living: dict[str, Any], day: str, headline: str,
             body: str, *, kind: str, actors: list[str],
             faction: str | None, region: str,
             source: str) -> dict[str, Any]:
    history = [n["headline"] for n in living["news"]]
    item = {
        "id": "news-" + _fingerprint(headline + day)[:10],
        "day": day, "headline": headline[:120],
        "body": body[:500], "kind": kind, "actors": actors,
        "faction": faction, "region": region, "source": source,
        "novelty": headline_novelty(headline, history),
        "fingerprint": _fingerprint(headline),
    }
    living["news"].append(item)
    living["news"] = living["news"][-_NEWS_KEEP:]
    living["headline_fps"] = (
        living.get("headline_fps") or [])[-200:] + \
        [item["fingerprint"]]
    living["stats"]["news_published"] += 1
    return item


def validate_news_candidate(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    headline = re.sub(r"\s+", " ",
                      str(raw.get("headline") or "")).strip()
    body = re.sub(r"\s+", " ", str(raw.get("body") or "")).strip()
    if len(headline) < 8 or not body:
        return None
    kind = re.sub(r"[^a-z_]", "",
                  str(raw.get("kind") or "generated").lower())[:32]
    return {"headline": headline[:120], "body": body[:500],
            "kind": kind or "generated"}


def _rel_key(a: str, b: str) -> str:
    return "|".join(sorted((a, b)))


def _interaction(living: dict[str, Any], rng: random.Random,
                 culture: dict[str, Any], day: str,
                 ) -> dict[str, Any] | None:
    npcs = [n for n in living["npcs"].values()
            if n["status"] == "active"]
    if len(npcs) < 2:
        return None
    # weighted pick: influential + same-region/faction pairs meet
    a = rng.choices(npcs, weights=[1 + n["influence"] / 20
                                   for n in npcs])[0]
    pool = [n for n in npcs if n["id"] != a["id"]]
    weights = [1.0
               + (2.0 if n["region"] == a["region"] else 0.0)
               + (2.0 if n["faction"] and
                  n["faction"] == a["faction"] else 0.0)
               for n in pool]
    b = rng.choices(pool, weights=weights)[0]
    same_faction = bool(a["faction"]) and \
        a["faction"] == b["faction"]
    rival = False
    if a["faction"] and b["faction"] and not same_faction:
        tension = living["relations"].get(
            "faction:" + _rel_key(a["faction"], b["faction"]), 0)
        rival = float(tension) > 25
    kinds = list(_INTERACTIONS)
    if same_faction:
        kinds += ["alliance", "collaboration", "mentorship"] * 2
    if rival:
        kinds += ["feud", "challenge", "public_argument"] * 2
    if a["traits"]["kindness"] > 0.7:
        kinds += ["rescue", "mentorship"]
    if a["traits"]["greed"] > 0.75:
        kinds += ["betrayal", "venture"]
    kind = rng.choice(kinds)
    delta = {
        "alliance": 18, "feud": -22, "mentorship": 12,
        "rivalry": -10, "bond": 20, "betrayal": -30,
        "venture": 8, "public_argument": -14, "rescue": 24,
        "collaboration": 10, "challenge": -6,
        "reconciliation": 16,
    }[kind] * rng.uniform(0.5, 1.4)
    key = _rel_key(a["id"], b["id"])
    current = float(living["relations"].get(key, 0.0))
    living["relations"][key] = round(
        max(-100.0, min(100.0, current + delta)), 1)
    mood_delta = delta / 400.0
    for npc in (a, b):
        npc["mood"] = round(max(-1.0, min(1.0,
                                          npc["mood"]
                                          + mood_delta)), 3)
    if kind in ("venture", "collaboration", "alliance"):
        gain = rng.randint(5, 90)
        a["wealth"] += gain
        b["wealth"] += gain // 2
        a["influence"] = round(min(100.0, a["influence"]
                                   + rng.uniform(0.2, 2.0)), 1)
    if kind == "betrayal":
        b["wealth"] = max(0, b["wealth"] - rng.randint(10, 120))
        a["influence"] = round(max(0.0, a["influence"]
                                   - rng.uniform(0.5, 3.0)), 1)
    living["stats"]["interactions"] += 1
    return {"kind": kind, "a": a, "b": b, "delta": round(delta, 1),
            "relation": living["relations"][key],
            "same_faction": same_faction, "rival": rival}


_HEADLINE_TEMPLATES = {
    "alliance": "{a} and {b} seal an alliance in {region}",
    "feud": "{a} and {b} feud spills into {region} streets",
    "mentorship": "{a} takes {b} under their wing",
    "rivalry": "{a} vs {b}: the rivalry {region} cannot ignore",
    "bond": "{a} and {b} are inseparable in {region} now",
    "betrayal": "{b} betrayed by {a}, {region} whispers",
    "venture": "{a} and {b} launch a venture in {region}",
    "public_argument": "{a} and {b} clash publicly in {region}",
    "rescue": "{a} rescues {b} in {region}",
    "collaboration": "{a} and {b} build something in {region}",
    "challenge": "{a} challenges {b} before all of {region}",
    "reconciliation": "{a} and {b} bury the hatchet in {region}",
}
_BODY_BITS = (
    "Witnesses in {region} say it changes the balance around "
    "{club}.",
    "{enforcement} is watching, but {world} is talking about "
    "nothing else.",
    "Old hands in {region} call it the start of something.",
    "By nightfall the story had crossed every district of "
    "{world}.",
    "Nobody in {region} believes this is the end of it.",
)


def _day_step(living: dict[str, Any], tenant: str,
              culture: dict[str, Any], day: str,
              member_count: int, *,
              generator: Callable | None = None,
              publish: bool = True) -> dict[str, Any]:
    """One tenant-local day of social dynamics.  Deterministic in
    (tenant, day, culture, prior state)."""
    rng = _seed("arena-living-day", tenant, day,
                culture["world"], culture["locale"],
                living["day_counter"])
    happenings: list[dict[str, Any]] = []
    news: list[dict[str, Any]] = []

    # arrivals / retirements keep the population breathing
    target = _population_target(member_count)
    active = [n for n in living["npcs"].values()
              if n["status"] == "active"]
    if len(active) < target and rng.random() < 0.8:
        factions = list(living["factions"].values())
        faction = rng.choice(factions) if factions and \
            rng.random() < 0.7 else None
        npc = _spawn_npc(living, rng, culture, day,
                         faction=faction)
        happenings.append({"kind": "arrival", "npc": npc["name"],
                           "region": npc["region"]})
        if publish and rng.random() < 0.5:
            news.append(_publish(
                living, day,
                f"{npc['name']}, {npc['epithet']}, arrives in "
                f"{npc['region']}",
                f"A new {npc['role']} with one goal: "
                f"{npc['goal']}. {culture['world']} takes note.",
                kind="arrival", actors=[npc["id"]],
                faction=npc["faction"], region=npc["region"],
                source="seeded"))
    for npc in list(active):
        npc["days_active"] += 1
        retire_p = 0.002 + max(0, npc["age_years"] - 60) * 0.001
        if rng.random() < retire_p and len(active) > _POP_MIN:
            npc["status"] = "retired"
            living["stats"]["retired"] += 1
            happenings.append({"kind": "retirement",
                               "npc": npc["name"],
                               "region": npc["region"]})
            if publish:
                news.append(_publish(
                    living, day,
                    f"{npc['name']} retires after "
                    f"{npc['days_active']} days in "
                    f"{npc['region']}",
                    f"The {npc['role']} steps back; "
                    f"{culture['world']} thanks them.",
                    kind="retirement", actors=[npc["id"]],
                    faction=npc["faction"], region=npc["region"],
                    source="seeded"))
            break

    # daily walks: mood reverts, wealth/influence drift by traits
    for npc in living["npcs"].values():
        if npc["status"] != "active":
            continue
        npc["mood"] = round(max(-1.0, min(1.0,
            npc["mood"] * 0.92 + rng.uniform(-0.08, 0.08)
            + living["mood"] * 0.03)), 3)
        npc["wealth"] = max(0, npc["wealth"] + rng.randint(
            -15, int(10 + npc["traits"]["ambition"] * 40)))
        npc["influence"] = round(max(0.0, min(100.0,
            npc["influence"] + rng.uniform(-1.2, 1.2)
            + (npc["traits"]["charisma"] - 0.5))), 1)

    # interactions: the social graph actually moves
    interactions = []
    for _ in range(rng.randint(2, 5)):
        out = _interaction(living, rng, culture, day)
        if out:
            interactions.append(out)
            happenings.append({
                "kind": out["kind"], "a": out["a"]["name"],
                "b": out["b"]["name"], "delta": out["delta"],
                "region": out["a"]["region"]})

    # factions: power from members, tension from interactions,
    # leadership can change hands
    for faction in living["factions"].values():
        members = [n for n in living["npcs"].values()
                   if n["faction"] == faction["id"]
                   and n["status"] == "active"]
        faction["members"] = len(members)
        pull = (sum(n["influence"] for n in members)
                / max(1, len(members))) if members else 0.0
        faction["power"] = round(max(0.0, min(100.0,
            faction["power"] * 0.94 + pull * 0.06
            + rng.uniform(-1.5, 1.5))), 1)
        faction["treasury_influence"] = max(
            0, faction["treasury_influence"]
            + rng.randint(-20, 35))
        if members:
            challenger = max(members, key=lambda n: n["influence"])
            leader = living["npcs"].get(faction["leader"] or "")
            if leader is None or leader["status"] != "active" or \
                    challenger["influence"] > \
                    leader["influence"] + 12:
                if faction["leader"] != challenger["id"]:
                    old = leader["name"] if leader else "no one"
                    faction["leader"] = challenger["id"]
                    happenings.append({
                        "kind": "leadership",
                        "faction": faction["name"],
                        "a": challenger["name"], "b": old,
                        "region": faction["region"]})
                    if publish:
                        news.append(_publish(
                            living, day,
                            f"{challenger['name']} takes the "
                            f"helm of {faction['name']}",
                            f"{old} steps aside as power shifts "
                            f"in {faction['region']}.",
                            kind="leadership",
                            actors=[challenger["id"]],
                            faction=faction["id"],
                            region=faction["region"],
                            source="seeded"))
    for out in interactions:
        fa, fb = out["a"]["faction"], out["b"]["faction"]
        if fa and fb and fa != fb:
            key = "faction:" + _rel_key(fa, fb)
            current = float(living["relations"].get(key, 0.0))
            living["relations"][key] = round(max(-100.0, min(
                100.0, current - out["delta"] * 0.4
                + rng.uniform(-2, 2))), 1)

    # lead story: injectable generator first, seeded fallback,
    # novelty-gated either way
    if publish and interactions:
        lead = max(interactions, key=lambda o: abs(o["delta"]))
        headline = _HEADLINE_TEMPLATES[lead["kind"]].format(
            a=lead["a"]["name"], b=lead["b"]["name"],
            region=lead["a"]["region"])
        body = rng.choice(_BODY_BITS).format(
            region=lead["a"]["region"], club=culture["club"],
            enforcement=culture["enforcement"],
            world=culture["world"])
        source = "seeded"
        if generator is not None:
            context = {
                "tenant": tenant, "local_date": day,
                "culture": culture,
                "happenings": happenings,
                "recent_headlines": [n["headline"]
                                     for n in living["news"][-12:]],
                "instruction": "Write ONE novel news story for "
                               "this living world from these "
                               "happenings. Return {headline, "
                               "body, kind}. No repeats.",
            }
            try:
                candidate = validate_news_candidate(
                    generator(context))
            except Exception:  # noqa: BLE001 - generator hook
                candidate = None
            if candidate and headline_novelty(
                    candidate["headline"],
                    [n["headline"] for n in living["news"]]) >= 0.4:
                headline, body = candidate["headline"], \
                    candidate["body"]
                source = "generator"
        if _fingerprint(headline) in living["headline_fps"]:
            headline = (f"{headline} — {day} edition, "
                        f"{lead['a']['epithet']} insists")
        news.append(_publish(
            living, day, headline, body, kind=lead["kind"],
            actors=[lead["a"]["id"], lead["b"]["id"]],
            faction=lead["a"]["faction"],
            region=lead["a"]["region"], source=source))

    # indices
    actives = [n for n in living["npcs"].values()
               if n["status"] == "active"]
    if actives:
        living["mood"] = round(max(-1.0, min(1.0,
            sum(n["mood"] for n in actives) / len(actives))), 3)
    tensions = [abs(float(v)) for k, v in
                living["relations"].items()
                if k.startswith("faction:")]
    living["tension"] = round(
        min(1.0, (sum(tensions) / len(tensions) / 100.0)
            if tensions else 0.2), 3)
    _prune(living)
    living["day_counter"] += 1
    living["last_day"] = day
    return {"day": day, "happenings": happenings, "news": news,
            "mood": living["mood"], "tension": living["tension"],
            "population": len(actives)}


def _prune(living: dict[str, Any]) -> None:
    npcs = living["npcs"]
    if len(npcs) > _NPC_CAP:
        retired = sorted(
            (n for n in npcs.values() if n["status"] != "active"),
            key=lambda n: n["days_active"])
        for npc in retired[:len(npcs) - _NPC_CAP]:
            npcs.pop(npc["id"], None)
    relations = living["relations"]
    if len(relations) > _REL_KEEP:
        weakest = sorted(
            (k for k in relations
             if not k.startswith("faction:")),
            key=lambda k: abs(float(relations[k])))
        for key in weakest[:len(relations) - _REL_KEEP]:
            relations.pop(key, None)


def _arc_step(living: dict[str, Any], tenant: str,
              culture: dict[str, Any], state: dict[str, Any],
              day: str, now: float, *,
              publish: bool = True) -> dict[str, Any] | None:
    """Seasonal story arc: generated per season, beats daily,
    resolves with the season."""
    season = state.get("season") or {}
    arc = living.get("arc")
    if season.get("status") != "active":
        if arc and arc.get("status") == "active":
            arc["status"] = "resolved"
            arc["resolved_day"] = day
            factions = living["factions"]
            winner = factions.get(arc.get("protagonist") or "")
            arc["outcome"] = (
                f"{winner['name']} ends the season at power "
                f"{winner['power']}" if winner else "unresolved")
            living["arc_history"] = (
                living.get("arc_history") or [])[-19:] + [arc]
            living["arc"] = None
            if publish:
                return _publish(
                    living, day,
                    f"Season arc closes: {arc['title']}",
                    arc["outcome"] + ". " + culture["world"]
                    + " turns the page.",
                    kind="arc_resolved", actors=[],
                    faction=arc.get("protagonist"),
                    region=culture["regions"][0]
                    if culture["regions"] else culture["world"],
                    source="seeded")
        return None
    if not arc or arc.get("season_number") != season.get("number"):
        rng = _seed("arena-arc", tenant, season.get("number"),
                    culture["world"])
        factions = list(living["factions"].values())
        protagonist = rng.choice(factions) if factions else None
        kind = rng.choice(_ARC_KINDS)
        title = (f"The {rng.choice(_FACTION_EPITHETS)} "
                 f"{kind.replace('_', ' ').title()} of "
                 f"{culture['world']}")
        arc = {
            "id": "arc-" + hashlib.sha256(
                f"{tenant}|{season.get('number')}|{title}"
                .encode()).hexdigest()[:8],
            "season_number": season.get("number"),
            "season_name": season.get("name"),
            "kind": kind, "title": title, "status": "active",
            "phase": "emergence",
            "protagonist": protagonist["id"] if protagonist
            else None,
            "protagonist_name": protagonist["name"]
            if protagonist else culture["world"],
            "stakes": rng.choice((
                "who runs the night", "the soul of the markets",
                "every region's loyalty", "the old order itself",
                "a generation's future")),
            "started_day": day, "beats": 0,
        }
        living["arc"] = arc
        if publish:
            return _publish(
                living, day, f"Season arc begins: {title}",
                f"{arc['protagonist_name']} stands at the centre; "
                f"at stake: {arc['stakes']}.",
                kind="arc_started", actors=[],
                faction=arc["protagonist"],
                region=culture["regions"][0]
                if culture["regions"] else culture["world"],
                source="seeded")
        return None
    # phase by season progress
    starts = float(season.get("starts_at") or now)
    ends = float(season.get("ends_at") or now + 1)
    frac = (now - starts) / max(1.0, ends - starts)
    arc["phase"] = ("emergence" if frac < 0.25 else
                    "escalation" if frac < 0.6 else
                    "climax" if frac < 0.9 else "resolution")
    arc["beats"] = int(arc.get("beats") or 0) + 1
    return None


def advance_living(arena: Any, tenant: str,
                   state: dict[str, Any], cfg: dict[str, Any],
                   now: float, *, generator: Callable | None = None,
                   ) -> dict[str, Any]:
    """Advance the living world to today (tenant-local).

    Exactly-once per local day regardless of tick frequency.
    Gaps simulate missed days bounded by MAX_CATCHUP_DAYS and
    publish one digest; longer gaps compress.  Called by
    ``Arena.tick``; returns happenings + news + notify intents."""
    living = _living(state)
    culture = culture_profile(state, cfg)
    today = local_date(cfg["timezone"], now)
    member_count = len(state.get("members") or {})
    out: dict[str, Any] = {"days_advanced": 0, "news": [],
                           "happenings": [], "notify": [],
                           "digest": None, "compressed_days": 0}
    if living["last_day"] == today and living["npcs"]:
        out["already_today"] = True
        return out
    genesis_news: list[dict[str, Any]] = []
    if not living["npcs"]:
        genesis_news = _genesis(living, tenant, culture, today,
                                member_count)
        living["last_day"] = ""  # today still steps below
    if living["last_day"]:
        gap = (date.fromisoformat(today)
               - date.fromisoformat(living["last_day"])).days
    else:
        gap = 1
    gap = max(1, gap)
    steps = min(gap, MAX_CATCHUP_DAYS)
    compressed = gap - steps
    out["compressed_days"] = compressed
    if compressed:
        living["stats"]["compressed_days"] += compressed
        # scaled drift for the compressed stretch: the world did
        # not freeze, it just was not narrated day by day
        rng = _seed("arena-living-compress", tenant, today,
                    compressed)
        for npc in living["npcs"].values():
            if npc["status"] == "active":
                npc["days_active"] += compressed
                npc["wealth"] = max(0, npc["wealth"]
                                    + rng.randint(-5, 25)
                                    * compressed // 7)
                npc["influence"] = round(max(0.0, min(100.0,
                    npc["influence"]
                    + rng.uniform(-1, 1) * math.sqrt(compressed))),
                    1)
    first_step = date.fromisoformat(today) - timedelta(
        days=steps - 1)
    digest_headlines: list[str] = []
    for i in range(steps):
        day = (first_step + timedelta(days=i)).isoformat()
        is_today = day == today
        result = _day_step(
            living, tenant, culture, day, member_count,
            generator=generator if is_today else None,
            publish=is_today or gap <= 3)
        out["days_advanced"] += 1
        out["happenings"] += result["happenings"]
        if is_today:
            out["news"] += result["news"]
        else:
            digest_headlines += [n["headline"]
                                 for n in result["news"]]
        arc_news = _arc_step(living, tenant, culture, state,
                             day, now, publish=is_today)
        if arc_news and is_today:
            out["news"].append(arc_news)
    if genesis_news:
        out["news"] = genesis_news + out["news"]
    if gap > 1:
        living["stats"]["digests"] += 1
        top = digest_headlines[-3:]
        digest = _publish(
            living, today,
            f"While you were away: {gap} days in "
            f"{culture['world']}",
            (f"The world kept living for {gap} days"
             + (f" ({compressed} compressed)" if compressed
                else "")
             + ". " + ("; ".join(top) if top else
                       "Factions shifted, neighbours met, "
                       "the story moved on.")),
            kind="digest", actors=[], faction=None,
            region=culture["regions"][0] if culture["regions"]
            else culture["world"], source="seeded")
        out["digest"] = digest
        out["news"].append(digest)
    # mood -> culture feedback (bounded, slow): tomorrow's event
    # generation feels today's world
    weights = state.setdefault("culture", {"weights": {},
                                           "resolved": 0}
                               ).setdefault("weights", {})
    mood = living["mood"]
    for kind, sign in (("festival", 1), ("celebration", 1),
                       ("crackdown", -1), ("slump", -1)):
        current = float(weights.get(kind, 1.0))
        weights[kind] = round(max(0.2, min(3.0,
            current + sign * mood * 0.02)), 3)
    for item in out["news"]:
        if item["kind"] in ("digest", "arc_started",
                            "arc_resolved", "genesis",
                            "leadership") or \
                item is out["news"][-1]:
            out["notify"].append(arena._notify(
                "group", "arena_news",
                f"📰 {item['headline']} — {item['body']}",
                f"arena:news:{item['id']}"))
    arena._audit(state, "living_advance", "",
                 f"days={out['days_advanced']} "
                 f"compressed={compressed} "
                 f"mood={living['mood']} "
                 f"tension={living['tension']} "
                 f"pop={sum(1 for n in living['npcs'].values() if n['status'] == 'active')}",
                 now)
    out["mood"] = living["mood"]
    out["tension"] = living["tension"]
    out["arc"] = living.get("arc")
    return out


def living_effects(state: dict[str, Any]) -> dict[str, float]:
    """Clamped informational indices (no direct economy lever;
    the mood->culture-weight feedback is the coupling)."""
    living = state.get("living") or {}
    return {
        "mood": round(max(-1.0, min(1.0,
                                    float(living.get("mood")
                                          or 0.0))), 3),
        "tension": round(max(0.0, min(1.0,
                                      float(living.get("tension")
                                            or 0.0))), 3),
        "population": float(sum(
            1 for n in (living.get("npcs") or {}).values()
            if n.get("status") == "active")),
    }


def living_snapshot(state: dict[str, Any],
                    cfg: dict[str, Any]) -> dict[str, Any]:
    living = state.get("living") or {}
    npcs = sorted(
        (n for n in (living.get("npcs") or {}).values()
         if n.get("status") == "active"),
        key=lambda n: -n["influence"])
    factions = sorted(
        (living.get("factions") or {}).values(),
        key=lambda f: -f["power"])
    leader_names = {n["id"]: n["name"]
                    for n in (living.get("npcs") or {}).values()}
    return {
        "ok": True,
        "world": (cfg.get("theme") or {}).get("world_name"),
        "last_day": living.get("last_day") or None,
        "day_counter": int(living.get("day_counter") or 0),
        "mood": living.get("mood", 0.0),
        "tension": living.get("tension", 0.0),
        "population": len(npcs),
        "npcs": npcs[:20],
        "factions": [{**f, "leader_name":
                      leader_names.get(f.get("leader") or "")}
                     for f in factions],
        "faction_tensions": {
            k[len("faction:"):]: v for k, v in
            (living.get("relations") or {}).items()
            if k.startswith("faction:")},
        "arc": living.get("arc"),
        "arc_history": (living.get("arc_history") or [])[-5:],
        "news": list(reversed(living.get("news") or []))[:10],
        "stats": living.get("stats") or {},
        "effects": living_effects(state),
    }


def news_feed(state: dict[str, Any],
              limit: int = 10) -> dict[str, Any]:
    living = state.get("living") or {}
    items = list(reversed(living.get("news") or []))
    return {"ok": True, "news": items[:max(1, int(limit))],
            "total": len(items),
            "last_day": living.get("last_day") or None}
