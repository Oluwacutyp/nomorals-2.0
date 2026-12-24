"""Arena fun department (Wave 36) — generated mini-games and fun
events, streak celebrations, and the seasonal Neon Empire / Royal
Ledger / Lagos Pop rotation worn by arena menus and cards.

This is the integration layer between the living world and the
design/UX department: it imports ``designux`` delight (easter eggs,
``FunState`` streaks/combos, surprise budget, seasonal events),
identity (``theme_for_day`` rotation, WCAG audit), typography
(styled headings with plain twins, protected typed tokens), cards
(text/HTML/SVG + media hooks) and motion — and arena menus (one
declared model, WA buttons/list + TG inline + numbered fallback).

Laws, inherited from both parents and never traded away:

* **Generated, not preset.**  Mini-games and fun events are composed
  combinatorially from (tenant, member, day, slot, theme, season):
  mechanics parameters, titles, venues, hosts and twists are drawn
  from a seeded stream, so the same inputs reproduce the same game
  on every surface (and in tests), while different tenants/days get
  genuinely different worlds.  Novelty history is honoured — a
  fingerprint already seen is regenerated, never re-announced.
* **Fun never interrupts the serious.**  Critical message kinds
  (error/moderation/payment/security/refusal) get no delight, the
  daily surprise budget caps wonder before it becomes spam, and
  streak copy never shames absence: a reset is a comeback, a freeze
  is a save, milestones celebrate showing up.
* **Rotation is the identity.**  Menus/cards wear whichever family
  ``theme_for_day`` resolves (pin > tenant override > seasonal
  rotation of all three).  Decoration touches the header, divider
  and card chrome only: action ids, button labels, callbacks and
  numbered replies are byte-identical to the unthemed menu, so a
  member who just types ``2`` loses nothing on any route.
* **Typography with a plain twin.**  Styled headings always ship
  with their plain text, protected tokens (commands, mentions,
  URLs) are never styled, and a header font that measures poorly
  for the actual heading falls back to a readable alphabet.
* **Specs, not sends or money.**  Rewards are capped specs the
  integrator pays through the arena ledger; media/sticker/audio
  are hooks; nothing here sends, persists, or moves money.
"""
from __future__ import annotations

import hashlib
import random
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Iterable

from ..designux.accessibility import audit_text
from ..designux.cards import RichCard, audio_cue_spec, sticker_pack_spec
from ..designux.delight import (CRITICAL_KINDS, DelightEngine, FunState,
                                daily_surprise, seasonal_event)
from ..designux.formatting import Button
from ..designux.icons import icon, kaomoji_for
from ..designux.identity import (THEME_NAMES, RotationPolicy,
                                 ThemeDecision, VisualIdentity,
                                 audit_theme, rotation_schedule,
                                 season_for, theme_family, theme_for_day)
from ..designux.motion import preset
from ..designux.typography import (plain, readability,
                                   style_text)
from .menus import Menu, build_menu, render_numbered, render_telegram, \
    render_whatsapp

__all__ = [
    "MINI_GAME_KINDS", "STREAK_MILESTONES", "FUN_COMMAND_INTENTS",
    "MAX_REWARD_COINS", "MiniGame", "GradeResult", "FunEvent",
    "Celebration", "ArenaFunEngine",
    "generate_minigame", "daily_minigames", "grade_minigame",
    "generate_fun_event", "streak_celebration", "streak_progress",
    "render_streak_bar", "styled_heading", "themed_menu",
    "themed_card", "minigame_card", "celebration_card", "event_card",
    "daily_delight_packet", "declared_fun_commands",
    "generation_diversity", "audit_fun_packet",
]

#: Hard cap on any single fun reward spec.  The integrator pays
#: through the ledger (with its own daily caps); this bound means no
#: generated game/event, however lucky the seed, can even *ask* for
#: an economy-bending payout.
MAX_REWARD_COINS = 250

MINI_GAME_KINDS = (
    "sequence", "quick_math", "scramble", "odd_one_out",
    "memory_flash", "treasure_map", "higher_lower", "emoji_rebus",
)
_KIND_LABEL = {
    "sequence": "Sequence Signal", "quick_math": "Quick Ledger",
    "scramble": "Word Scramble", "odd_one_out": "Odd One Out",
    "memory_flash": "Memory Flash", "treasure_map": "Treasure Map",
    "higher_lower": "Higher or Lower", "emoji_rebus": "Emoji Rebus",
}

#: Celebration milestones.  Superset of the engine's paid milestones
#: (3/7/14/30/100 in arena config): 60/200/365 celebrate even where
#: a tenant pays nothing extra — joy is not gated on payout.
STREAK_MILESTONES = (3, 7, 14, 30, 60, 100, 200, 365)
_TIERS = {3: "spark", 7: "flame", 14: "blaze", 30: "inferno",
          60: "comet", 100: "legend", 200: "mythic", 365: "eternal"}
_TIER_ICON = {"spark": "sparkle", "flame": "fire", "blaze": "fire",
              "inferno": "bolt", "comet": "star", "legend": "crown",
              "mythic": "gem", "eternal": "party", "comeback": "heart",
              "freeze_save": "shield", "daily": "streak"}

#: Declared command intents for the integrator, in the menus.py
#: ``COMMAND_INTENTS`` shape.  Declaring is this builder's job;
#: catalog/route wiring is the integrator's (own-files rule).
FUN_COMMAND_INTENTS: tuple[dict[str, Any], ...] = (
    {"name": "arena_fun", "aliases": ["fun", "delight"],
     "args": "", "phase": "any", "menu": "home",
     "blurb": "Today's fun: mini-game, event, theme, streak"},
    {"name": "arena_minigame", "aliases": ["minigame", "game2"],
     "args": "[kind]", "phase": "any", "menu": "home",
     "blurb": "Play today's generated mini-game"},
    {"name": "arena_minigame_answer", "aliases": [],
     "args": "<game> <answer>", "phase": "any", "menu": "home",
     "blurb": "Answer a mini-game (number, letter, or text)"},
    {"name": "arena_streak", "aliases": ["streak2"],
     "args": "", "phase": "any", "menu": "home",
     "blurb": "Streak, next milestone, celebration card"},
    {"name": "arena_theme", "aliases": ["theme2"],
     "args": "[neon|royal|lagos_pop|rotate]", "phase": "any",
     "menu": "home",
     "blurb": "Seasonal theme rotation (Neon/Royal/Lagos Pop)"},
    {"name": "arena_fun_event", "aliases": ["funevent"],
     "args": "", "phase": "any", "menu": "home",
     "blurb": "Today's generated fun event"},
)


def declared_fun_commands() -> list[dict[str, Any]]:
    return [dict(c) for c in FUN_COMMAND_INTENTS]


# ---------------------------------------------------------------------
# seeded generation core
# ---------------------------------------------------------------------

def _rng(*parts: Any) -> random.Random:
    seed = hashlib.sha256(
        "\x00".join(str(p) for p in parts).encode()).digest()
    return random.Random(int.from_bytes(seed[:8], "big"))


