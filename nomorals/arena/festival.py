"""Arena living world, beyond the season (wave 38).

Wave 36 generated the day, wave 37 the season arc, the co-op
group, duels and typography.  This layer generates the *world*
those happen in, and audits the design of everything it makes:

* :func:`generate_festival_month` -- a whole month composed
  from (tenant, year, month): weekly festival beats, a market
  day, a rest-and-celebrate day, a boss weekend, a finale;
  every day themed by rotation, capped rewards, no two
  adjacent days the same beat, and a comeback door every week
  (absence is a plot twist, never a dead calendar).
* :func:`world_chronicle` -- the tenant's generated history:
  dated lore entries (foundings, upsets, comebacks, legends)
  seeded by tenant, so the world remembers itself the same
  way on every surface.  Entries name no real member and
  shame nobody; legends are roles, not people.
* :func:`generate_world_map` -- districts + routes as a real
  graph: every district reachable from home (proven by BFS
  in the packet), travel minutes on edges, a generated venue
  per district, buttons per route.  A map you cannot walk
  is decoration; this one proves connectivity.
* :func:`design_audit` -- the design department judging its
  own output: festival/chronicle/map packets scored by the
  wave-37 attractiveness audit plus month laws (beat variety,
  rest present, caps respected, plain twins, alt text,
  buttons).  Findings name the broken law; the score is
  arithmetic, never a vibe.

Laws inherited: generated not preset (same inputs, same world,
every surface; different tenants, different worlds), rewards
are capped specs the ledger pays, nothing sends/persists/
moves money, absence is never shamed, plain twin + alt text
always.
"""
from __future__ import annotations

import calendar as _calendar
import hashlib
import random
from collections import deque
from datetime import date
from typing import Any, Iterable

from ..designux.identity import theme_for_day
from .fun import MAX_REWARD_COINS, generate_fun_event
from .fun_deeper import attractiveness_audit, type_pairing

__all__ = [
    "FESTIVAL_COMMAND_INTENTS", "FESTIVAL_MONTH_MAX_POOL_COINS",
    "generate_festival_month", "world_chronicle",
    "generate_world_map", "design_audit",
    "declared_festival_commands",
]

FESTIVAL_MONTH_MAX_POOL_COINS = MAX_REWARD_COINS * 31

FESTIVAL_COMMAND_INTENTS: tuple[dict[str, Any], ...] = (
    {"name": "arena_festival", "aliases": ["festival"],
     "args": "[month]", "phase": "any", "menu": "home",
     "blurb": "This month's generated festival calendar"},
    {"name": "arena_chronicle", "aliases": ["chronicle"],
     "args": "", "phase": "any", "menu": "home",
     "blurb": "Your world's generated history"},
    {"name": "arena_world_map", "aliases": ["worldmap"],
     "args": "", "phase": "any", "menu": "home",
     "blurb": "Districts and routes of your world"},
    {"name": "arena_design_audit", "aliases": ["designaudit"],
     "args": "[text]", "phase": "any", "menu": "home",
     "blurb": "Design audit of today's arena packet"},
)


def declared_festival_commands() -> list[dict[str, Any]]:
    return [dict(c) for c in FESTIVAL_COMMAND_INTENTS]


def _rng(*parts: Any) -> random.Random:
    seed = hashlib.sha256(
        "\x1f".join(str(p) for p in parts).encode()).hexdigest()
    return random.Random(int(seed[:16], 16))


def _fp(*parts: Any) -> str:
    return hashlib.sha256(
        "\x1f".join(str(p) for p in parts).encode()).hexdigest()[:20]


def _tenant(tenant: str) -> str:
    return str(tenant or "default").strip() or "default"


_BUTTONS = [
    {"label": "🎪 Festival", "action": "arena_festival"},
    {"label": "📜 Chronicle", "action": "arena_chronicle"},
    {"label": "🗺️ World map", "action": "arena_world_map"},
    {"label": "🏠 Arena home", "action": "arena_home"},
]

# ================================================================ festival

_BEATS = ("market", "tournament", "parade", "craft_fair",
          "story_night", "feast", "quest_day", "music_night")
