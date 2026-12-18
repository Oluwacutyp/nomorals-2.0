"""The ambitious table: long arcs, persistent state, and stakes that
outlive a single game.

* **world** — a continuing town that never ends: the room stays live
  between visits (the bridge resumes it instead of restarting), the
  simulation ticks once per visit, and the town you leave is the town
  you come back to. Quitting settles the town as a completed run —
  prosperity pays out in coins instead of the flat draw crumb.
* **battle_arena** — turn-to-death combat where shop items are real
  gear (the engine consumes them from the player's inventory on close).
* **escape_room** — cooperative puzzles, three strikes per lock, and a
  keycard that opens exactly one of them.
* **political** — three elections, campaign pledges, vetoes, and a
  mayor at the end.
"""
from __future__ import annotations

import random
import re
from typing import Any

from ...core.logging_setup import get_logger
from ...social.chat.design import name as styled_name
from ...social.chat.design import number as styled_number
from ...social.chat.design import story as styled_story
from ..ai import GameMind
from ..combat import skill_power_mult
from ..failures import record_failure
from ..gamemaster import feed
from ..players import Player
from .base import MultiGame, Room, spend_mirrored_item

__all__ = ["AMBITIOUS_GAMES"]

_log = get_logger(__name__)

# ── world: the town's building catalog ──────────────────────────────────────

BUILDINGS: dict[str, dict[str, Any]] = {
    "house": {"cost_g": 10, "cost_f": 0, "cost_t": 0,
              "effect": "+2 max population"},
    "shed": {"cost_g": 8, "cost_f": 4, "cost_t": 1,
             "effect": "+2 food/day"},
    "farm": {"cost_g": 12, "cost_f": 6, "cost_t": 1,
             "effect": "+3 food/day"},
    "market": {"cost_g": 15, "cost_f": 0, "cost_t": 0,
               "effect": "trade price +1"},
    "workshop": {"cost_g": 12, "cost_f": 0, "cost_t": 2,
                 "effect": "+1 tool per craft"},
    "well": {"cost_g": 14, "cost_f": 2, "cost_t": 1,
             "effect": "famine losses halved"},
    "wall": {"cost_g": 18, "cost_f": 0, "cost_t": 2,
             "effect": "raids bounce off"},
    "temple": {"cost_g": 20, "cost_f": 6, "cost_t": 1,
               "effect": "plague keeps its distance"},
    "granary": {"cost_g": 10, "cost_f": 4, "cost_t": 0,
                "effect": "trade price +1"},
    "tradepost": {"cost_g": 25, "cost_f": 0, "cost_t": 2,
                  "effect": "a trade route — auto-sells surplus food daily"},
    "wonder": {"cost_g": 200, "cost_f": 20, "cost_t": 5,
               "effect": "a wonder of the age — renown beyond measure",
               "requires_rank": 5},
}

#: four-season wheel — 10 days each. Farm yield by season.
SEASONS: tuple[str, ...] = ("spring", "summer", "autumn", "winter")
SEASON_DAYS = 10
FARM_YIELD: dict[str, int] = {"spring": 5, "summer": 4,
                              "autumn": 6, "winter": 1}

#: weighted town events — the town has a life of its own. Each tick the
#: table is rolled once; nothing happens most days.
#: Rewards scale with day count so long-term play stays rewarding.
TOWN_EVENTS: tuple[tuple[str, int, str], ...] = (
    # (event, weight, flavor)
    ("rain", 3, "rain soaks the fields — +5 food"),
    ("caravan", 2, "a caravan crosses the gate — +6 gold"),
    ("festival", 2, "the festival brings a stranger — +1 person (−2 food)"),
    ("drought", 2, "the well sputters — −4 food"),
    ("merchant", 1, "a merchant lingers — trade pays +2 for 3 days"),
    ("plague", 1, "a cough moves through the houses"),
    ("raid", 1, "raiders hit the night market"),
    ("goldrush", 1, "prospectors strike a rich vein — +15 gold"),
    ("taxday", 1, "tax collectors make their rounds — +2 gold per 10 people"),
)

#: town ranks — population thresholds the town climbs as it grows.
#: The rank feeds the prosperity score, gates technologies and the
#: wonder, and is announced with fanfare. Eight ranks, hamlet → legend.
TOWN_RANKS: tuple[tuple[int, str, str], ...] = (
    # (population, title, fanfare)
    (8, "hamlet", "a few huts hold together — a hamlet"),
    (20, "village", "the huts are a village now"),
    (40, "town", "the village is a town — the market ring is full"),
    (60, "city", "the town is a city — the walls ring with hammers"),
    (90, "metropolis", "a metropolis — traders come from three lands away"),
    (120, "capital", "the capital — banners fly from every tower"),
    (160, "empire", "an empire in all but name"),
    (220, "legend", "a legend sung by every bard alive"),
)

#: technologies — researched with `research <name>` for gold once the
#: town reaches the required rank. Each one deepens the economy.
TECHS: dict[str, dict[str, Any]] = {
    "irrigation": {"cost_g": 30, "rank": 1,
                   "effect": "+1 food/day per farm"},
    "deep_mining": {"cost_g": 40, "rank": 2,
                    "effect": "+2 gold per mine action"},
    "guilds": {"cost_g": 50, "rank": 3,
               "effect": "+1 gold/day per market"},
    "medicine": {"cost_g": 60, "rank": 3,
                 "effect": "plague immunity, faster growth"},
    "engineering": {"cost_g": 80, "rank": 4,
                    "effect": "building upgrades reach level 5, +1 tool per craft"},
    "astronomy": {"cost_g": 100, "rank": 5,
                  "effect": "golden ages last longer, richer caravans"},
}

#: building upgrade cap — each `upgrade <name>` raises one building
#: type's level, multiplying its effects by (1 + 0.5 × level).
#: Most upgrade levels per building without the engineering tech.
#: Game rule, not a truncation — the default (3) is preserved; set
#: ``NM_GAMES_UPGRADE_MAX=0`` for uncapped upgrades. The live value
#: is env-driven (see :meth:`AmbitiousGame._upgrade_cap`).

#: visitors and dilemmas — they don't resolve immediately. The event
#: sets ``pending_choice`` and the player answers `1` / `2`
#: (or `choose 1`). Other moves still work while a dilemma waits;
#: it expires after 3 days.
#: (name, weight, min_day, prompt, options)
#: each option: (label, effects, result_text). Effects map a resource
#: to a delta (negative = cost, must be affordable) plus special keys:
#: mercenary_days / warded_days / golden_age (timers), quests_done,
#: upgrade:<building> (free upgrade level), quest:<preset>, and the
#: special:<name> hooks handled in code.
CHOICE_EVENTS: tuple = (
    ("refugees", 2, 1,
     "a column of refugees begs at the gate — take them in?",
     (("open the gates (−8 food)",
       {"food": -8, "pop": 3, "happiness": 4, "quests_done": 1},
       "the gates open — new mouths, new hands, new hope."),
      ("turn them away",
       {"happiness": -4},
       "the gates stay shut. the town feels colder."))),
    ("scholar", 2, 20,
     "a traveling scholar offers star-charts and strange tales — host them for a night?",
     (("host them (−6 food)",
       {"food": -6, "gold": 20, "happiness": 4, "quests_done": 1},
       "the scholar pays in star-charts — +20 gold, and stories for the winter."),
      ("send them on",
       {},
       "the scholar bows and walks into the dusk."))),
    ("mercenaries", 2, 15,
     "a sellsword company offers its blades — hire them for 20 days?",
     (("hire them (−25 gold)",
       {"gold": -25, "mercenary_days": 20, "quests_done": 1},
       "the company plants its banner on the wall — raiders will think twice."),
      ("decline",
       {},
       "the captain shrugs and marches on."))),
    ("healer", 1, 10,
     "a healer offers warding herbs against the coughing sickness — buy a stock?",
     (("buy the herbs (−15 gold)",
       {"gold": -15, "warded_days": 20, "happiness": 3},
       "the herbs hang in every doorway — plague will find no purchase here."),
      ("decline",
       {},
       "the healer pockets the herbs and moves on."))),
    ("artisan", 1, 25,
     "a master artisan offers to improve your craft — commission a masterwork?",
     (("commission it (−30 gold)",
       {"gold": -30, "quests_done": 1, "special:artisan": 1},
       ""),  # result names the upgraded building; built at offer time
      ("decline",
       {},
       "the artisan finds richer patrons elsewhere."))),
    ("tax_revolt", 1, 30,
     "grumbling in the market — the taxes bite too hard. ease them, or crack down?",
     (("ease the taxes (−10 gold)",
       {"gold": -10, "happiness": 8},
       "the market breathes again — the grumbling fades."),
      ("crack down (+12 gold)",
       {"gold": 12, "happiness": -6, "pop": -1},
       "the collectors take their due. a family leaves in the night."))),
    ("shrine", 2, 40,
     "a pilgrim begs 12 food for the mountain shrine, within 8 days — accept the quest?",
     (("accept the quest",
       {"quest:shrine": 1},
       "the pilgrim marks your name — lay food on the shrine stones within 8 days (use: tithe)."),
      ("decline",
       {},
       "the pilgrim bows and climbs alone."))),
    ("dragon", 1, 100,
     "a dragon circles the fields — it demands 40 gold tribute, or a fight.",
     (("pay the tribute (−40 gold)",
       {"gold": -40, "happiness": 2},
       "the dragon takes the gold and wheels away. the town exhales."),
      ("fight it!",
       {"special:dragon": 1},
       ""))),  # result computed from the battle
)