def _fingerprint(*parts: Any) -> str:
    return hashlib.sha256(
        "\x00".join(str(p) for p in parts).encode()).hexdigest()[:16]


# Flavour banks per theme family: the rotation is felt in the games
# themselves, not only in the chrome.  Unknown/generic themes fall
# back to the neutral bank (presets are seeds, never a locale lock).
_FLAVOUR = {
    "neon": {
        "venues": ("the Circuit Arcade", "Rooftop Relay", "the Neon "
                   "Vault", "Midnight Grid", "the Pulse Dome"),
        "hosts": ("DJ Voltage", "the Night Operator", "Captain "
                  "Static", "Madame Laser"),
        "epithets": ("Electric", "Midnight", "Chrome", "Ultraviolet",
                     "High-Voltage"),
        "nouns": ("Circuit", "Signal", "Arcade", "Overdrive", "Glow"),
    },
    "royal": {
        "venues": ("the Velvet Hall", "the Gilded Archive", "the "
                   "Crown Conservatory", "Ledger Court", "the Ivory "
                   "Gallery"),
        "hosts": ("the Keeper of Ledgers", "Lady Aurelia", "the "
                  "Court Herald", "Master Quill"),
        "epithets": ("Velvet", "Gilded", "Regal", "Ceremonial",
                     "Antique"),
        "nouns": ("Ledger", "Crown", "Seal", "Banquet", "Tapestry"),
    },
    "lagos_pop": {
        "venues": ("the Danfo Depot Party", "Palm Court", "the "
                   "Ankara Arcade", "Suya Smoke Corner", "the "
                   "Hibiscus Yard"),
        "hosts": ("Aunty Celebration", "the Party Captain", "DJ "
                  "Sunshine", "the Gist Master"),
        "epithets": ("Sunlit", "Golden", "Hibiscus", "Danfo", "Palm"),
        "nouns": ("Carnival", "Celebration", "Parade", "Groove",
                  "Festival"),
    },
    "": {
        "venues": ("the Arena", "the Commons", "the Lantern Yard",
                   "the Open Court"),
        "hosts": ("the Host", "the Keeper", "the Herald"),
        "epithets": ("Golden", "Hidden", "Roaring", "Patient",
                     "Sudden"),
        "nouns": ("Lantern", "Anthem", "Crossing", "Ember", "Rush"),
    },
}
_TWISTS = (
    "the crowd is chanting your name",
    "a mysterious sponsor doubles the applause (not the payout)",
    "the house band plays your entrance theme",
    "someone in the front row brought confetti, just in case",
    "the scoreboard is feeling generous with style points",
    "a rival is watching, pretending not to care",
)


def _flavour(rng: random.Random, theme: str) -> dict[str, str]:
    bank = _FLAVOUR.get(theme) or _FLAVOUR[""]
    return {"venue": rng.choice(bank["venues"]),
            "host": rng.choice(bank["hosts"]),
            "epithet": rng.choice(bank["epithets"]),
            "noun": rng.choice(bank["nouns"]),
            "twist": rng.choice(_TWISTS)}