_BEAT_TITLES = {
    "market": "Market Day", "tournament": "Tournament Day",
    "parade": "Parade Day", "craft_fair": "Craft Fair",
    "story_night": "Story Night", "feast": "Feast Day",
    "quest_day": "Quest Day", "music_night": "Music Night",
    "rest": "Rest & Celebrate", "boss": "Boss Weekend",
    "finale": "Grand Finale", "opener": "Festival Opener",
    "comeback": "Comeback Door",
}
_EPITHETS = ("Velvet", "Neon", "Golden", "Midnight", "Crimson",
             "Ivory", "Electric", "Royal", "Solar", "Lunar",
             "Amber", "Emerald")
_NOUNS = ("Lanterns", "Drums", "Rivers", "Crowns", "Gardens",
          "Signals", "Harvests", "Voyages", "Mirrors", "Sparks")


def generate_festival_month(tenant: str, *, year: int,
                            month: int) -> dict[str, Any]:
    """A generated festival month for one tenant.

    Shape law: opener on day 1, finale on the last day, a rest
    day every week (still celebrates), a comeback door every
    week, boss weekend in the final week, no adjacent repeat
    beats, per-day reward cap and a month pool cap.
    """
    tenant = _tenant(tenant)
    if not 1 <= int(month) <= 12:
        raise ValueError("month must be 1..12")
    if not 1970 <= int(year) <= 9999:
        raise ValueError("year out of range")
    ndays = _calendar.monthrange(int(year), int(month))[1]
    rng = _rng("festival", tenant, year, month)
    name = (f"Festival of {rng.choice(_EPITHETS)} "
            f"{rng.choice(_NOUNS)}")
    beats: list[str] = []
    for index in range(ndays):
        day_no = index + 1
        if index == 0:
            beat = "opener"
        elif index == ndays - 1:
            beat = "finale"
        elif day_no % 7 == 0:
            beat = "rest"
        elif day_no % 7 == 3:
            beat = "comeback"
        elif index >= ndays - 4 and "boss" not in beats:
            beat = "boss"
        else:
            choices = [b for b in _BEATS
                       if not beats or b != beats[-1]]
            beat = rng.choice(choices)
        beats.append(beat)
    days: list[dict[str, Any]] = []
    pool = 0
    for index, beat in enumerate(beats):
        day = date(int(year), int(month), index + 1)
        event = generate_fun_event(tenant, day=day)
        reward = min(MAX_REWARD_COINS,
                     40 + 20 * (beat in ("boss", "finale"))
                     + rng.randint(0, 60))
        pool += reward
        days.append({
            "day": day.isoformat(), "index": index, "beat": beat,
            "title": _BEAT_TITLES[beat],
            "theme": theme_for_day(tenant, day).theme,
            "event": event.to_dict()
            if hasattr(event, "to_dict") else dict(event),
            "reward_coins": reward,
            "comeback_door": beat == "comeback",
            "buttons": [dict(b) for b in _BUTTONS[:2]],
        })
    pool = min(pool, FESTIVAL_MONTH_MAX_POOL_COINS)
    plain = (f"{name}: {ndays} days, opener "
             f"{days[0]['day']}, finale {days[-1]['day']}, "
             f"pool {pool} coins")
    return {
        "tenant": tenant, "year": int(year), "month": int(month),
        "name": name, "days": days, "day_count": ndays,
        "pool_coins": pool,
        "pool_cap": FESTIVAL_MONTH_MAX_POOL_COINS,
        "rest_days": sum(1 for b in beats if b == "rest"),
        "comeback_doors": sum(1 for b in beats
                              if b == "comeback"),
        "plain": plain, "plain_twin": plain,
        "alt_text": f"Festival calendar: {name}",
        "buttons": [dict(b) for b in _BUTTONS],
        "fingerprint": _fp("festival", tenant, year, month, name),
    }


# ================================================================ chronicle

_LEGEND_ROLES = ("the Lantern Keeper", "the First Drummer",
                 "the River Cartographer", "the Velvet Champion",
                 "the Night Market Founder", "the Comeback Queen",
                 "the Signal Watcher", "the Garden Architect")
_CHRONICLE_KINDS = ("founding", "upset", "comeback", "legend",
                    "discovery", "alliance", "festival_first")
