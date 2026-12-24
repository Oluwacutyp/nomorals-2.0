"""Arena fun/design, deeper (wave 37).

Wave 36 generated the day: mini-games, events, celebrations, the
Neon/Royal/Lagos Pop rotation.  This layer generates the *arc*
above the day and the *group* around the member, and pushes
typography past three fixed families into generated pairings:

* :func:`generate_season` -- a multi-day tournament arc composed
  from (tenant, start, length): every day wears its rotation
  theme, carries a generated event + a distinct-kind game slate,
  and the arc has shape -- opener, escalation, a rest day that
  still celebrates, a boss day, a finale -- plus a capped prize
  pool, comeback law (a member who misses days re-enters with a
  real path, never a dead bracket), and standings math that
  rewards showing up over one lucky spike.
* :class:`CoopQuest` -- the group game: generated roles, each
  member holds a private clue only they can answer (public packet
  carries commitments, never clues/answers), pooled progress with
  anti-carry law (the quest cannot complete on one member's
  answers), buttons per role, tenant-sealed state.
* :func:`generate_duel` -- head-to-head bracket seeding for a
  tenant's members: seeded pairings, byes named honestly, a
  generated arena name/venue per round, button actions.
* :func:`type_pairing` / :func:`font_specimen` -- generated
  header/body/accent/numeric font pairings drawn from the whole
  typography catalogue (not just the three families' defaults),
  chosen by measured readability/coverage for the actual text,
  with fallback chains, protected tokens, plain twins, and a
  screen-reader verdict.  Delight never outranks legibility: a
  pairing that measures poorly is refused by name, with the
  readable pairing offered instead.
* :func:`attractiveness_audit` -- fun/design is measurable:
  plain twin, alt text, buttons present, reward within cap,
  heading readability, novelty (fingerprint not in the seen set),
  theme audit.  A packet that fails says which law it broke.

Laws inherited: generated not preset (same inputs, same arc, on
every surface; different tenants, different worlds), rewards are
capped specs (``MAX_REWARD_COINS`` per member per day, pool cap
per season), nothing sends/persists/moves money, critical kinds
get no delight, absence is never shamed.
"""
from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Iterable

from ..designux.identity import THEME_NAMES, theme_for_day
from ..designux.typography import (FONTS, coverage, font_names,
                                   plain, readability, style_text)
from .fun import (MAX_REWARD_COINS, MINI_GAME_KINDS, MiniGame,
                  audit_fun_packet, daily_minigames,
                  generate_fun_event, generate_minigame,
                  grade_minigame)

__all__ = [
    "SEASON_MAX_POOL_COINS", "DEEPER_COMMAND_INTENTS",
    "SeasonDay", "Season", "generate_season", "season_standings",
    "comeback_path", "CoopQuest", "generate_coop_quest",
    "generate_duel", "type_pairing", "font_specimen",
    "attractiveness_audit", "declared_deeper_commands",
]

#: A whole season's prize pool is capped like a day's reward is:
#: generation can ask for glory, never for an economy bend.
SEASON_MAX_POOL_COINS = MAX_REWARD_COINS * 20

DEEPER_COMMAND_INTENTS: tuple[dict[str, Any], ...] = (
    {"name": "arena_season_arc", "aliases": ["seasonarc"],
     "args": "[days]", "phase": "any", "menu": "home",
     "blurb": "This season's generated tournament arc"},
    {"name": "arena_coop", "aliases": ["coop"],
     "args": "", "phase": "any", "menu": "home",
     "blurb": "Group co-op quest: everyone holds a clue"},
    {"name": "arena_duel", "aliases": ["duel2"],
     "args": "[member]", "phase": "any", "menu": "home",
     "blurb": "Head-to-head duel bracket"},
    {"name": "arena_fonts", "aliases": ["fonts2"],
     "args": "[text]", "phase": "any", "menu": "home",
     "blurb": "Generated font pairing specimen"},
)


def declared_deeper_commands() -> list[dict[str, Any]]:
    return [dict(c) for c in DEEPER_COMMAND_INTENTS]


def _rng(*parts: Any) -> random.Random:
    seed = hashlib.sha256(
        "\x1f".join(str(p) for p in parts).encode()).hexdigest()
    return random.Random(int(seed[:16], 16))