def _reward(rng: random.Random, difficulty: int, *,
            chance_based: bool = False) -> dict[str, Any]:
    """Capped reward spec.  Chance games pay less than skill games
    at the same difficulty — honest odds, honest prizes."""
    base = 8 + 9 * difficulty + rng.randint(0, 6)
    if chance_based:
        base = max(5, base // 2)
    coins = min(MAX_REWARD_COINS, base)
    spec: dict[str, Any] = {"coins": coins, "points": 10 * difficulty,
                            "paid_by": "integrator-ledger",
                            "cap": MAX_REWARD_COINS}
    if difficulty >= 4:
        spec["badge"] = f"fun-{difficulty}"
    if difficulty >= 5:
        spec["title"] = "Arena Spark"
    return spec


# ---------------------------------------------------------------------
# mini-game mechanics: each returns (prompt, choices, answer, hint)
# ---------------------------------------------------------------------

_WORDS = {
    "arena": ("champion", "trophy", "victory", "stadium", "captain",
              "league", "medal", "banner"),
    "music": ("rhythm", "melody", "trumpet", "chorus", "guitar",
              "festival", "dancer", "anthem"),
    "market": ("ledger", "harvest", "merchant", "bargain", "vault",
               "copper", "silver", "treasure"),
    "sky": ("thunder", "rainbow", "comet", "lantern", "sunrise",
            "moonlight", "breeze", "horizon"),
}
_CATEGORIES = {
    "fruits": ("mango", "banana", "papaya", "orange", "pineapple",
               "guava"),
    "instruments": ("drum", "guitar", "trumpet", "violin", "flute",
                    "piano"),
    "vehicles": ("bus", "canoe", "train", "bicycle", "ferry",
                 "airplane"),
    "animals": ("lion", "eagle", "turtle", "zebra", "falcon",
                "dolphin"),
    "colours": ("crimson", "amber", "violet", "emerald", "scarlet",
                "indigo"),
}
_REBUS_A = {"⚡": "neon", "🌴": "palm", "👑": "royal", "🌙": "moon",
            "☀️": "solar", "🔥": "ember", "💎": "crystal",
            "🎵": "rhythm"}
_REBUS_B = {"🏙️": "city", "🎉": "party", "🏆": "champion",
            "🌊": "tide", "🎪": "carnival", "📜": "ledger",
            "🚀": "rocket", "🌸": "bloom"}


def _choices(rng: random.Random, answer: Any,
             decoys: Iterable[Any]) -> tuple[str, ...]:
    seen = {str(answer)}
    out = [str(answer)]
    for d in decoys:
        if str(d) not in seen:
            seen.add(str(d))
            out.append(str(d))
        if len(out) == 4:
            break
    rng.shuffle(out)
    return tuple(out)


def _mech_sequence(rng, difficulty):
    pattern = rng.choice(("arith", "geom", "squares", "alternating"))
    if pattern == "arith":
        start, step = rng.randint(2, 20), rng.randint(2, 3 + difficulty)
        seq = [start + step * i for i in range(5)]
        answer, hint = seq[-1] + step, "the same step every time"
    elif pattern == "geom":
        start, ratio = rng.randint(2, 6), rng.choice((2, 3))
        seq = [start * ratio ** i for i in range(4)]
        answer, hint = seq[-1] * ratio, "it multiplies, it does not add"
    elif pattern == "squares":
        start, off = rng.randint(2, 6), rng.randint(0, 9)
        seq = [(start + i) ** 2 + off for i in range(4)]
        answer = (start + 4) ** 2 + off
        hint = "think squares wearing a small disguise"
    else:
        start = rng.randint(3, 15)
        up, down = rng.randint(4, 9), rng.randint(1, 3)
        seq = [start]
        for i in range(4):
            seq.append(seq[-1] + (up if i % 2 == 0 else -down))
        answer = seq[-1] + up
        hint = "up, down, up, down — two steps taking turns"
    decoys = [answer + d for d in rng.sample(
        (-3, -2, -1, 1, 2, 3, 5, 10), 5)]
    prompt = ("What comes next?  " + ", ".join(map(str, seq)) + ", ?")
    return prompt, _choices(rng, answer, decoys), str(answer), hint


def _mech_quick_math(rng, difficulty):
    scale = 9 + 11 * difficulty
    a, b = rng.randint(3, scale), rng.randint(2, scale)
    op = rng.choice(("+", "-", "×")) if difficulty > 1 else "+"
    if op == "-" and b > a:
        a, b = b, a
    answer = {"+" : a + b, "-": a - b, "×": a * b}[op]
    decoys = [answer + d for d in rng.sample(
        (-10, -2, -1, 1, 2, 10), 5)]
    return (f"Quick ledger: what is {a} {op} {b}?",
            _choices(rng, answer, decoys), str(answer),
            "the ledger rewards a steady hand, not a rushed one")


def _mech_scramble(rng, difficulty):
    category = rng.choice(sorted(_WORDS))
    words = [w for w in _WORDS[category]
             if len(w) <= 5 + difficulty] or list(_WORDS[category])
    word = rng.choice(words)
    letters = list(word)
    for _ in range(20):
        rng.shuffle(letters)
        if "".join(letters) != word:
            break
    decoys = [w for w in _WORDS[category] if w != word]
    rng.shuffle(decoys)
    decoys.sort(key=lambda w: abs(len(w) - len(word)))
    return (f"Unscramble this {category} word: "
            f"{''.join(letters).upper()}",
            _choices(rng, word, decoys), word,
            f"it belongs with the {category} crowd; "
            f"it starts with '{word[0]}'")


def _mech_odd_one_out(rng, difficulty):
    cats = rng.sample(sorted(_CATEGORIES), 2)
    home, away = cats
    trio = rng.sample(_CATEGORIES[home], 3)
    outsider = rng.choice(_CATEGORIES[away])
    items = trio + [outsider]
    rng.shuffle(items)
    return ("Which one does not belong?  " + ", ".join(items),
            tuple(items), outsider,
            "three of them share a home; one is visiting")


def _mech_memory_flash(rng, difficulty):
    symbols = ("⚡", "🌴", "👑", "⭐", "🔥", "💎", "🎵", "🌙")
    length = 4 + difficulty
    seq = [rng.choice(symbols) for _ in range(length)]
    pos = rng.randrange(length)
    answer = seq[pos]
    decoys = [s for s in symbols if s != answer]
    rng.shuffle(decoys)
    ordinal = ("first", "second", "third", "fourth", "fifth",
               "sixth", "seventh", "eighth", "ninth")[pos]
    return (f"Memory flash: {' '.join(seq)} — what was the "
            f"{ordinal} symbol?",
            _choices(rng, answer, decoys), answer,
            "picture the row; position is the whole trick")


def _mech_treasure_map(rng, difficulty):
    cols, rows = "ABCD", "1234"
    tx, ty = rng.randrange(4), rng.randrange(4)
    answer = f"{cols[tx]}{rows[ty]}"
    # Two clues that jointly pin the cell among the offered choices:
    # Manhattan distance from a corner landmark + row/column parity.
    lx, ly = rng.choice(((0, 0), (3, 0), (0, 3), (3, 3)))
    landmark = f"{cols[lx]}{rows[ly]}"
    dist = abs(tx - lx) + abs(ty - ly)
    parity = "even" if (tx + ty) % 2 == 0 else "odd"
    cells = [f"{c}{r}" for c in cols for r in rows if f"{c}{r}" != answer]
    rng.shuffle(cells)

    def fits(cell: str) -> bool:
        x, y = cols.index(cell[0]), rows.index(cell[1])
        return (abs(x - lx) + abs(y - ly) == dist
                and ("even" if (x + y) % 2 == 0 else "odd") == parity)

    decoys = [c for c in cells if not fits(c)][:3]
    prompt = (f"The treasure hides on a 4×4 map (columns A–D, rows "
              f"1–4). It is {dist} steps (Manhattan) from {landmark}, "
              f"on an {parity} square (column+row parity). "
              f"Which cell?")
    return (prompt, _choices(rng, answer, decoys), answer,
            "count steps like a taxi: across, then down")


def _mech_higher_lower(rng, difficulty):
    current = rng.randint(3, 12)
    nxt = rng.choice([c for c in range(2, 15) if c != current])
    answer = "higher" if nxt > current else "lower"
    higher_left = 14 - current
    lower_left = current - 2
    prompt = (f"The dealer shows {current} (cards run 2–14). "
              f"Is the next card higher or lower?")
    return (prompt, ("higher", "lower"), answer,
            f"honest odds: {higher_left} ranks sit above, "
            f"{lower_left} below — the house hides nothing")


def _mech_emoji_rebus(rng, difficulty):
    a_emoji, a_word = rng.choice(sorted(_REBUS_A.items()))
    b_emoji, b_word = rng.choice(sorted(_REBUS_B.items()))
    answer = f"{a_word} {b_word}"
    decoys = []
    for _ in range(8):
        cand = (f"{rng.choice(sorted(_REBUS_A.values()))} "
                f"{rng.choice(sorted(_REBUS_B.values()))}")
        if cand != answer and cand not in decoys:
            decoys.append(cand)
    return (f"Decode the rebus: {a_emoji} {b_emoji} — "
            f"two words, one arena phrase.",
            _choices(rng, answer, decoys), answer,
            "each emoji is one word; say what you see")


_MECHANICS = {
    "sequence": _mech_sequence, "quick_math": _mech_quick_math,
    "scramble": _mech_scramble, "odd_one_out": _mech_odd_one_out,
    "memory_flash": _mech_memory_flash,
    "treasure_map": _mech_treasure_map,
    "higher_lower": _mech_higher_lower,
    "emoji_rebus": _mech_emoji_rebus,
}


@dataclass(frozen=True)
class MiniGame:
    """One generated mini-game.  ``answer`` is private: the public
    dict (what a surface may show) omits it and carries only a
    commitment hash, so a leaked packet cannot leak the answer."""
    id: str
    kind: str
    title: str
    prompt: str
    choices: tuple[str, ...]
    answer: str
    hint: str
    difficulty: int
    time_limit_s: int
    reward: dict[str, Any]
    tenant: str
    member: str
    day: str
    slot: int
    theme: str
    season: str
    flavour: dict[str, str]
    fingerprint: str

    @property
    def answer_commitment(self) -> str:
        return _fingerprint("answer", self.id, self.answer)

    def to_public_dict(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "title": self.title,
                "prompt": self.prompt, "choices": list(self.choices),
                "hint": self.hint, "difficulty": self.difficulty,
                "time_limit_s": self.time_limit_s,
                "reward": dict(self.reward), "tenant": self.tenant,
                "member": self.member, "day": self.day,
                "slot": self.slot, "theme": self.theme,
                "season": self.season, "flavour": dict(self.flavour),
                "fingerprint": self.fingerprint,
                "answer_commitment": self.answer_commitment}

    def to_dict(self) -> dict[str, Any]:
        """Private/persistence form (integrator stores this)."""
        out = self.to_public_dict()
        out["answer"] = self.answer
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MiniGame":
        return cls(
            id=data["id"], kind=data["kind"], title=data["title"],
            prompt=data["prompt"], choices=tuple(data["choices"]),
            answer=data["answer"], hint=data.get("hint", ""),
            difficulty=int(data["difficulty"]),
            time_limit_s=int(data["time_limit_s"]),
            reward=dict(data["reward"]), tenant=data["tenant"],
            member=data["member"], day=data["day"],
            slot=int(data["slot"]), theme=data["theme"],
            season=data["season"], flavour=dict(data["flavour"]),
            fingerprint=data["fingerprint"])


def _difficulty_for(streak: int, level: int) -> int:
    """Difficulty grows with showing up and levelling, capped so a
    daily game stays a game (1..5)."""
    return max(1, min(5, 1 + (1 if streak >= 3 else 0)
                      + (1 if streak >= 14 else 0)
                      + (1 if level >= 5 else 0)
                      + (1 if level >= 15 else 0)))


def generate_minigame(tenant: str, member: str = "", *,
                      day: date | None = None, slot: int = 0,
                      kind: str | None = None,
                      difficulty: int | None = None,
                      streak: int = 0, level: int = 0,
                      theme: str = "", season: str = "",
                      hemisphere: str = "north",
                      climate: str = "temperate",
                      avoid_fingerprints: Iterable[str] = (),
                      avoid_kinds: Iterable[str] = ()) -> MiniGame:
    """Generate one mini-game, deterministic in its inputs.

    ``theme``/``season`` default to the day's rotation/season for
    the tenant (Neon/Royal/Lagos Pop), so the game itself wears the
    season.  Fingerprints/kinds in the avoid sets are regenerated
    with a bumped salt — novelty is enforced, not hoped for; an
    explicitly requested ``kind`` is never silently swapped (only
    its parameters regenerate)."""
    day = day or date.today()
    tenant = str(tenant or "default").strip() or "default"
    member = str(member or "")
    if kind is not None and kind not in MINI_GAME_KINDS:
        raise ValueError(f"unknown mini-game kind {kind!r}; "
                         f"have {list(MINI_GAME_KINDS)}")
    if not theme or not season:
        decision = theme_for_day(tenant, day, hemisphere=hemisphere,
                                 climate=climate)
        theme = theme or decision.theme
        season = season or decision.season
    theme = theme_family(theme).name if theme else ""
    season = season if season else season_for(day, hemisphere, climate)
    difficulty = (max(1, min(5, int(difficulty)))
                  if difficulty is not None
                  else _difficulty_for(int(streak), int(level)))
    avoid_fp, avoid_k = set(avoid_fingerprints), set(avoid_kinds)
    for attempt in range(64):
        rng = _rng("minigame", tenant, member, day.isoformat(), slot,
                   kind or "any", attempt)
        game_kind = kind or rng.choice(
            [k for k in MINI_GAME_KINDS if k not in avoid_k]
            or list(MINI_GAME_KINDS))
        prompt, choices, answer, hint = _MECHANICS[game_kind](
            rng, difficulty)
        flavour = _flavour(rng, theme)
        title = (f"{flavour['epithet']} {flavour['noun']}: "
                 f"{_KIND_LABEL[game_kind]}")
        fp = _fingerprint("game", tenant, game_kind, prompt, answer)
        if fp in avoid_fp:
            continue
        game_id = "fun-" + _fingerprint(
            tenant, member, day.isoformat(), slot, game_kind, fp)
        return MiniGame(
            id=game_id, kind=game_kind, title=title, prompt=prompt,
            choices=tuple(choices), answer=str(answer), hint=hint,
            difficulty=difficulty,
            time_limit_s=30 + 15 * difficulty,
            reward=_reward(rng, difficulty,
                           chance_based=game_kind == "higher_lower"),
            tenant=tenant, member=member, day=day.isoformat(),
            slot=int(slot), theme=theme, season=season,
            flavour=flavour, fingerprint=fp)
    raise RuntimeError("could not generate a novel mini-game in "
                       "64 attempts (avoid set too large?)")


def daily_minigames(tenant: str, member: str = "", *,
                    day: date | None = None, count: int = 3,
                    **kw: Any) -> list[MiniGame]:
    """Today's slate: distinct kinds, distinct fingerprints."""
    games: list[MiniGame] = []
    for slot in range(max(0, min(int(count), len(MINI_GAME_KINDS)))):
        games.append(generate_minigame(
            tenant, member, day=day, slot=slot,
            avoid_fingerprints=[g.fingerprint for g in games],
            avoid_kinds=[g.kind for g in games], **kw))
    return games


@dataclass(frozen=True)
class GradeResult:
    game_id: str
    correct: bool
    given: str
    expected: str          # revealed only after grading
    score: int
    reward: dict[str, Any]  # spec to pay ({} when wrong)
    verdict: str
    timed_out: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"game_id": self.game_id, "correct": self.correct,
                "given": self.given, "expected": self.expected,
                "score": self.score, "reward": dict(self.reward),
                "verdict": self.verdict, "timed_out": self.timed_out}