_CHRONICLE_LINES = {
    "founding": "{role} raised the first banner over {place}, "
                "and the world agreed to remember.",
    "upset": "Nobody backed the underdogs at {place}; "
             "{role} still tells it as a warning about odds.",
    "comeback": "After a quiet season, {role} returned through "
                "the comeback door at {place} and the crowd "
                "made room like no time had passed.",
    "legend": "They say {role} once settled a duel at {place} "
              "with a single perfect answer.",
    "discovery": "A new route to {place} was charted, and "
                 "{role} named it for the weather that day.",
    "alliance": "Two rival houses shared a feast at {place}; "
                "{role} kept the seating chart as a treaty.",
    "festival_first": "The first festival lit {place} end to "
                      "end; {role} danced the opener.",
}
_PLACES = ("the Lantern Steps", "Drum Square", "the River Gate",
           "the Velvet Arcade", "Signal Hill", "the Garden Rows",
           "the Night Market", "Crown Bridge")


def world_chronicle(tenant: str, *, count: int = 8,
                    day: date | None = None) -> dict[str, Any]:
    """The tenant's generated history, same on every surface.

    Legends are roles, never real members; no entry shames an
    absence or a loss -- upsets celebrate underdogs, comebacks
    celebrate return.
    """
    tenant = _tenant(tenant)
    count = max(1, min(int(count), 24))
    rng = _rng("chronicle", tenant)
    entries: list[dict[str, Any]] = []
    kinds = list(_CHRONICLE_KINDS)
    for i in range(count):
        kind = kinds[i % len(kinds)] if i < len(kinds) \
            else rng.choice(kinds)
        role = rng.choice(_LEGEND_ROLES)
        place = rng.choice(_PLACES)
        year = 1 + (i * 37 + rng.randint(0, 20)) % 400
        entries.append({
            "index": i, "kind": kind, "era_year": year,
            "role": role, "place": place,
            "text": _CHRONICLE_LINES[kind].format(
                role=role, place=place),
        })
    entries.sort(key=lambda e: (e["era_year"], e["index"]))
    plain = "\n".join(
        f"Year {e['era_year']}: {e['text']}" for e in entries)
    return {
        "tenant": tenant,
        "day": (day or date.today()).isoformat(),
        "entries": entries, "entry_count": len(entries),
        "plain": plain, "plain_twin": plain,
        "alt_text": f"World chronicle for {tenant}: "
                    f"{len(entries)} entries",
        "buttons": [dict(b) for b in _BUTTONS],
        "fingerprint": _fp("chronicle", tenant, count),
    }


# ================================================================ world map

_DISTRICT_KINDS = ("market", "arena", "garden", "harbour",
                   "library", "workshop", "observatory", "theatre")
_VENUES = ("Hall", "Steps", "Arcade", "Terrace", "Yard",
           "Gallery", "Pavilion", "Crossing")