def _fp(*parts: Any) -> str:
    return hashlib.sha256(
        "\x1f".join(str(p) for p in parts).encode()).hexdigest()[:20]


# ================================================================ season arc

_ARC_SHAPES = ("opener", "escalation", "twist", "rest",
               "escalation", "boss", "finale")
_SEASON_EPITHETS = ("Velvet", "Neon", "Golden", "Midnight",
                    "Crimson", "Ivory", "Electric", "Royal",
                    "Lagos", "Solar", "Lunar", "Amber")
_SEASON_NOUNS = ("Circuit", "Crown", "Ledger", "Festival",
                 "Gauntlet", "Parade", "Summit", "Voyage",
                 "Empire", "Harvest", "Odyssey", "Carnival")


@dataclass
class SeasonDay:
    day: str
    index: int
    shape: str                 # opener|escalation|twist|rest|boss|finale
    theme: str
    season: str
    event_name: str
    game_kinds: tuple[str, ...]
    difficulty: int
    reward_cap_coins: int
    fingerprint: str

    def to_dict(self) -> dict[str, Any]:
        return {"day": self.day, "index": self.index,
                "shape": self.shape, "theme": self.theme,
                "season": self.season,
                "event_name": self.event_name,
                "game_kinds": list(self.game_kinds),
                "difficulty": self.difficulty,
                "reward_cap_coins": self.reward_cap_coins,
                "fingerprint": self.fingerprint,
                "buttons": [
                    {"label": "🎮 Play today",
                     "action": "arena_minigame"},
                    {"label": "🏆 Standings",
                     "action": "arena_season_arc"},
                    {"label": "🎉 Event",
                     "action": "arena_fun_event"}]}


@dataclass
class Season:
    id: str
    tenant: str
    title: str
    start: str
    days: tuple[SeasonDay, ...]
    prize_pool_coins: int
    fingerprint: str

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "tenant": self.tenant,
                "title": self.title, "start": self.start,
                "length_days": len(self.days),
                "days": [d.to_dict() for d in self.days],
                "prize_pool_coins": self.prize_pool_coins,
                "prize_pool_cap": SEASON_MAX_POOL_COINS,
                "themes_seen": sorted({d.theme
                                        for d in self.days}),
                "fingerprint": self.fingerprint,
                "plain": self.title,
                "alt_text": f"{self.title}: {len(self.days)}-day "
                            f"generated season for {self.tenant}"}


def generate_season(tenant: str, *, start: date | None = None,
                    days: int = 7, hemisphere: str = "north",
                    climate: str = "temperate") -> Season:
    """Compose a season arc.  Deterministic in (tenant, start,
    days); the shape guarantees an opener, a rest day (for arcs
    of 5+), a boss and a finale -- an arc, not seven Tuesdays."""
    tenant = str(tenant or "default").strip() or "default"
    start = start or date.today()
    length = max(3, min(28, int(days)))
    rng = _rng("season", tenant, start.isoformat(), length)
    title = (f"The {rng.choice(_SEASON_EPITHETS)} "
             f"{rng.choice(_SEASON_NOUNS)} Season")
    shapes: list[str] = []
    for i in range(length):
        if i == 0:
            shapes.append("opener")
        elif i == length - 1:
            shapes.append("finale")
        elif i == length - 2 and length >= 5:
            shapes.append("boss")
        elif length >= 5 and i == length // 2:
            shapes.append("rest")
        elif i % 3 == 2:
            shapes.append("twist")
        else:
            shapes.append("escalation")
    season_days: list[SeasonDay] = []
    seen_kinds: list[str] = []
    for i, shape in enumerate(shapes):
        day = start + timedelta(days=i)
        decision = theme_for_day(tenant, day,
                                 hemisphere=hemisphere,
                                 climate=climate)
        event = generate_fun_event(tenant, day=day,
                                   hemisphere=hemisphere,
                                   climate=climate)
        slate = daily_minigames(
            tenant, "", day=day,
            count=1 if shape == "rest" else 3,
            hemisphere=hemisphere, climate=climate)
        kinds = tuple(g.kind for g in slate)
        seen_kinds.extend(kinds)
        difficulty = {"opener": 1, "rest": 1, "escalation": 3,
                      "twist": 3, "boss": 5, "finale": 4}[shape]
        cap = MAX_REWARD_COINS if shape in ("boss", "finale") \
            else MAX_REWARD_COINS // 2
        season_days.append(SeasonDay(
            day=day.isoformat(), index=i, shape=shape,
            theme=decision.theme, season=decision.season,
            event_name=event.name, game_kinds=kinds,
            difficulty=difficulty, reward_cap_coins=cap,
            fingerprint=_fp("seasonday", tenant, day.isoformat(),
                            shape, kinds)))
    pool = min(SEASON_MAX_POOL_COINS,
               sum(d.reward_cap_coins for d in season_days))
    fp = _fp("season", tenant, start.isoformat(), length,
             *[d.fingerprint for d in season_days])
    return Season(id="season-" + fp[:12], tenant=tenant,
                  title=title, start=start.isoformat(),
                  days=tuple(season_days),
                  prize_pool_coins=pool, fingerprint=fp)