def _normalise(text: Any) -> str:
    """Typed answers survive typography: styled glyphs invert to
    ASCII (``plain``), case/punctuation/extra space forgive."""
    out = plain(str(text or "")).strip().lower()
    out = re.sub(r"[,!?;:'\"()\[\]{}]", "", out).strip(".")
    return re.sub(r"\s+", " ", out).strip()


def grade_minigame(game: MiniGame, answer: Any, *,
                   elapsed_s: float | None = None) -> GradeResult:
    """Grade an answer: choice number (``2``), letter (``b``), the
    choice text, or free text.  Speed earns a bounded bonus inside
    the time limit; a slow correct answer still counts (half score,
    full reward — fun is not a reflex exam)."""
    given_raw = str(answer or "").strip()
    given = _normalise(given_raw)
    if given.isdigit() and 1 <= int(given) <= len(game.choices):
        given = _normalise(game.choices[int(given) - 1])
    elif len(given) == 1 and "a" <= given <= "z":
        idx = ord(given) - ord("a")
        if idx < len(game.choices):
            given = _normalise(game.choices[idx])
    expected = _normalise(game.answer)
    correct = bool(given) and given == expected
    if not correct and given and expected:
        try:  # numeric equivalence: 42 == 42.0
            correct = float(given) == float(expected)
        except ValueError:
            correct = False
    timed_out = (elapsed_s is not None
                 and float(elapsed_s) > game.time_limit_s)
    if not correct:
        return GradeResult(
            game.id, False, given_raw, game.answer, 0, {},
            f"Not this time — it was {game.answer}. "
            f"Hint for the rematch: {game.hint}", timed_out)
    base = 100 * game.difficulty
    if timed_out:
        score = base // 2
        verdict = (f"Correct, at a stroll: {game.answer}. "
                   f"Full reward, half style points.")
    elif elapsed_s is not None and game.time_limit_s:
        frac = max(0.0, 1.0 - float(elapsed_s) / game.time_limit_s)
        score = base + round(base * 0.5 * frac)
        verdict = f"Correct and quick: {game.answer}!"
    else:
        score = base
        verdict = f"Correct: {game.answer}!"
    return GradeResult(game.id, True, given_raw, game.answer, score,
                       dict(game.reward), verdict, timed_out)