def generate_world_map(tenant: str, *, districts: int = 8,
                       day: date | None = None) -> dict[str, Any]:
    """Districts + routes as a provably-connected graph.

    A spanning tree guarantees reachability; extra edges add
    shortcuts.  The packet carries the BFS proof (every
    district reached from home, with hop counts) so a caller
    never has to trust the drawing.
    """
    tenant = _tenant(tenant)
    n = max(3, min(int(districts), 16))
    rng = _rng("worldmap", tenant, n)
    kinds = [_DISTRICT_KINDS[i % len(_DISTRICT_KINDS)]
             for i in range(n)]
    rng.shuffle(kinds)
    nodes = []
    for i in range(n):
        epithet = rng.choice(_EPITHETS)
        nodes.append({
            "id": f"d{i}", "kind": kinds[i],
            "name": f"{epithet} {kinds[i].title()} "
                    f"{rng.choice(_VENUES)}",
            "home": i == 0,
        })
    edges: list[dict[str, Any]] = []
    seen: set[tuple[int, int]] = set()

    def add_edge(a: int, b: int) -> None:
        key = (min(a, b), max(a, b))
        if a == b or key in seen:
            return
        seen.add(key)
        edges.append({"from": f"d{key[0]}", "to": f"d{key[1]}",
                      "minutes": rng.randint(2, 25)})

    for i in range(1, n):            # spanning tree first
        add_edge(i, rng.randint(0, i - 1))
    for _ in range(n // 2):          # shortcuts
        add_edge(rng.randint(0, n - 1), rng.randint(0, n - 1))
    adjacency: dict[str, list[str]] = {node["id"]: []
                                       for node in nodes}
    for edge in edges:
        adjacency[edge["from"]].append(edge["to"])
        adjacency[edge["to"]].append(edge["from"])
    hops: dict[str, int] = {"d0": 0}
    queue: deque[str] = deque(["d0"])
    while queue:
        current = queue.popleft()
        for nxt in adjacency[current]:
            if nxt not in hops:
                hops[nxt] = hops[current] + 1
                queue.append(nxt)
    plain = "; ".join(
        f"{node['name']} ({node['kind']}, "
        f"{hops.get(node['id'], '?')} hops)"
        for node in nodes)
    return {
        "tenant": tenant,
        "day": (day or date.today()).isoformat(),
        "districts": nodes, "routes": edges,
        "connected": len(hops) == n, "hops_from_home": hops,
        "plain": plain, "plain_twin": plain,
        "alt_text": f"World map: {n} districts, all reachable "
                    f"from {nodes[0]['name']}",
        "buttons": [dict(b) for b in _BUTTONS],
        "fingerprint": _fp("worldmap", tenant, n),
    }


# ================================================================ audit

def design_audit(tenant: str, *, text: str = "The Arena",
                 day: date | None = None,
                 seen_fingerprints: Iterable[str] = ()
                 ) -> dict[str, Any]:
    """The design department judging today's packet.

    Builds the day's pairing + festival/chronicle/map packets
    and scores them: wave-37 attractiveness laws plus month
    laws (rest + comeback present, caps, no adjacent repeat
    beats), chronicle law (roles not people), map law
    (connected).  Every failure names its law.
    """
    tenant = _tenant(tenant)
    day = day or date.today()
    pairing = type_pairing(tenant, text, day=day)
    festival = generate_festival_month(
        tenant, year=day.year, month=day.month)
    chronicle = world_chronicle(tenant, day=day)
    world_map = generate_world_map(tenant, day=day)
    beats = [d["beat"] for d in festival["days"]]
    checks: dict[str, bool] = {
        "pairing_readable": pairing["verdict"] == "readable"
        or pairing["heading"]["styled"] == pairing["plain_twin"],
        "plain_twins": all(p.get("plain_twin") for p in
                           (festival, chronicle, world_map)),
        "alt_text": all(p.get("alt_text") for p in
                        (festival, chronicle, world_map)),
        "buttons": all(p.get("buttons") for p in
                       (festival, chronicle, world_map)),
        "month_rest_present": festival["rest_days"] >= 3,
        "month_comeback_present": festival["comeback_doors"] >= 3,
        "month_caps": festival["pool_coins"]
        <= festival["pool_cap"] and all(
            d["reward_coins"] <= MAX_REWARD_COINS
            for d in festival["days"]),
        "month_no_adjacent_repeat": all(
            a != b for a, b in zip(beats, beats[1:])),
        "chronicle_roles_not_people": all(
            e["role"].startswith("the ")
            for e in chronicle["entries"]),
        "map_connected": world_map["connected"],
        "novel": festival["fingerprint"]
        not in set(seen_fingerprints),
    }
    base = attractiveness_audit(
        {**festival, "heading": pairing["heading"]},
        seen_fingerprints=seen_fingerprints)
    findings = [f"check failed: {name}"
                for name, ok in checks.items() if not ok]
    score = round(100 * sum(checks.values()) / len(checks))
    plain = (f"Design audit {day.isoformat()}: {score}/100, "
             f"{len(findings)} findings")
    return {
        "tenant": tenant, "day": day.isoformat(),
        "ok": not findings, "score": score, "checks": checks,
        "findings": findings, "base_audit": base,
        "pairing": pairing, "festival_name": festival["name"],
        "plain": plain, "plain_twin": plain,
        "alt_text": plain,
        "buttons": [dict(b) for b in _BUTTONS],
        "fingerprint": _fp("design_audit", tenant,
                           day.isoformat(), text),
    }