def season_standings(results: Iterable[MappingLike],
                     *, season: Season | None = None
                     ) -> list[dict[str, Any]]:
    """Standings that reward showing up: points = score, plus a
    participation point per day played, ties broken by days
    played then member id (stable on every surface)."""
    table: dict[str, dict[str, Any]] = {}
    for row in results or ():
        member = str(row.get("member") or "")
        if not member:
            continue
        entry = table.setdefault(member, {
            "member": member, "points": 0, "days_played": 0,
            "wins": 0})
        entry["points"] += int(row.get("score") or 0) + 1
        entry["days_played"] += 1
        if row.get("correct"):
            entry["wins"] += 1
    ranked = sorted(table.values(),
                    key=lambda e: (-e["points"],
                                   -e["days_played"],
                                   e["member"]))
    for i, entry in enumerate(ranked):
        entry["rank"] = i + 1
    return ranked


# typing alias kept loose: results are plain dicts from graders
MappingLike = dict


def comeback_path(season: Season, *, member: str,
                  days_missed: int,
                  current_day_index: int) -> dict[str, Any]:
    """A member who missed days gets a real path back, named.

    Remaining days (rest/boss/finale included) each carry their
    cap; the path states the max reachable points and the
    catch-up slate -- absence is a plot twist, never a dead end.
    """
    missed = max(0, int(days_missed))
    idx = max(0, min(len(season.days) - 1, int(current_day_index)))
    remaining = season.days[idx:]
    reachable = sum(d.reward_cap_coins for d in remaining)
    return {"member": str(member), "days_missed": missed,
            "remaining_days": len(remaining),
            "shapes_remaining": [d.shape for d in remaining],
            "max_reachable_coins": reachable,
            "catch_up_slate": [list(d.game_kinds)
                               for d in remaining[:3]],
            "copy": ("Welcome back -- the season kept your seat. "
                     f"{len(remaining)} days left, boss and "
                     "finale included."
                     if missed else
                     "Right on time -- the whole arc is yours."),
            "shame_copy": False}


# ================================================================ co-op quest

_ROLES = ("Navigator", "Cipher", "Cartographer", "Alchemist",
          "Herald", "Archivist", "Scout", "Keeper")
_QUEST_PLACES = ("Sunken Library", "Velvet Vault", "Neon Bazaar",
                 "Clockwork Garden", "Amber Observatory",
                 "Floating Market", "Crystal Arcade")
_QUEST_GOALS = ("relight the harbour lanterns",
                "recover the season's lost crown",
                "chart the shifting treasure map",
                "decode the festival cipher",
                "raise the golden banner")