# ---------------------------------------------------------------------
# generated fun events (seasonal + daily surprise, arena-flavoured)
# ---------------------------------------------------------------------

@dataclass(frozen=True)
class FunEvent:
    """A generated fun event: delight's seasonal event + daily
    surprise, composed with a venue/host/twist, a mini-game slate
    and a capped reward pool.  An event, not a preset."""
    id: str
    name: str
    tenant: str
    day: str
    theme: str
    season: str
    seasonal: dict[str, Any]
    surprise: dict[str, Any]
    flavour: dict[str, str]
    activities: tuple[str, ...]
    window_hours: int
    reward_pool: dict[str, Any]
    announcement: str
    fingerprint: str

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name,
                "tenant": self.tenant, "day": self.day,
                "theme": self.theme, "season": self.season,
                "seasonal": dict(self.seasonal),
                "surprise": dict(self.surprise),
                "flavour": dict(self.flavour),
                "activities": list(self.activities),
                "window_hours": self.window_hours,
                "reward_pool": dict(self.reward_pool),
                "announcement": self.announcement,
                "fingerprint": self.fingerprint}


def generate_fun_event(tenant: str, *, day: date | None = None,
                       theme: str = "", season: str = "",
                       hemisphere: str = "north",
                       climate: str = "temperate",
                       avoid_fingerprints: Iterable[str] = ()
                       ) -> FunEvent:
    day = day or date.today()
    tenant = str(tenant or "default").strip() or "default"
    if not theme or not season:
        decision = theme_for_day(tenant, day, hemisphere=hemisphere,
                                 climate=climate)
        theme = theme or decision.theme
        season = season or decision.season
    theme = theme_family(theme).name if theme else ""
    seasonal = seasonal_event(season, tenant, day)
    surprise = daily_surprise(tenant, day)
    avoid = set(avoid_fingerprints)
    for attempt in range(64):
        rng = _rng("funevent", tenant, day.isoformat(), attempt)
        flavour = _flavour(rng, theme)
        suffix = rng.choice(("Games", "Social", "Hour", "Fair",
                             "Gathering"))
        name = (f"The {flavour['epithet']} {flavour['noun']} "
                f"{suffix}")
        fp = _fingerprint("event", tenant, day.isoformat(), name,
                          flavour["venue"])
        if fp in avoid:
            continue
        activities = tuple(rng.sample(MINI_GAME_KINDS, 3))
        pool_coins = min(MAX_REWARD_COINS * 4,
                         rng.randint(150, 600))
        announcement = (
            f"{seasonal['icon']} {name} at {flavour['venue']}, "
            f"hosted by {flavour['host']}. {seasonal['name']}: "
            f"{seasonal['flavour']}. Today also brings "
            f"{surprise['kind']}. Play: "
            + ", ".join(_KIND_LABEL[a] for a in activities)
            + f". And {flavour['twist']}.")
        return FunEvent(
            id="funevent-" + fp, name=name, tenant=tenant,
            day=day.isoformat(), theme=theme, season=season,
            seasonal=seasonal, surprise=surprise, flavour=flavour,
            activities=activities,
            window_hours=rng.choice((2, 3, 4, 6, 8)),
            reward_pool={"coins": pool_coins,
                         "seasonal_reward": seasonal["reward"],
                         "paid_by": "integrator-ledger",
                         "per_member_cap": MAX_REWARD_COINS},
            announcement=announcement, fingerprint=fp)
    raise RuntimeError("could not generate a novel fun event in "
                       "64 attempts (avoid set too large?)")


# ---------------------------------------------------------------------
# streak celebrations
# ---------------------------------------------------------------------

def streak_progress(streak: int) -> dict[str, Any]:
    """Where a streak stands against the milestone ladder."""
    streak = max(0, int(streak))
    reached = [m for m in STREAK_MILESTONES if streak >= m]
    nxt = next((m for m in STREAK_MILESTONES if streak < m), None)
    prev = reached[-1] if reached else 0
    frac = 1.0 if nxt is None else (streak - prev) / (nxt - prev)
    return {"streak": streak, "is_milestone": streak in _TIERS,
            "tier": _TIERS.get(streak), "last_milestone": prev or None,
            "next_milestone": nxt,
            "days_to_next": (nxt - streak) if nxt else 0,
            "fraction": round(max(0.0, min(1.0, frac)), 4)}


def render_streak_bar(streak: int, width: int = 14) -> dict[str, str]:
    """Unicode progress bar + plain twin (meaning never rides on
    block glyphs alone)."""
    prog = streak_progress(streak)
    width = max(4, int(width))
    filled = round(prog["fraction"] * width)
    bar = "█" * filled + "░" * (width - filled)
    if prog["next_milestone"]:
        plain_text = (f"{prog['streak']} day streak; "
                      f"{prog['days_to_next']} days to the "
                      f"{prog['next_milestone']}-day milestone")
    else:
        plain_text = f"{prog['streak']} day streak; every milestone reached"
    return {"bar": bar, "plain": plain_text,
            "labelled": f"🔥 {bar} {plain_text}"}


_CELEBRATION_LINES = {
    "spark": ("Three days in — a spark is officially a habit.",
              "Day three: the flame noticed you back."),
    "flame": ("A full week of showing up. The flame is yours.",
              "Seven days: this is a rhythm now, not a fluke."),
    "blaze": ("Two weeks blazing. The arena keeps your seat warm.",
              "Fourteen days — consistency with style."),
    "inferno": ("Thirty days. An inferno of showing up.",
                "A month of days, each one chosen. Legendary pace."),
    "comet": ("Sixty days streaking across the sky like a comet.",
              "Two months in orbit and still accelerating."),
    "legend": ("One hundred days. They will tell stories about this.",
               "A century of days. The ledger bows."),
    "mythic": ("Two hundred days — mythic territory, population: you.",
               "200 days. Historians are taking notes."),
    "eternal": ("A full year. Eternal flame, eternal member.",
                "365 days: the calendar itself applauds."),
    "comeback": ("Welcome back — the streak restarts, the legend "
                 "doesn't. Day one of the next run.",
                 "Back in the arena. Absence forgiven, presence "
                 "celebrated."),
    "freeze_save": ("A streak freeze held the flame while life "
                    "happened. The streak lives.",
                    "Freeze deployed, flame intact. That is what "
                    "freezes are for."),
    "daily": ("Checked in. The streak grows another day.",
              "Another day, another brick in the streak."),
}