def season_of(day: int) -> str:
    return SEASONS[(day - 1) // SEASON_DAYS % len(SEASONS)]


class WorldGame(MultiGame):
    name = "world"
    description = ("a continuing town — seasons, ranks, technologies, "
                   "dilemmas, and it just grows")
    min_players = 1
    max_players = 3
    ai_seats = 0
    move_timeout = 0
    rules = ("Your town, one action at a time: farm (+food, more in "
             "autumn, less in winter), mine (+gold), craft (+tools), "
             "trade (sell food), rest (+people, +happiness, −food), feast "
             "(−food, +happiness), or build "
             "house|shed|farm|market|workshop|well|wall|temple|granary|"
             "tradepost|wonder. upgrade <name> improves a building type, "
             "research <tech> unlocks irrigation, guilds, medicine and "
             "more, tithe feeds an active shrine quest. Visitors bring "
             "dilemmas — answer 1 or 2. Happiness drives productivity "
             "and growth; golden ages double income. Eight ranks, hamlet "
             "to legend. Four seasons turn every 10 days. Leave whenever "
             "— 'retire' ends your run and settles your prosperity in "
             "coins; a City Blueprint (/game shop) builds one building "
             "for free. Across the river, a rival town grows too — "
             "'trade <n>' sells food to it, 'ally' befriends it (better "
             "prices, slower growth), 'rival' declares it a rival "
             "(worse prices, faster growth). Each season the towns are "
             "compared — outshine them and the town rejoices.")

    #: rival towns across the river.
    RIVAL_NAMES = ("Millbrook", "Oakhaven", "Stonebridge", "Ravenford",
                   "Emberfall", "Thistledown")

    def new_state(self, rng: random.Random) -> dict[str, Any]:
        return {"day": 1, "pop": 8, "food": 24, "gold": 12, "tools": 3,
                "buildings": {}, "max_pop": 10, "log": [],
                "merchant_days": 0, "rank": 0,
                # the rival town across the river — it grows every
                # day, and each season the towns are compared.
                "rival": {"name": rng.choice(self.RIVAL_NAMES),
                          "prosperity": 12, "stance": "neutral"},
                # prosperity systems
                "happiness": 60,      # 0–100, drives productivity & growth
                "upgrades": {},       # building -> town-wide upgrade level
                "tech": [],           # researched technologies
                "quests_done": 0,     # resolved dilemmas and quests
                "golden_age": 0,      # days of double income remaining
                "mercenary_days": 0,  # hired raid protection
                "warded_days": 0,     # healer's plague protection
                "vein_days": 0,       # deep-vein mining bonus
                "pending_choice": None,  # dilemma awaiting an answer
                "quest": None,        # active multi-day quest
                "last_golden_age": -1000}

    @staticmethod
    def _norm(s: dict[str, Any]) -> dict[str, Any]:
        """Fill defaults for saves from before the prosperity systems."""
        s.setdefault("happiness", 60)
        s.setdefault("rival", {"name": "Millbrook", "prosperity": 12,
                               "stance": "neutral"})
        s.setdefault("upgrades", {})
        s.setdefault("tech", [])
        s.setdefault("quests_done", 0)
        s.setdefault("golden_age", 0)
        s.setdefault("mercenary_days", 0)
        s.setdefault("warded_days", 0)
        s.setdefault("vein_days", 0)
        s.setdefault("pending_choice", None)
        s.setdefault("quest", None)
        s.setdefault("last_golden_age", -1000)
        if "milestone" in s:  # pre-rank saves
            s["rank"] = max(int(s.pop("milestone")),
                            int(s.get("rank", 0)))
        s.setdefault("rank", 0)
        return s

    def setup(self, room, mind):
        s = self._norm(room.state)
        if s.get("day"):
            return self._report(room)
        return ("your town wakes on day one, in spring — 8 people, 24 "
                "food, 12 gold, 3 tools. farm · mine · craft · trade · "
                "rest · feast · build <name> · upgrade <name> · "
                "research <tech> · tithe. seasons turn, events roll, "
                "visitors bring dilemmas — and the town ticks after you "
                "act.")

    def _max_pop(self, room: Room) -> int:
        return 10 + 2 * room.state["buildings"].get("house", 0)

    def _upgrade_cap(self, room: Room) -> int | None:
        """Most upgrade levels per building; None = uncapped.

        Engineering raises the cap to 5; otherwise the live
        ``NM_GAMES_UPGRADE_MAX`` knob (default 3, 0 = uncapped).
        """
        from ..limits import upgrade_max as _upgrade_max

        s = room.state
        if "engineering" in s.get("tech", []):
            return 5
        cap = _upgrade_max()
        return None if cap == 0 else cap

    def _upgrade_mult(self, room: Room, name: str) -> float:
        """Effect multiplier for a building type: 1 + 0.5 × level."""
        return 1.0 + 0.5 * room.state.get("upgrades", {}).get(name, 0)

    def _prosperity(self, room: Room) -> int:
        """The town's standing, for the seasonal rival comparison."""
        s = room.state
        return (int(s["pop"]) + int(s["gold"]) // 5
                + 2 * sum(int(v) for v in s["buildings"].values())
                + int(s.get("happiness", 60)) // 10)

    def _rival_growth(self, room: Room) -> int:
        """How much the rival town grows per day — stance matters:
        an ally grows slowly, a declared rival grows fast."""
        stance = (room.state.get("rival") or {}).get("stance", "neutral")
        base = 1 + room.state["day"] // 50
        if stance == "ally":
            return max(1, base // 2)
        if stance == "rival":
            return base * 2
        return base

    def _productivity(self, room: Room) -> float:
        """Happiness drives output: 0.75× at 0% → 1.25× at 100%."""
        return 0.75 + room.state.get("happiness", 60) / 200.0

    def _income_mult(self, room: Room) -> float:
        mult = self._productivity(room)
        if room.state.get("golden_age", 0) > 0:
            mult *= 2
        return mult

    def _food_per_day(self, room: Room) -> int:
        s = room.state
        b = s["buildings"]
        base = (2 * b.get("shed", 0) * self._upgrade_mult(room, "shed") +
                3 * b.get("farm", 0) * self._upgrade_mult(room, "farm"))
        if "irrigation" in s.get("tech", []):
            base += 1 * b.get("farm", 0)
        return int(base * self._productivity(room))

    def _gold_per_day(self, room: Room) -> int:
        """Buildings generate gold income — the town earns, not just events."""
        s = room.state
        b = s["buildings"]
        # market: trade hub, granary: surplus sales, workshop: tool sales,
        # temple: donations scale with population
        income = (2 * b.get("market", 0) * self._upgrade_mult(room, "market") +
                  1 * b.get("granary", 0) * self._upgrade_mult(room, "granary") +
                  1 * b.get("workshop", 0) * self._upgrade_mult(room, "workshop"))
        if "guilds" in s.get("tech", []):
            income += 1 * b.get("market", 0)
        # temple donations scale with town size
        if b.get("temple"):
            income += max(1, s["pop"] // 10)
        return int(income * self._income_mult(room))

    def _trade_price(self, room: Room) -> int:
        s = room.state
        return (1 +
                int(s["buildings"].get("market", 0) *
                    self._upgrade_mult(room, "market")) +
                s["buildings"].get("granary", 0) +
                (2 if s["merchant_days"] > 0 else 0))

    def _trade_routes(self, room: Room, events: list[str]) -> None:
        """Each trade post auto-sells surplus food at market price."""
        s = room.state
        posts = s["buildings"].get("tradepost", 0)
        if not posts:
            return
        reserve = s["pop"] * 2 + 5
        surplus = s["food"] - reserve
        if surplus <= 0:
            return
        price = self._trade_price(room)
        sell = min(surplus, 4 * posts)
        s["food"] -= sell
        gain = sell * price
        if s.get("golden_age", 0) > 0:
            gain *= 2
        s["gold"] += gain
        events.append(f"trade routes carry {sell} food downriver — "
                      f"+{gain} gold")

    def _mine_yield(self, room: Room) -> int:
        """Mine scales with progress — deeper shafts, better tools."""
        s = room.state
        day = s["day"]
        # +3 base, +1 per 75 days, +1 per workshop level (better picks)
        y = 3 + day // 75 + s["buildings"].get("workshop", 0)
        if "deep_mining" in s.get("tech", []):
            y += 2
        if s.get("vein_days", 0) > 0:
            y += 3
        return y

    def _check_golden_age(self, room: Room, events: list[str]) -> None:
        """A happy, sizable town can enter a golden age: double income."""
        s = room.state
        if (s.get("golden_age", 0) <= 0 and s["happiness"] >= 75 and
                s["pop"] >= 30 and
                s["day"] - s.get("last_golden_age", -1000) >= 40):
            dur = 7 if "astronomy" in s.get("tech", []) else 5
            s["golden_age"] = dur
            s["last_golden_age"] = s["day"]
            s["happiness"] = min(100, s["happiness"] + 10)
            events.append(f"🌟 GOLDEN AGE — {dur} days of double income! "
                          f"the town rejoices.")

    def _report(self, room: Room) -> str:
        s = self._norm(room.state)
        b = ", ".join(f"{k}×{v}" for k, v in s["buildings"].items()) \
            or "none yet"
        season = season_of(s["day"])
        days_left = SEASON_DAYS - ((s["day"] - 1) % SEASON_DAYS)
        rank_title = TOWN_RANKS[s["rank"]][1]
        lines = [f"day {s['day']} ({season}, {days_left} days in) — "
                 f"{rank_title} · "
                 f"population {s['pop']}/{self._max_pop(room)} · "
                 f"food {s['food']} · gold {s['gold']} · tools "
                 f"{s['tools']} · happiness {s['happiness']}%",
                 f"buildings: {b} · yield: +{self._food_per_day(room)} "
                 f"food/day, +{self._gold_per_day(room)} gold/day · eat "
                 f"1/person/day · farm pays "
                 f"{FARM_YIELD[season]} + farm levels"]
        if s["upgrades"]:
            lines.append("upgrades: " + ", ".join(
                f"{k} lv{v}" for k, v in sorted(s["upgrades"].items())))
        if s["tech"]:
            lines.append("tech: " + ", ".join(s["tech"]))
        if s["golden_age"] > 0:
            lines.append(f"🌟 GOLDEN AGE — double income for "
                         f"{s['golden_age']} more day(s)")
        rival = s.get("rival") or {}
        if rival:
            lines.append(f"🏘️ rival town: {rival.get('name')} — "
                         f"prosperity {rival.get('prosperity')} "
                         f"({rival.get('stance', 'neutral')})")
        if s["merchant_days"] > 0:
            lines.append(f"merchant in town — trade pays +2 for "
                         f"{s['merchant_days']} more day(s)")
        if s["mercenary_days"] > 0:
            lines.append(f"⚔️ sellswords on the wall — "
                         f"{s['mercenary_days']} day(s) of raid cover left")
        if s["warded_days"] > 0:
            lines.append(f"🌿 warding herbs — plague cover for "
                         f"{s['warded_days']} more day(s)")
        q = s.get("quest")
        if q:
            lines.append(f"⛩️ quest: {q['name']} — {q['have']}/{q['need']} "
                         f"food, {q['days_left']} day(s) left (tithe)")
        pc = s.get("pending_choice")
        if pc:
            lines.append(f"⚖️ {pc['prompt']}")
            for i, (label, _e, _r) in enumerate(pc["options"], 1):
                lines.append(f"   {i}. {label}")
            lines.append("   answer with 1 or 2 — the dilemma waits, "
                         "other moves still work")
        for line in s["log"][-4:]:
            lines.append(f"  {line}")
        lines.append("your move: farm · mine · craft · trade · rest · "
                     "feast · build <name> · upgrade <name> · "
                     "research <tech> · tithe")
        return "\n".join(lines)

    def _tick(self, room: Room) -> list[str]:
        s = self._norm(room.state)
        events: list[str] = []
        old_season = season_of(s["day"])
        s["day"] += 1
        # prosperity recognized: golden ages start before income lands
        self._check_golden_age(room, events)
        # daily yields
        s["food"] += self._food_per_day(room)
        gold_income = self._gold_per_day(room)
        if gold_income > 0:
            s["gold"] += gold_income
            events.append(f"the town's enterprises bring +{gold_income} gold")
        # trade routes move surplus food downriver
        self._trade_routes(room, events)
        # the rival town grows every day, and each season the two
        # towns are compared — outshine them and the town rejoices.
        rival = s.setdefault("rival", {"name": "Millbrook",
                                       "prosperity": 12,
                                       "stance": "neutral"})
        rival["prosperity"] = int(rival.get("prosperity", 12)) \
            + self._rival_growth(room)
        # a season turning is a town-wide event
        if season_of(s["day"]) != old_season:
            events.append(f"the season turns — {season_of(s['day'])} "
                          f"arrives.")
            mine = self._prosperity(room)
            theirs = int(rival.get("prosperity", 0))
            if mine > theirs:
                s["happiness"] = min(100, s["happiness"] + 5)
                events.append(f"🏆 your town outshines "
                              f"{rival.get('name')} this season "
                              f"({mine} vs {theirs}) — +5 happiness.")
            elif theirs > mine:
                s["happiness"] = max(0, s["happiness"] - 3)
                events.append(f"{rival.get('name')} outshines your town "
                              f"this season ({theirs} vs {mine}) — "
                              "−3 happiness.")
        # the town's own life: one weighted roll per tick
        self._roll_event(room, events)
        # upkeep: the town eats
        eat = s["pop"]
        s["food"] -= eat
        if s["food"] < 0:
            lost = min(s["pop"] - 1, -s["food"] // 3 + 1)
            if s["buildings"].get("well"):
                lost = max(1, lost // 2)  # the well stretches the food
            s["pop"] = max(1, s["pop"] - lost)
            s["food"] = 0
            s["happiness"] = max(0, s["happiness"] - 10)
            events.append(f"famine — {lost} left the town")
        elif (s["food"] >= s["pop"] * 1.3 and
              s["pop"] < self._max_pop(room) and
              s["happiness"] >= 45 and
              season_of(s["day"]) != "winter"):
            # a miserable town doesn't attract families
            if "medicine" in s["tech"] or s["day"] % 2 == 0:
                s["pop"] += 1
                events.append("a family moved in (+1)")
        # timers tick down
        for key in ("merchant_days", "mercenary_days", "warded_days",
                    "vein_days", "golden_age"):
            if s[key] > 0:
                s[key] -= 1
        # happiness drifts toward contentment (higher with a wonder)
        target = 75 if s["buildings"].get("wonder") else 55
        if s["happiness"] < target:
            s["happiness"] += 1
        elif s["happiness"] > target:
            s["happiness"] -= 1
        # quest progress and expiry
        self._quest_tick(room, events)
        # ranks: the town earns titles
        while (s["rank"] + 1 < len(TOWN_RANKS) and
               s["pop"] >= TOWN_RANKS[s["rank"] + 1][0]):
            s["rank"] += 1
            events.append("🏆 " + TOWN_RANKS[s["rank"]][2])
        # unanswered dilemmas expire
        pc = s.get("pending_choice")
        if pc and s["day"] > pc["expires"]:
            s["pending_choice"] = None
            events.append("the moment passes — the visitors move on.")
        s["log"].extend(events)
        s["log"] = s["log"][-12:]
        return events

    def _quest_tick(self, room: Room, events: list[str]) -> None:
        """Advance the active quest: completion pays, expiry stings."""
        s = room.state
        q = s.get("quest")
        if not q:
            return
        done_msg = self._quest_progress(room)
        if done_msg:
            events.append(done_msg)
            return
        q["days_left"] -= 1
        if q["days_left"] <= 0:
            s["quest"] = None
            s["happiness"] = max(0, s["happiness"] - 4)
            events.append("the shrine's patience runs out — the quest "
                          "fails.")

    def _quest_progress(self, room: Room) -> str | None:
        """Pay out a fulfilled quest. Returns the announcement, or None."""
        s = room.state
        q = s.get("quest")
        if not q or q["have"] < q["need"]:
            return None
        s["gold"] += q["reward_g"]
        s["quests_done"] += 1
        s["happiness"] = min(100, s["happiness"] + 6)
        s["quest"] = None
        return (f"⛩️ the shrine accepts your offering — "
                f"+{q['reward_g']} gold, and the pilgrim's blessing.")

    def _event_table(self, room: Room) -> list[tuple]:
        """The weighted roll table for this tick.

        Entries are (kind, name, weight, flavor). ``simple`` events
        resolve immediately; ``choice`` events set a pending dilemma.
        Seasonal, progress, and mood gates keep the town's life fresh
        from day 1 to day 1000.
        """
        s = room.state
        day = s["day"]
        season = season_of(day)
        table = [("simple", name, w, flavor)
                 for name, w, flavor in TOWN_EVENTS]
        table.append(("simple", "storm", 2, ""))
        table.append(("simple", "bountiful", 2, ""))
        if season == "autumn":
            table.append(("simple", "harvest_moon", 2, ""))
        if day >= 60:
            table.append(("simple", "deep_vein", 1, ""))
        if day >= 40:
            table.append(("simple", "flood", 1, ""))
        if day >= 50:
            table.append(("simple", "earthquake", 1, ""))
        if season == "summer":
            # droughts bite harder in summer: double the weight
            table = [e for e in table if e[1] != "drought"] + \
                [("simple", "drought", 4,
                  "the summer heat cracks the fields — −4 food")]
        if not s.get("pending_choice"):
            # one dilemma at a time
            for name, weight, min_day, *_ in CHOICE_EVENTS:
                if day < min_day:
                    continue
                if name == "tax_revolt" and s["happiness"] >= 50:
                    continue  # content towns don't revolt
                table.append(("choice", name, weight, ""))
        return table

    def _roll_event(self, room: Room, events: list[str]) -> None:
        s = room.state
        rng = room.rng()
        table = self._event_table(room)
        total_w = sum(w for _, _, w, _ in table)
        roll = rng.randrange(total_w)
        pick = None
        for kind, name, w, flavor in table:
            roll -= w
            if roll < 0:
                pick = (kind, name, flavor)
                break
        if pick is None:
            return
        kind, name, flavor = pick
        if kind == "choice":
            self._offer_choice(room, name, events)
            return
        self._apply_simple_event(room, rng, name, flavor, events)

    def _apply_simple_event(self, room: Room, rng: random.Random,
                            name: str, flavor: str,
                            events: list[str]) -> None:
        s = room.state
        b = s["buildings"]
        # event rewards scale with progress (day // 50 bonus)
        progress_bonus = s["day"] // 50
        if name == "rain":
            s["food"] += 5
        elif name == "caravan":
            gain = 6 + progress_bonus * 2
            if "astronomy" in s.get("tech", []):
                gain += 4
            s["gold"] += gain
            flavor = f"a caravan crosses the gate — +{gain} gold"
        elif name == "festival":
            s["happiness"] = min(100, s["happiness"] + 5)
            if s["pop"] < self._max_pop(room) and s["food"] >= 2:
                s["pop"] += 1
                s["food"] -= 2
            else:
                gain = 2 + progress_bonus
                s["gold"] += gain
                flavor = f"the festival passes — +{gain} gold"
        elif name == "goldrush":
            gain = 15 + progress_bonus * 3
            s["gold"] += gain
            flavor = f"prospectors strike a rich vein — +{gain} gold"
        elif name == "taxday":
            gain = max(2, (s["pop"] // 10) * 2 + progress_bonus)
            s["gold"] += gain
            s["happiness"] = max(0, s["happiness"] - 3)
            flavor = f"tax collectors make their rounds — +{gain} gold"
        elif name == "drought":
            s["food"] = max(0, s["food"] - 4)
        elif name == "merchant":
            s["merchant_days"] = 3
        elif name == "plague":
            if b.get("temple") or "medicine" in s.get("tech", []):
                events.append("the plague comes — and the town's wards "
                              "keep it at the gate.")
                return
            if s["warded_days"] > 0:
                events.append("the plague comes — the healer's herbs "
                              "turn it aside.")
                return
            lost = min(2, s["pop"] - 1)
            s["happiness"] = max(0, s["happiness"] - 8)
            if lost > 0:
                s["pop"] -= lost
                events.append(f"the plague takes {lost}.")
                return
        elif name == "raid":
            if s["mercenary_days"] > 0:
                events.append("raiders try the gate — the hired swords "
                              "send them running.")
                return
            if b.get("wall"):
                s["happiness"] = max(0, s["happiness"] - 2)
                events.append("raiders try the wall — and bounce off.")
                return
            lost = min(6, s["gold"])
            s["gold"] -= lost
            s["happiness"] = max(0, s["happiness"] - 5)
            flavor = f"raiders take {lost} gold"
        elif name == "storm":
            loss = 1 if b.get("workshop") else 2
            s["tools"] = max(0, s["tools"] - loss)
            flavor = f"a storm tears through the yards — −{loss} tools"
        elif name == "bountiful":
            gain = 4 + progress_bonus
            s["food"] += 8
            s["gold"] += gain
            flavor = f"a bountiful stretch — +8 food, +{gain} gold"
        elif name == "harvest_moon":
            s["food"] += 10
            flavor = "the harvest moon hangs huge — +10 food"
        elif name == "deep_vein":
            s["vein_days"] = 5
            flavor = "the miners hit a deep vein — mining pays +3 for 5 days"
        elif name == "flood":
            loss = 4 if b.get("well") else 8
            s["food"] = max(0, s["food"] - loss)
            flavor = f"the river floods — −{loss} food"
        elif name == "earthquake":
            if "engineering" in s.get("tech", []) or \
                    b.get("wall", 0) >= 2:
                events.append("the earth shakes — the engineered "
                              "foundations hold. nothing falls.")
                return
            victims = [k for k, v in b.items() if v > 0 and k != "wonder"]
            if victims:
                fallen = rng.choice(victims)
                b[fallen] -= 1
                if b[fallen] <= 0:
                    del b[fallen]
                events.append(f"the earth shakes — a {fallen} collapses!")
                return
            events.append("the earth shakes — but there's little to break.")
            return
        events.append(flavor)

    # ── dilemmas: visitors with choices ──────────────────────────────────
    def _offer_choice(self, room: Room, name: str,
                      events: list[str]) -> None:
        s = room.state
        for cname, _w, _md, prompt, options in CHOICE_EVENTS:
            if cname == name:
                break
        else:
            return
        if name == "artisan":
            options = self._artisan_options(room, options)
        s["pending_choice"] = {"name": name, "prompt": prompt,
                               "options": options,
                               "expires": s["day"] + 3}
        events.append(f"⚖️ {prompt} (answer 1 or 2)")

    def _artisan_options(self, room: Room, options: tuple) -> tuple:
        """Bake the concrete masterwork into the artisan's offer."""
        s = room.state
        owned = [(k, v) for k, v in s["buildings"].items()
                 if v > 0 and k != "wonder"]
        if not owned:
            return options
        name = max(owned, key=lambda kv: kv[1])[0]
        _label, _effects, _result = options[0]
        effects = {"gold": -30, "quests_done": 1, f"upgrade:{name}": 1}
        result = (f"the artisan's masterwork raises your {name}s a full "
                  f"level.")
        return ((f"commission it (−30 gold, {name} +1 level)",
                 effects, result), options[1])

    def _resolve_choice(self, room: Room, idx: int) -> str:
        s = room.state
        pc = s.get("pending_choice")
        if pc is None or idx >= len(pc["options"]):
            return "the moment has passed."
        if pc["name"] == "dragon" and idx == 1:
            return self._dragon_fight(room)
        label, effects, result = pc["options"][idx]
        problem = self._can_afford(room, effects)
        if problem:
            return f"you can't — {problem}."
        self._apply_effects(room, effects)
        s["pending_choice"] = None
        return f"⚖️ {result}"

    def _dragon_fight(self, room: Room) -> str:
        s = room.state
        s["pending_choice"] = None
        if s["buildings"].get("wall", 0) >= 2 or s["mercenary_days"] > 0:
            s["gold"] += 80
            s["quests_done"] += 1
            s["happiness"] = min(100, s["happiness"] + 6)
            return ("⚖️ the town fights as one — ballistae on the wall, "
                    "sellswords in the square — and the dragon falls! "
                    "its hoard: +80 gold.")
        lost_g = min(30, s["gold"])
        s["gold"] -= lost_g
        s["pop"] = max(1, s["pop"] - 4)
        s["happiness"] = max(0, s["happiness"] - 8)
        return ("⚖️ the dragon is stronger — it takes "
                f"{lost_g} gold and 4 souls before it tires of the game.")

    def _can_afford(self, room: Room, effects: dict[str, Any]) -> str | None:
        """None if the choice's costs are affordable, else a reason."""
        s = room.state
        if effects.get("food", 0) < 0 and s["food"] < -effects["food"]:
            return "not enough food"
        if effects.get("gold", 0) < 0 and s["gold"] < -effects["gold"]:
            return "not enough gold"
        if effects.get("pop", 0) < 0 and s["pop"] + effects["pop"] < 1:
            return "too few people left"
        return None

    def _apply_effects(self, room: Room, effects: dict[str, Any]) -> None:
        s = room.state
        for key, val in effects.items():
            if key == "food":
                s["food"] = max(0, s["food"] + int(val))
            elif key == "gold":
                s["gold"] = max(0, s["gold"] + int(val))
            elif key == "pop":
                s["pop"] = max(1, min(self._max_pop(room),
                                      s["pop"] + int(val)))
            elif key == "happiness":
                s["happiness"] = max(0, min(100, s["happiness"] + int(val)))
            elif key == "quests_done":
                s["quests_done"] = max(0, s["quests_done"] + int(val))
            elif key in ("mercenary_days", "warded_days", "golden_age"):
                s[key] = max(0, s[key] + int(val))
            elif key.startswith("upgrade:"):
                name = key.split(":", 1)[1]
                cap = self._upgrade_cap(room)
                new_level = int(s["upgrades"].get(name, 0)) + int(val)
                s["upgrades"][name] = (new_level if cap is None
                                       else min(cap, new_level))
            elif key == "quest:shrine":
                s["quest"] = {"name": "offering for the mountain shrine",
                              "need": 12, "have": 0, "days_left": 8,
                              "reward_g": 50}
            # special:artisan is baked into concrete upgrade: effects at
            # offer time; special:dragon resolves in _dragon_fight.

    def describe_options(self, room) -> list[str]:
        return ["farm", "mine", "craft", "trade", "rest", "feast",
                "retire"]

    def on_move(self, room, player, text, mind):
        s = self._norm(room.state)
        t = text.strip().lower()
        out: list[str] = []
        if t == "retire":
            # the run ends by play — the town closes its gates and
            # the prosperity settles (finish_won already pays a win).
            s["retired"] = True
            return [f"🏁 {player.name} retires the town — the gates "
                    "close on a finished run.",
                    self._report(room)]
        # a waiting dilemma: 1 / 2 (or `choose 1`) answers it; anything
        # else plays on and the dilemma keeps waiting (3 days)
        pc = s.get("pending_choice")
        if pc:
            m = re.fullmatch(r"(?:choose\s+)?([12])", t)
            if m:
                out.append(self._resolve_choice(room, int(m.group(1)) - 1))
                out.extend(self._tick(room))
                out.append(self._report(room))
                return out
        if t == "farm":
            gain = (FARM_YIELD[season_of(s["day"])] +
                    s["buildings"].get("farm", 0))
            s["food"] += gain
            out.append(f"the {season_of(s['day'])} fields give +{gain} "
                       "food.")
        elif t == "mine":
            gain = self._mine_yield(room)
            s["gold"] += gain
            out.append(f"the mine gives +{gain} gold.")
        elif t == "craft":
            bonus = s["buildings"].get("workshop", 0)
            if "engineering" in s["tech"]:
                bonus += 1
            if s["gold"] >= 2 and s["tools"] < 12:
                s["gold"] -= 2
                s["tools"] += 1 + bonus
                out.append(f"the forge makes +{1 + bonus} tool(s) (−2g).")
            else:
                out.append("crafting needs 2 gold and room in the "
                           "tool shed (12 max).")
        elif t.startswith("trade"):
            # 'trade <n>' sells n food to the rival town; plain
            # 'trade' sells to the market as before. Stance moves
            # the price: an ally pays +1, a rival −1 (min 1).
            rival = s.setdefault("rival", {"name": "Millbrook",
                                           "prosperity": 12,
                                           "stance": "neutral"})
            stance = rival.get("stance", "neutral")
            bonus = 1 if stance == "ally" else (-1 if stance == "rival" else 0)
            parts = t.split()
            if len(parts) == 2 and parts[1].isdigit():
                n = int(parts[1])
                if n <= 0:
                    out.append("sell how much food to the rival?")
                elif s["food"] < n:
                    out.append(f"you only have {s['food']} food.")
                else:
                    price = max(1, self._trade_price(room) + bonus)
                    s["food"] -= n
                    s["gold"] += n * price
                    out.append(f"you sell {n} food to "
                               f"{rival.get('name')} for +{n * price}g "
                               f"({price}g each).")
            elif s["food"] >= 5:
                price = self._trade_price(room)
                sold = min(10, s["food"] - 2)
                s["food"] -= sold
                s["gold"] += sold * price
                note = " (merchant paying well)" if s["merchant_days"] > 0 else ""
                out.append(f"the 🪙 {price}/food market takes {sold} food "
                           f"for +{sold * price}g{note}.")
            else:
                out.append("the market wants 5+ food on the table.")
        elif t == "ally":
            rival = s.setdefault("rival", {"name": "Millbrook",
                                           "prosperity": 12,
                                           "stance": "neutral"})
            rival["stance"] = "ally"
            out.append(f"you send envoys to {rival.get('name')} — allies "
                       "now. They pay +1 per food and grow slower.")
        elif t == "rival":
            rival = s.setdefault("rival", {"name": "Millbrook",
                                           "prosperity": 12,
                                           "stance": "neutral"})
            rival["stance"] = "rival"
            out.append(f"you declare {rival.get('name')} a rival — they "
                       "pay −1 per food and grow twice as fast. Beat "
                       "them at the season turn and the town rejoices.")
        elif t == "rest":
            if s["food"] >= 2 and s["pop"] < self._max_pop(room):
                s["food"] -= 2
                s["pop"] += 1
                s["happiness"] = min(100, s["happiness"] + 2)
                out.append("the doors are open — +1 person, +2 happiness "
                           "(−2 food).")
            elif s["pop"] >= self._max_pop(room):
                out.append("the town is full — build a house first.")
            else:
                out.append("resting costs 2 food you don't have.")
        elif t == "feast":
            if s["food"] >= 12:
                s["food"] -= 10
                s["happiness"] = min(100, s["happiness"] + 8)
                out.append("a feast under the lanterns — +8 happiness "
                           "(−10 food).")
            else:
                out.append("a feast needs 12 food on the table.")
        elif t == "tithe":
            q = s.get("quest")
            if not q:
                out.append("no quest waits for an offering.")
            elif s["food"] >= 6:
                s["food"] -= 6
                q["have"] += 6
                out.append(f"you lay 6 food on the shrine stones "
                           f"({q['have']}/{q['need']}).")
                done = self._quest_progress(room)
                if done:
                    out.append(done)
            else:
                out.append("a tithe needs 6 food to spare.")
        elif t.startswith("upgrade "):
            name = t[8:].strip()
            spec = BUILDINGS.get(name)
            count = s["buildings"].get(name, 0)
            if spec is None or count == 0:
                out.append("upgradeable: " +
                           ", ".join(k for k, v in s["buildings"].items()
                                     if v > 0) or "build something first.")
            else:
                level = s["upgrades"].get(name, 0)
                cap = self._upgrade_cap(room)
                if cap is not None and level >= cap:
                    out.append(f"{name} is at max level ({cap}).")
                else:
                    cost_g = spec["cost_g"] * (level + 1)
                    cost_t = spec["cost_t"] + level
                    if s["gold"] >= cost_g and s["tools"] >= cost_t:
                        s["gold"] -= cost_g
                        s["tools"] -= cost_t
                        s["upgrades"][name] = level + 1
                        mult = 1 + 0.5 * (level + 1)
                        out.append(f"{name} rises to level {level + 1} — "
                                   f"effects ×{mult:g} "
                                   f"(−{cost_g}g, −{cost_t}t).")
                    else:
                        out.append(f"upgrading {name} needs {cost_g}g, "
                                   f"{cost_t}t.")
        elif t.startswith("research "):
            name = t[9:].strip()
            spec = TECHS.get(name)
            if spec is None:
                out.append("researchable: " + ", ".join(TECHS) + ".")
            elif name in s["tech"]:
                out.append(f"{name} is already researched.")
            elif s["rank"] < spec["rank"]:
                need = TOWN_RANKS[spec["rank"]][1]
                out.append(f"{name} needs a {need} — grow the town first.")
            elif s["gold"] >= spec["cost_g"]:
                s["gold"] -= spec["cost_g"]
                s["tech"].append(name)
                out.append(f"📚 {name} researched — {spec['effect']}.")
            else:
                out.append(f"{name} needs {spec['cost_g']}g.")
        elif t.startswith("build "):
            # 'build <name> free' spends a City Blueprint for a free
            # build — explicit, so a 400-coin blueprint is never
            # burned silently on a cheap shed by a plain 'build'.
            raw = t[6:].strip()
            use_blueprint = raw.endswith(" free") or \
                raw.endswith(" blueprint")
            if use_blueprint:
                raw = raw.rsplit(" ", 1)[0].strip()
            name = raw
            spec = BUILDINGS.get(name)
            if spec is None:
                out.append("buildable: " + ", ".join(BUILDINGS) + ".")
            elif spec.get("requires_rank", 0) > s["rank"]:
                need = TOWN_RANKS[spec["requires_rank"]][1]
                out.append(f"a {name} needs a {need} — grow the town first.")
            elif use_blueprint and not spend_mirrored_item(
                    room, player, "blueprint"):
                out.append("no City Blueprint — buy one with "
                           "'/game shop buy blueprint' (🪙 400).")
            elif use_blueprint:
                # City Blueprint: one building free, no resources.
                s["buildings"][name] = \
                    int(s["buildings"].get(name, 0)) + 1
                if name == "wonder":
                    s["happiness"] = min(100, s["happiness"] + 15)
                    out.append("a WONDER rises over the town — the age "
                               "will remember this. +15 happiness. "
                               "(📐 City Blueprint spent — free build.)")
                else:
                    out.append(f"a {name} rises — {spec['effect']}. "
                               "(📐 City Blueprint spent — free build.)")
            elif s["gold"] >= spec["cost_g"] and s["food"] >= spec["cost_f"] \
                    and s["tools"] >= spec["cost_t"]:
                s["gold"] -= spec["cost_g"]
                s["food"] -= spec["cost_f"]
                s["tools"] -= spec["cost_t"]
                s["buildings"][name] = \
                    int(s["buildings"].get(name, 0)) + 1
                if name == "wonder":
                    s["happiness"] = min(100, s["happiness"] + 15)
                    out.append("a WONDER rises over the town — the age "
                               "will remember this. +15 happiness.")
                else:
                    out.append(f"a {name} rises — {spec['effect']}.")
            else:
                out.append(f"a {name} needs {spec['cost_g']}g, "
                           f"{spec['cost_f']}f, {spec['cost_t']}t — or a "
                           f"City Blueprint: 'build {name} free'.")
        else:
            out.append("farm · mine · craft · trade · rest · feast · "
                       "build <name> · upgrade <name> · research <tech> · "
                       "tithe · retire.")
        out.extend(self._tick(room))
        out.append(self._report(room))
        return out

    def ai_turn(self, room, mind):
        return []

    def is_over(self, room):
        # the town ends when its mayor retires it — never by the
        # clock alone, so an open town never blocks the chat's one
        # game slot without a way out.
        return bool(room.state.get("retired", False))

    def finish_won(self, room, player):
        """Leaving the town settles it as a completed run — a win.

        A never-ending game has no final victor; the prosperity the
        town reached is the result, and it pays like one.
        """
        return True

    def winner(self, room):
        """The retiring mayor is the victor of a finished run — the
        name the leaderboard and the season board record. Before
        retirement there is no victor yet (the town is still going),
        so this returns None and the settle treats the run as open.
        """
        if not room.state.get("retired", False):
            return None
        humans = [p for p in room.players if not p.is_ai]
        return humans[0] if humans else "all"

    def coin_payout(self, room, player, won, score, difficulty,
                    streak_after):
        """Prosperity settlement: base win pay plus an *uncapped* share
        of the town's score — a 360-day thriving town pays hundreds,
        not the flat draw crumb."""
        from ..economy import GameEconomy
        base = 40
        prosperity = max(0, int(score)) // 10
        mult = GameEconomy.DIFFICULTY_COIN_MULT.get(
            str(difficulty or "normal").strip().lower(), 1.0)
        subtotal = int(round((base + prosperity) * mult))
        streak_bonus = GameEconomy.streak_bonus(streak_after)
        total = subtotal + streak_bonus
        parts = [f"town settled {base}", f"prosperity +{prosperity}",
                 f"x{mult:g} {difficulty}"]
        if streak_bonus:
            parts.append(f"streak +{streak_bonus}")
        return total, " + ".join(parts)

    def final_message(self, room, mind):
        s = self._norm(room.state)
        title = TOWN_RANKS[s["rank"]][1]
        n_buildings = sum(s["buildings"].values())
        return (f"🏁 the {title} closes its gates after {s['day']} days — "
                f"population {s['pop']}, {n_buildings} buildings, "
                f"{len(s['tech'])} technologies, {s['quests_done']} "
                f"quests completed. final prosperity score: "
                f"{self.score(room, None)}.")

    def score(self, room, player):
        """Prosperity score: days, people, buildings, stockpiles, rank,
        technologies, quests, and upgrades all count. A 360-day
        thriving town scores in the thousands."""
        s = self._norm(room.state)
        return (s["day"] * 2 +
                s["pop"] * 3 +
                sum(s["buildings"].values()) * 5 +
                s["gold"] // 10 +
                s["food"] // 20 +
                s["rank"] * 25 +
                len(s["tech"]) * 30 +
                s["quests_done"] * 15 +
                sum(s["upgrades"].values()) * 10)


# ── battle arena ─────────────────────────────────────────────────────────────

class BattleArenaGame(MultiGame):
    name = "arena"
    description = "turn-to-death combat — shop gear is real equipment"
    min_players = 1
    max_players = 1
    ai_seats = 1
    move_timeout = 120  # §34 turn clock: the clock starts at
    # advance_turn — before the reply is even sent, let alone read —
    # so a human reading a long arena board needs the longer clock
    # (matches PoliticalGame's 120). A player who just moved is
    # never stalled for that turn (the engine re-validates the
    # deadline at _handle_timeout), but the clock itself must
    # leave room for the round trip.
    #: the DM narrates the kill
    dm_finale = True
    rules = ("You vs the house: 50 HP each (your level adds more). attack (deal atk − their "
             "defense, 10% crits double it), focus (next hit +50%, "
             "costs your turn), fury (two 80% attacks, 2-turn cooldown), "
             "defend (halve the next hit), potion (+30 HP), skill <name> "
             "(martial arts you learned with /skill — each has its own "
             "cooldown), or equip "
             "shop gear — /game shop buys real swords & armor with "
             "durability that wears down and can be repaired. "
             "Matching gear sets unlock combo attacks. "
             "Winning earns XP — level up for +max HP, +atk, +def. "
             "The house ranks up with you, E-rank to S-rank: higher ranks "
             "hit harder and fight smarter. "
             "Every fight spawns a fresh named hunter with their own "
             "rolled weapons, armor (better grades at higher ranks), "
             "martial-arts skills, and potions — D-rank and up cast "
             "techniques back at you. "
             "⚡ power rates both fighters (HP + attack×10 + defense×10 + "
             "skills): if the foe out-powers you, the win pays an upset "
             "bonus on top of the rank-scaled XP. "
             "First to 0 HP loses.")

    def new_state(self, rng: random.Random) -> dict[str, Any]:
        def fighter():
            return {"hp": 50, "max_hp": 50, "atk": 10, "def": 5,
                    "potions": 1, "defending": False, "shield": False,
                    "focused": False, "fury_cd": 0,
                    "combo_every": 0, "combo_count": 0, "combo_name": ""}
        return {"you": fighter(), "house": fighter(),
                "done": False, "consumed": {}, "gear_wear": {},
                "combo_triggers": 0,
                "dmg_dealt": 0,          # HP the player has taken off the house (the score)
                "gear_base": {"atk": 10, "def": 5}, "set_bonus": None,
                # ── achievement tracking ──
                "turns": 0,              # player turns taken
                "used_basic_attack": False,
                "dual_casts": 0,         # successful dual-casts
                "dual_lowest_odds": 1.0,  # lowest success chance attempted
                "mana_hit_zero": False,
                # ── fight-pattern record (the analysis reads these) ──
                "dodges_you": 0,         # house swings that missed you
                "dodges_house": 0,       # your swings the house dodged
                "skills_used": {},       # skill slug → times cast
                "combos_used": {},       # combo name → times landed
                "underdog_wins": 0}  # (persisted per player elsewhere)

    def setup(self, room, mind):
        s = room.state
        self._apply_progression(room)
        # full refold at setup: progression → loadout → skills →
        # stats, ending at full HP (preserve_hp=False).
        self._refold_fighter(room, preserve_hp=False)
        self._spawn_enemy(room, getattr(mind, "rng", None))
        # power is finalized once both fighters are fully kitted
        try:
            from ..power import power_bar
            power_line = (f"\n⚡ power {s['player_power']} "
                          f"{power_bar(s['player_power'], s.get('house_power', 1))} "
                          f"vs {s.get('house_power', '?')}")
        except Exception:  # noqa: BLE001
            power_line = ""
        gear_note = self._gear_note(room)
        skill_note = self._skill_note(room)
        prog = self._prog_bonus(room)
        lvl_note = (f"level {prog['level']} — +{prog['max_hp']} HP, "
                    f"+{prog['atk']} atk, +{prog['def']} def. "
                    if prog["level"] > 1 else "")
        rank = s.get("house_rank", "E")
        foe = s.get("house_name", "a hunter")
        foe_gear = self._house_gear_note(room)
        foe_skills = s.get("house_skills", {})
        # level-up points the engine's safety net topped up at this
        # battle's start (M-2): announced here, never silent. The
        # wording follows the player's level-up mode.
        topup_note = ""
        for p in room.humans:
            top = (s.get("level_topup") or {}).get(p.key) or {}
            if not top or not int(top.get("points") or 0):
                continue
            pts = int(top["points"])
            spent = top.get("spent") or {}
            if spent:
                bits = ", ".join(f"+{v} {k}" for k, v in spent.items())
                topup_note = (f"📊 level-up top-up: +{pts} points "
                              f"auto-spent ({bits}). ")
            elif top.get("mode") == "prompt":
                topup_note = (f"📊 level-up top-up: +{pts} points — "
                              f"choose where they go: /stats strength · "
                              f"/stats stamina · /stats mana · "
                              f"/stats intelligence. ")
            else:
                topup_note = (f"📊 level-up top-up: +{pts} attribute "
                              f"points banked — spend with /stats. ")
            break
        myth_foe = bool(s.get("myth_foe"))
        difficulty = str(s.get("difficulty") or "normal")
        try:
            from ..enemies import DIFFICULTY_BLURB
            diff_note = DIFFICULTY_BLURB.get(difficulty, "")
        except Exception:  # noqa: BLE001
            diff_note = ""
        foe_line = (f"a {rank}-rank hunter, {foe}, blocks your path."
                    + (f" 🎯 {difficulty} — {diff_note}"
                       if difficulty != "normal" and diff_note else "")
                    + (" 👹 a MYTH-FOE — they rose to kill a legend."
                       if myth_foe else "")
                    + (" 👑 this week's world boss — the same beast the "
                       "raid hunts."
                       if s.get("weekly_boss") else "")
                    + (f" {foe_gear}" if foe_gear else "")
                    + (f" they know {len(foe_skills)} "
                       f"{'skill' if len(foe_skills) == 1 else 'skills'}."
                       if foe_skills else ""))
        # the champion's entrance: the earned title BOLD on its own
        # line, the name directly under it, both centered — never
        # "Title Name" as one plain string — and what the equipped
        # title does, right under the block. The session title is
        # the active one, so the line reads live.
        from ..titles import title_block, title_effect_line
        who_block = ""
        fx_line = ""
        for p in room.humans:
            title = s.get("titles", {}).get(p.key, "")
            pname = getattr(p, "name", "") or "you"
            who_block = title_block(title, pname)
            fx_line = title_effect_line(title, live=True)
            break
        return ("⚔️ battle arena — the champion enters:\n"
                + (who_block + "\n" if who_block else "")
                + (fx_line + "\n" if fx_line else "")
                + f"{s['you']['max_hp']} HP, {s['you']['atk']} atk, "
                f"{s['you']['def']} def, 1 potion.\n"
                + (lvl_note if lvl_note else "")
                + (topup_note if topup_note else "")
                + (skill_note + "\n" if skill_note else "")
                + foe_line + "\n"
                + "attack · focus · fury · defend · potion · "
                "skill <name> · item <gear|potion|shield>\n"
                + (gear_note + "\n" if gear_note else "")
                + power_line
                + ("\n" if power_line else "")
                + "the house is already warming up.")

    def _house_gear_note(self, room) -> str:
        """One-liner describing the enemy's rolled gear."""
        gear = room.state.get("house_gear", {})
        bits = []
        weapon = gear.get("weapon") or {}
        armor = gear.get("armor") or {}
        if weapon.get("name"):
            bits.append(weapon["name"])
        if armor.get("name"):
            bits.append(armor["name"])
        note = ""
        if bits:
            note = "wielding " + " and ".join(bits) + "."
        if room.state.get("house_set_bonus"):
            note += f" ✨ {room.state['house_set_bonus']} set bonus!"
        return note

    # ── progression ──────────────────────────────────────────────────────────
    #: Solo-Leveling-style hunter ranks for the house AI. Higher player
    #: level → higher rank → the house mirrors a bigger share of the
    #: player's progression bonus, gains flat rank stats, and fights with
    #: a higher combat skill (see GameMind.combat_move).
    #: (rank, min_player_level, bonus_share, flat_hp, flat_atk, flat_def)
    HUNTER_RANKS: tuple = (
        ("E", 1, 0.40, 0, 0, 0),
        ("D", 3, 0.50, 4, 1, 0),
        ("C", 5, 0.60, 8, 1, 1),
        ("B", 8, 0.70, 12, 2, 1),
        ("A", 12, 0.80, 16, 2, 2),
        ("S", 16, 0.90, 24, 3, 3),
        ("SS", 20, 0.95, 32, 4, 4),
        ("X", 25, 1.00, 40, 5, 5),
    )

    @classmethod
    def house_rank_for(cls, level: int) -> tuple[str, int]:
        """(rank_name, rank_index) for a player level."""
        idx = 0
        for i, (_name, min_level, _sh, _hp, _atk, _df) in enumerate(
                cls.HUNTER_RANKS):
            if level >= min_level:
                idx = i
        return cls.HUNTER_RANKS[idx][0], idx

    def _prog_bonus(self, room) -> dict[str, int]:
        """The human's mirrored level bonus (engine fills state)."""
        for p in room.humans:
            prog = room.state.get("progression", {}).get(p.key)
            if prog:
                return {"level": int(prog.get("level", 1)),
                        "max_hp": int(prog.get("max_hp", 0)),
                        "atk": int(prog.get("atk", 0)),
                        "def": int(prog.get("def", 0))}
        return {"level": 1, "max_hp": 0, "atk": 0, "def": 0}

    def _apply_progression(self, room) -> None:
        """Fold the player's persistent level into base stats.

        The house ranks up Solo-Leveling style: each hunter rank mirrors a
        bigger share of the player's bonus, adds flat rank stats, and
        fights smarter.  The dynamic opponent (gear, skills, name) spawns
        separately in ``_spawn_enemy``.  Progression always feels
        powerful — but the house never falls too far behind.
        """
        s = room.state
        prog = self._prog_bonus(room)
        rank, rank_idx = self.house_rank_for(prog["level"])
        _name, _min, share, fhp, fatk, fdef = self.HUNTER_RANKS[rank_idx]
        s["gear_base"] = {"atk": 10 + prog["atk"], "def": 5 + prog["def"]}
        y, h = s["you"], s["house"]
        y["max_hp"] = 50 + prog["max_hp"]
        y["hp"] = y["max_hp"]
        h["max_hp"] = 50 + int(prog["max_hp"] * share) + fhp
        h["hp"] = h["max_hp"]
        h["atk"] = 10 + int(prog["atk"] * share) + fatk
        h["def"] = 5 + int(prog["def"] * share) + fdef
        s["player_level"] = prog["level"]
        s["house_rank"] = rank
        s["house_skill"] = rank_idx

    def _spawn_enemy(self, room, rng=None) -> None:
        """Roll the dynamic opponent: name, gear, skills, potions.

        Called after the player's loadout and skills are applied so the
        power backstop measures the real, fully-kitted player.  Higher
        ranks roll better gear grades and more skills; a power backstop
        re-rolls the gear up a grade when the enemy would otherwise be
        trivial next to the player.
        """
        import random as _random
        s = room.state
        rank_idx = int(s.get("house_skill", 0))
        h = s["house"]
        try:
            from ..enemies import roll_enemy
            from ..power import fighter_power
        except Exception as exc:  # noqa: BLE001
            record_failure("ambitious.spawn_enemy", exc)
            return
        rng = rng or _random.Random()
        pkey = next((p.key for p in room.humans), "")
        slugs = s.get("skills", {}).get(pkey, [])
        tiers = s.get("skill_tiers", {}).get(pkey, {})
        player_power = fighter_power(s["you"], slugs, tiers)
        s["player_power"] = player_power
        # difficulty is a real dial: easy/normal/hard/expert changes the
        # hunter's stats, gear grades, and technique counts.
        difficulty = str(s.get("_difficulty") or "normal").lower()
        s["difficulty"] = difficulty
        # myth check: if the player brought myth-tier gear, the house
        # answers with a myth-foe hunter — same Cutyp legacy stays
        # player-exclusive, but the fight scales up to meet it.
        loadout = self._loadout(room)
        myth_foe = any(isinstance(piece, dict)
                       and piece.get("grade") == "myth"
                       for piece in loadout.values())
        s["myth_foe"] = myth_foe
        enemy = None
        # boss fight every 10th arena bout — the house sends its champion
        bouts = int(s.get("_arena_bouts", 0)) + 1
        s["_arena_bouts"] = bouts
        is_boss_fight = (bouts % 10 == 0)
        if is_boss_fight:
            from ..enemies import roll_boss
            enemy = roll_boss(
                rng, rank_idx, player_power,
                foe_base={"max_hp": h["max_hp"], "atk": h["atk"],
                          "def": h["def"]},
                difficulty=difficulty)
            # the weekly world boss: every 10th bout is this week's
            # named beast — the same rotation the raid fights.
            try:
                from ..deepening import weekly_boss
                info = weekly_boss()
                enemy["name"] = info["name"]
                s["weekly_boss"] = {"week": info["week"],
                                    "boss": info["name"]}
            except Exception:  # noqa: BLE001
                pass
        else:
            # archetype variety: not every foe is a hunter
            archetype = rng.choices(
                ("hunter", "beast", "machine", "shade"),
                weights=(60, 15, 15, 10))[0]
            # declarative role (A2): the solver picks the foe's
            # combat role from ROLE_POOL — weighted, level-gated,
            # anti-repeat against the roles this table has already
            # faced — instead of a second hardcoded lottery. The
            # role shapes the foe's stats (see roll_enemy); the
            # archetype still picks the name pool.
            role = ""
            try:
                from ..declarative import ROLE_POOL, solve
                picked = solve(list(ROLE_POOL), 1, rng=rng,
                               history=list(s.get("roles_seen") or []),
                               level=rank_idx + 1)
                if picked:
                    role = picked[0].slug
                    s.setdefault("roles_seen", []).append(role)
            except Exception as exc:  # noqa: BLE001
                record_failure("ambitious.spawn_enemy:role", exc)
            enemy = roll_enemy(
                rng, rank_idx, player_power,
                foe_base={"max_hp": h["max_hp"], "atk": h["atk"],
                          "def": h["def"]},
                myth_foe=myth_foe, difficulty=difficulty,
                archetype=archetype, role=role)
        # house_skills must land before _apply_house_gear: the 20%
        # power cap counts skill power when it measures.
        s["house_skills"] = enemy["skills"]
        # archetype/elite/boss shaping lands on the house fighter BEFORE
        # gear + power cap, so the 20% competitive cap still holds.
        shaped = enemy.get("shaped_base") or {}
        if shaped:
            h["max_hp"] = int(shaped.get("max_hp", h["max_hp"]))
            h["hp"] = h["max_hp"]
            h["atk"] = int(shaped.get("atk", h["atk"]))
            h["def"] = int(shaped.get("def", h["def"]))
        self._apply_house_gear(room, enemy)
        s["house_name"] = enemy["name"]
        s["house_archetype"] = enemy.get("archetype", "hunter")
        s["house_elite"] = enemy.get("elite")
        s["house_is_boss"] = bool(enemy.get("is_boss", False))
        s["house_enrage_at"] = float(enemy.get("enrage_at", 0.0))
        s["house_enraged"] = False
        s["house_enrage_mult"] = float(enemy.get("enrage_mult", 1.0))
        s["house_lifesteal"] = bool(enemy.get("lifesteal", False))
        s["house_skill_cd"] = {}
        s["house_skill_used"] = []
        h["potions"] = enemy["potions"]
        s["house_power"] = fighter_power(h, tuple(enemy["skills"]),
                                        enemy["skills"])

    def _apply_house_gear(self, room, enemy) -> None:
        """Fold the rolled enemy gear into the house fighter's stats.

        Enemy gear fights at the rank's effectiveness (see
        ``enemies.GEAR_EFFECTIVENESS``) — an S-rank's legendary blade
        bites far harder than an E-rank's rusty common one — except for
        myth-foe hunters, whose myth-forged kit is maintained at full
        power.
        After gear and any set bonus land, a power cap trims the house
        back when it would otherwise wall the player: the house may
        out-power the player by at most 20%.  The fight stays
        competitive; never a foregone conclusion either way.
        """
        s = room.state
        h = s["house"]
        gear = enemy.get("gear", {})
        myth_foe = bool(enemy.get("myth_foe"))
        weapon = gear.get("weapon") or {}
        armor = gear.get("armor") or {}
        # rank-classed effectiveness: higher ranks maintain their kit.
        # myth-foe hunters maintain theirs at full power.
        try:
            from ..enemies import GEAR_EFFECTIVENESS
            rank_idx = max(0, min(7, int(enemy.get("rank_idx", 2))))
            rank_eff = GEAR_EFFECTIVENESS.get(rank_idx, 0.5)
        except Exception as exc:  # noqa: BLE001
            record_failure("ambitious.gear_effectiveness", exc)
            rank_eff = 0.5
        effectiveness = 1.0 if myth_foe else rank_eff
        h["atk"] += int(int(weapon.get("atk", 0)) * effectiveness)
        h["def"] += int(int(armor.get("def", 0)) * effectiveness)
        h["combo_every"], h["combo_count"], h["combo_name"] = 0, 0, ""
        s["house_set_bonus"] = None
        # set bonus: matching weapon + armor of one set
        sets: dict[str, set] = {}
        for slot, piece in (("weapon", weapon), ("armor", armor)):
            if piece.get("set"):
                sets.setdefault(piece["set"], set()).add(slot)
        try:
            from ..gear import SET_BONUSES
            from ..power import fighter_power
        except Exception as exc:  # noqa: BLE001
            record_failure("ambitious.house_set_bonus", exc)
            SET_BONUSES = {}
        for set_name, slots in sets.items():
            bonus = SET_BONUSES.get(set_name)
            if bonus and all(x in slots for x in bonus.needs):
                h["atk"] = int(round(h["atk"] * (1 + bonus.atk_pct)))
                h["def"] = int(round(h["def"] * (1 + bonus.def_pct)))
                h["combo_every"] = bonus.combo_every
                h["combo_name"] = bonus.combo_name
                s["house_set_bonus"] = set_name
                break
        s["house_gear"] = gear
        # ── mythic ascension ────────────────────────────────────────
        # A myth-foe hunter rose to kill a legend: after gear lands,
        # their raw stats swell until the fight is genuinely
        # competitive — targeting 100% of the player's power (up from
        # 85%: uncapped XP means fast levelling, so the answer is a
        # stronger foe, never a weaker reward). The power cap below
        # still holds as the ceiling, so the house can challenge but
        # never wall.
        try:
            player_power = int(s.get("player_power") or 0)
        except Exception:  # noqa: BLE001
            player_power = 0
        if myth_foe and player_power > 0:
            skills = s.get("house_skills", {})
            try:
                from ..power import fighter_power as _fp
            except Exception as exc:  # noqa: BLE001
                record_failure("ambitious.myth_ascension", exc)
                _fp = None
            if _fp is not None:
                target = player_power * 1.0
                for _ in range(25):
                    if _fp(h, tuple(skills), skills) >= target:
                        break
                    h["atk"] = int(h["atk"] * 1.08) + 2
                    h["def"] = int(h["def"] * 1.08) + 2
                    h["max_hp"] = int(h["max_hp"] * 1.04) + 5
                    h["hp"] = h["max_hp"]
        # ── the power cap ─────────────────────────────────────────────
        # The house may out-power the player by at most the configured
        # headroom (default +35% — +50% when it fights with forbidden
        # techniques, which are meant to be scary, but they have
        # cooldowns and the player has their own arts). Raised from
        # 20%/30%: arena XP is uncapped by design, so levelling fast
        # must meet a foe that scales to match — the balance lives in
        # enemy strength, not in limiting XP. The headroom is a knob
        # (NM_GAMES_ARENA_HOUSE_POWER_CAP, 0 = uncapped) — the fight
        # stays competitive; never a foregone conclusion either way.
        try:
            player_power = int(s.get("player_power") or 0)
        except Exception:  # noqa: BLE001
            player_power = 0
        if player_power > 0:
            skills = s.get("house_skills", {})
            try:
                from ..skills import is_enemy_skill
                has_forbidden = any(is_enemy_skill(sl) for sl in skills)
            except Exception as exc:  # noqa: BLE001
                record_failure("ambitious.forbidden_cap", exc)
                has_forbidden = False
            try:
                from ..limits import arena_house_power_cap
                headroom = arena_house_power_cap()
            except Exception:  # noqa: BLE001
                headroom = 0.35
            if headroom <= 0:
                return
            cap = 1.0 + headroom + (0.15 if has_forbidden else 0.0)
            for _ in range(25):
                if fighter_power(h, tuple(skills), skills) \
                        <= player_power * cap:
                    break
                h["atk"] = max(1, int(h["atk"] * 0.9))
                h["def"] = max(0, int(h["def"] * 0.9))
                # max HP counts toward power too (fighter_power
                # adds it raw) — trimming atk/def alone can never
                # bring an ascended myth-foe back under the cap, so
                # the cap trims HP as well, keeping current HP
                # inside the new max.
                h["max_hp"] = max(1, int(h["max_hp"] * 0.9))
                h["hp"] = min(int(h.get("hp", h["max_hp"])),
                              h["max_hp"])

    #: win-XP multiplier per hunter rank — harder opponents pay more.
    #: E×1.0 → X×2.25, so climbing is always worth it.
    RANK_XP_MULT = (1.0, 1.15, 1.3, 1.45, 1.6, 1.75, 2.0, 2.25)

    def xp_reward(self, won: bool | None, room, player) -> int:
        """Rich arena XP: wins pay, losses still move the bar, and clean
        fighting earns bonuses — the style bonus is uncapped by
        default (``NM_GAMES_ARENA_STYLE_BONUS_CAP``, 0 = unlimited);
        set the knob to cap it again.

        The payout scales with the opponent: higher hunter ranks multiply
        the win, and beating a stronger foe (higher power than you) adds
        an upset bonus.  A tough win is worth far more than a routine one.
        """
        from ..progression import ARENA_LOSS_XP, ARENA_WIN_XP
        s = room.state
        if won is not True:
            return ARENA_LOSS_XP
        xp = ARENA_WIN_XP
        bonus = 0
        y = s.get("you", {})
        # flawless-ish: finished above half HP
        if y.get("hp", 0) >= y.get("max_hp", 50) // 2:
            bonus += 15
        # killing crit
        if s.get("crit_kill_by") == "you":
            bonus += 10
        # set combos actually fired
        bonus += 5 * int(s.get("combo_triggers", 0))
        # The style bonus is uncapped by default — the old hard +30
        # was the one hard cap in the arena XP path. The knob
        # (NM_GAMES_ARENA_STYLE_BONUS_CAP, 0 = unlimited) opts back
        # into a cap; a failed import reads as unlimited, the new
        # default, never the old cut.
        try:
            from ..limits import arena_style_bonus_cap
            style_cap = arena_style_bonus_cap()
        except Exception:  # noqa: BLE001
            style_cap = 0
        total = xp + (bonus if style_cap <= 0 else min(style_cap, bonus))
        # a brutal finish — overkill pays outside the bonus cap
        if s.get("brutal_finish") == "you":
            total += 10
        # the opponent's strength sets the stakes
        rank_idx = max(0, min(7, int(s.get("house_skill", 0))))
        total = int(round(total * self.RANK_XP_MULT[rank_idx]))
        you_pow = int(s.get("player_power", 0))
        foe_pow = int(s.get("house_power", 0))
        if you_pow > 0 and foe_pow >= you_pow * 1.1:
            total = int(round(total * 1.25))  # the upset bonus
        # elites and bosses pay extra — harder fights, bigger rewards
        from ..progression import BOSS_KILL_MULT, ELITE_KILL_MULT
        if s.get("house_is_boss"):
            total = int(round(total * BOSS_KILL_MULT))
        elif s.get("house_elite"):
            total = int(round(total * ELITE_KILL_MULT))
        return total

    # ── gear ───────────────────────────────────────────────────────────────
    def _loadout(self, room) -> dict[str, dict[str, Any]]:
        """Equipped gear snapshot for the human seat."""
        s = room.state
        for p in room.humans:
            return s.get("loadout", {}).get(p.key, {})
        return {}

    def _gear_wear(self, room, player_key: str,
                   instance_id: str) -> int:
        """Wear recorded so far this battle for one piece."""
        return int(room.state.get("gear_wear", {})
                   .get(player_key, {}).get(instance_id, 0))

    def _record_wear(self, room, player_key: str,
                     instance_id: str, amount: int = 1) -> None:
        s = room.state
        wear = s.setdefault("gear_wear", {}).setdefault(player_key, {})
        wear[instance_id] = int(wear.get(instance_id, 0)) + amount

    def _apply_loadout(self, room) -> None:
        """Fold equipped gear into the fighter's stats + set bonus."""
        s = room.state
        y = s["you"]
        base_atk, base_def = s["gear_base"]["atk"], s["gear_base"]["def"]
        y["atk"], y["def"] = base_atk, base_def
        y["combo_every"], y["combo_count"], y["combo_name"] = 0, 0, ""
        s["set_bonus"] = None
        loadout = self._loadout(room)
        for slot, piece in loadout.items():
            if slot == "weapon":
                y["atk"] += int(piece.get("atk", 0))
            elif slot == "armor":
                y["def"] += int(piece.get("def", 0))
        # set bonus: matching weapon + armor of one set
        sets: dict[str, set] = {}
        for slot, piece in loadout.items():
            if piece.get("set"):
                sets.setdefault(piece["set"], set()).add(slot)
        try:
            from ..gear import SET_BONUSES
        except Exception as exc:  # noqa: BLE001
            record_failure("ambitious.loadout_set_bonus", exc)
            SET_BONUSES = {}
        for set_name, slots in sets.items():
            bonus = SET_BONUSES.get(set_name)
            if bonus and all(x in slots for x in bonus.needs):
                y["atk"] = int(round(y["atk"] * (1 + bonus.atk_pct)))
                y["def"] = int(round(y["def"] * (1 + bonus.def_pct)))
                y["combo_every"] = bonus.combo_every
                y["combo_name"] = bonus.combo_name
                s["set_bonus"] = set_name
                break

    #: a full gear set also grants its active skill for the fight —
    #: the set's signature technique, castable with skill <name>.
    ARENA_SET_SKILLS = {
        "storm": "whirlwind",
        "shadow": "shadow_step",
        "cutyp": "thousand_fists",
        "bossbane": "dragon_punch",
        "dragon": "iron_palm",
    }

    def _apply_set_skill(self, room) -> None:
        """Grant (or revoke) the full-set skill.

        The set skill lives only in this fight's state — the engine
        mirrors learned skills one way into state, never back, so a
        granted technique never leaks into the player's permanent
        list. Called at the end of every refold, so a shattered set
        loses its skill mid-fight and a newly completed set gains it.
        """
        s = room.state
        pkey = next((p.key for p in room.humans), "")
        if not pkey:
            return
        slugs = s.setdefault("skills", {}).setdefault(pkey, [])
        old = s.get("set_skill")
        if old and old in slugs:
            slugs.remove(old)
        s["set_skill"] = ""
        slug = self.ARENA_SET_SKILLS.get(s.get("set_bonus") or "")
        if not slug:
            return
        try:
            from ..skills import SKILL_CATALOG
        except Exception:  # noqa: BLE001
            return
        if slug not in SKILL_CATALOG or slug in slugs:
            return
        slugs.append(slug)
        s["set_skill"] = slug

    def _apply_skills(self, room) -> None:
        """Fold learned *passive* skills into the fighter's stats.

        Reads the engine-mirrored ``state["skills"][player_key]`` list so
        game code stays store-free.  Active skills are cast with
        ``skill <name>`` during the fight (see ``on_move``).
        """
        s = room.state
        y = s["you"]
        try:
            from ..skills import passive_bonuses
        except Exception as exc:  # noqa: BLE001
            record_failure("ambitious.passive_skills", exc)
            return
        slugs: list[str] = []
        for p in room.humans:
            slugs = s.get("skills", {}).get(p.key, [])
            break
        bonus = passive_bonuses(slugs)
        if bonus["max_hp"]:
            y["max_hp"] += bonus["max_hp"]
            y["hp"] = y["max_hp"]
        y["atk"] += bonus["atk"]
        y["def"] += bonus["def"]
        s["crit_bonus"] = bonus["crit"]
        s["skill_cd"] = {}
        s["skill_used"] = []

    def _skill_note(self, room) -> str:
        """One-liner listing learned skills at battle start."""
        try:
            from ..skills import SKILL_CATALOG, effective_def
        except Exception:  # noqa: BLE001
            return ""
        slugs: list[str] = []
        pkey = ""
        for p in room.humans:
            pkey = p.key
            slugs = room.state.get("skills", {}).get(p.key, [])
            break
        if not slugs:
            return ""
        tiers = room.state.get("skill_tiers", {}).get(pkey, {})
        names = []
        for s_ in slugs:
            if s_ not in SKILL_CATALOG:
                continue
            names.append(effective_def(s_, tiers.get(s_, 1)).name)
        note = "🥋 skills: " + ", ".join(names) + " — cast with skill <name>." \
            if names else ""
        set_slug = room.state.get("set_skill")
        if set_slug and set_slug in SKILL_CATALOG:
            note += (f" ✨ your {room.state.get('set_bonus')} set grants "
                     f"{SKILL_CATALOG[set_slug].name} for this fight.")
        return note

    def _apply_stats(self, room) -> None:
        """Fold RPG attributes into the fighter's stats.

        Reads the engine-mirrored ``state["rpg_stats"][player_key]`` so
        game code stays store-free.  Strength feeds attack, stamina
        feeds HP/defense, mana sets the technique pool, intelligence
        sharpens combos.
        """
        s = room.state
        y = s["you"]
        try:
            from ..stats import StatBlock, apply_stats_to_fighter, gear_stat_bonuses
        except Exception as exc:  # noqa: BLE001
            record_failure("ambitious.rpg_stats", exc)
            return
        pkey = ""
        for p in room.humans:
            pkey = p.key
            break
        if not pkey:
            return
        raw = s.get("rpg_stats", {}).get(pkey)
        stats = StatBlock.from_dict(raw)
        loadout = s.get("loadout", {}).get(pkey, {})
        gear_bonus = gear_stat_bonuses(loadout)
        apply_stats_to_fighter(y, stats, gear_bonus)
        # title effects: some titles grant battle buffs
        try:
            from ..titles import title_battle_effects
            title = s.get("titles", {}).get(pkey, "")
            effects = title_battle_effects(title)
            for key, val in effects.items():
                if key in ("atk", "def", "max_hp"):
                    y[key] = int(y.get(key, 0)) + int(val)
                    if key == "max_hp":
                        y["hp"] = int(y.get("hp", 0)) + int(val)
            if effects:
                s["title_effects"] = effects
        except Exception as exc:  # noqa: BLE001
            record_failure("ambitious.title_effects", exc)

    def _refold_fighter(self, room, preserve_hp: bool = True) -> None:
        """Re-apply loadout → skills → stats onto the player fighter.

        The single refold used by setup, gear shatter (``_break_check``)
        and equip (``_equip``) (H-19). The old code called
        ``_apply_loadout`` alone mid-fight, resetting atk/def to the
        gear base and silently dropping every passive-skill and RPG
        stat bonus for the rest of the fight.

        ``preserve_hp=True`` (mid-fight): the fighter's current HP
        survives the refold, clamped to the new max HP — the applies
        below would otherwise heal (``_apply_skills`` sets hp to
        max HP on a bonus; ``_apply_stats`` adds the stamina gain to
        hp). Skill cooldowns / used lists are likewise preserved, so
        a refold never resets a cooling-down skill. The house is
        never touched: progression (which resets the house) is not
        re-run here. ``preserve_hp=False`` (setup): the refold ends
        at full HP, exactly as the old setup sequence did.
        """
        s = room.state
        y = s["you"]
        hp = int(y.get("hp", y.get("max_hp", 50)))
        skill_cd = s.get("skill_cd")
        skill_used = s.get("skill_used")
        # reset to the progression base first: _apply_skills and
        # _apply_stats ADD their bonuses onto the fighter, so a
        # second refold without a reset would stack them (stamina
        # HP counted twice, strength twice, ...). Only _apply_loadout
        # resets (atk/def from gear_base); the base itself is the
        # flat level bonus, which never changes mid-fight.
        prog = self._prog_bonus(room)
        base = s.get("gear_base") or {"atk": 10, "def": 5}
        y["max_hp"] = 50 + int(prog["max_hp"])
        y["atk"] = int(base["atk"])
        y["def"] = int(base["def"])
        self._apply_loadout(room)
        self._apply_skills(room)
        self._apply_stats(room)
        # the full-set skill lands last, after the set bonus is known.
        self._apply_set_skill(room)
        if preserve_hp:
            y["hp"] = max(0, min(hp, int(y.get("max_hp", hp))))
            if skill_cd is not None:
                s["skill_cd"] = skill_cd
            if skill_used is not None:
                s["skill_used"] = skill_used
        else:
            y["hp"] = int(y.get("max_hp", hp))

    def _gear_note(self, room) -> str:
        loadout = self._loadout(room)
        if not loadout:
            return ""
        bits = []
        for slot in ("weapon", "armor", "trinket"):
            piece = loadout.get(slot)
            if piece:
                dur = ("∞ unbreakable" if piece.get("unbreakable")
                       else f"{piece['durability']} dur")
                bits.append(f"{piece['name']} ({dur})")
        note = "wearing: " + ", ".join(bits) + "."
        if room.state.get("set_bonus"):
            note += f" ✨ {room.state['set_bonus']} set bonus active!"
        return note

    def _break_check(self, room, player_key: str) -> list[str]:
        """Shatter anything worn down to 0 durability this turn."""
        out: list[str] = []
        s = room.state
        loadout = s.get("loadout", {}).get(player_key, {})
        for slot in list(loadout):
            piece = loadout[slot]
            if piece.get("unbreakable"):
                continue  # the Cutyp legacy never shatters
            left = int(piece.get("durability", 0)) - self._gear_wear(
                room, player_key, piece["id"])
            if left <= 0:
                del loadout[slot]
                out.append(styled_story("💥 your ")
                           + styled_name(piece["name"])
                           + styled_story(" SHATTERS!"))
        if out:
            # full refold (H-19): the shattered piece leaves the
            # loadout, but skill + stat bonuses stay folded in.
            self._refold_fighter(room)
            # the repair command stays plain ASCII — styling never
            # touches anything the reader must type back.
            out.append("repair it with /repair — or fight on bare-handed.")
        return out

    def _seat_name(self, room: Room, seat: str) -> str:
        """Display name for an arena seat ("you"/"house")."""
        if seat == "you":
            for p in room.players:
                if not p.is_ai:
                    return p.name or "you"
            return "you"
        return room.state.get("house_name", "the house")

    def dm_finale_event(self, room: Room) -> str | None:
        s = room.state
        you = self._seat_name(room, "you")
        foe = self._seat_name(room, "house")
        if s.get("house", {}).get("hp", 1) <= 0:
            if s.get("brutal_finish") == "you":
                return (f"{you} stands over the ruins of {foe} — "
                        f"a brutal finish the bards will exaggerate")
            return f"{you} stands victorious over the fallen {foe}"
        if s.get("you", {}).get("hp", 1) <= 0:
            return f"{foe} stands victorious — {you} falls in the arena"
        return None

    def _hit(self, room: Room, src: str, dst: str, mind: GameMind,
             mult: float = 1.0, ignore_def: float = 0.0) -> str:
        from ..combat import strike
        s = room.state
        a, d = s[src], s[dst]
        if src == "you" and dst == "house" and s.get("house_is_boss"):
            # boss fight: an equipped title with a boss bonus hits
            # the boss harder — every player strike flows through
            # here (attack, skills, dual-cast payoff), so the bonus
            # lands on all of them. The house's own swings never
            # get it (src == "house" takes the other branch).
            try:
                from ..titles import equipped_title_effects
                pkey = ""
                for p in room.humans:
                    pkey = p.key
                    break
                pct = float(equipped_title_effects(
                    s.get("titles", {}), pkey).get("boss_dmg_pct") or 0)
            except Exception:  # noqa: BLE001
                pct = 0.0
            if pct:
                mult = float(mult) * (1.0 + pct)
        crit_bonus = (float(s.get("crit_bonus") or 0.0)
                      if src == "you" else 0.0)
        pre_hp = int(d.get("hp", 0))
        rep = strike(a, d, mind.rng, mult=mult, ignore_def=ignore_def,
                     crit_bonus=crit_bonus)
        if src == "you":
            # the player's performance ledger: HP actually removed
            # (a shielded blow counts what it burned, a kill counts
            # the HP that was there — never the overkill excess)
            dealt = max(0, pre_hp - max(0, int(d.get("hp", 0))))
            if dealt:
                s["dmg_dealt"] = int(s.get("dmg_dealt", 0)) + dealt
        if rep["dodged"]:
            # the analysis counts dodges per side: dst == "you"
            # means the house's swing missed the player.
            if dst == "you":
                s["dodges_you"] = int(s.get("dodges_you", 0)) + 1
            elif dst == "house":
                s["dodges_house"] = int(s.get("dodges_house", 0)) + 1
            # Battle narration wears the settled design system
            # (story in italic serif, key numbers double-struck
            # digits) — the numbers stay the real numbers.
            return styled_story(
                f"{src} swings — and hits only air. "
                "shadow step dodged it clean.")
        raw, crit, focused = rep["dmg"], rep["crit"], rep["focused"]
        # track the beating the human takes (flawless-win achievements)
        # and the truly excessive kills (brutal finishes)
        if dst == "you":
            s["dmg_taken"] = int(s.get("dmg_taken", 0)) + raw
            # track the lowest HP for comeback achievements
            cur_hp = d["hp"]
            if "lowest_hp" not in s or cur_hp < s["lowest_hp"]:
                s["lowest_hp"] = cur_hp
        hp_before = d["hp"] + raw  # strike already applied
        if d["hp"] <= 0 and raw >= 2 * max(1, hp_before):
            s["brutal_finish"] = src
            msg_brutal = " 💀 BRUTAL FINISH!"
        else:
            msg_brutal = ""
        # gear wear: the attacker's weapon and the defender's armor
        wear_notes: list[str] = []
        if src == "you" or dst == "you":
            wear_notes = self._apply_wear(room, src, dst)
        if rep["shielded"]:
            return (styled_story(f"the shield SHATTERS — {dst} is "
                                 "burned to ")
                    + styled_number(1)
                    + styled_story(" HP. one more hit and it's over."))
        if crit and d["hp"] <= 0:
            # a killing crit — "you" is the human seat, "house" the AI
            s["crit_kill_by"] = src
        if d["hp"] <= 0:
            # the DM notes the kill (drained + narrated after the move)
            atk_name = self._seat_name(room, src)
            def_name = self._seat_name(room, dst)
            if s.get("brutal_finish") == src:
                feed(room,
                     f"{atk_name} obliterates {def_name} — a BRUTAL FINISH",
                     big=True)
            elif crit:
                feed(room,
                     f"{atk_name} lands a killing CRIT on {def_name}",
                     big=True)
            else:
                feed(room, f"{atk_name} strikes down {def_name}")
        kind = "CRIT — " if crit else ""
        tag = " (focused)" if focused else ""
        msg = (styled_story(f"{kind}{src} lands ")
               + styled_number(raw)
               + styled_story(f"{tag} — {dst} at ")
               + styled_number(max(0, d["hp"]))
               + styled_story(f" HP.{msg_brutal}"))
        # set combo: every Nth attack strikes twice — both seats can combo
        if d["hp"] > 0 and a.get("combo_every"):
            a["combo_count"] = int(a.get("combo_count", 0)) + 1
            if a["combo_count"] % int(a["combo_every"]) == 0:
                if src == "you":
                    s["combo_triggers"] = int(s.get("combo_triggers", 0)) + 1
                second = max(1, int((a["atk"] - d["def"] // 2) * 0.7))
                pre_combo = int(d["hp"])
                d["hp"] -= second
                if src == "you":
                    dealt = max(0, pre_combo - max(0, int(d["hp"])))
                    if dealt:
                        s["dmg_dealt"] = int(s.get("dmg_dealt", 0)) + dealt
                msg += (styled_story(" ⚡ ")
                        + styled_name(a.get('combo_name', 'combo'))
                        + styled_story("! a second strike for ")
                        + styled_number(second)
                        + styled_story(f" — {dst} at ")
                        + styled_number(max(0, d["hp"]))
                        + styled_story(" HP."))
                if src == "you":
                    wear_extra = self._apply_wear(room, src, dst)
                    wear_notes.extend(w for w in wear_extra
                                      if w not in wear_notes)
        if wear_notes:
            msg += " " + " ".join(wear_notes)
        return msg

    def _apply_wear(self, room, src: str, dst: str) -> list[str]:
        """Wear the human's gear for one exchange. Returns break notes."""
        s = room.state
        player_key = None
        for p in room.humans:
            player_key = p.key
            break
        if player_key is None:
            return []
        loadout = s.get("loadout", {}).get(player_key, {})
        if src == "you":
            piece = loadout.get("weapon")
            if piece and not piece.get("unbreakable"):
                self._record_wear(room, player_key, piece["id"], 1)
        if dst == "you":
            piece = loadout.get("armor")
            if piece and not piece.get("unbreakable"):
                self._record_wear(room, player_key, piece["id"], 1)
        return self._break_check(room, player_key)

    def _check(self, room: Room) -> str | None:
        s = room.state
        if s["house"]["hp"] <= 0:
            s["done"] = True
            # Phase 2: the fight outcome grades the journaled rounds —
            # the delayed label the tactics policy trains on.
            self._grade_fight(room, won=False)
            return "🏁 the house goes down — the arena is yours."
        if s["you"]["hp"] <= 0:
            s["done"] = True
            self._grade_fight(room, won=True)
            return "🏁 the house takes you. the arena keeps its score."
        return None

    def _tactics_policy(self) -> Any | None:
        """The arena's learned combat policy, cached for 10 minutes
        (a retrain lands within one cache window). None means the math
        carries — the policy is not trusted until it beats the math on
        a held-out slice."""
        import time as _time

        now = _time.time()
        cached = getattr(self, "_tactics_policy_cache", None)
        loaded_at = getattr(self, "_tactics_policy_at", 0.0)
        if now - loaded_at < 600:
            return cached  # fresh enough (None included: no policy yet)
        self._tactics_policy_at = now
        try:
            from ..npc_learn import load_tactics_policy

            self._tactics_policy_cache = load_tactics_policy(
                getattr(self, "name", "arena"))
        except Exception:  # noqa: BLE001 - a bad policy never kills a move
            self._tactics_policy_cache = None
        return self._tactics_policy_cache

    def _journal_combat_round(self, room: Room, state: dict[str, float],
                              action: str, you_before: int,
                              house_before: int) -> None:
        """Journal one house round (best-effort). The payoff is the
        immediate exchange: damage dealt to the player plus self-heal
        — a FEATURE, never the label (the fight outcome grades it)."""
        try:
            from ..npc_learn import TacticsJournal

            s = room.state
            payoff = ((you_before - int(s["you"].get("hp", 0)))
                      + (int(s["house"].get("hp", 0)) - house_before))
            TacticsJournal().record_round(
                room.game, state, action, payoff=float(payoff),
                fight_id=room.id,
                stats={"self": dict(s["house"]), "foe": dict(s["you"])})
        except Exception:  # noqa: BLE001 - journaling never kills a move
            _log.debug("tactics journal failed", exc_info=True)

    def _grade_fight(self, room: Room, *, won: bool) -> None:
        """Attach the fight outcome to the room's journaled rounds
        (best-effort, idempotent)."""
        try:
            from ..npc_learn import TacticsJournal

            TacticsJournal().grade_fight(room.game, room.id, won)
        except Exception:  # noqa: BLE001 - grading never kills a game
            _log.debug("tactics grade failed", exc_info=True)

    def _equip(self, room: Room, player: Player, item: str) -> str | None:
        """Wear gear or spend a consumable.

        Gear (swords, armor) is *equipped* — it stays yours, wears with
        use, and can be repaired.  Only true consumables (shield, potion)
        are spent.  Reads the engine-mirrored snapshots in state so game
        code stays store-free.
        """
        s = room.state
        item = (item or "").strip().lower()
        if not item:
            return None
        # ── consumables keep the old spend path ──
        if item in ("shield", "potion"):
            inv = s.get("inventory", {}).get(player.key, {})
            if int(inv.get(item, 0)) <= 0:
                return None
            inv[item] = int(inv[item]) - 1
            s["consumed"].setdefault(player.key, {})
            s["consumed"][player.key][item] = \
                int(s["consumed"][player.key].get(item, 0)) + 1
            y = s["you"]
            if item == "shield":
                y["shield"] = True
                return styled_story(
                    "the shield is up — it will take one fatal hit.")
            y["hp"] = min(y["max_hp"], y["hp"] + 30)
            s["potions_used"] = int(s.get("potions_used", 0)) + 1
            return (styled_story("the potion drinks down — +")
                    + styled_number(30) + styled_story(" HP."))
        # ── gear: resolve against the mirrored closet ──
        closet = s.get("gear_closet", {}).get(player.key, [])
        piece = None
        for cand in closet:
            if item == cand["slug"].lower() \
                    or item in cand["slug"].lower() \
                    or item in cand["name"].lower():
                piece = cand
                break
        if piece is None:
            return None
        if int(piece.get("durability", 0)) <= 0:
            return (f"your {piece['name']} is broken — "
                    f"/repair {piece['slug']} first.")
        loadout = s.setdefault("loadout", {}).setdefault(player.key, {})
        slot = piece["slot"]
        old = loadout.get(slot)
        loadout[slot] = dict(piece)
        # full refold (H-19): the new piece lands, and skill + stat
        # bonuses are re-folded on top instead of being dropped.
        self._refold_fighter(room)
        # record the equip so the engine persists it on close
        s.setdefault("gear_equipped", {})[player.key] = {
            sl: p["id"] for sl, p in loadout.items()
        }
        swapped = f" (replacing {old['name']})" if old else ""
        msg = f"equipped {piece['name']}{swapped}."
        if s.get("set_bonus"):
            msg += f" ✨ {s['set_bonus']} set bonus active!"
        return msg

    def _cast_skill(self, room, player, ref: str, mind,
                    src: str = "you", dst: str = "house") -> str | None:
        """Cast a learned active skill. Returns the result message, or
        None if the ref isn't a usable skill (so the caller can fall
        through to the move list).  ``src``/``dst`` let the house cast
        its own rolled skills — including forbidden techniques — with
        the same code path."""
        from ..skills import (
            SKILL_CATALOG,
            effective_def,
            is_enemy_skill,
            lookup_skill,
            resolve_skill,
        )
        s = room.state
        me = s[src]
        foe = s[dst]
        foe_name = "the house" if dst == "house" else "you"
        my_name = "the house" if src == "house" else "you"
        if src == "you":
            # players can only cast what they learned — the forbidden
            # catalog is invisible to them
            defn = resolve_skill(ref)
        else:
            defn = lookup_skill(ref)
        if defn is None or defn.kind != "active":
            return None
        if src == "you":
            learned: list[str] = []
            pkey = ""
            for p in room.humans:
                pkey = p.key
                learned = s.get("skills", {}).get(p.key, [])
                break
            tiers = s.get("skill_tiers", {}).get(pkey, {})
            cd = s.setdefault("skill_cd", {})
            used = s.setdefault("skill_used", [])
            if defn.slug not in learned:
                known = [SKILL_CATALOG[x].name for x in learned
                         if x in SKILL_CATALOG]
                hint = (f"you know: {', '.join(known)}."
                        if known else "you haven't learned any skills yet — "
                        "/skill to see the school.")
                return f"you don't know {defn.name}. {hint}"
        else:
            learned = list(s.get("house_skills", {}).keys())
            tiers = s.get("house_skills", {})
            cd = s.setdefault("house_skill_cd", {})
            used = s.setdefault("house_skill_used", [])
            if defn.slug not in learned:
                return None
            pkey = "house"
            if is_enemy_skill(defn.slug):
                # the player just witnessed a forbidden technique
                s["enemy_skill_cast"] = True
        # upgrades fight: fold the caster's tier into the blueprint
        # (forbidden arts have no tiers — they fight as written)
        tier = int(tiers.get(defn.slug, 1))
        defn = effective_def(defn, tier)
        if int(cd.get(defn.slug, 0)) > 0:
            if src == "you":
                return (styled_name(defn.name)
                        + styled_story(" is recovering — ")
                        + styled_number(cd[defn.slug])
                        + styled_story(" turn(s) left."))
            return None  # the house silently picks another move
        if defn.once_per_battle and defn.slug in used:
            if src == "you":
                return (styled_name(defn.name)
                        + styled_story(" is spent for this battle."))
            return None
        # mana: techniques burn fuel — the house fights on instinct,
        # only the player manages a pool. Fighters without a mana pool
        # (legacy saves, unit tests) cast freely.
        if src == "you" and "max_mana" in me:
            need = int(defn.mana_cost)
            have = int(me.get("mana", 0))
            if have < need:
                return (styled_story("not enough mana — ")
                        + styled_name(defn.name)
                        + styled_story(" needs ")
                        + styled_number(need)
                        + styled_story(", you have ")
                        + styled_number(have)
                        + styled_story(". It regenerates each turn."))
            me["mana"] = have - need
        # ── effects ──
        msg = ""
        if defn.slug == "shadow_step":
            me["dodge_next"] = True
            msg = (styled_name(my_name)
                   + styled_story(
                       f" {'melt' if src == 'you' else 'melts'} into "
                       "shadow — ")
                   + styled_name(foe_name)
                   + styled_story("'s next attack will miss."))
            if defn.counter_mult:
                parts = [self._hit(room, src, dst, mind,
                                   mult=defn.counter_mult
                                   * skill_power_mult(me))]
                win = self._check(room)
                if win:
                    parts.append(win)
                msg += (styled_story(" You strike from the dark! "
                                     if src == "you"
                                     else " It strikes from the dark! ")
                        + " ".join(parts))
        elif defn.slug == "war_cry":
            me["atk"] += defn.atk_buff
            me["warcry_turns"] = defn.buff_turns
            me["warcry_amt"] = defn.atk_buff
            verb = "ROAR" if src == "you" else "roars"
            msg = (styled_name(my_name)
                   + styled_story(f" {verb} — +")
                   + styled_number(defn.atk_buff)
                   + styled_story(" attack for ")
                   + styled_number(defn.buff_turns)
                   + styled_story(" turns!"))
        elif defn.slug == "second_wind":
            heal = int(me["max_hp"] * defn.heal_pct)
            me["hp"] = min(me["max_hp"], me["hp"] + heal)
            msg = (styled_name(my_name)
                   + styled_story(
                       f" {'breathe' if src == 'you' else 'breathes'} "
                       "deep — +")
                   + styled_number(heal)
                   + styled_story(" HP (")
                   + styled_number(f"{me['hp']}/{me['max_hp']}")
                   + styled_story(")."))
        else:
            # striking skills: dragon_punch / whirlwind / thousand_fists /
            # pressure_point — N hits at mult×, optionally ignoring
            # defense.  Forbidden techniques add their own horrors:
            # lifesteal, venom, debuffs, frenzy, executions.
            parts = []
            mult = float(defn.mult or 0.0)
            # frenzy: the bloodied hit harder
            if defn.frenzy and me["hp"] < me["max_hp"] * 0.5:
                mult = (mult * 1.5) if mult > 0 else 1.5
                parts.append(styled_story(
                    "🩸 blood frenzy — the wounds only feed it!"))
            # execution: the mercy stroke lands heaviest on the dying
            if defn.execute_mult:
                foe_frac = foe["hp"] / max(1, foe["max_hp"])
                if foe_frac < (defn.execute_below or 0.3):
                    mult = defn.execute_mult
                    parts.append(styled_story(
                        "⚰️ it smells the end — EXECUTION!"))
            # intelligence sharpens every striking technique —
            # the scholar's build hits differently from the brawler's
            mult = mult * skill_power_mult(me)
            target_before = foe["hp"]
            if mult > 0:
                for _ in range(max(1, defn.hits)):
                    parts.append(self._hit(room, src, dst, mind,
                                           mult=mult,
                                           ignore_def=defn.ignore_def_pct))
                    win = self._check(room)
                    if win:
                        parts.append(win)
                        # a skill landed the killing blow
                        s["killing_skill"] = defn.slug
                        break
            # lifesteal: drink what you dealt
            if defn.lifesteal_pct:
                dealt = max(0, target_before - foe["hp"])
                if dealt > 0:
                    heal = int(dealt * defn.lifesteal_pct)
                    me["hp"] = min(me["max_hp"], me["hp"] + heal)
                    parts.append("🩸 " + styled_name(my_name)
                                 + styled_story(" drinks ")
                                 + styled_number(heal)
                                 + styled_story(" HP from the wound."))
            # venom: the wound keeps bleeding
            if defn.poison_turns and defn.poison_dmg and foe["hp"] > 0:
                foe["poison"] = {"turns": defn.poison_turns,
                                 "dmg": defn.poison_dmg}
                parts.append(styled_story("☠️ venom seeps in — ")
                             + styled_number(defn.poison_dmg)
                             + styled_story(" dmg for ")
                             + styled_number(defn.poison_turns)
                             + styled_story(" turns."))
            # debuffs: take their strength while it lasts
            if defn.debuff_turns:
                if defn.atk_debuff and not foe.get("atk_debuff"):
                    amt = defn.atk_debuff
                    foe["atk"] = max(1, foe["atk"] - amt)
                    foe["atk_debuff"] = {"turns": defn.debuff_turns,
                                         "amt": amt}
                    parts.append(styled_story("🌑 dread settles — ")
                                 + styled_name(foe_name)
                                 + styled_story("'s attack withers (−")
                                 + styled_number(amt)
                                 + styled_story(")."))
                if defn.def_debuff and not foe.get("def_debuff"):
                    amt = defn.def_debuff
                    foe["def"] = max(0, foe["def"] - amt)
                    foe["def_debuff"] = {"turns": defn.debuff_turns,
                                         "amt": amt}
                    parts.append(styled_story("🦴 armor cracks — ")
                                 + styled_name(foe_name)
                                 + styled_story("'s defense crumbles (−")
                                 + styled_number(amt)
                                 + styled_story(")."))
            head = ("🥋" if not is_enemy_skill(defn.slug) else "😈")
            msg = (f"{head} " + styled_name(my_name)
                   + styled_story(" unleashes ")
                   + styled_name(defn.name) + "! "
                   + " ".join(parts))
        cd[defn.slug] = defn.cooldown
        if defn.once_per_battle:
            used.append(defn.slug)
        # the analysis counts the player's casts (the house casts
        # its own skills through this same path — those are not
        # the player's record).
        if src == "you":
            used_skills = s.setdefault("skills_used", {})
            used_skills[defn.slug] = int(
                used_skills.get(defn.slug, 0)) + 1
        return msg

    def _dual_cast(self, room, player, ref: str, mind) -> str | None:
        """Cast two complementary skills as one dual-cast combo.

        ``ref`` is ``"<skill1> + <skill2>"`` or ``"<skill1> <skill2>"``.
        Only ordered pairs in the combo catalog chain — the setup must
        come first.  Costs: HP sacrifice, mana, and extra cooldown on
        both skills.  Higher tiers make the weave harder; on failure
        the HP is lost and the turn is wasted.
        """
        from ..skills import (
            SKILL_CATALOG,
            combo_success_chance,
            effective_def,
            find_combo,
            resolve_skill,
        )
        from ..stats import MANA_REGEN_PER_TURN  # noqa: F401 (doc anchor)
        s = room.state
        me = s["you"]
        foe = s["house"]
        # parse "a + b" or "a b"
        ref = (ref or "").strip()
        if "+" in ref:
            first_ref, second_ref = [p.strip() for p in ref.split("+", 1)]
        else:
            bits = ref.split()
            if len(bits) < 2:
                return None
            first_ref, second_ref = bits[0], " ".join(bits[1:])
        d1 = resolve_skill(first_ref)
        d2 = resolve_skill(second_ref)
        if d1 is None or d2 is None or d1.kind != "active" \
                or d2.kind != "active":
            return None
        # the player must know both techniques
        learned: list[str] = []
        pkey = ""
        for p in room.humans:
            pkey = p.key
            learned = s.get("skills", {}).get(p.key, [])
            break
        tiers = s.get("skill_tiers", {}).get(pkey, {})
        if d1.slug not in learned or d2.slug not in learned:
            known = [SKILL_CATALOG[x].name for x in learned
                     if x in SKILL_CATALOG]
            if known:
                hint = (styled_story("you know: ")
                        + ", ".join(styled_name(n) for n in known)
                        + styled_story("."))
            else:
                hint = styled_story(
                    "you haven't learned any skills yet.")
            return (styled_story(
                        "dual-cast needs both techniques learned. ") + hint)
        combo = find_combo(d1.slug, d2.slug)
        if combo is None:
            # maybe they had the order backwards — say so
            if find_combo(d2.slug, d1.slug) is not None:
                return (styled_name(d2.name)
                        + styled_story(" → ")
                        + styled_name(d1.name)
                        + styled_story(" chains, not the reverse — "
                                       "the setup must come first."))
            return (styled_name(d1.name)
                    + styled_story(" and ")
                    + styled_name(d2.name)
                    + styled_story(" don't chain — only complementary "
                                   "techniques combo. ")
                    # the command stays plain ASCII — styling never
                    # touches anything the reader must type back.
                    + "/skill combos lists every pairing.")
        cd = s.setdefault("skill_cd", {})
        used = s.setdefault("skill_used", [])
        t1 = int(tiers.get(d1.slug, 1))
        t2 = int(tiers.get(d2.slug, 1))
        e1 = effective_def(d1, t1)
        e2 = effective_def(d2, t2)
        # cooldowns: both skills must be ready
        for e in (e1, e2):
            if int(cd.get(e.slug, 0)) > 0:
                return (styled_name(e.name)
                        + styled_story(" is recovering — ")
                        + styled_number(cd[e.slug])
                        + styled_story(" turn(s) left."))
            if e.once_per_battle and e.slug in used:
                return (styled_name(e.name)
                        + styled_story(" is spent for this battle."))
        # mana: both skills' costs plus the combo's weave cost.
        # Fighters without a mana pool (legacy, tests) weave freely.
        mana_need = int(e1.mana_cost) + int(e2.mana_cost) + combo.mana_cost
        if "max_mana" in me:
            mana_have = int(me.get("mana", 0))
            if mana_have < mana_need:
                return (styled_story("not enough mana — the weave needs ")
                        + styled_number(mana_need)
                        + styled_story(", you have ")
                        + styled_number(mana_have)
                        + styled_story("."))
            me["mana"] = mana_have - mana_need
        hp_cost = max(1, int(me["max_hp"] * combo.hp_cost_pct))
        me["hp"] = max(1, int(me["hp"]) - hp_cost)
        # both skills go on cooldown, plus the combo's extra burn
        cd[e1.slug] = int(e1.cooldown) + combo.extra_cd
        cd[e2.slug] = int(e2.cooldown) + combo.extra_cd
        if e1.once_per_battle:
            used.append(e1.slug)
        if e2.once_per_battle:
            used.append(e2.slug)
        # ── the weave: can you hold both techniques at once? ──
        intel = int(me.get("intelligence", 0))
        chance = combo_success_chance(combo, t1, t2, intel)
        # an equipped title with a dual-cast bonus steadies the
        # weave — the bonus lifts the chance toward the 95% cap,
        # never past it, so a weave can always fail.
        try:
            from ..titles import equipped_title_effects
            pct = float(equipped_title_effects(
                s.get("titles", {}), pkey).get("combo_pct") or 0)
        except Exception:  # noqa: BLE001
            pct = 0.0
        if pct:
            chance = min(0.95, chance + pct)
        # track the riskiest weave attempted (for the gambler)
        if chance < float(s.get("dual_lowest_odds", 1.0)):
            s["dual_lowest_odds"] = chance
        roll = mind.rng.random()
        if roll >= chance:
            return (styled_story("💔 the dual-cast unravels! You wove ")
                    + styled_name(e1.name)
                    + styled_story(" into ")
                    + styled_name(e2.name)
                    + styled_story(" and it slipped — −")
                    + styled_number(hp_cost)
                    + styled_story(" HP, both techniques recovering. (")
                    + styled_number(int(chance * 100))
                    + styled_story("% chance)"))
        # success: count it
        s["dual_casts"] = int(s.get("dual_casts", 0)) + 1
        used_combos = s.setdefault("combos_used", {})
        used_combos[combo.name] = int(
            used_combos.get(combo.name, 0)) + 1
        # ── success: setup effect, then the combined strike ──
        parts = [styled_story("⚡ DUAL-CAST — ")
                 + styled_name(combo.name) + styled_story("! ")
                 + styled_story(combo.desc)]
        parts.append(styled_story("🩸 −")
                     + styled_number(hp_cost)
                     + styled_story(" HP sacrificed."))
        # setup: apply the first skill's non-strike effect
        if e1.slug == "war_cry":
            me["atk"] += int(e1.atk_buff)
            me["warcry_turns"] = int(e1.buff_turns)
            me["warcry_amt"] = int(e1.atk_buff)
            parts.append(styled_story("🗣️ +")
                         + styled_number(e1.atk_buff)
                         + styled_story(" attack for ")
                         + styled_number(e1.buff_turns)
                         + styled_story(" turns!"))
        elif e1.slug in ("shadow_step", "smoke_bomb", "crane_dance"):
            me["dodge_next"] = True
            parts.append(styled_story(
                "🌫️ you vanish — their next attack will miss."))
            if e1.slug == "smoke_bomb" and e1.atk_debuff:
                amt = int(e1.atk_debuff)
                foe["atk"] = max(1, int(foe["atk"]) - amt)
                foe["atk_debuff"] = {"turns": int(e1.debuff_turns),
                                    "amt": amt}
                parts.append(styled_story("🌑 −")
                             + styled_number(amt)
                             + styled_story(" enemy attack for ")
                             + styled_number(e1.debuff_turns)
                             + styled_story(" turns."))
            if e1.slug == "crane_dance" and e1.heal_pct:
                heal = int(me["max_hp"] * float(e1.heal_pct))
                me["hp"] = min(me["max_hp"], int(me["hp"]) + heal)
                parts.append(styled_story("💚 +")
                             + styled_number(heal)
                             + styled_story(" HP as you flow."))
        elif e1.slug == "second_wind":
            heal = int(me["max_hp"] * float(e1.heal_pct))
            me["hp"] = min(me["max_hp"], int(me["hp"]) + heal)
            parts.append(styled_story("💚 +")
                         + styled_number(heal)
                         + styled_story(" HP — breath returns."))
            if combo.second == "war_cry":
                # Phoenix Rising: the combo's own payoff is the buff
                me["atk"] += 5
                me["warcry_turns"] = 4
                me["warcry_amt"] = 5
                parts.append(styled_story("🔥 +")
                             + styled_number(5)
                             + styled_story(" attack for ")
                             + styled_number(4)
                             + styled_story(" turns — risen!"))
                s["killing_skill"] = f"combo:{combo.name}"
                return " ".join(parts)
        # payoff: the combined strike — intelligence sharpens the weave
        if combo.mult > 0:
            tech_mult = combo.mult * skill_power_mult(me)
            for _ in range(max(1, combo.hits)):
                parts.append(self._hit(room, "you", "house", mind,
                                       mult=tech_mult,
                                       ignore_def=combo.ignore_def_pct))
                win = self._check(room)
                if win:
                    parts.append(win)
                    s["killing_skill"] = f"combo:{combo.name}"
                    break
        # intelligence sharpens the telling, not just the landing
        if intel >= 10:
            parts.append(styled_story("(woven at ")
                         + styled_number(int(chance * 100))
                         + styled_story(
                             "% — intelligence steadied your hands)"))
        return " ".join(parts)

    def on_move(self, room, player, text, mind):
        s = room.state
        t = text.strip().lower()
        out: list[str] = []
        # start-of-turn decay: fury/skill cooldowns, war-cry expiry,
        # poison burns, debuff expiry
        from ..combat import tick_fighter
        out.extend(tick_fighter(s["you"], s.get("skill_cd")))
        # mana regenerates a little every turn — the well refills
        try:
            from ..stats import MANA_REGEN_PER_TURN
            y = s["you"]
            if "max_mana" in y:
                before = int(y.get("mana", 0))
                y["mana"] = min(int(y["max_mana"]),
                                before + MANA_REGEN_PER_TURN)
        except Exception as exc:  # noqa: BLE001
            record_failure("ambitious.mana_regen", exc)
        # venom can finish the job before you even move
        win = self._check(room)
        if win:
            out.append(win)
            return out
        # achievement tracking: count the turn
        s["turns"] = int(s.get("turns", 0)) + 1
        # mana starvation: note if the well ran dry
        if int(s["you"].get("mana", 1)) <= 0:
            s["mana_hit_zero"] = True
        if t == "attack":
            s["used_basic_attack"] = True
            out.append(self._hit(room, "you", "house", mind))
            win = self._check(room)
            if win:
                out.append(win)
                return out
        elif t == "focus":
            if s["you"]["focused"]:
                return [styled_story(
                    "you're already focused — attack to spend it.")]
            s["you"]["focused"] = True
            out.append(styled_story(
                "you steady your breathing — next hit +")
                + styled_number(50) + styled_story("%."))
        elif t == "fury":
            if s["you"]["fury_cd"] > 0:
                return [styled_story("fury is warming up — ")
                        + styled_number(s["you"]["fury_cd"])
                        + styled_story(" turn(s) left.")]
            out.append(self._hit(room, "you", "house", mind, mult=0.8))
            win = self._check(room)
            if not win:
                out.append(self._hit(room, "you", "house", mind,
                                     mult=0.8))
                win = self._check(room)
            s["you"]["fury_cd"] = 2
            if win:
                out.append(win)
                return out
            out.append(styled_story("you're spent — fury warms up ")
                       + styled_number(2)
                       + styled_story(" turns."))
        elif t == "defend":
            s["you"]["defending"] = True
            out.append(styled_story("you raise your guard."))
        elif t == "potion":
            # heal against max_hp, not the level-1 50 (H-31): a
            # levelled player heals up to their real max HP.
            if s["you"]["potions"] > 0 \
                    and s["you"]["hp"] < s["you"]["max_hp"]:
                s["you"]["potions"] -= 1
                s["you"]["hp"] = min(s["you"]["max_hp"],
                                     s["you"]["hp"] + 30)
                out.append(styled_story("potion — ")
                           + styled_number(s["you"]["hp"])
                           + styled_story(" HP (")
                           + styled_number(s["you"]["potions"])
                           + styled_story(" left)."))
            else:
                out.append(styled_story(
                    "no potion — or you're already full."))
                return out
        elif t.startswith("item "):
            item = t[5:].strip()
            msg = self._equip(room, player, item)
            if msg is None:
                out.append(f"you don't hold {item!r} — /game shop to "
                           "buy it.")
                return out
            out.append(msg)
        elif t.startswith("skill "):
            msg = self._cast_skill(room, player, t[6:].strip(), mind)
            if msg is None:
                out.append("no such skill — your moves: attack · focus · "
                           "fury · defend · potion · skill <name> · "
                           "combo <a> + <b> · item <gear>.")
                return out
            out.append(msg)
            win = self._check(room)
            if win:
                out.append(win)
                return out
        elif t.startswith("combo ") or t.startswith("dual "):
            ref = t[6:].strip() if t.startswith("combo ") else t[5:].strip()
            msg = self._dual_cast(room, player, ref, mind)
            if msg is None:
                out.append("no such pairing — your moves: attack · focus · "
                           "fury · defend · potion · skill <name> · "
                           "combo <a> + <b> · item <gear>.")
                return out
            out.append(msg)
            win = self._check(room)
            if win:
                out.append(win)
                return out
        else:
            out.append("attack · focus · fury · defend · potion · "
                       "skill <name> · item <gear>.")
            return out
        # the house answers
        self._house_act(room, mind, out)
        win = self._check(room)
        if win:
            out.append(win)
        else:
            extra = []
            if s["you"]["focused"]:
                extra.append("focused")
            if s["you"]["fury_cd"]:
                extra.append("fury in " + styled_number(s["you"]["fury_cd"]))
            tail = f" ({', '.join(extra)})" if extra else ""
            y = s["you"]
            vitals = (styled_number(f"{y['hp']}/{y['max_hp']}")
                      + styled_story(" HP"))
            if "max_mana" in y:
                vitals += (styled_story(" · ⚡")
                           + styled_number(f"{int(y.get('mana', 0))}/"
                                           f"{int(y['max_mana'])}")
                           + styled_story(" mana"))
            out.append(styled_story("your turn — ") + vitals
                       + styled_story(" (")
                       + styled_number(y["potions"])
                       + styled_story(f" potions){tail}."))
        return out

    def _house_skill_pick(self, room, mind) -> str | None:
        """Pick a skill for the house to cast this turn, or None.

        E-rank hunters are bare-knuckle brawlers; D+ cast.  The pick is
        tactical, not random: heal when bleeding, dodge when the player
        is focused (or a small feint chance), buff early, otherwise the
        hardest-hitting ready strike.  Forbidden techniques get their
        own instincts: siphon when hurt, dread early, execute the dying.
        """
        from ..skills import effective_def, lookup_skill
        s = room.state
        if int(s.get("house_skill", 0)) < 1:
            return None
        skills: dict[str, int] = s.get("house_skills", {})
        if not skills:
            return None
        cd = s.setdefault("house_skill_cd", {})
        used = s.setdefault("house_skill_used", [])
        house, you = s["house"], s["you"]
        ready = []
        for slug, tier in skills.items():
            # forbidden techniques live outside the learnable catalog
            defn = lookup_skill(slug)
            if defn is None:
                continue
            if int(cd.get(slug, 0)) > 0:
                continue
            if defn.once_per_battle and slug in used:
                continue
            ready.append((slug, effective_def(defn, int(tier))))
        if not ready:
            return None
        by_slug = {slug: d for slug, d in ready}
        # bleeding: the breath that saves lives — or the drink that
        # steals them back
        if "second_wind" in by_slug and \
                house["hp"] < house["max_hp"] * 0.45:
            return "second_wind"
        if "soul_siphon" in by_slug and \
                house["hp"] < house["max_hp"] * 0.6:
            return "soul_siphon"
        # the kill is close: no mercy
        if "executioner" in by_slug and \
                you["hp"] < you["max_hp"] * 0.35:
            return "executioner"
        # the player is winding up something big: vanish
        if "shadow_step" in by_slug and \
                (you.get("focused") or mind.rng.random() < 0.12):
            return "shadow_step"
        # roar — or dread — early while there's still fight left in it
        if house["hp"] > house["max_hp"] * 0.6 and not house.get("warcry_turns"):
            if "war_cry" in by_slug:
                return "war_cry"
            if "dread_aura" in by_slug and not you.get("atk_debuff"):
                return "dread_aura"
        # soften them up before the big swings
        if "bone_crusher" in by_slug and not you.get("def_debuff") \
                and mind.rng.random() < 0.5:
            return "bone_crusher"
        if "venom_fang" in by_slug and not you.get("poison") \
                and mind.rng.random() < 0.4:
            return "venom_fang"
        # otherwise the hardest ready strike
        strikes = [(slug, d) for slug, d in ready
                   if (d.mult or 0) > 0 or d.execute_mult > 0]
        if strikes:
            def _threat(sd):
                slug, d = sd
                base = (d.mult or 0) * (d.hits or 1)
                if slug == "executioner" and \
                        you["hp"] < you["max_hp"] * 0.5:
                    base = d.execute_mult
                if d.frenzy and house["hp"] < house["max_hp"] * 0.5:
                    base *= 1.5
                return base
            strikes.sort(key=_threat, reverse=True)
            return strikes[0][0]
        # pure debuff with no strike left to cast
        if "dread_aura" in by_slug:
            return "dread_aura"
        return None

    def _house_act(self, room: Room, mind: GameMind,
                   out: list[str]) -> None:
        """The house's turn, per the combat brain — focus, fury, guard,
        drink, swing, or (D+ hunters) cast a rolled skill."""
        from ..combat import tick_fighter
        s = room.state
        house = s["house"]
        pre_hp = int(house.get("hp", 0))
        out.extend(tick_fighter(house, s.get("house_skill_cd")))
        # the only venom on the house is the player's — its burn is
        # damage the player dealt, and it counts toward the score
        burned = max(0, pre_hp - max(0, int(house.get("hp", 0))))
        if burned:
            s["dmg_dealt"] = int(s.get("dmg_dealt", 0)) + burned
        # venom can finish the house before it acts
        if self._check(room):
            return
        # boss enrage: below the threshold, once per fight, the boss surges
        if (s.get("house_is_boss") and not s.get("house_enraged")
                and s.get("house_enrage_at", 0) > 0
                and house["hp"] <= house["max_hp"] * s["house_enrage_at"]):
            s["house_enraged"] = True
            mult = s.get("house_enrage_mult", 1.35)
            house["atk"] = int(house["atk"] * mult)
            out.append(
                styled_story("💢 ")
                + styled_name(s.get('house_name', 'the boss'))
                + styled_story(" ENRAGES — its attacks surge!"))
        if house["fury_cd"] > 0:
            house["fury_cd"] -= 1
        # a skilled hunter opens with technique, not fists
        pick = self._house_skill_pick(room, mind)
        if pick:
            msg = self._cast_skill(room, None, pick, mind,
                                   src="house", dst="you")
            if msg:
                out.append(msg)
                return
        # Phase 2: the house fights with its learned policy when one
        # is trained (the policy is per-game; the engine's mind is
        # shared, so it passes per call). The round is journaled for
        # the tactics retrain loop — state -> action -> fight outcome
        # (the label attaches at fight end, in _check). The try/finally
        # records on every exit path, so a mid-fury fight end still
        # journals the round that ended it.
        state = mind._combat_state(house, s["you"])
        move = mind.combat_move(house, s["you"],
                                skill=int(s.get("house_skill", 0)),
                                policy=self._tactics_policy())
        action = str(move.get("action", "attack"))
        you_before = int(s["you"].get("hp", 0))
        house_before = int(house.get("hp", 0))
        try:
            if move["action"] == "potion" and house["potions"] > 0:
                house["potions"] -= 1
                house["hp"] = min(house["max_hp"], house["hp"] + 30)
                out.append(styled_story("the house drinks — it'll be "
                                        "back at ")
                           + styled_number(50) + styled_story("."))
                return
            if move["action"] == "defend":
                house["defending"] = True
                out.append(styled_story("the house guards."))
                return
            if move["action"] == "focus" and not house["focused"]:
                house["focused"] = True
                out.append(styled_story(
                    "the house settles in — its next hit will land "
                    "harder."))
                return
            if move["action"] == "fury" and house["fury_cd"] <= 0:
                out.append(self._hit(room, "house", "you", mind, mult=0.8))
                if not self._check(room):
                    out.append(self._hit(room, "house", "you", mind,
                                         mult=0.8))
                house["fury_cd"] = 2
                return
            out.append(self._hit(room, "house", "you", mind))
        finally:
            self._journal_combat_round(room, state, action,
                                       you_before, house_before)

    def ai_turn(self, room, mind):
        return []

    def describe_options(self, room) -> list[str]:
        return ["attack", "focus", "fury", "defend", "potion"]

    def is_over(self, room):
        return room.state.get("done", False)

    def winner(self, room):
        if room.state["house"]["hp"] <= 0:
            # a boss kill in the weekly rotation is recorded by the
            # deepening hook at the finish.
            if room.state.get("house_is_boss") \
                    and room.state.get("weekly_boss"):
                wb = room.state["weekly_boss"]
                room.state["weekly_boss_kill"] = {
                    "week": wb.get("week", ""),
                    "boss": wb.get("boss", "")}
            return room.humans[0] if room.humans else None
        if room.state["you"]["hp"] <= 0:
            return Player(key="ai:arena", platform="ai",
                          name="The House", is_ai=True)
        return None

    def score(self, room, player):
        """Performance score: the damage the player dealt this fight.

        ``dmg_dealt`` accumulates where damage is actually applied
        (strikes and skills in ``_hit``, combo second strikes, and
        the player's venom burning in ``_house_act``), so a loss
        still scores the beating the player gave — winning is
        ``winner()``'s job, not the score's. Landing the kill adds a
        finish bonus: a flat purse for the kill, more for walking
        away with your own HP intact, and half again for a brutal
        finish. A fight where the player did nothing scores 0.
        """
        if player is not None and getattr(player, "is_ai", False):
            return 0
        s = room.state
        dmg = int(s.get("dmg_dealt", 0) or 0)
        if dmg <= 0:
            return 0
        total = dmg
        if int(s.get("house", {}).get("hp", 1)) <= 0:
            you = s.get("you", {})
            max_hp = max(1, int(you.get("max_hp", 50) or 50))
            hp_left = max(0, int(you.get("hp", 0) or 0))
            total += 25 + int(25 * hp_left / max_hp)
            if s.get("brutal_finish") == "you":
                total += dmg // 2
        return total

    def describe_state(self, room):
        s = room.state
        base = (styled_name("you") + " "
                + styled_number(s["you"]["hp"]) + " HP · "
                + styled_name(s.get("house_name", "the house")) + " "
                + styled_number(s["house"]["hp"]) + " HP")
        if s.get("player_power") and s.get("house_power"):
            base += (" · ⚡" + styled_number(s["player_power"])
                     + " vs " + styled_number(s["house_power"]))
        return base


# ── escape room ──────────────────────────────────────────────────────────────

PUZZLES: tuple[dict[str, Any], ...] = (
    {"kind": "number", "prompt": "Lock 1 — a dial: 'twice nine, plus the "
     "number of letters in the word door' — what number?", "answer": "26",
     "hint": "18 + 4"},
    {"kind": "word", "prompt": "Lock 2 — a word wheel: 'I speak without "
     "a mouth and hear without ears. What am I?'", "answer": "echo",
     "hint": "a sound returning"},
    {"kind": "number", "prompt": "Lock 3 — a code: 'the square of 7 minus "
     "the square of 5' — what number?", "answer": "24", "hint": "49 − 25"},
    {"kind": "word", "prompt": "Lock 4 — a cipher plate: 'the opposite of "
     "north, in one word' — what word?", "answer": "south", "hint": "go down the map"},
    {"kind": "number", "prompt": "Lock 5 — a sequence plate: 2, 6, 18, "
     "54, … — what number comes next?", "answer": "162", "hint": "×3 each step"},
    {"kind": "word", "prompt": "Lock 6 — a mirror plate: 'what small boat "
     "reads the same forwards and backwards, in one word?'",
     "answer": "kayak", "hint": "you sit in it, it bobs"},
)


class EscapeRoomGame(MultiGame):
    name = "escape"
    description = "6 locks, 3 strikes each — the table breaks out together"
    min_players = 1
    max_players = 6
    ai_seats = 1
    move_timeout = 180
    rules = ("Six locks, in order. On your turn: 'answer <your guess>' "
             "(or 'hint' for a nudge, or 'use keycard' if you own one). "
             "Three wrong attempts across the table on one lock and it "
             "seals forever — the room wins. Break all six and the door "
             "is yours. The house tries too — it's good, but it misses. "
             "/game escape build: author your own room — 'lock <prompt> "
             "| <answer> | <hint>' six times, then the table plays it, "
             "and the room joins the group's pool. /game escape play:<id> "
             "plays a player-authored room.")

    #: authoring variants.
    variants = {
        "build": "author your own 6 locks — the room joins the pool",
        "play:<id>": "play a player-authored room by id",
    }

    def new_state(self, rng: random.Random,
                  variant: str = "") -> dict[str, Any]:
        variant = (variant or "").strip().lower()
        if variant == "build":
            return {"puzzles": [], "lock": 0, "fails": 0,
                    "max_fails": 3, "hints_used": 0, "done": False,
                    "consumed": {}, "authoring": True,
                    "authored_room": True, "variant": variant}
        if variant.startswith("play:"):
            return {"puzzles": list(PUZZLES), "lock": 0, "fails": 0,
                    "max_fails": 3, "hints_used": 0, "done": False,
                    "consumed": {}, "variant": variant,
                    "play_id": variant[5:]}
        return {"puzzles": list(PUZZLES), "lock": 0, "fails": 0,
                "max_fails": 3, "hints_used": 0, "done": False,
                "consumed": {}, "variant": variant}

    def load_shared(self, db, room):
        # play:<id> — a player-authored room from the group's pool.
        play_id = room.state.get("play_id")
        if not play_id:
            return
        try:
            from ..deepening import submitted_pool
            pool = submitted_pool(db, "escape_room", room.chat_key,
                                  limit=50)
            for entry in pool:
                if str(entry.get("id")) != str(play_id):
                    continue
                locks = entry.get("locks") or []
                puzzles = []
                for lock in locks:
                    if lock.get("prompt") and lock.get("answer"):
                        puzzles.append({
                            "kind": "word",
                            "prompt": str(lock["prompt"]),
                            "answer": str(lock["answer"]),
                            "hint": str(lock.get("hint") or "think.")})
                if len(puzzles) >= 1:
                    room.state["puzzles"] = puzzles
                    room.state["submitted_room"] = True
                return
        except Exception:  # noqa: BLE001
            pass

    def setup(self, room, mind):
        if room.state.get("authoring"):
            return ("✍️ escape room — author mode. Define 6 locks:\n"
                    "'lock <prompt> | <answer> | <hint>'\n"
                    "e.g. 'lock I have keys but no locks | keyboard | "
                    "you type on it'. When the sixth lock lands, the "
                    "table plays your room — and it joins the group's "
                    "pool for later games.")
        p = room.state["puzzles"][0]
        n = len(room.state["puzzles"])
        tag = " — ✍️ a player-authored room" \
            if room.state.get("submitted_room") else ""
        return (f"escape room — the door is {n} locks deep.{tag}\n"
                f"{p['prompt']}\n"
                f"'answer <guess>', 'hint', or 'use keycard'. "
                f"the house is looking too.")

    def _cur(self, room: Room) -> dict[str, Any]:
        return room.state["puzzles"][room.state["lock"]]

    def _advance(self, room: Room) -> list[str]:
        s = room.state
        s["lock"] += 1
        s["fails"] = 0
        if s["lock"] >= len(s["puzzles"]):
            s["done"] = True
            return ["🏁 the last lock turns. the door opens — the table "
                    "walks out together."]
        p = s["puzzles"][s["lock"]]
        return [f"lock {s['lock']+1}/{len(s['puzzles'])} — {p['prompt']}"]

    def _attempt(self, room: Room, who: str, text: str) -> list[str]:
        s = room.state
        p = self._cur(room)
        t = re.sub(r"answer\s*", "", text.strip().lower())
        if not t:
            return ["'answer <your guess>' — or 'hint'."]
        a = p["answer"].lower()
        if a in t or t in a or (a.isdigit() and a in t):
            out = [f"{who} cracks it — {p['answer']}."]
            out.extend(self._advance(room))
            return out
        s["fails"] += 1
        left = s["max_fails"] - s["fails"]
        if left <= 0:
            s["done"] = True
            return [f"{who} is wrong — and the lock seals itself. "
                    f"the room keeps everyone. 🏁"]
        out = [f"{who} is wrong. {left} strikes left on this lock."]
        if s["fails"] == 2:
            out.append(f"the room offers a hint: {p['hint']}")
        return out

    def on_move(self, room, player, text, mind):
        s = room.state
        t = text.strip().lower()
        if s.get("authoring"):
            # authoring: 'lock <prompt> | <answer> | <hint>' — six
            # locks, then the room opens for play and joins the
            # group's pool (the deepening hook saves it).
            if not t.startswith("lock "):
                return [f"author mode — define lock "
                        f"{len(s['puzzles']) + 1}/6: 'lock <prompt> | "
                        "<answer> | <hint>'."]
            parts = [p.strip() for p in t[5:].split("|")]
            if len(parts) != 3 or not all(parts):
                return ["'lock <prompt> | <answer> | <hint>' — all "
                        "three parts, separated by |."]
            s["puzzles"].append({"kind": "word", "prompt": parts[0],
                                 "answer": parts[1], "hint": parts[2]})
            if len(s["puzzles"]) < 6:
                return [f"lock {len(s['puzzles'])}/6 set — "
                        f"{6 - len(s['puzzles'])} to go."]
            s["authoring"] = False
            s.setdefault("submitted", []).append(
                {"kind": "escape_room",
                 "payload": {"locks": list(s["puzzles"])},
                 "author_key": player.key,
                 "author_name": player.name})
            p = s["puzzles"][0]
            return ["✍️ the room is built — 6 locks, and it joins the "
                    "group's pool.\n"
                    f"lock 1/6 — {p['prompt']}\n"
                    "'answer <guess>', 'hint', or 'use keycard'."]
        if t.startswith("hint"):
            s["hints_used"] += 1
            return [f"hint: {self._cur(room)['hint']}"]
        if t.startswith("use keycard"):
            inv = s.get("inventory", {}).get(player.key, {})
            if int(inv.get("keycard", 0)) > 0:
                inv["keycard"] = int(inv["keycard"]) - 1
                s["consumed"].setdefault(player.key, {})
                s["consumed"][player.key]["keycard"] = \
                    int(s["consumed"][player.key].get("keycard", 0)) + 1
                out = ["the keycard hums — the lock takes it and opens."]
                out.extend(self._advance(room))
                return out
            return ["you don't own a keycard — /game shop (it's 🪙 500)."]
        if t.startswith("answer"):
            return self._attempt(room, player.name, t)
        return self._attempt(room, player.name, "answer " + t)

    def ai_turn(self, room, mind):
        s = room.state
        if s.get("authoring") or not s.get("puzzles"):
            return []
        # the house solves known locks with 40% — a real teammate
        if mind.rng.random() < 0.4:
            p = self._cur(room)
            out = [f"{room.current.name} cracks it — {p['answer']}."]
            out.extend(self._advance(room))
            return out
        if mind.rng.random() < 0.5:
            out = [f"{room.current.name} tries a guess — the lock "
                   "shakes its head."]
            s["fails"] += 1
            left = s["max_fails"] - s["fails"]
            if left <= 0:
                s["done"] = True
                out.append("the lock seals. the room wins. 🏁")
            else:
                out.append(f"{left} strikes left.")
            return out
        return []

    def describe_options(self, room) -> list[str]:
        return ["hint", "use keycard"]

    def is_over(self, room):
        return room.state.get("done", False)

    def winner(self, room):
        if room.state["lock"] >= len(room.state["puzzles"]):
            # co-op win: the table escaped together — every human
            # at the table won (contrast the old "draw", which paid
            # draw rate for a shared victory).
            return "all"
        return Player(key="ai:escape", platform="ai", name="The Room",
                      is_ai=True)

    #: the DM narrates the breakout (or the room keeping its guests)
    dm_finale = True

    def dm_finale_event(self, room):
        s = room.state
        if s.get("lock", 0) >= len(s.get("puzzles", [])):
            names = ", ".join(p.name for p in room.humans) or "the table"
            return (f"{names} crack the last lock — the door swings open, "
                    f"the room lets them go")
        return "the locks hold — the room keeps its guests a while longer"

    def score(self, room, player):
        return room.state["lock"] * 10 - room.state["hints_used"] * 2

    def describe_state(self, room):
        s = room.state
        return (f"lock {min(s['lock'] + 1, len(s['puzzles']))}/"
                f"{len(s['puzzles'])} · strikes: {s['fails']}/"
                f"{s['max_fails']}")


# ── political simulator ──────────────────────────────────────────────────────

PLEDGES: tuple[str, ...] = (
    "I will plant a tree on every street corner.",
    "I will turn the town clock back to 3:33 — the good hours.",
    "I will make the market pay for its own stalls.",
    "I will build a bridge, and name it after nobody.",
    "I will give the library a second door.",
    "I will tax the fog 10% on market days.",
    "I will appoint a committee for the fountain.",
    "I will make the town band play exactly one song a year.",
)


class PoliticalGame(MultiGame):
    name = "political"
    description = "3 elections — pledge, campaign, vote, be mayor"
    min_players = 2
    max_players = 6
    ai_seats = 2
    needs_group = True
    move_timeout = 120
    rules = ("Everyone here is a candidate. Three elections, each for a "
             "different office — sheriff, then treasurer, then mayor — "
             "each with two phases: campaign (your turn: a pledge — your "
             "words or 'pledge N' from the board) and vote (your turn: a "
             "candidate's name — you can vote yourself). Most votes wins "
             "the election and the office. Each office carries a real "
             "power: the sheriff gets a second free veto, the treasurer "
             "banks +15 score, and the mayor breaks ties — in the "
             "mayoral election a tie goes to the tied candidate who "
             "pledged first. Other ties void the election. After 3, the "
             "most election wins makes mayor. One free 'veto <name>' per "
             "game cancels one vote — a Veto Token (/game shop, 🪙 250) "
             "buys another.")
    howto = ("\U0001f5f3\ufe0f Political is live — /game join to run (up to 6 candidates).\n"
             "3 elections, one office each: sheriff, treasurer, mayor. Each: campaign (your turn: make a pledge), then vote "
             "(name a candidate — yourself counts).\n"
             "Most votes takes the election and the office. Offices carry powers: sheriff +1 free veto, treasurer +15 score, mayor breaks ties "
             "(a mayoral tie goes to whoever pledged first).\n"
             "One free 'veto <name>' per game cancels a single vote — a "
             "Veto Token buys another.")

    #: the office fought over in each of the three elections, in
    #: order — sheriff first so the extra veto is usable in the
    #: elections after it, mayor last so the tie-break decides the
    #: final office.
    OFFICES: tuple[str, ...] = ("sheriff", "treasurer", "mayor")

    #: what each office is worth inside the game.
    OFFICE_POWERS: dict[str, str] = {
        "sheriff": "a second free veto for the rest of the game",
        "treasurer": "+15 score at the finish (the purse)",
        "mayor": "breaks ties — a mayoral tie goes to whoever pledged first",
    }

    def _office(self, room) -> str:
        idx = int(room.state.get("election", 1)) - 1
        if 0 <= idx < len(self.OFFICES):
            return self.OFFICES[idx]
        return self.OFFICES[-1]

    def new_state(self, rng: random.Random) -> dict[str, Any]:
        return {"election": 1, "elections": 3, "phase": "campaign",
                "pledged": {}, "votes": {}, "wins": {}, "done": False,
                "veto_used": {},
                # office → winner key, in election order — the
                # finish hook persists it as the group's office
                # holders, and score()/veto read the powers off it.
                "office_wins": {},
                # every pledge ever made, per candidate — the mayor's
                # pledges become group quests at the finish.
                "all_pledges": {}}

    def setup(self, room, mind):
        s = room.state
        for p in room.players:
            s["wins"][p.key] = 0
        names = ", ".join(p.name for p in room.players)
        office = self._office(room)
        return (f"political — candidates: {names}.\n"
                f"election 1/3 for {office} "
                f"({self.OFFICE_POWERS[office]}), campaign phase — "
                f"{room.players[0].name}, your pledge "
                f"(your words, or 'pledge 1–8').\n"
                "the mayor's pledges become group quests — "
                "keep them with '/game pledges'.")

    def _candidates(self, room: Room) -> list[Player]:
        return list(room.players)

    def _election_over(self, room: Room) -> bool:
        s = room.state
        return all(p.key in s["pledged"] for p in self._candidates(room))

    def _vote_over(self, room: Room) -> bool:
        s = room.state
        return all(p.key in s["votes"]
                   for p in self._candidates(room))

    def _tally(self, room: Room) -> list[str]:
        s = room.state
        counts: dict[str, int] = {}
        for target in s["votes"].values():
            if target:
                counts[target] = counts.get(target, 0) + 1
        lines = ["the ballot counts: " +
                 ", ".join(f"{room.player(k).name} {v}"
                           for k, v in counts.items()) or "empty"]
        office = self._office(room)
        if counts:
            top = max(counts.values())
            leaders = [k for k, v in counts.items() if v == top]
            if len(leaders) == 1:
                winner_key = leaders[0]
            elif office == "mayor":
                # the mayoral power: a tie goes to the tied
                # candidate who pledged first (pledge order is
                # insertion order of the pledged map).
                pledged_order = list(s.get("pledged", {}).keys())
                winner_key = min(
                    leaders,
                    key=lambda k: pledged_order.index(k)
                    if k in pledged_order else len(pledged_order))
                lines.append("a tie — but the mayoral power breaks it: "
                             "the tied candidate who pledged first takes it.")
            else:
                winner_key = None
            if winner_key is not None:
                w = room.player(winner_key)
                s["wins"][winner_key] = int(s["wins"].get(winner_key, 0)) + 1
                s.setdefault("office_wins", {})[office] = winner_key
                lines.append(f"{w.name if w else '?'} wins election "
                             f"{s['election']} and takes the office of "
                             f"{office} ({self.OFFICE_POWERS[office]}).")
            else:
                lines.append("a tie — the election is void.")
        else:
            lines.append("nobody voted — a void election.")
        s["election"] += 1
        if s["election"] > s["elections"]:
            s["done"] = True
            best = max(s["wins"].items(), key=lambda kv: kv[1],
                       default=("", 0))
            w = room.player(best[0]) if best[0] else None
            lines.append("🏁 the final count — " +
                         (f"**{w.name} is mayor** with {best[1]} "
                          f"elections." if (w and best[1] > 0)
                          else "no clear mayor — the town keeps "
                          "campaigning."))
            # the mayor's pledges become group quests — the
            # deepening hook saves them at the finish.
            if w is not None and best[1] > 0:
                pledges = (s.get("all_pledges") or {}).get(best[0], [])
                s["pledges"] = [{"mayor_key": w.key,
                                 "mayor_name": w.name,
                                 "pledge": p} for p in pledges]
                if pledges:
                    lines.append(f"📜 {w.name}'s pledges are now group "
                                 "quests — '/game pledges' to see them, "
                                 "'/game pledge done <n>' pays 🪙 50 "
                                 "when one is kept.")
            # the offices won stand as the group's office holders —
            # the deepening hook persists them at the finish.
            s["offices"] = [
                {"office": office,
                 "holder_key": key,
                 "holder_name": (room.player(key).name
                                 if room.player(key) else key)}
                for office, key in (s.get("office_wins") or {}).items()]
            if s["offices"]:
                holders = ", ".join(
                    f"{o['holder_name']} ({o['office']})"
                    for o in s["offices"])
                lines.append(f"🏛️ office holders: {holders}.")
        else:
            s["phase"] = "campaign"
            s["pledged"], s["votes"] = {}, {}
            first = room.players[0]
            office = self._office(room)
            lines.append(f"election {s['election']}/{s['elections']} for "
                         f"{office} ({self.OFFICE_POWERS[office]}) — "
                         f"campaign phase. {first.name}, your pledge?")
        return lines

    def on_move(self, room, player, text, mind):
        s = room.state
        t = text.strip()
        tl = t.lower()
        if s["phase"] == "campaign":
            if tl.startswith("pledge ") and tl[7:].strip().isdigit():
                n = int(tl[7:].strip())
                if 1 <= n <= len(PLEDGES):
                    s["pledged"][player.key] = PLEDGES[n - 1]
                    s.setdefault("all_pledges", {}).setdefault(
                        player.key, []).append(PLEDGES[n - 1])
                    out = [f"{player.name} pledges: “{PLEDGES[n-1]}”"]
                else:
                    return ["pledge 1 through 8 — or your own words."]
            elif len(tl) >= 3:
                s["pledged"][player.key] = t[:200]
                s.setdefault("all_pledges", {}).setdefault(
                    player.key, []).append(t[:200])
                out = [f"{player.name} pledges: “{t[:200]}”"]
            else:
                return ["a real pledge — your words, or 'pledge N'."]
        else:  # voting
            if tl.startswith("veto "):
                target = tl[5:].strip().lower()
                match = None
                for v, cand in list(s["votes"].items()):
                    c = room.player(cand)
                    if c and target in c.name.lower():
                        match = (v, c)
                        break
                if match is None:
                    return ["veto a candidate who already voted — "
                            "'veto <name>'."]
                used = int(s["veto_used"].get(player.key, 0))
                spent_token = False
                # the sheriff's power: a second free veto for the
                # rest of the game (one free veto otherwise).
                free_vetoes = 1
                if (s.get("office_wins") or {}).get("sheriff") \
                        == player.key:
                    free_vetoes = 2
                if used >= free_vetoes:
                    # the free veto is spent — a Veto Token buys
                    # another (the shop item's consumer).
                    if not spend_mirrored_item(room, player, "veto"):
                        return ["your free veto is spent — buy a Veto "
                                "Token ('/game shop buy veto', 🪙 250) "
                                "for another."]
                    spent_token = True
                v, c = match
                s["votes"][v] = None
                s["veto_used"][player.key] = used + 1
                note = " (Veto Token spent)" if spent_token else ""
                out = [f"{player.name} vetoes {c.name}'s vote. "
                       f"the ballot shrinks.{note}"]
                if self._vote_over(room):
                    out.extend(self._tally(room))
                return out
            for p in self._candidates(room):
                if tl and (p.name.lower() in tl or tl in p.name.lower()):
                    s["votes"][player.key] = p.key
                    out = [f"{player.name} votes {p.name}."]
                    if self._vote_over(room):
                        out.extend(self._tally(room))
                    return out
            names = ", ".join(p.name for p in self._candidates(room))
            return [f"vote a candidate: {names} (or 'veto <name>')."]
        if self._election_over(room) and s["phase"] == "campaign":
            s["phase"] = "vote"
            s["votes"] = {}
            out.append("the pledges are on the board. voting — name a "
                       "candidate (you can vote yourself).")
        return out

    def ai_turn(self, room, mind):
        s = room.state
        me = room.current
        if s["phase"] == "campaign" and me.key not in s["pledged"]:
            pledge = mind.choice(list(PLEDGES),
                                 "political campaign pledge")
            s["pledged"][me.key] = pledge
            out = [f"{me.name} pledges: “{pledge}”"]
            if self._election_over(room):
                s["phase"] = "vote"
                s["votes"] = {}
                out.append("the pledges are on the board. voting — "
                           "name a candidate.")
            return out
        if s["phase"] == "vote" and me.key not in s["votes"]:
            cands = self._candidates(room)
            # the house votes strategically: favors whoever pledged
            # something the table liked most (pledge length as a
            # deterministic stand-in for "conviction")
            weights = {p.key: len(s["pledged"].get(p.key, "")) +
                       mind.rng.random() * 6 for p in cands}
            pick = max(weights.items(), key=lambda kv: kv[1])
            s["votes"][me.key] = pick[0]
            out = [f"{me.name} votes {room.player(pick[0]).name}."]
            if self._vote_over(room):
                out.extend(self._tally(room))
            return out
        return []

    def describe_options(self, room) -> list[str]:
        s = room.state
        if s.get("phase") == "vote":
            # vote by name — every candidate is a button.
            return [p.name for p in self._candidates(room)]
        # campaign: the eight stock pledges are buttons; free-text
        # pledges still work by typing.
        return [f"pledge {i}" for i in range(1, len(PLEDGES) + 1)]

    def is_over(self, room):
        return room.state.get("done", False)

    def winner(self, room):
        best = max(room.state.get("wins", {}).items(),
                   key=lambda kv: kv[1], default=("", 0))
        w = room.player(best[0]) if best[0] else None
        if w is None or best[1] == 0:
            return "draw"
        if w.is_ai:
            return w
        return w

    def score(self, room, player):
        pts = int(room.state.get("wins", {}).get(player.key, 0)) * 10
        # the treasurer's power: the purse pays +15 at the finish.
        if (room.state.get("office_wins") or {}).get("treasurer") \
                == player.key:
            pts += 15
        return pts

    def describe_state(self, room):
        s = room.state
        holders = " · ".join(
            f"{room.player(k).name if room.player(k) else k} ({o})"
            for o, k in (s.get("office_wins") or {}).items())
        base = (f"election {min(s['election'], s['elections'])}/"
                f"{s['elections']} · office: {self._office(room)} · "
                f"phase: {s['phase']} · standings: "
                + " · ".join(f"{room.player(k).name if room.player(k) else k} "
                             f"{v}" for k, v in s["wins"].items()))
        return base + (f" · offices: {holders}" if holders else "")


AMBITIOUS_GAMES: tuple[MultiGame, ...] = (
    WorldGame(), BattleArenaGame(), EscapeRoomGame(), PoliticalGame(),
)