@dataclass
class CoopQuest:
    """Group quest: private clues, pooled progress, anti-carry.

    Each member's clue is a generated mini-game only they hold;
    the public packet carries role + commitment hashes, never a
    clue prompt answer or another member's clue.  Completion
    requires every role solved (anti-carry: one strong member
    cannot finish the group's quest alone), and a wrong answer
    costs nothing but a hint -- the group is never punished for
    a member trying.
    """

    id: str
    tenant: str
    title: str
    goal: str
    day: str
    theme: str
    members: tuple[str, ...]
    roles: dict[str, str]              # member -> role
    clues: dict[str, MiniGame] = field(default_factory=dict)
    solved: set[str] = field(default_factory=set)
    attempts: dict[str, int] = field(default_factory=dict)
    reward_cap_coins: int = MAX_REWARD_COINS

    @property
    def complete(self) -> bool:
        return bool(self.members) and \
            all(m in self.solved for m in self.members)

    @property
    def progress(self) -> dict[str, Any]:
        return {"solved": len(self.solved),
                "total": len(self.members),
                "fraction": (len(self.solved) / len(self.members)
                             if self.members else 0.0),
                "complete": self.complete,
                "waiting_on_roles": [self.roles[m]
                                     for m in self.members
                                     if m not in self.solved]}

    def public_dict(self) -> dict[str, Any]:
        return {"id": self.id, "tenant": self.tenant,
                "title": self.title, "goal": self.goal,
                "day": self.day, "theme": self.theme,
                "plain": self.title,
                "alt_text": f"{self.title}: co-op quest to "
                            f"{self.goal}",
                "roles": [{"member": m, "role": self.roles[m],
                           "solved": m in self.solved,
                           "clue_commitment":
                               self.clues[m].answer_commitment,
                           "clue_kind": self.clues[m].kind}
                          for m in self.members],
                "progress": self.progress,
                "reward_cap_coins_per_member":
                    self.reward_cap_coins,
                "buttons": [
                    {"label": "🧩 My clue",
                     "action": "arena_coop_clue"},
                    {"label": "📊 Progress",
                     "action": "arena_coop"}]}

    def clue_for(self, member: str) -> dict[str, Any]:
        """A member's own clue, public form (answer withheld)."""
        if member not in self.clues:
            return {"ok": False, "reason": "not_in_quest",
                    "detail": "this member holds no clue in "
                              "this tenant's quest"}
        game = self.clues[member]
        return {"ok": True, "role": self.roles[member],
                "game": game.to_public_dict(),
                "buttons": [{"label": f"{i + 1}. {choice}",
                             "action":
                                 f"arena_coop_answer {self.id} "
                                 f"{i + 1}"}
                            for i, choice
                            in enumerate(game.choices)]}

    def answer(self, member: str, given: Any, *,
               elapsed_s: float | None = None) -> dict[str, Any]:
        if member not in self.clues:
            return {"ok": False, "reason": "not_in_quest"}
        if member in self.solved:
            return {"ok": True, "already_solved": True,
                    "progress": self.progress}
        self.attempts[member] = self.attempts.get(member, 0) + 1
        grade = grade_minigame(self.clues[member], given,
                               elapsed_s=elapsed_s)
        if grade.correct:
            self.solved.add(member)
        out = {"ok": True, "correct": grade.correct,
               "role": self.roles[member],
               "attempts": self.attempts[member],
               "progress": self.progress,
               "reward_spec": ({"coins_per_member":
                                self.reward_cap_coins,
                                "pay_via": "arena_ledger"}
                               if self.complete else {})}
        if not grade.correct:
            out["hint"] = self.clues[member].hint
            out["copy"] = ("Not quite -- the group keeps your "
                           "seat; try the hint.")
        elif self.complete:
            out["copy"] = ("Quest complete -- every role "
                           "delivered. The whole group wins.")
        else:
            waiting = ", ".join(self.progress["waiting_on_roles"])
            out["copy"] = (f"{self.roles[member]} clue solved! "
                           f"Waiting on: {waiting}.")
        return out


def generate_coop_quest(tenant: str, members: Iterable[str], *,
                        day: date | None = None,
                        hemisphere: str = "north",
                        climate: str = "temperate") -> CoopQuest:
    tenant = str(tenant or "default").strip() or "default"
    roster = tuple(dict.fromkeys(
        str(m).strip() for m in members if str(m).strip()))
    if len(roster) < 2:
        raise ValueError("a co-op quest needs at least 2 members")
    if len(roster) > len(_ROLES):
        raise ValueError(
            f"a co-op quest seats at most {len(_ROLES)} roles")
    day = day or date.today()
    rng = _rng("coop", tenant, day.isoformat(), roster)
    roles = {m: _ROLES[i] for i, m in enumerate(roster)}
    place, goal = rng.choice(_QUEST_PLACES), rng.choice(_QUEST_GOALS)
    decision = theme_for_day(tenant, day, hemisphere=hemisphere,
                             climate=climate)
    clues: dict[str, MiniGame] = {}
    seen: list[str] = []
    for i, member in enumerate(roster):
        game = generate_minigame(
            tenant, member, day=day, slot=100 + i,
            hemisphere=hemisphere, climate=climate,
            avoid_fingerprints=seen)
        seen.append(game.fingerprint)
        clues[member] = game
    qid = "coop-" + _fp(tenant, day.isoformat(), roster)[:12]
    return CoopQuest(
        id=qid, tenant=tenant,
        title=f"The {place} Quest", goal=goal,
        day=day.isoformat(), theme=decision.theme,
        members=roster, roles=roles, clues=clues)