@dataclass(frozen=True)
class Celebration:
    """A streak celebration spec: copy, tier, confetti/motion/audio
    specs and the next milestone — rendered as a themed card by
    :func:`celebration_card`.  No shame copy exists in this type."""
    kind: str               # tier | comeback | freeze_save | daily
    streak: int
    best: int
    title: str
    message: str
    member: str = ""
    tenant: str = ""
    day: str = ""
    freezes_used: int = 0
    freeze_earned: bool = False
    progress: dict[str, Any] = field(default_factory=dict)
    bar: dict[str, str] = field(default_factory=dict)

    @property
    def icon(self) -> str:
        return icon(_TIER_ICON.get(self.kind, "party"))

    def confetti(self, identity: VisualIdentity | None = None, *,
                 reduced_motion: bool = False) -> dict[str, Any]:
        scale = {"daily": 12, "spark": 30, "comeback": 40,
                 "freeze_save": 24, "flame": 60, "blaze": 90,
                 "inferno": 140, "comet": 180, "legend": 240,
                 "mythic": 300, "eternal": 400}.get(self.kind, 40)
        colours = []
        if identity is not None:
            pal = identity.palette
            colours = [pal.accent, pal.success, pal.warning,
                       pal.muted]
        return {"pieces": 0 if reduced_motion else scale,
                "static": bool(reduced_motion),
                "colours": colours,
                "motion": preset("celebrate",
                                 reduced_motion=reduced_motion
                                 ).to_dict(),
                "kaomoji": kaomoji_for("celebrate", self.streak),
                "audio": audio_cue_spec("celebration", identity)}

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "streak": self.streak,
                "best": self.best, "title": self.title,
                "message": self.message, "member": self.member,
                "tenant": self.tenant, "day": self.day,
                "icon": self.icon,
                "freezes_used": self.freezes_used,
                "freeze_earned": self.freeze_earned,
                "progress": dict(self.progress),
                "bar": dict(self.bar)}


def streak_celebration(streak: int, *, best: int = 0,
                       previous_best: int = 0,
                       freezes_used: int = 0,
                       freeze_earned: bool = False,
                       member: str = "", tenant: str = "",
                       day: date | None = None,
                       daily: bool = False) -> Celebration | None:
    """The celebration for a check-in result, or None for an
    ordinary non-milestone day (unless ``daily=True`` asks for the
    small acknowledgement).  Milestone > freeze-save > comeback >
    daily.  Copy is seeded by (tenant, member, streak, day) so the
    same celebration reads identically on every surface."""
    streak = max(0, int(streak))
    if streak <= 0:
        return None
    day = day or date.today()
    if streak in _TIERS:
        kind = _TIERS[streak]
    elif freezes_used > 0:
        kind = "freeze_save"
    elif streak == 1 and max(previous_best, best) >= 7:
        kind = "comeback"
    elif daily:
        kind = "daily"
    else:
        return None
    rng = _rng("celebrate", tenant, member, streak, day.isoformat())
    message = rng.choice(_CELEBRATION_LINES[kind])
    if freeze_earned and kind != "freeze_save":
        message += " You also earned a streak freeze. 🛡️"
    who = f"{member}, " if member else ""
    title = (f"{streak}-day streak!" if kind not in
             ("comeback", "freeze_save")
             else ("Welcome back!" if kind == "comeback"
                   else "Streak saved!"))
    return Celebration(
        kind=kind, streak=streak, best=max(int(best), streak),
        title=title, message=who + message, member=member,
        tenant=tenant, day=day.isoformat(),
        freezes_used=int(freezes_used),
        freeze_earned=bool(freeze_earned),
        progress=streak_progress(streak),
        bar=render_streak_bar(streak))


# ---------------------------------------------------------------------
# typography: styled headings with plain twins + readability floor
# ---------------------------------------------------------------------

_READABLE_FLOOR = 0.62


def styled_heading(text: str, identity: VisualIdentity, *,
                   font: str | None = None) -> dict[str, Any]:
    """Style a heading in the identity's header font — unless that
    font measures poorly for this actual text, in which case fall
    back (sans_bold, then plain): delight never outranks legibility.
    Protected tokens (commands/mentions/URLs) are never styled, and
    the plain twin always rides along."""
    text = str(text or "")
    chosen = font or identity.header_font
    score = readability(text, chosen)
    fell_back = False
    if score < _READABLE_FLOOR and chosen != "plain":
        for cand in ("sans_bold", "serif_bold", "plain"):
            if readability(text, cand) >= _READABLE_FLOOR or cand == "plain":
                chosen, score, fell_back = cand, readability(text, cand), True
                break
    styled = style_text(text, chosen)
    return {"styled": styled, "plain": text, "font": chosen,
            "requested_font": font or identity.header_font,
            "readability": score, "fell_back": fell_back,
            "inverts_to_plain": plain(styled) == text
            or _normalise(plain(styled)) == _normalise(text)}


# ---------------------------------------------------------------------
# seasonal theme rotation in menus and cards
# ---------------------------------------------------------------------

def _decision(tenant: str, day: date, kw: dict[str, Any]
              ) -> ThemeDecision:
    allowed = {"season", "hemisphere", "climate", "policy",
               "pinned", "tenant_override", "dark", "overrides"}
    return theme_for_day(tenant, day,
                         **{k: v for k, v in kw.items() if k in allowed})


def themed_menu(menu_id: str = "home", tenant: str = "default", *,
                day: date | None = None,
                theme_names: dict[str, Any] | None = None,
                body: str = "", **theme_kw: Any) -> dict[str, Any]:
    """An arena menu wearing today's rotating family.

    Returns the decision, the decorated menu, numbered text, WA and
    TG renders, alt text and the WCAG audit.  Only header/divider/
    body chrome is decorated; action ids, labels, callbacks and
    numbered replies are identical to the unthemed menu."""
    day = day or date.today()
    decision = _decision(tenant, day, theme_kw)
    ident = decision.identity
    fam = theme_family(decision.theme)
    base = build_menu(menu_id, theme_names, body=body)
    heading = styled_heading(base.title or "Arena", ident)
    chrome = (f"({heading['plain']}) · {fam.motif} {fam.display} · "
              f"{decision.season}\n{ident.divider}")
    decorated = Menu(
        id=base.id,
        title=f"{ident.motif} {heading['styled']}",
        body=chrome + (f"\n{body}" if body else ""),
        actions=list(base.actions))
    audit = audit_theme(decision.theme, decision.season, ident.dark,
                        tenant)
    return {
        "menu_id": decorated.id, "tenant": tenant,
        "day": day.isoformat(), "theme": decision.theme,
        "display": fam.display, "season": decision.season,
        "source": decision.source,
        "next_change": (decision.next_change.isoformat()
                        if decision.next_change else None),
        "decision": decision.to_dict(),
        "heading": heading,
        "menu": decorated,
        "text": render_numbered(decorated),
        "whatsapp": render_whatsapp(decorated),
        "telegram": render_telegram(decorated),
        "alt_text": (f"{base.title} menu in the {fam.display} theme "
                     f"({fam.tagline}), {decision.season} season. "
                     f"{len(decorated.actions)} actions: "
                     + ", ".join(a.label for a in decorated.actions)
                     + ". Reply with a number or tap a button."),
        "audit": audit,
    }


