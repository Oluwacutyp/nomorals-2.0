"""Delight, easter eggs and fun mechanics (Wave 32) — engineered,
not sprinkled: triggers are declared, cooldowns and surprise budgets
keep wonder from becoming spam, critical moments are never
interrupted, and every mechanic is evaluable (see experiment.py).
Devon must actually live: seasonal/daily surprises are generated
from the calendar + tenant seed, not only presets in code."""
from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass, field
from datetime import date

__all__ = ["EasterEgg", "EGGS", "DelightEngine", "FunState",
           "seasonal_event", "daily_surprise", "CRITICAL_KINDS"]

CRITICAL_KINDS = frozenset({"error", "moderation", "payment",
                            "security", "refusal"})


@dataclass(frozen=True)
class EasterEgg:
    name: str
    trigger: str       # regex over the plain message
    response: str
    icon: str = "sparkle"
    cooldown_s: int = 3600
    rarity: float = 1.0   # 0..1 chance when triggered (seeded, honest)


EGGS: tuple[EasterEgg, ...] = (
    EasterEgg("konami", r"↑↑↓↓←→←→|up up down down",
              "30 lives. Use them gloriously.", "game"),
    EasterEgg("coffee", r"\bcoffee\b", "☕ Brewing. Virtual, but heartfelt.",
              "sparkle", rarity=0.5),
    EasterEgg("birthday-song", r"\bhappy birthday\b",
              "🎂 A whole chorus, just for you.", "birthday"),
    EasterEgg("devon-alive", r"\bare you (alive|real)\b",
              "Alive enough to have opinions about fonts.", "heart"),
    EasterEgg("secret-menu", r"\bsecret menu\b",
              "You found it. There is no menu. That was the secret.",
              "gem", cooldown_s=86400),
    EasterEgg("streak-keeper", r"\bstreak\b",
              "The streak lives because you showed up.", "fire", rarity=0.4),
    EasterEgg("lagos-nights", r"\blagos\b",
              "Lagos nights: generator hum, suya smoke, endless gist.",
              "moon", rarity=0.6),
    EasterEgg("torch", r"\bseptorch\b",
              "A torch is just a question that learned to glow.", "bolt",
              rarity=0.6),
)


@dataclass
class FunState:
    """Per (tenant, user) fun mechanics: streaks, combos, surprise
    budget.  Fun rewards showing up; it never punishes absence
    (no streak-shame, no decay threats)."""
    streak_days: int = 0
    last_day: str = ""
    combo: int = 0
    surprises_today: int = 0
    surprise_day: str = ""
    eggs_found: set[str] = field(default_factory=set)

    def touch(self, day: date) -> dict:
        iso = day.isoformat()
        if iso == self.last_day:
            self.combo += 1
            return {"streak": self.streak_days, "combo": self.combo,
                    "milestone": None}
        from datetime import timedelta
        yesterday = (day - timedelta(days=1)).isoformat()
        self.streak_days = self.streak_days + 1 if self.last_day == yesterday else 1
        self.last_day = iso
        self.combo = 1
        milestone = self.streak_days if self.streak_days in (3, 7, 14, 30, 100, 365) else None
        return {"streak": self.streak_days, "combo": self.combo,
                "milestone": milestone}


_SEASONAL = {
    "spring": ("First Bloom Festival", "🌸", "plant something; watch it argue with the sun"),
    "summer": ("Long Light Fair", "☀️", "the day refuses to end; neither do we"),
    "autumn": ("Ember Harvest", "🍂", "gather what the year grew"),
    "winter": ("Frost Lantern Night", "🏮", "small lights, big dark, we win"),
    "rainy": ("First Rain Dance", "🌧️", "the roof becomes a drum"),
    "dry": ("Harmattan Gold Week", "🌾", "dust in the air, gold in the light"),
    "festival": ("Carnival of Small Joys", "🎉", "confetti is a valid strategy"),
    "neutral": ("Signature Day", "✦", "an ordinary day, signed"),
}
_DAILY = ("a tiny quest appears", "a compliment ambush", "a one-minute game",
          "a song for the group mood", "a sticker drop", "a riddle with a prize",
          "a throwback memory", "a micro-celebration for someone quiet")


def seasonal_event(season: str, tenant: str, day: date) -> dict:
    """Generated seasonal event: named from the season, varied by
    tenant+date seed (real generation, deterministic per day)."""
    name, icon, flavour = _SEASONAL.get(season, _SEASONAL["neutral"])
    seed = hashlib.sha256(f"{tenant}\x00{day.isoformat()}".encode()).digest()
    return {"name": name, "icon": icon, "flavour": flavour,
            "season": season, "tenant": tenant,
            "variant": seed[0] % 7 + 1,
            "reward": ("badge", "sticker", "title", "coins")[seed[1] % 4]}


def daily_surprise(tenant: str, day: date) -> dict:
    seed = hashlib.sha256(f"surprise\x00{tenant}\x00{day.isoformat()}".encode()).digest()
    return {"kind": _DAILY[seed[0] % len(_DAILY)], "tenant": tenant,
            "day": day.isoformat(), "rarity": round(seed[1] / 255, 3)}


class DelightEngine:
    """Trigger matching with cooldowns + daily surprise budget.
    In-memory state keyed (tenant, user); a store can persist it."""

    def __init__(self, eggs: tuple[EasterEgg, ...] = EGGS,
                 surprise_budget_per_day: int = 3, clock=time.time):
        self.eggs = eggs
        self.budget = surprise_budget_per_day
        self.clock = clock
        self._last_fired: dict[tuple[str, str, str], float] = {}
        self._fun: dict[tuple[str, str], FunState] = {}

    def fun_state(self, tenant: str, user: str) -> FunState:
        return self._fun.setdefault((tenant, user), FunState())

    def check(self, tenant: str, user: str, text: str, *,
              kind: str = "chat", day: date | None = None) -> dict | None:
        """An easter-egg hit or None.  Critical kinds never delight;
        rarity is seeded per (tenant,user,egg,day) so it is stable
        within a day and honest across days."""
        if kind in CRITICAL_KINDS:
            return None
        day = day or date.today()
        state = self.fun_state(tenant, user)
        if state.surprise_day != day.isoformat():
            state.surprise_day = day.isoformat()
            state.surprises_today = 0
        if state.surprises_today >= self.budget:
            return None
        plain = str(text or "").lower()
        now = self.clock()
        for egg in self.eggs:
            if not re.search(egg.trigger, plain):
                continue
            key = (tenant, user, egg.name)
            if now - self._last_fired.get(key, -1e18) < egg.cooldown_s:
                continue
            roll = hashlib.sha256(
                f"{tenant}\x00{user}\x00{egg.name}\x00{day}".encode()
            ).digest()[0] / 255
            if roll > egg.rarity:
                continue
            self._last_fired[key] = now
            state.surprises_today += 1
            state.eggs_found.add(egg.name)
            return {"egg": egg.name, "response": egg.response,
                    "icon": egg.icon, "found_total": len(state.eggs_found),
                    "budget_left": self.budget - state.surprises_today}
        return None