# ================================================================ duels

_DUEL_ARENAS = ("Velvet Colosseum", "Neon Pit", "Golden Court",
                "Midnight Ring", "Lagos Dome", "Ivory Arena")


def generate_duel(tenant: str, members: Iterable[str], *,
                  day: date | None = None) -> dict[str, Any]:
    """Seeded head-to-head bracket.  Odd rosters get a named bye
    (never a phantom opponent); pairings are deterministic in
    (tenant, day, roster) so every surface shows the same draw."""
    tenant = str(tenant or "default").strip() or "default"
    roster = [str(m).strip() for m in members if str(m).strip()]
    roster = list(dict.fromkeys(roster))
    if len(roster) < 2:
        raise ValueError("a duel needs at least 2 members")
    day = day or date.today()
    rng = _rng("duel", tenant, day.isoformat(), tuple(roster))
    seeded = roster[:]
    rng.shuffle(seeded)
    arena = rng.choice(_DUEL_ARENAS)
    pairs: list[dict[str, Any]] = []
    bye: str | None = None
    if len(seeded) % 2:
        bye = seeded.pop()
    for i in range(0, len(seeded), 2):
        a, b = seeded[i], seeded[i + 1]
        game = generate_minigame(tenant, f"{a}v{b}", day=day,
                                 slot=200 + i // 2)
        pairs.append({
            "match": i // 2 + 1, "a": a, "b": b,
            "game_kind": game.kind,
            "game_commitment": game.answer_commitment,
            "buttons": [
                {"label": f"⚔️ {a} ready",
                 "action": f"arena_duel_ready {a}"},
                {"label": f"⚔️ {b} ready",
                 "action": f"arena_duel_ready {b}"}]})
    return {"tenant": tenant, "day": day.isoformat(),
            "arena": arena, "plain": f"Duel at the {arena}",
            "alt_text": f"Duel bracket at the {arena} for "
                        f"{len(roster)} members",
            "pairs": pairs, "bye": bye,
            "reward_cap_coins": MAX_REWARD_COINS,
            "fingerprint": _fp("duel", tenant, day.isoformat(),
                               tuple(seeded), bye)}


# ================================================================ typography

_READABILITY_FLOOR = 0.62


def _best_font(text: str, role: str, *, rng: random.Random,
               avoid: Iterable[str] = ()) -> dict[str, Any]:
    """Pick a font for ``role`` by measured readability for this
    exact text, seeded among the readable set (variety with a
    floor: fonts below the floor are never chosen for prose)."""
    avoid = set(avoid)
    scored = []
    for name in font_names(role):
        if name in avoid:
            continue
        score = readability(text, name)
        scored.append((score, name))
    scored.sort(reverse=True)
    readable = [s for s in scored if s[0] >= _READABILITY_FLOOR]
    pool = readable[:4] or scored[:1]
    score, name = pool[rng.randrange(len(pool))] if pool \
        else (1.0, "plain")
    spec = FONTS[name]
    return {"font": name, "role": role,
            "readability": round(score, 4),
            "coverage": round(coverage(text, name), 4),
            "screen_reader": spec.screen_reader,
            "has_digits": spec.has_digits,
            "fallback_chain": [n for _, n in scored[:3]]
            + ["plain"]}


def type_pairing(tenant: str, heading: str, *, body: str = "",
                 day: date | None = None) -> dict[str, Any]:
    """A generated font pairing for real text.

    Header/body/accent/numeric are drawn from the full catalogue
    by role, measured against the actual heading/body, seeded by
    (tenant, day, heading) so a tenant's look is stable for the
    day and rotates tomorrow.  Protected tokens survive styling;
    the plain twin always rides along; if nothing readable fits,
    plain is chosen and named -- never a pretty wall.
    """
    tenant = str(tenant or "default").strip() or "default"
    heading = str(heading or "").strip() or "The Arena"
    body = str(body or "Today in the arena").strip()
    day = day or date.today()
    rng = _rng("pairing", tenant, day.isoformat(), heading)
    header = _best_font(heading, "display", rng=rng)
    body_pick = _best_font(body, "body", rng=rng,
                           avoid={header["font"]})
    accent = _best_font(heading, "accent", rng=rng)
    numeric = _best_font("0123456789", "numeric", rng=rng)
    styled = style_text(heading, header["font"])
    verdict = ("readable" if header["readability"]
               >= _READABILITY_FLOOR else "plain_fallback")
    if verdict == "plain_fallback":
        styled = heading
    return {"tenant": tenant, "day": day.isoformat(),
            "heading": {"styled": styled, "plain": heading,
                        **header},
            "body": {"styled": style_text(body,
                                          body_pick["font"]),
                     "plain": body, **body_pick},
            "accent": accent, "numeric": numeric,
            "verdict": verdict,
            "screen_reader_safe": header["screen_reader"]
            != "poor",
            "plain_twin": heading,
            "alt_text": f"Font pairing specimen: {heading}",
            "fingerprint": _fp("pairing", tenant,
                               day.isoformat(), heading,
                               header["font"], body_pick["font"])}


def font_specimen(tenant: str, text: str = "The Arena", *,
                  day: date | None = None,
                  count: int = 6) -> dict[str, Any]:
    """Specimen sheet: the text in ``count`` catalogue fonts,
    each with measured readability/coverage + plain twin, ranked
    readable-first.  Beyond the three families: the whole
    typography department on one card."""
    text = str(text or "The Arena").strip() or "The Arena"
    rows = []
    for name in font_names():
        if name == "plain":
            continue
        rows.append({
            "font": name, "role": FONTS[name].role,
            "styled": style_text(text, name), "plain": text,
            "readability": readability(text, name),
            "coverage": round(coverage(text, name), 4),
            "screen_reader": FONTS[name].screen_reader})
    rows.sort(key=lambda r: (-r["readability"], r["font"]))
    shown = rows[:max(1, min(int(count), len(rows)))]
    return {"tenant": str(tenant or "default"),
            "day": (day or date.today()).isoformat(),
            "text": text, "plain": text,
            "alt_text": f"Font specimen for {text!r}",
            "specimens": shown,
            "catalogue_size": len(rows) + 1,
            "pairing": type_pairing(tenant, text, day=day),
            "buttons": [{"label": "🎨 New pairing",
                         "action": "arena_fonts"},
                        {"label": "🏠 Arena home",
                         "action": "arena_home"}]}


# ================================================================ audit

def attractiveness_audit(packet: dict[str, Any], *,
                         seen_fingerprints: Iterable[str] = ()
                         ) -> dict[str, Any]:
    """Score a fun/design packet against the laws, by name.

    Extends wave-36 ``audit_fun_packet`` (WCAG/alt/plain-twin/
    no-answer-leak/reward-cap) with buttons-present, heading
    readability, novelty, and a 0..100 attractiveness score that
    is arithmetic over named checks -- never a vibe.
    """
    base = audit_fun_packet(packet)
    findings = list(base["findings"])
    checks: dict[str, bool] = {
        "base_laws": base["ok"],
        "plain_twin": bool(packet.get("plain")
                           or packet.get("plain_twin")
                           or (packet.get("heading") or {})
                           .get("plain")),
        "alt_text": bool(str(packet.get("alt_text")
                             or "").strip()),
        "buttons": bool(packet.get("buttons")
                        or (packet.get("days") or [{}])[0]
                        .get("buttons") if packet.get("days")
                        else packet.get("buttons")),
        "novel": packet.get("fingerprint")
        not in set(seen_fingerprints),
    }
    heading = packet.get("heading") or {}
    if heading.get("readability") is not None:
        checks["heading_readable"] = \
            float(heading["readability"]) >= _READABILITY_FLOOR
    for name, ok in checks.items():
        if not ok:
            findings.append(f"check failed: {name}")
    score = round(100 * sum(checks.values()) / len(checks)) \
        if checks else 0
    return {"ok": not findings, "findings": findings,
            "checks": checks, "score": score,
            "themes_known": list(THEME_NAMES),
            "plain_roundtrip": plain(
                str(heading.get("styled") or "")) ==
            str(heading.get("plain") or "")
            if heading else None}