def themed_card(card: RichCard, tenant: str = "default", *,
                day: date | None = None,
                reduced_motion: bool = False,
                **theme_kw: Any) -> dict[str, Any]:
    """A rich card wearing today's rotating family: text/HTML/SVG
    renders, media hooks, alt text, heading typography, WCAG +
    text audits.  One card, every fidelity, same meaning."""
    day = day or date.today()
    decision = _decision(tenant, day, theme_kw)
    ident = decision.identity
    fam = theme_family(decision.theme)
    text = card.render_text(ident)
    return {
        "tenant": tenant, "day": day.isoformat(),
        "theme": decision.theme, "display": fam.display,
        "season": decision.season, "source": decision.source,
        "decision": decision.to_dict(),
        "heading": styled_heading(card.title, ident),
        "card": {"kind": card.kind, "title": card.title,
                 "subtitle": card.subtitle,
                 "rows": [list(r) for r in card.rows],
                 "body": card.body, "badge": card.badge,
                 "animation": card.animation},
        "text": text,
        "html": card.render_html(ident),
        "svg": card.render_svg(ident),
        "alt_text": (f"{card.alt_text()} Rendered in the "
                     f"{fam.display} theme, {decision.season} "
                     f"season."),
        "hooks": [{"kind": h.kind, "spec": h.spec,
                   "alt_text": h.alt_text,
                   "department": h.department}
                  for h in card.hooks(ident)],
        "sticker_pack": sticker_pack_spec(ident),
        "motion": preset(card.animation,
                         reduced_motion=reduced_motion).to_dict(),
        "audit": audit_theme(decision.theme, decision.season,
                             ident.dark, tenant),
        "text_audit": audit_text(text).to_dict(),
        "contrast": card.contrast(ident),
    }


def minigame_card(game: MiniGame, *, day: date | None = None,
                  reduced_motion: bool = False,
                  **theme_kw: Any) -> dict[str, Any]:
    """The mini-game as a themed card packet.  Choice buttons carry
    ``arena_minigame_answer <id> <n>`` actions; the answer itself
    never enters the packet."""
    fam = theme_family(game.theme) if game.theme else None
    card = RichCard(
        kind="event", title=game.title,
        subtitle=f"{_KIND_LABEL[game.kind]} · difficulty "
                 f"{game.difficulty}/5 · {game.time_limit_s}s",
        rows=(("Host", game.flavour["host"]),
              ("Venue", game.flavour["venue"]),
              ("Reward", f"{game.reward['coins']} coins (spec)"),
              ("Theme", fam.display if fam else game.theme)),
        body=game.prompt + "\n" + "\n".join(
            f"{i}. {c}" for i, c in enumerate(game.choices, 1)),
        buttons=tuple(
            Button(f"{i}. {c}"[:24],
                   f"arena_minigame_answer {game.id} {i}")
            for i, c in enumerate(game.choices, 1)),
        badge="game", animation="pop")
    theme_kw.setdefault("pinned", game.theme or None)
    theme_kw.setdefault("season", game.season)
    packet = themed_card(card, game.tenant,
                         day=day or date.fromisoformat(game.day),
                         reduced_motion=reduced_motion, **theme_kw)
    packet["game"] = game.to_public_dict()
    return packet


def celebration_card(celebration: Celebration, *,
                     day: date | None = None,
                     reduced_motion: bool = False,
                     **theme_kw: Any) -> dict[str, Any]:
    """The streak celebration as a themed card packet, confetti and
    audio specs included (static/silent under reduced motion)."""
    prog = celebration.progress or streak_progress(celebration.streak)
    rows = [("Streak", f"{celebration.streak} days"),
            ("Best", f"{celebration.best} days")]
    if prog.get("next_milestone"):
        rows.append(("Next milestone",
                     f"{prog['next_milestone']} days "
                     f"({prog['days_to_next']} to go)"))
    card = RichCard(
        kind="celebration", title=celebration.title,
        subtitle=f"{celebration.kind} · {celebration.streak}-day streak",
        rows=tuple(rows),
        body=celebration.message + "\n"
        + (celebration.bar or render_streak_bar(celebration.streak)
           )["labelled"],
        badge=_TIER_ICON.get(celebration.kind, "party"),
        animation="celebrate")
    packet = themed_card(
        card, celebration.tenant or "default",
        day=day or (date.fromisoformat(celebration.day)
                    if celebration.day else None),
        reduced_motion=reduced_motion, **theme_kw)
    packet["celebration"] = celebration.to_dict()
    confetti = celebration.confetti(reduced_motion=reduced_motion)
    pal = packet["decision"]["identity"]["palette"]
    confetti["colours"] = [pal["accent"], pal["success"],
                           pal["warning"], pal["muted"]]
    packet["confetti"] = confetti
    return packet


def event_card(event: FunEvent, *, reduced_motion: bool = False,
               **theme_kw: Any) -> dict[str, Any]:
    card = RichCard(
        kind="event", title=event.name,
        subtitle=f"{event.seasonal['name']} · {event.window_hours}h window",
        rows=(("Venue", event.flavour["venue"]),
              ("Host", event.flavour["host"]),
              ("Play", ", ".join(_KIND_LABEL[a]
                                 for a in event.activities)),
              ("Surprise", event.surprise["kind"])),
        body=event.announcement, badge="party", animation="celebrate")
    theme_kw.setdefault("pinned", event.theme or None)
    theme_kw.setdefault("season", event.season)
    packet = themed_card(card, event.tenant,
                         day=date.fromisoformat(event.day),
                         reduced_motion=reduced_motion, **theme_kw)
    packet["event"] = event.to_dict()
    return packet


# ---------------------------------------------------------------------
# delight integration: one engine, budget + critical-kind laws kept
# ---------------------------------------------------------------------

class ArenaFunEngine:
    """Composes designux ``DelightEngine`` with arena fun.

    Per (tenant, member) ``FunState`` lives in the delight engine
    (streaks/combos/surprise budget/eggs found); this layer adds
    generated games/events, streak celebrations and themed packets.
    State is in-memory here; the integrator persists ``FunState``
    and game records through its own store."""

    def __init__(self, delight: DelightEngine | None = None, *,
                 hemisphere: str = "north",
                 climate: str = "temperate",
                 policy: RotationPolicy | None = None):
        self.delight = delight or DelightEngine()
        self.hemisphere = hemisphere
        self.climate = climate
        self.policy = policy
        self._seen_games: dict[tuple[str, str], list[str]] = {}
        self._seen_events: dict[str, list[str]] = {}

    # -- messages: easter eggs, never on critical kinds -------------
    def check_message(self, tenant: str, member: str, text: str, *,
                      kind: str = "chat",
                      day: date | None = None) -> dict | None:
        if kind in CRITICAL_KINDS:
            return None
        return self.delight.check(tenant, member, text, kind=kind,
                                  day=day)

    def fun_state(self, tenant: str, member: str) -> FunState:
        return self.delight.fun_state(tenant, member)

    # -- check-in: streak touch + celebration + today's game --------
    def checkin(self, tenant: str, member: str, *,
                day: date | None = None, streak: int | None = None,
                best: int = 0, previous_best: int = 0,
                freezes_used: int = 0, freeze_earned: bool = False,
                daily: bool = True) -> dict[str, Any]:
        """Delight-side check-in.  ``streak`` may be the arena
        engine's authoritative streak (money/streak law lives
        there); omitted, the delight ``FunState`` streak is touched
        and used.  Either way the celebration, theme and game agree."""
        day = day or date.today()
        state = self.fun_state(tenant, member)
        touched = state.touch(day)
        effective = int(streak) if streak is not None \
            else int(touched["streak"])
        celebration = streak_celebration(
            effective, best=max(best, effective),
            previous_best=previous_best, freezes_used=freezes_used,
            freeze_earned=freeze_earned, member=member,
            tenant=tenant, day=day, daily=daily)
        game = self.minigame(tenant, member, day=day,
                             streak=effective)
        packet: dict[str, Any] = {
            "tenant": tenant, "member": member,
            "day": day.isoformat(), "streak": effective,
            "combo": touched["combo"],
            "milestone": touched["milestone"],
            "progress": streak_progress(effective),
            "bar": render_streak_bar(effective),
            "celebration": (celebration.to_dict()
                            if celebration else None),
            "game": game.to_public_dict(),
            "theme": self.theme(tenant, day=day).to_dict(),
        }
        if celebration is not None:
            packet["celebration_card"] = celebration_card(
                celebration, day=day, hemisphere=self.hemisphere,
                climate=self.climate, policy=self.policy)
        return packet

    # -- generation with novelty memory ------------------------------
    def minigame(self, tenant: str, member: str = "", *,
                 day: date | None = None, **kw: Any) -> MiniGame:
        key = (tenant, member)
        seen = self._seen_games.setdefault(key, [])
        game = generate_minigame(
            tenant, member, day=day,
            hemisphere=self.hemisphere, climate=self.climate,
            avoid_fingerprints=seen, **kw)
        seen.append(game.fingerprint)
        del seen[:-64]          # bounded novelty memory
        return game

    def fun_event(self, tenant: str, *,
                  day: date | None = None, **kw: Any) -> FunEvent:
        seen = self._seen_events.setdefault(tenant, [])
        event = generate_fun_event(
            tenant, day=day, hemisphere=self.hemisphere,
            climate=self.climate, avoid_fingerprints=seen, **kw)
        seen.append(event.fingerprint)
        del seen[:-64]
        return event

    def theme(self, tenant: str, *, day: date | None = None,
              **kw: Any) -> ThemeDecision:
        kw.setdefault("hemisphere", self.hemisphere)
        kw.setdefault("climate", self.climate)
        kw.setdefault("policy", self.policy)
        return _decision(tenant, day or date.today(), kw)

    def menu(self, menu_id: str, tenant: str, **kw: Any
             ) -> dict[str, Any]:
        kw.setdefault("hemisphere", self.hemisphere)
        kw.setdefault("climate", self.climate)
        kw.setdefault("policy", self.policy)
        return themed_menu(menu_id, tenant, **kw)

    def rotation(self, tenant: str, *, start: date | None = None,
                 days: int = 21) -> list[dict[str, Any]]:
        return [s.to_dict() for s in rotation_schedule(
            tenant, start or date.today(), days, policy=self.policy,
            hemisphere=self.hemisphere, climate=self.climate)]


def daily_delight_packet(tenant: str, member: str = "", *,
                         day: date | None = None,
                         engine: ArenaFunEngine | None = None,
                         streak: int = 0, **theme_kw: Any
                         ) -> dict[str, Any]:
    """Everything fun about today for one member, in one packet:
    theme decision + rotation lookahead, seasonal event, daily
    surprise, generated fun event, mini-game slate, streak progress
    and the themed home menu.  Pure data for any surface."""
    day = day or date.today()
    engine = engine or ArenaFunEngine()
    decision = engine.theme(tenant, day=day, **theme_kw)
    event = engine.fun_event(tenant, day=day)
    games = daily_minigames(tenant, member, day=day, count=3,
                            streak=streak,
                            hemisphere=engine.hemisphere,
                            climate=engine.climate)
    return {
        "tenant": tenant, "member": member, "day": day.isoformat(),
        "theme": decision.to_dict(),
        "rotation": engine.rotation(tenant, start=day, days=21),
        "seasonal_event": seasonal_event(decision.season, tenant, day),
        "daily_surprise": daily_surprise(tenant, day),
        "fun_event": event.to_dict(),
        "fun_event_card": event_card(event),
        "minigames": [g.to_public_dict() for g in games],
        "streak": streak_progress(streak),
        "streak_bar": render_streak_bar(streak),
        "home_menu": engine.menu("home", tenant, day=day, **theme_kw),
        "commands": declared_fun_commands(),
    }


# ---------------------------------------------------------------------
# evaluation: diversity + packet audit (fun is measurable)
# ---------------------------------------------------------------------

def generation_diversity(tenant: str, *, days: int = 30,
                         start: date | None = None) -> dict[str, Any]:
    """Proof of generation over a window: distinct game kinds,
    titles, prompts, event names and themes actually produced.
    A preset system scores near 1; this must not."""
    start = start or date(2026, 1, 5)
    kinds, titles, prompts, events, themes = set(), set(), set(), set(), set()
    for i in range(max(1, int(days))):
        day = start + timedelta(days=i)
        game = generate_minigame(tenant, "diversity", day=day, slot=i)
        kinds.add(game.kind)
        titles.add(game.title)
        prompts.add(game.prompt)
        themes.add(game.theme)
        events.add(generate_fun_event(tenant, day=day).name)
    return {"tenant": tenant, "days": int(days),
            "distinct_kinds": len(kinds), "kinds": sorted(kinds),
            "distinct_titles": len(titles),
            "distinct_prompts": len(prompts),
            "distinct_events": len(events),
            "themes_seen": sorted(themes),
            "all_three_themes": set(THEME_NAMES) <= themes}


def audit_fun_packet(packet: dict[str, Any]) -> dict[str, Any]:
    """Audit a themed menu/card/game packet against the fun laws:
    WCAG audit ok, alt text present, plain twin present, no answer
    leaked into a public game dict, rewards within cap."""
    findings: list[str] = []
    audit = packet.get("audit") or {}
    if audit and not audit.get("ok", False):
        findings.append(f"theme audit failed: {audit.get('findings')}")
    if "alt_text" in packet and not str(packet["alt_text"]).strip():
        findings.append("alt_text empty")
    heading = packet.get("heading") or {}
    if heading and not heading.get("plain"):
        findings.append("heading plain twin missing")
    game = packet.get("game") or {}
    if game:
        if "answer" in game:
            findings.append("answer leaked into public game dict")
        coins = (game.get("reward") or {}).get("coins", 0)
        if coins > MAX_REWARD_COINS:
            findings.append(f"reward {coins} over cap {MAX_REWARD_COINS}")
    return {"ok": not findings, "findings": findings,
            "theme": packet.get("theme"),
            "checks": ["wcag", "alt-text", "plain-twin",
                       "no-answer-leak", "reward-cap"]}
