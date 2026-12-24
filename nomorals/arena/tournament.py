"""Arena championship: the generated tournament season.

The festival calendar names a tournament day and the duel
packets can draw a bracket, but until now nothing in the world
could actually be *entered*, played, backed by a crowd, or won.
This department is that missing season, composed with the
departments around it instead of beside them:

* **Generated, never a preset season.**  Each tenant season
  composes its own championship from seeded slots: a discipline
  (form x surface x scoring x per-round twists), a name checked
  for novelty against the tenant's own history, a venue district
  from the generated world map, and the month's generated
  festival as its frame.  A saga brief (the current chapter's
  pressure, when the integrator passes one) bends the twist.
  Same tenant + season reproduces the same championship on every
  surface; a different tenant lives a different one.
* **A real field.**  Members enter for a fee; a persistent NPC
  roster (names, factions, districts, traits, ratings, careers)
  fills the remaining slots so a quiet group still gets a full
  bracket and a busy group gets a waitlist with promotion and
  refunds.  Seeding is by rating, standard bracket order, byes
  to the top seeds when the field is not a power of two.
* **Matches members can steer.**  An entrant picks a tactic
  (press / balance / counter) before their match; NPCs pick
  theirs seeded.  Outcomes are deterministic per match (replay
  reproduces them), rating-aware, upset-capable, narrated from
  composed lines, and ratings/careers persist across seasons.
  A third-place match, a giant-killer honour and a crowd
  favourite honour mean losing a semifinal is not the end of
  the story.
* **A conserved crowd economy.**  Entry fees and a capped,
  labelled sponsor seed form the prize pool; spectator backing
  is parimutuel in two markets (champion futures and per-match),
  escrowed on placement, settled exactly once with a disclosed
  rake to the treasury, largest-remainder integer payouts, and
  full refunds when nobody backed the winner or a match is
  forfeited/cancelled.  Backing never moves a match outcome:
  the crowd buys a share of the pool, not a result.  Entrants
  may back only themselves in futures and never a match they
  play in.  ``minted - burned`` always equals wallets +
  treasury + escrow (:meth:`TournamentHall.audit_conservation`).
* **Titles, honours, hooks.**  The champion carries a generated
  title into the hall of fame; careers, streaks and honours
  persist per tenant.  Every transition emits news/saga hooks
  (headline + department pressure) for the integrator to publish
  into the living news feed and saga; nothing here sends.
* **Buttons everywhere, public-first.**  Every reply carries a
  WhatsApp render, a Telegram keyboard and a numbered fallback
  from the one menu model, with dynamic actions (enter, back a
  named entrant, pick a tactic) and per-member numbered-pick
  sessions.  Any member of any group may view, enter and back;
  only group owner/admin may force a round or cancel (with full
  refunds).  Display names are phone/JID-redacted and member
  keys never appear in a reply or view.

Money legs: unbound, the department keeps its own book
(genesis grants and the sponsor seed are labelled ``fake``).
Bound via :meth:`TournamentHall.bind_economy` (wave 51 wiring),
every leg rides the canonical group ledger through
``EconomyBinding`` discipline: entry/backing debits move
member -> ``cup:escrow``, prizes/refunds/rake move escrow ->
member/treasury, the sponsor seed is treasury-funded only (no
mint into the real supply), and every leg carries a
deterministic ``arena:cup:`` op id so a crash/retry dedupes in
the ledger exactly once.  No network, no sends.
"""
from __future__ import annotations

import copy
import hashlib
import math
import random
import time
from datetime import datetime, timezone
from typing import Any

from ..community.group_economy import canonical_member_key
from .empire import format_big, redact_phones, safe_name
from .festival import generate_festival_month, generate_world_map
from .menus import Menu, MenuAction, render_numbered, \
    render_telegram, render_whatsapp

__all__ = [
    "TournamentError", "TournamentHall", "TACTICS",
    "TOURNAMENT_COMMAND_INTENTS", "declared_tournament_commands",
    "resolve_tournament_policy", "generate_championship",
    "allocate_exact", "catalog_entries", "control_entries",
    "parity_cells", "tournament_integrator_bundle",
    "audit_tournament",
]

TACTICS = ("press", "balance", "counter")
# press beats counter, counter beats balance, balance beats press
_BEATS = {"press": "counter", "counter": "balance",
          "balance": "press"}

TOURNAMENT_COMMAND_INTENTS: tuple[dict[str, Any], ...] = (
    {"name": "arena_tournament", "aliases": ["tournament", "cup"],
     "args": "", "phase": "any", "menu": "tournament",
     "blurb": "This season's generated championship: field, "
              "bracket, pool, your place in it"},
    {"name": "arena_tournament_enter", "aliases": ["cup_enter"],
     "args": "", "phase": "any", "menu": "tournament",
     "blurb": "Enter the championship (fee to the prize pool)"},
    {"name": "arena_tournament_withdraw",
     "aliases": ["cup_withdraw"], "args": "", "phase": "any",
     "menu": "tournament",
     "blurb": "Withdraw before seeding (fee refunded)"},
    {"name": "arena_tournament_bet", "aliases": ["cup_bet"],
     "args": "<entrant> <amount> [match]", "phase": "any",
     "menu": "tournament",
     "blurb": "Back an entrant: champion futures or a match, "
              "parimutuel pool"},
    {"name": "arena_tournament_tactic", "aliases": ["cup_tactic"],
     "args": "<press|balance|counter>", "phase": "any",
     "menu": "tournament",
     "blurb": "Pick your tactic for your next match"},
    {"name": "arena_tournament_bracket",
     "aliases": ["cup_bracket"], "args": "", "phase": "any",
     "menu": "tournament",
     "blurb": "The full bracket with scores and backing pools"},
    {"name": "arena_tournament_honours",
     "aliases": ["cup_honours", "hall_of_fame"], "args": "",
     "phase": "any", "menu": "tournament",
     "blurb": "Hall of fame, titles and your career record"},
    {"name": "arena_tournament_advance",
     "aliases": ["cup_advance"], "args": "[force|cancel]",
     "phase": "any", "menu": "tournament",
     "blurb": "Play due rounds (owner/admin may force/cancel)"},
)


def declared_tournament_commands() -> list[dict[str, Any]]:
    return [dict(c) for c in TOURNAMENT_COMMAND_INTENTS]


class TournamentError(ValueError):
    """Refused loudly, never silently defaulted."""


# ── policy ────────────────────────────────────────────────────────

_DEFAULT_POLICY = {
    "field_size": 8,            # entrants incl. NPC fill, 4..16
    "entry_fee": 500,           # sparks, member -> prize pool
    "sponsor_seed": 5_000,      # capped fake sponsor leg
    "min_bet": 50,
    "max_bet": 50_000,          # per backing slip
    "default_stake": 250,       # button backing stake
    "rake_bps": 500,            # 5% of settled backing pools
    "registration_hours": 24.0,
    "round_hours": 12.0,
    "rest_hours": 24.0,         # between seasons
    "npc_roster": 24,
}


def resolve_tournament_policy(
        cfg: dict[str, Any] | None) -> dict[str, Any]:
    """Tenant championship policy, clamped: config tunes, never
    breaks the bracket or the pool."""
    raw = (cfg or {}).get("tournament") or {}
    if not isinstance(raw, dict):
        raw = {}
    pol = dict(_DEFAULT_POLICY)
    for key in pol:
        if key in raw:
            try:
                pol[key] = type(pol[key])(raw[key])
            except (TypeError, ValueError):
                pass
    pol["field_size"] = max(4, min(16, int(pol["field_size"])))
    pol["entry_fee"] = max(0, min(1_000_000, int(pol["entry_fee"])))
    pol["sponsor_seed"] = max(
        0, min(10_000_000, int(pol["sponsor_seed"])))
    pol["min_bet"] = max(1, int(pol["min_bet"]))
    pol["max_bet"] = max(pol["min_bet"],
                         min(100_000_000, int(pol["max_bet"])))
    pol["default_stake"] = max(
        pol["min_bet"], min(pol["max_bet"],
                            int(pol["default_stake"])))
    pol["rake_bps"] = max(0, min(2_000, int(pol["rake_bps"])))
    for key in ("registration_hours", "round_hours", "rest_hours"):
        pol[key] = max(0.05, min(24 * 30, float(pol[key])))
    pol["npc_roster"] = max(8, min(64, int(pol["npc_roster"])))
    return pol


# ── generation banks (slots, never a preset season) ──────────────

_FORMS = ("Lantern Relay", "Duel of Wits", "Rhythm Clash",
          "Market Sprint", "Harbour Hunt", "Debate Slam",
          "Craft-Off", "Quiz Gauntlet", "Drum Circle",
          "Signal Chase", "Garden Trial", "Ledger Race")
_SURFACES = ("the floodlit steps", "a rooftop circuit",
             "the night-market lanes", "a river barge deck",
             "the velvet arcade", "an open-air amphitheatre",
             "the harbour boardwalk", "a lantern-lit courtyard")
_SCORING = ("best of three legs", "first to five points",
            "best of five legs", "two legs and a decider")
_TWISTS = ("the crowd picks the opening challenge",
           "a sudden-death decider if legs are level",
           "the venue lights dim for the final leg",
           "a wildcard challenge card is drawn live",
           "the underdog chooses the first surface",
           "form from the last round carries a small edge",
           "the commentators call every leg in rhyme",
           "a comeback leg is worth double after a loss")
_NAME_ADJ = ("Golden", "Velvet", "Midnight", "Crimson", "Solar",
             "Lunar", "Amber", "Emerald", "Electric", "Ivory",
             "Scarlet", "Onyx", "Copper", "Jade", "Ember",
             "Crystal", "Patient", "Roaring", "Hidden", "Lucky")
_NAME_NOUN = ("Lantern", "Drum", "River", "Crown", "Signal",
              "Harvest", "Mirror", "Spark", "Bridge", "Garden",
              "Harbour", "Bell", "Vault", "Storm", "Key", "Map")
_TROPHIES = ("Cup", "Championship", "Trophy", "Crown", "Laurel")
_TITLE_SHAPES = ("{adj} Champion of {place}",
                 "Keeper of the {noun} {trophy}",
                 "{place}'s {adj} {noun}",
                 "The {adj} {noun} of {place}")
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
_TRAITS = ("ice-cold under pressure", "a crowd-pleasing showboat",
           "a patient tactician", "all heart, no brakes",
           "a quiet giant-killer", "a veteran of a dozen finals",
           "a rising name nobody can price",
           "unbeaten when the lights dim")
_NARRATIVE = (
    "{winner} takes it {score} — {loser} made them earn every leg.",
    "{score} to {winner}; the {venue} crowd is on its feet.",
    "{winner} closes it out {score} after a nervy middle leg.",
    "A {score} win for {winner}, and {loser} leaves to applause.",
)
_UPSET_LINE = ("UPSET: {winner} ({wr}) topples {loser} ({lr}) "
               "{score} — the backing pool just caught fire.")


def _rng(*parts: Any) -> random.Random:
    digest = hashlib.sha256(
        "\x1f".join(str(p) for p in parts).encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


def _fp(*parts: Any) -> str:
    return hashlib.sha256(
        "\x1f".join(str(p) for p in parts).encode()).hexdigest()[:12]


def allocate_exact(pool: int, weights: dict[str, int],
                   ) -> dict[str, int]:
    """Split ``pool`` by integer weights, largest remainder,
    deterministic tie-break: the parts always sum to the pool."""
    pool = int(pool)
    total = sum(max(0, int(w)) for w in weights.values())
    if pool <= 0 or total <= 0:
        return {k: 0 for k in weights}
    out: dict[str, int] = {}
    remainders: list[tuple[int, str]] = []
    for key in sorted(weights):
        share, rem = divmod(pool * max(0, int(weights[key])), total)
        out[key] = share
        remainders.append((rem, key))
    dust = pool - sum(out.values())
    for _rem, key in sorted(remainders, reverse=True)[:dust]:
        out[key] += 1
    return out


def generate_championship(tenant: str, season: int, now: float, *,
                          cfg: dict[str, Any] | None = None,
                          past_names: Any = (),
                          saga_brief: dict[str, Any] | None = None,
                          ) -> dict[str, Any]:
    """Compose one championship.  Pure function of (tenant,
    season, month, policy, history, saga pressure): replaying
    genesis reproduces it on every surface."""
    pol = resolve_tournament_policy(cfg)
    rng = _rng("championship", tenant, season)
    past = set(past_names or ())
    name = ""
    for _attempt in range(32):
        name = (f"{rng.choice(_NAME_ADJ)} {rng.choice(_NAME_NOUN)} "
                f"{rng.choice(_TROPHIES)}")
        if name not in past:
            break
    moment = datetime.fromtimestamp(now, timezone.utc)
    festival = generate_festival_month(
        tenant, year=moment.year, month=moment.month)
    world_map = generate_world_map(tenant)
    venue = rng.choice(world_map["districts"])
    rounds = max(2, math.ceil(math.log2(pol["field_size"])))
    twists = rng.sample(_TWISTS, k=min(rounds, len(_TWISTS)))
    pressure = ""
    if saga_brief and saga_brief.get("active"):
        pressure = (f"The saga's {saga_brief.get('department')} "
                    f"chapter hangs over the draw: "
                    f"{saga_brief.get('title')}.")
        twists = [f"the saga chapter sets the tone — "
                  f"{saga_brief.get('title')}"] + twists[1:]
    discipline = {
        "form": rng.choice(_FORMS),
        "surface": rng.choice(_SURFACES),
        "scoring": rng.choice(_SCORING),
        "twists": twists,
        "legs_to_win": 3 if "five" in rng.choice(_SCORING) else 2,
    }
    discipline["legs_to_win"] = (
        3 if "five" in discipline["scoring"] else 2)
    return {
        "id": "cup-" + _fp(tenant, season, name),
        "season": int(season), "name": name,
        "discipline": discipline,
        "venue": {"district": venue["name"], "kind": venue["kind"]},
        "festival": festival["name"],
        "saga_pressure": pressure,
        "policy": pol,
        "fingerprint": _fp("championship", tenant, season, name,
                           discipline["form"], venue["name"]),
    }


def _career() -> dict[str, Any]:
    return {"rating": 1000, "played": 0, "won": 0, "lost": 0,
            "titles": 0, "finals": 0, "streak": 0, "best_streak": 0,
            "backed_won": 0, "backed_lost": 0, "backing_profit": 0}


class TournamentHall:
    """One hall, many tenants, conserved money, exactly-once."""

    #: Canonical-ledger escrow account (per tenant ledger).
    ESCROW_ACCOUNT = "cup:escrow"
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

    def bind_economy(self, economy: Any) -> "TournamentHall":
        """Bind to the canonical GroupEconomy (wave 51): from
        here every money leg is a ledger move, never the
        department's own purse.  Idempotent for the same
        economy; rebinding to a different one is refused
        loudly (two supplies is the bug this prevents)."""
        if self._economy is not None and economy is not None \
                and self._economy is not economy:
            raise TournamentError(
                "tournament hall already bound to another "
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

    # -- canonical money legs (wave 51) -------------------------
    def _leg_op(self, tenant: str, leg: str) -> str:
        return f"arena:cup:{_fp(tenant)}:{leg}"

    def _wallet_of(self, tenant: str, key: str,
                   m: dict) -> int:
        if self.bound:
            return int(self._economy.balance(tenant, key))
        return int(m["wallet"])

    def _move(self, t: dict, tenant: str, src: str, dst: str,
              amount: int, leg: str, reason: str,
              now: float | None = None) -> bool:
        """One paired money move.  Unbound: adjust the
        department mirrors (wallet/treasury/escrow fields are
        updated by callers' mirror writes).  Bound: a canonical
        ledger ``_move`` under a deterministic op id — a retry
        after a crash between ledger and snapshot replays the
        receipt and moves nothing twice.  ``src``/``dst`` are
        member keys, ``""`` (treasury) or ESCROW_ACCOUNT."""
        amount = int(amount)
        if amount <= 0:
            return True
        if not self.bound:
            return True
        return bool(self._economy._move(
            tenant, src, dst, amount, "wager",
            f"arena championship {reason}"[:300],
            now=now, op_id=self._leg_op(tenant, leg)))

    # -- plumbing -------------------------------------------------
    def _tenant(self, tenant: str) -> dict[str, Any]:
        return self.state["tenants"].setdefault(str(tenant), {
            "members": {}, "npcs": {}, "treasury": 0, "escrow": 0,
            "receipts": {}, "season_no": 0, "current": None,
            "history": [], "hall_of_fame": [], "hooks": [],
            "sessions": {}, "next_open_at": 0.0,
            "stats": {"seasons": 0, "matches": 0, "backing": 0,
                      "backing_volume": 0, "upsets": 0}})

    def _member(self, t: dict, member: str,
                name: str = "") -> tuple[str, dict[str, Any]]:
        key = canonical_member_key(member)
        if not key:
            raise TournamentError("member required")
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
              department: str, now: float) -> dict[str, Any]:
        hook = {"id": "hook-" + _fp(kind, headline, now),
                "kind": kind, "headline": redact_phones(headline),
                "department": department, "at": now,
                "saga_pressure": department}
        t["hooks"].append(hook)
        t["hooks"] = t["hooks"][-60:]
        return hook

    # -- roster ---------------------------------------------------
    def _ensure_roster(self, t: dict, tenant: str,
                       pol: dict[str, Any]) -> None:
        """The persistent NPC field: generated once per tenant,
        then careers/ratings evolve season over season."""
        if len(t["npcs"]) >= pol["npc_roster"]:
            return
        rng = _rng("championship-roster", tenant)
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
            career = _career()
            career["rating"] = 880 + rng.randint(0, 320)
            t["npcs"][npc_id] = {
                "id": npc_id, "name": name,
                "faction": rng.choice(_FACTIONS),
                "district": rng.choice(districts),
                "trait": rng.choice(_TRAITS),
                "titles": [], "honours": [], "career": career}

    # -- menus / results ------------------------------------------
    def _menu_actions(self, t: dict, member_key: str,
                      view: str = "home") -> list[MenuAction]:
        cup = t["current"]
        actions: list[MenuAction] = []
        if view == "back" and cup and cup["status"] != "finished":
            stake = cup["policy"]["default_stake"]
            entrants = sorted(
                cup["entrants"].values(),
                key=lambda e: (-e["rating"], e["name"]))
            alive = [e for e in entrants
                     if e["status"] in ("entered", "alive")]
            for e in alive[:8]:
                actions.append(MenuAction(
                    f"cup_bet_{e['id']}_{stake}",
                    f"Back {e['name']} · {stake:,}",
                    "arena_tournament_bet", hint=e["id"]))
            actions.append(MenuAction(
                "cup_home", "⬅ Championship",
                "arena_tournament"))
            return actions[:10]
        if cup and cup["status"] == "registration":
            mine = self._my_entrant(cup, member_key)
            if mine is None and not self._waitlisted(cup,
                                                     member_key):
                actions.append(MenuAction(
                    "cup_enter",
                    f"🏆 Enter · {cup['policy']['entry_fee']:,}",
                    "arena_tournament_enter"))
            else:
                actions.append(MenuAction(
                    "cup_withdraw", "Withdraw (refund)",
                    "arena_tournament_withdraw"))
        if cup and cup["status"] == "running":
            match = self._my_next_match(cup, member_key)
            if match is not None:
                for tactic in TACTICS:
                    actions.append(MenuAction(
                        f"cup_tactic_{tactic}",
                        f"{tactic.title()} tactic",
                        "arena_tournament_tactic", hint=tactic))
        if cup and cup["status"] in ("registration", "running"):
            actions.append(MenuAction(
                "cup_back", "🎟 Back an entrant",
                "arena_tournament_bet"))
        actions += [
            MenuAction("cup_bracket", "🗂 Bracket",
                       "arena_tournament_bracket"),
            MenuAction("cup_honours", "🏅 Hall of fame",
                       "arena_tournament_honours"),
            MenuAction("cup_advance", "▶ Play due rounds",
                       "arena_tournament_advance"),
            MenuAction("cup_home", "🏆 Championship",
                       "arena_tournament"),
        ]
        return actions[:10]

    def _menu(self, t: dict, member_key: str, title: str,
              body: str, view: str = "home") -> dict[str, Any]:
        menu = Menu(id="tournament", title=redact_phones(title),
                    body=redact_phones(body),
                    actions=self._menu_actions(t, member_key, view))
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
                **extra: Any) -> dict[str, Any]:
        cup = t["current"]
        title = (f"🏆 {cup['name']}" if cup
                 else "🏆 Championship")
        out = {"ok": ok, "reply": redact_phones(reply),
               "plain": redact_phones(reply), **extra}
        out.update(self._menu(t, member_key, title, "", view))
        out["menu"] = {"whatsapp": out["whatsapp"],
                       "telegram": out["telegram"],
                       "numbered": out["numbered"],
                       "actions": out["actions"]}
        return self._record(t, op_id, out)

    # -- lookups --------------------------------------------------
    @staticmethod
    def _my_entrant(cup: dict, member_key: str) -> dict | None:
        for e in cup["entrants"].values():
            if e.get("member_key") == member_key:
                return e
        return None

    @staticmethod
    def _waitlisted(cup: dict, member_key: str) -> bool:
        return any(w["member_key"] == member_key
                   for w in cup["waitlist"])

    def _my_next_match(self, cup: dict,
                       member_key: str) -> dict | None:
        mine = self._my_entrant(cup, member_key)
        if mine is None:
            return None
        for match in cup["matches"]:
            if match["status"] == "ready" and mine["id"] in (
                    match["a"], match["b"]):
                return match
        return None

    @staticmethod
    def _entrant_by_ref(cup: dict, ref: str) -> dict | None:
        ref = str(ref or "").strip()
        if ref in cup["entrants"]:
            return cup["entrants"][ref]
        low = ref.lower()
        hits = [e for e in cup["entrants"].values()
                if e["name"].lower() == low
                or e["name"].lower().startswith(low)]
        return hits[0] if len(hits) == 1 else None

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
            raise TournamentError("grant amount must be positive")
        key, m = self._member(t, member, name)
        if self.bound:
            # canonical earn leg (verified member, group earn
            # caps) — never a fake mint into the real supply
            from .tick_hooks import EconomyBinding
            op = op_id or f"grant:{key}:{int(amount)}"
            ok = EconomyBinding(self._economy).credit_earn(
                tenant, key, int(amount),
                "arena championship grant", "arena:cup",
                float(now if now is not None else time.time()),
                self._leg_op(tenant, op))
            if not ok:
                raise TournamentError(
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
            held += sum(m["wallet"] for m in t["members"].values())
            cup = t["current"]
            expected_escrow = 0
            if cup and cup["status"] in ("registration",
                                         "running"):
                expected_escrow = (
                    cup["prize_pool"]
                    + sum(w["fee"] for w in cup["waitlist"])
                    + sum(b["amount"] for b in cup["bets"]
                          if b["status"] == "open"))
            escrow_detail[tid] = {
                "escrow": t["escrow"],
                "expected": expected_escrow,
                "ok": t["escrow"] == expected_escrow}
        expected = self.state["minted"] - self.state["burned"]
        if self.bound:
            # canonical supply is the ledger's, not the hall's:
            # conservation = escrow account holds exactly the
            # prize pool + waitlist fees + open slips, per tenant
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
        return {"ok": held == expected and all(
                    d["ok"] for d in escrow_detail.values()),
                "bound": False,
                "held": held, "expected": expected,
                "minted": self.state["minted"],
                "burned": self.state["burned"],
                "tenants": len(self.state["tenants"]),
                "escrow": escrow_detail}

    def balance(self, tenant: str, member: str) -> dict[str, Any]:
        t = self._tenant(tenant)
        _key, m = self._member(t, member)
        return {"name": m["name"],
                "wallet": self._wallet_of(tenant, _key, m),
                "titles": list(m["titles"]),
                "career": copy.deepcopy(m["career"])}

    def snapshot(self) -> dict[str, Any]:
        return copy.deepcopy(self.state)

    @classmethod
    def restore(cls, snapshot: dict[str, Any]) -> "TournamentHall":
        return cls(copy.deepcopy(snapshot))

    # -- season lifecycle -----------------------------------------
    def open_season(self, tenant: str, *, now: float | None = None,
                    cfg: dict[str, Any] | None = None,
                    saga_brief: dict[str, Any] | None = None,
                    op_id: str = "") -> dict[str, Any]:
        """Open the tenant's next generated championship.
        Idempotent while a season is live: opening twice returns
        the live season, never a second pool."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        cup = t["current"]
        if cup and cup["status"] in ("registration", "running"):
            return self._result(
                t, op_id, True,
                f"{cup['name']} is already live "
                f"({cup['status']}).", "",
                tournament=self._public_cup(t, cup), already=True)
        pol = resolve_tournament_policy(cfg)
        self._ensure_roster(t, tenant, pol)
        t["season_no"] += 1
        season = t["season_no"]
        spec = generate_championship(
            tenant, season, now, cfg=cfg,
            past_names=[h["name"] for h in t["history"]],
            saga_brief=saga_brief)
        sponsor = pol["sponsor_seed"]
        if self.bound:
            # treasury-funded only: no fake mint into the
            # canonical supply; a poor treasury seeds less and
            # entry fees carry the pool (disclosed in reply)
            sponsor = min(
                sponsor,
                max(0, int(self._economy.treasury_balance(
                    tenant))))
            if sponsor and not self._move(
                    t, tenant, "", self.ESCROW_ACCOUNT, sponsor,
                    f"s{season}:sponsor", "sponsor seed", now):
                sponsor = 0
            from_treasury, minted = sponsor, 0
            t["treasury"] = int(
                self._economy.treasury_balance(tenant))
        else:
            from_treasury = min(t["treasury"], sponsor)
            t["treasury"] -= from_treasury
            minted = sponsor - from_treasury
            if minted:
                self._mint(minted)
        t["escrow"] += sponsor
        cup = {
            **spec, "status": "registration",
            "opened_at": now,
            "registration_closes_at":
                now + pol["registration_hours"] * 3600,
            "round_closes_at": 0.0, "round": 0,
            "prize_pool": sponsor, "sponsor_seed": sponsor,
            "sponsor_fake": minted > 0,
            "entrants": {}, "waitlist": [], "matches": [],
            "bets": [], "champion": None, "runner_up": None,
            "third": None, "honours": {}, "payouts": {},
            "finished_at": 0.0,
        }
        t["current"] = cup
        t["stats"]["seasons"] += 1
        hook = self._hook(
            t, "tournament_open",
            f"{cup['name']} opens at {cup['venue']['district']}: "
            f"{cup['discipline']['form']}, "
            f"{pol['field_size']} places, prize pool "
            f"{format_big(sponsor)} sparks and growing.",
            "quests", now)
        reply = (
            f"🏆 {cup['name']} — {cup['discipline']['form']} on "
            f"{cup['discipline']['surface']} at "
            f"{cup['venue']['district']}, under the "
            f"{cup['festival']}. {pol['field_size']} places, "
            f"entry {pol['entry_fee']:,}, prize pool "
            f"{format_big(cup['prize_pool'])} sparks"
            + (" (sponsor seed, fake leg)" if minted else "")
            + f". Registration closes in "
              f"{pol['registration_hours']:g}h."
            + (f" {cup['saga_pressure']}"
               if cup["saga_pressure"] else ""))
        return self._result(
            t, op_id, True, reply, "",
            tournament=self._public_cup(t, cup), hooks=[hook],
            fake=minted > 0)

    def _ensure_open(self, tenant: str, now: float,
                     cfg: dict[str, Any] | None,
                     saga_brief: dict[str, Any] | None = None,
                     ) -> dict:
        t = self._tenant(tenant)
        cup = t["current"]
        if cup is None or cup["status"] in ("finished",
                                            "cancelled"):
            if now >= t["next_open_at"]:
                opened = self.open_season(
                    tenant, now=now, cfg=cfg,
                    saga_brief=saga_brief)
                hooks = opened.get("hooks") or []
                if hooks:
                    # surfaced by the calling view/enter so
                    # the integrator publishes the open hook
                    self._open_hooks[str(tenant)] = list(hooks)
        return t

    def enter(self, tenant: str, member: str, *, name: str = "",
              op_id: str = "", now: float | None = None,
              cfg: dict[str, Any] | None = None,
              saga_brief: dict[str, Any] | None = None,
              ) -> dict[str, Any]:
        """Enter the field (or the waitlist, fee escrowed either
        way so promotion is instant and refunds are exact)."""
        now = time.time() if now is None else now
        t = self._ensure_open(tenant, now, cfg, saga_brief)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key, m = self._member(t, member, name)
        cup = t["current"]
        if cup is None or cup["status"] != "registration":
            return self._result(
                t, op_id, False,
                "Registration is closed for this championship; "
                "back an entrant or wait for the next season.",
                key, reason="registration_closed")
        if self._my_entrant(cup, key) or self._waitlisted(cup, key):
            return self._result(
                t, op_id, False,
                f"{m['name']} is already in the draw.", key,
                reason="already_entered")
        fee = cup["policy"]["entry_fee"]
        wallet = self._wallet_of(tenant, key, m)
        if wallet < fee:
            return self._result(
                t, op_id, False,
                f"Entry is {fee:,} sparks; wallet holds "
                f"{wallet:,}. Shortfall "
                f"{fee - wallet:,}. Earn sparks with "
                f"/arena checkin or /arena work.", key,
                reason="insufficient", shortfall=fee - wallet)
        if fee and not self._move(
                t, tenant, key, self.ESCROW_ACCOUNT, fee,
                f"enter:{op_id or key + ':' + str(cup['season'])}",
                "entry fee", now):
            return self._result(
                t, op_id, False,
                "Entry fee could not be escrowed; nothing "
                "moved.", key, reason="insufficient",
                shortfall=fee - self._wallet_of(tenant, key, m))
        m["wallet"] = self._wallet_of(tenant, key, m) \
            if self.bound else m["wallet"] - fee
        t["escrow"] += fee
        entrant_id = "e-" + _fp(tenant, cup["season"], key)
        record = {
            "id": entrant_id, "kind": "member", "member_key": key,
            "name": m["name"], "rating": m["career"]["rating"],
            "seed": None, "status": "entered", "fee": fee,
            "faction": "", "district": "", "trait": "",
            "wins": 0, "eliminated_round": None}
        if len(cup["entrants"]) < cup["policy"]["field_size"]:
            cup["entrants"][entrant_id] = record
            cup["prize_pool"] += fee
            place = (f"place {len(cup['entrants'])} of "
                     f"{cup['policy']['field_size']}")
            waitlisted = False
        else:
            cup["waitlist"].append(record)
            place = f"waitlist #{len(cup['waitlist'])}"
            waitlisted = True
        return self._result(
            t, op_id, True,
            f"🏆 {m['name']} enters {cup['name']} ({place}). "
            f"Prize pool {format_big(cup['prize_pool'])} sparks.",
            key, entrant=self._public_entrant(record),
            hooks=self._open_hooks.pop(str(tenant), []),
            waitlisted=waitlisted,
            wallet=self._wallet_of(tenant, key, m),
            prize_pool=cup["prize_pool"])

    def withdraw(self, tenant: str, member: str, *,
                 op_id: str = "", now: float | None = None,
                 ) -> dict[str, Any]:
        """Withdraw before seeding: full fee refund, waitlist
        head promoted into the place in the same operation.
        After seeding, withdrawal is a forfeit (see forfeit)."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key, m = self._member(t, member)
        cup = t["current"]
        if cup is None or cup["status"] != "registration":
            return self._result(
                t, op_id, False,
                "The draw is seeded; withdrawal now is a "
                "forfeit — use forfeit so the bracket moves on.",
                key, reason="already_seeded")
        mine = self._my_entrant(cup, key)
        waiting = next((w for w in cup["waitlist"]
                        if w["member_key"] == key), None)
        if mine is None and waiting is None:
            return self._result(
                t, op_id, False,
                f"{m['name']} is not in this draw.", key,
                reason="not_entered")
        record = mine or waiting
        fee = record["fee"]
        if fee:
            self._move(t, tenant, self.ESCROW_ACCOUNT, key, fee,
                       f"withdraw:{op_id or key + ':' + str(cup['season'])}",
                       "entry refund", now)
        m["wallet"] = self._wallet_of(tenant, key, m) \
            if self.bound else m["wallet"] + fee
        t["escrow"] -= fee
        promoted = None
        if mine is not None:
            cup["prize_pool"] -= fee
            del cup["entrants"][mine["id"]]
            if cup["waitlist"]:
                promoted = cup["waitlist"].pop(0)
                cup["entrants"][promoted["id"]] = promoted
                cup["prize_pool"] += promoted["fee"]
        else:
            cup["waitlist"].remove(waiting)
        return self._result(
            t, op_id, True,
            f"{m['name']} withdraws; {fee:,} sparks refunded."
            + (f" {promoted['name']} is promoted from the "
               f"waitlist." if promoted else ""),
            key, refunded=fee,
            wallet=self._wallet_of(tenant, key, m),
            promoted=(self._public_entrant(promoted)
                      if promoted else None))

    # -- seeding / bracket ----------------------------------------
    @staticmethod
    def _seed_order(size: int) -> list[int]:
        order = [1, 2]
        while len(order) < size:
            nxt = []
            for seed in order:
                nxt += [seed, 2 * len(order) + 1 - seed]
            order = nxt
        return order

    def _close_registration(self, t: dict, tenant: str,
                            now: float) -> list[dict[str, Any]]:
        cup = t["current"]
        pol = cup["policy"]
        hooks = []
        # waitlist refunds: nobody pays for a place they never got
        for waiting in cup["waitlist"]:
            member = t["members"][waiting["member_key"]]
            if waiting["fee"]:
                self._move(
                    t, tenant, self.ESCROW_ACCOUNT,
                    waiting["member_key"], waiting["fee"],
                    f"s{cup['season']}:waitlist-refund:"
                    f"{waiting['member_key']}",
                    "waitlist refund", now)
            member["wallet"] = self._wallet_of(
                tenant, waiting["member_key"], member) \
                if self.bound else \
                member["wallet"] + waiting["fee"]
            t["escrow"] -= waiting["fee"]
        if cup["waitlist"]:
            hooks.append(self._hook(
                t, "tournament_waitlist",
                f"{len(cup['waitlist'])} waitlisted entrant(s) "
                f"refunded in full as {cup['name']} seeds.",
                "markets", now))
            cup["waitlist"] = []
        # NPC fill: seeded rotation of the persistent roster,
        # defending NPC champion always invited back
        rng = _rng("championship-field", tenant, cup["season"])
        roster = list(t["npcs"].values())
        rng.shuffle(roster)
        roster.sort(key=lambda n: -n["career"]["titles"])
        needed = pol["field_size"] - len(cup["entrants"])
        for npc in roster[:max(0, needed)]:
            cup["entrants"][npc["id"]] = {
                "id": npc["id"], "kind": "npc", "member_key": "",
                "name": npc["name"],
                "rating": npc["career"]["rating"],
                "seed": None, "status": "entered", "fee": 0,
                "faction": npc["faction"],
                "district": npc["district"],
                "trait": npc["trait"],
                "wins": 0, "eliminated_round": None}
        field = sorted(cup["entrants"].values(),
                       key=lambda e: (-e["rating"], e["name"]))
        for seed, entrant in enumerate(field, 1):
            entrant["seed"] = seed
            entrant["status"] = "alive"
        size = 1
        while size < len(field):
            size *= 2
        by_seed = {e["seed"]: e for e in field}
        slots = [by_seed.get(seed)
                 for seed in self._seed_order(size)]
        cup["status"] = "running"
        cup["round"] = 1
        # a late tick seeds on schedule, not from whenever it
        # happened to run: due rounds stay due and catch up
        base = cup["registration_closes_at"] \
            if now >= cup["registration_closes_at"] else now
        cup["round_closes_at"] = base + pol["round_hours"] * 3600
        cup["matches"] = []
        for index in range(0, size, 2):
            a, b = slots[index], slots[index + 1]
            match = self._new_match(cup, 1, index // 2, a, b)
            cup["matches"].append(match)
            if a is None or b is None:
                winner = a or b
                match["status"] = "bye"
                match["score"] = "bye"
                match["winner"] = winner["id"]
                match["narrative"] = (
                    f"{winner['name']} receives a bye as seed "
                    f"{winner['seed']}.")
        self._materialise_round(t, cup, 2, now)
        hooks.append(self._hook(
            t, "tournament_seeded",
            f"{cup['name']} is seeded: {field[0]['name']} top "
            f"seed, {len(field)} in the field, prize pool "
            f"{format_big(cup['prize_pool'])} sparks.",
            "news", now))
        return hooks

    def _round_name(self, cup: dict, round_no: int) -> str:
        size = 1
        while size < cup["policy"]["field_size"]:
            size *= 2
        total = int(math.log2(size))
        remaining = total - round_no + 1
        return {1: "Final", 2: "Semifinal", 3: "Quarterfinal"}.get(
            remaining, f"Round of {2 ** remaining}")

    def _new_match(self, cup: dict, round_no: int, index: int,
                   a: dict | None, b: dict | None,
                   kind: str = "bracket") -> dict[str, Any]:
        match_id = (f"m{round_no}-{index}" if kind == "bracket"
                    else "m-third")
        rng = _rng("championship-tactic", cup["id"], match_id)
        tactics = {}
        for entrant in (a, b):
            if entrant is not None and entrant["kind"] == "npc":
                tactics[entrant["id"]] = rng.choice(TACTICS)
        return {
            "id": match_id, "round": round_no, "index": index,
            "kind": kind,
            "label": ("Third place" if kind == "third"
                      else self._round_name(cup, round_no)),
            "a": a["id"] if a else None,
            "b": b["id"] if b else None,
            "winner": None, "loser": None, "score": "",
            "status": "ready" if a and b else "pending",
            "tactics": tactics, "narrative": "", "upset": False,
            "twist": cup["discipline"]["twists"][
                min(round_no - 1,
                    len(cup["discipline"]["twists"]) - 1)],
        }

    def _materialise_round(self, t: dict, cup: dict,
                           round_no: int, now: float) -> None:
        """Create next-round matches whose feeders are decided
        (byes first, then played rounds).  Pure bracket plumbing:
        a match exists exactly once."""
        size = 1
        while size < cup["policy"]["field_size"]:
            size *= 2
        total_rounds = int(math.log2(size))
        if round_no > total_rounds:
            return
        existing = {m["id"] for m in cup["matches"]}
        feeders = [m for m in cup["matches"]
                   if m["round"] == round_no - 1
                   and m["kind"] == "bracket"]
        feeders.sort(key=lambda m: m["index"])
        for index in range(0, len(feeders), 2):
            match_id = f"m{round_no}-{index // 2}"
            if match_id in existing:
                continue
            pair = feeders[index:index + 2]
            entrants = []
            for feeder in pair:
                entrants.append(
                    cup["entrants"].get(feeder["winner"])
                    if feeder["winner"] else None)
            while len(entrants) < 2:
                entrants.append(None)
            match = self._new_match(cup, round_no, index // 2,
                                    entrants[0], entrants[1])
            cup["matches"].append(match)
        # fill pending slots as feeders resolve
        for match in cup["matches"]:
            if match["kind"] != "bracket" or match["round"] < 2:
                continue
            feeders = sorted(
                (m for m in cup["matches"]
                 if m["round"] == match["round"] - 1
                 and m["kind"] == "bracket"),
                key=lambda m: m["index"])
            pair = feeders[match["index"] * 2:
                           match["index"] * 2 + 2]
            for slot, feeder in zip(("a", "b"), pair):
                if match[slot] is None and feeder["winner"]:
                    match[slot] = feeder["winner"]
                    entrant = cup["entrants"][feeder["winner"]]
                    if entrant["kind"] == "npc" and \
                            entrant["id"] not in match["tactics"]:
                        rng = _rng("championship-tactic",
                                   cup["id"], match["id"],
                                   entrant["id"])
                        match["tactics"][entrant["id"]] = \
                            rng.choice(TACTICS)
            if match["status"] == "pending" and match["a"] \
                    and match["b"]:
                match["status"] = "ready"

    # -- backing (spectator parimutuel) ---------------------------
    def _implied(self, cup: dict, entrant: dict) -> float:
        """Display-only implied chance from rating vs the field;
        payouts are parimutuel, never this number."""
        alive = [e for e in cup["entrants"].values()
                 if e["status"] in ("entered", "alive")]
        weights = {e["id"]: 10 ** (e["rating"] / 400)
                   for e in alive}
        total = sum(weights.values()) or 1.0
        return round(weights.get(entrant["id"], 0) / total, 4)

    def bet(self, tenant: str, member: str, pick: str,
            amount: int, *, market: str = "champion",
            match_id: str = "", name: str = "", op_id: str = "",
            now: float | None = None) -> dict[str, Any]:
        """Back an entrant.  Futures close when the semifinals
        start; match backing closes when the match plays.  The
        stake is escrowed now and settled exactly once."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key, m = self._member(t, member, name)
        cup = t["current"]
        if cup is None or cup["status"] not in ("registration",
                                                "running"):
            return self._result(
                t, op_id, False,
                "No live championship to back right now.", key,
                reason="no_live_cup")
        amount = int(amount)
        pol = cup["policy"]
        if not pol["min_bet"] <= amount <= pol["max_bet"]:
            return self._result(
                t, op_id, False,
                f"Backing slips run {pol['min_bet']:,}–"
                f"{pol['max_bet']:,} sparks.", key,
                reason="stake_out_of_range")
        entrant = self._entrant_by_ref(cup, pick)
        if entrant is None:
            return self._result(
                t, op_id, False,
                "Name an entrant in the field to back them.",
                key, reason="unknown_entrant", view="back")
        mine = self._my_entrant(cup, key)
        market = str(market or "champion").lower()
        match = None
        if market == "match":
            match = next((x for x in cup["matches"]
                          if x["id"] == match_id), None)
            if match is None or match["status"] != "ready" \
                    or entrant["id"] not in (match["a"],
                                             match["b"]):
                return self._result(
                    t, op_id, False,
                    "That match is not open for backing.", key,
                    reason="match_not_open")
            if mine is not None and mine["id"] in (match["a"],
                                                   match["b"]):
                return self._result(
                    t, op_id, False,
                    "Entrants cannot back a match they play in.",
                    key, reason="self_backing")
        elif market == "champion":
            if entrant["status"] not in ("entered", "alive"):
                return self._result(
                    t, op_id, False,
                    f"{entrant['name']} is out of the running.",
                    key, reason="entrant_out", view="back")
            semis = [x for x in cup["matches"]
                     if x["label"] == "Semifinal"
                     and x["status"] in ("played", "forfeit")]
            if semis:
                return self._result(
                    t, op_id, False,
                    "Champion backing closed at the semifinals; "
                    "match backing is still open.", key,
                    reason="futures_closed")
            if mine is not None and mine["id"] != entrant["id"]:
                return self._result(
                    t, op_id, False,
                    "Entrants may back only themselves for the "
                    "title.", key, reason="self_backing")
        else:
            return self._result(
                t, op_id, False,
                "Markets: champion or match.", key,
                reason="bad_market")
        wallet = self._wallet_of(tenant, key, m)
        if wallet < amount:
            return self._result(
                t, op_id, False,
                f"Wallet holds {wallet:,} sparks; "
                f"shortfall {amount - wallet:,}.", key,
                reason="insufficient",
                shortfall=amount - wallet)
        if not self._move(
                t, tenant, key, self.ESCROW_ACCOUNT, amount,
                f"bet:{op_id or key + ':' + str(len(cup['bets']))}",
                "backing stake", now):
            return self._result(
                t, op_id, False,
                "Backing stake could not be escrowed; nothing "
                "moved.", key, reason="insufficient",
                shortfall=amount
                - self._wallet_of(tenant, key, m))
        m["wallet"] = self._wallet_of(tenant, key, m) \
            if self.bound else m["wallet"] - amount
        t["escrow"] += amount
        slip = {
            "id": "slip-" + _fp(tenant, cup["id"], key, market,
                                match_id, entrant["id"],
                                len(cup["bets"]), amount),
            "member_key": key, "name": m["name"],
            "market": market, "match_id": match_id or "",
            "pick": entrant["id"], "amount": amount,
            "status": "open", "payout": 0, "at": now}
        cup["bets"].append(slip)
        t["stats"]["backing"] += 1
        t["stats"]["backing_volume"] += amount
        pool = sum(b["amount"] for b in cup["bets"]
                   if b["status"] == "open"
                   and b["market"] == market
                   and b["match_id"] == slip["match_id"])
        return self._result(
            t, op_id, True,
            f"🎟 {m['name']} backs {entrant['name']} "
            f"({amount:,} sparks, "
            f"{'champion' if market == 'champion' else 'match'} "
            f"pool now {format_big(pool)}; rake "
            f"{pol['rake_bps'] / 100:g}% disclosed, parimutuel).",
            key, slip={k: v for k, v in slip.items()
                       if k != "member_key"},
            pool=pool,
            wallet=self._wallet_of(tenant, key, m),
            implied=self._implied(cup, entrant))

    def _settle_pool(self, t: dict, tenant: str, cup: dict,
                     slips: list[dict],
                     winner_id: str | None,
                     now: float | None = None,
                     ) -> dict[str, Any]:
        """Parimutuel settlement, exactly once per slip: winners
        share the pool minus disclosed rake by stake (largest
        remainder); no winner backed = full refunds, no rake."""
        open_slips = [s for s in slips if s["status"] == "open"]
        pool = sum(s["amount"] for s in open_slips)
        if not open_slips:
            return {"pool": 0, "rake": 0, "paid": 0, "refunded": 0}
        winners = [s for s in open_slips
                   if winner_id and s["pick"] == winner_id]
        if not winners:
            for slip in open_slips:
                slip["status"] = "refunded"
                slip["payout"] = slip["amount"]
                member = t["members"][slip["member_key"]]
                self._move(t, tenant, self.ESCROW_ACCOUNT,
                           slip["member_key"], slip["amount"],
                           f"s{cup['season']}:slip-refund:"
                           f"{slip['id']}", "backing refund", now)
                member["wallet"] = self._wallet_of(
                    tenant, slip["member_key"], member) \
                    if self.bound else \
                    member["wallet"] + slip["amount"]
            t["escrow"] -= pool
            return {"pool": pool, "rake": 0, "paid": 0,
                    "refunded": pool}
        rake = pool * cup["policy"]["rake_bps"] // 10_000
        shares = allocate_exact(
            pool - rake,
            {s["id"]: s["amount"] for s in winners})
        paid = 0
        for slip in open_slips:
            member = t["members"][slip["member_key"]]
            if slip in winners:
                slip["status"] = "won"
                slip["payout"] = shares[slip["id"]]
                if slip["payout"]:
                    self._move(
                        t, tenant, self.ESCROW_ACCOUNT,
                        slip["member_key"], slip["payout"],
                        f"s{cup['season']}:slip-payout:"
                        f"{slip['id']}", "backing payout", now)
                member["wallet"] = self._wallet_of(
                    tenant, slip["member_key"], member) \
                    if self.bound else \
                    member["wallet"] + slip["payout"]
                member["career"]["backed_won"] += 1
                member["career"]["backing_profit"] += \
                    slip["payout"] - slip["amount"]
                paid += slip["payout"]
            else:
                slip["status"] = "lost"
                slip["payout"] = 0
                member["career"]["backed_lost"] += 1
                member["career"]["backing_profit"] -= \
                    slip["amount"]
        if rake:
            pool_key = open_slips[0]["market"] + ":" + \
                (open_slips[0]["match_id"] or "champion")
            self._move(t, tenant, self.ESCROW_ACCOUNT, "", rake,
                       f"s{cup['season']}:rake:{pool_key}",
                       "backing rake", now)
        t["treasury"] = int(self._economy.treasury_balance(
            tenant)) if self.bound else t["treasury"] + rake
        t["escrow"] -= pool
        return {"pool": pool, "rake": rake, "paid": paid,
                "refunded": 0}

    # -- tactics / forfeit ----------------------------------------
    def tactic(self, tenant: str, member: str, choice: str, *,
               op_id: str = "", now: float | None = None,
               ) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key, m = self._member(t, member)
        cup = t["current"]
        choice = str(choice or "").strip().lower()
        if choice not in TACTICS:
            return self._result(
                t, op_id, False,
                "Tactics: press, balance or counter.", key,
                reason="bad_tactic")
        match = (self._my_next_match(cup, key)
                 if cup and cup["status"] == "running" else None)
        if match is None:
            return self._result(
                t, op_id, False,
                "No live match of yours to set a tactic for.",
                key, reason="no_match")
        mine = self._my_entrant(cup, key)
        match["tactics"][mine["id"]] = choice
        opponent = cup["entrants"][
            match["b"] if match["a"] == mine["id"] else match["a"]]
        return self._result(
            t, op_id, True,
            f"{m['name']} will {choice} against "
            f"{opponent['name']} ({match['label']}). "
            f"Twist: {match['twist']}.", key,
            match_id=match["id"], tactic=choice)

    def forfeit(self, tenant: str, member: str, *,
                op_id: str = "", now: float | None = None,
                ) -> dict[str, Any]:
        """Seeded withdrawal: opponent advances, entry fee stays
        in the pool, match backing on that match is refunded."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key, m = self._member(t, member)
        cup = t["current"]
        match = (self._my_next_match(cup, key)
                 if cup and cup["status"] == "running" else None)
        if match is None:
            return self._result(
                t, op_id, False,
                "No live match of yours to forfeit.", key,
                reason="no_match")
        mine = self._my_entrant(cup, key)
        winner_id = (match["b"] if match["a"] == mine["id"]
                     else match["a"])
        hooks = self._resolve_match(
            t, tenant, cup, match, winner_id, "forfeit", now,
            narrative=f"{mine['name']} forfeits; "
                      f"{cup['entrants'][winner_id]['name']} "
                      f"advances.")
        return self._result(
            t, op_id, True,
            f"{m['name']} forfeits the {match['label']}; "
            f"match backing refunded, entry fee stays in the "
            f"pool.", key, hooks=hooks, match_id=match["id"])

    # -- match play ------------------------------------------------
    def _career_of(self, t: dict, entrant: dict) -> dict[str, Any]:
        if entrant["kind"] == "npc":
            return t["npcs"][entrant["id"]]["career"]
        return t["members"][entrant["member_key"]]["career"]

    def _resolve_match(self, t: dict, tenant: str, cup: dict,
                       match: dict,
                       winner_id: str, score: str, now: float,
                       narrative: str = "",
                       upset: bool = False) -> list[dict[str, Any]]:
        loser_id = (match["b"] if match["a"] == winner_id
                    else match["a"])
        winner = cup["entrants"][winner_id]
        loser = cup["entrants"][loser_id]
        match["winner"] = winner_id
        match["loser"] = loser_id
        match["score"] = score
        match["status"] = "forfeit" if score == "forfeit" \
            else "played"
        match["upset"] = upset
        match["narrative"] = narrative
        winner["wins"] += 1
        if match["kind"] == "bracket" and \
                match["label"] != "Final":
            loser["status"] = "eliminated"
            loser["eliminated_round"] = match["round"]
        elif match["label"] == "Final":
            loser["status"] = "runner_up"
            winner["status"] = "champion"
        # careers + Elo (integer, zero-sum)
        wc, lc = self._career_of(t, winner), \
            self._career_of(t, loser)
        expected = 1 / (1 + 10 ** (
            (lc["rating"] - wc["rating"]) / 400))
        delta = max(1, round(24 * (1 - expected)))
        wc["rating"] += delta
        lc["rating"] -= delta
        winner["rating"], loser["rating"] = wc["rating"], \
            lc["rating"]
        for career, won in ((wc, True), (lc, False)):
            career["played"] += 1
            career["won" if won else "lost"] += 1
            career["streak"] = career["streak"] + 1 if won else 0
            career["best_streak"] = max(career["best_streak"],
                                        career["streak"])
        t["stats"]["matches"] += 1
        if upset:
            t["stats"]["upsets"] += 1
        # match-market settlement (forfeit = full refund)
        slips = [s for s in cup["bets"] if s["market"] == "match"
                 and s["match_id"] == match["id"]]
        settlement = self._settle_pool(
            t, tenant, cup, slips,
            None if score == "forfeit" else winner_id, now)
        match["settlement"] = settlement
        hooks = [self._hook(
            t, "tournament_match",
            f"{cup['name']} {match['label']}: {narrative}",
            "news", now)]
        if upset:
            hooks.append(self._hook(
                t, "tournament_upset",
                f"Giant-killing at {cup['venue']['district']}: "
                f"{winner['name']} eliminates {loser['name']}.",
                "markets", now))
        # third-place match once both semifinals are decided
        semis = [x for x in cup["matches"]
                 if x["label"] == "Semifinal"
                 and x["status"] in ("played", "forfeit")]
        if len(semis) == 2 and not any(
                x["kind"] == "third" for x in cup["matches"]):
            losers = [cup["entrants"][x["loser"]] for x in semis]
            for entrant in losers:
                entrant["status"] = "alive"
            cup["matches"].append(self._new_match(
                cup, semis[0]["round"] + 1, 0, losers[0],
                losers[1], kind="third"))
        self._materialise_round(t, cup, match["round"] + 1, now)
        return hooks

    def _play_match(self, t: dict, tenant: str, cup: dict,
                    match: dict,
                    now: float) -> list[dict[str, Any]]:
        a = cup["entrants"][match["a"]]
        b = cup["entrants"][match["b"]]
        tactic_a = match["tactics"].get(a["id"], "balance")
        tactic_b = match["tactics"].get(b["id"], "balance")
        edge = 0.0
        if _BEATS[tactic_a] == tactic_b:
            edge = 0.07
        elif _BEATS[tactic_b] == tactic_a:
            edge = -0.07
        prob_a = 1 / (1 + 10 ** ((b["rating"] - a["rating"])
                                  / 400))
        prob_a = min(0.92, max(0.08, prob_a + edge))
        rng = _rng("championship-match", cup["id"], match["id"],
                   a["id"], b["id"], tactic_a, tactic_b)
        legs_to_win = cup["discipline"]["legs_to_win"]
        legs_a = legs_b = 0
        while legs_a < legs_to_win and legs_b < legs_to_win:
            if rng.random() < prob_a:
                legs_a += 1
            else:
                legs_b += 1
        winner, loser = (a, b) if legs_a > legs_b else (b, a)
        score = f"{max(legs_a, legs_b)}–{min(legs_a, legs_b)}"
        upset = winner["rating"] + 75 < loser["rating"]
        if upset:
            narrative = _UPSET_LINE.format(
                winner=winner["name"], wr=winner["rating"],
                loser=loser["name"], lr=loser["rating"],
                score=score)
        else:
            narrative = rng.choice(_NARRATIVE).format(
                winner=winner["name"], loser=loser["name"],
                score=score, venue=cup["venue"]["district"])
        match["tactics"] = {a["id"]: tactic_a, b["id"]: tactic_b}
        return self._resolve_match(t, tenant, cup, match,
                                   winner["id"],
                                   score, now,
                                   narrative=narrative,
                                   upset=upset)

    # -- finishing --------------------------------------------------
    def _finish(self, t: dict, tenant: str, cup: dict,
                now: float) -> list[dict[str, Any]]:
        final = next(m for m in cup["matches"]
                     if m["label"] == "Final")
        third_match = next((m for m in cup["matches"]
                            if m["kind"] == "third"), None)
        champion = cup["entrants"][final["winner"]]
        runner = cup["entrants"][final["loser"]]
        cup["champion"] = champion["id"]
        cup["runner_up"] = runner["id"]
        weights = {champion["id"]: 55, runner["id"]: 25}
        third = fourth = None
        if third_match and third_match["winner"]:
            third = cup["entrants"][third_match["winner"]]
            fourth = cup["entrants"][third_match["loser"]]
            third["status"] = "third"
            fourth["status"] = "fourth"
            cup["third"] = third["id"]
            weights[third["id"]] = 12
            weights[fourth["id"]] = 8
        else:  # no third-place match: finalists split the rest
            weights[champion["id"]] = 65
            weights[runner["id"]] = 35
        prizes = allocate_exact(cup["prize_pool"], weights)
        cup["payouts"] = {}
        for entrant_id, amount in prizes.items():
            entrant = cup["entrants"][entrant_id]
            cup["payouts"][entrant_id] = amount
            if entrant["kind"] == "member":
                member = t["members"][entrant["member_key"]]
                if amount:
                    self._move(
                        t, tenant, self.ESCROW_ACCOUNT,
                        entrant["member_key"], amount,
                        f"s{cup['season']}:prize:{entrant_id}",
                        "championship prize", now)
                member["wallet"] = self._wallet_of(
                    tenant, entrant["member_key"], member) \
                    if self.bound else member["wallet"] + amount
            else:
                # NPC purse stays in-world (treasury)
                if amount:
                    self._move(
                        t, tenant, self.ESCROW_ACCOUNT, "",
                        amount,
                        f"s{cup['season']}:prize:{entrant_id}",
                        "NPC purse to treasury", now)
                t["treasury"] = int(
                    self._economy.treasury_balance(tenant)) \
                    if self.bound else t["treasury"] + amount
        t["escrow"] -= cup["prize_pool"]
        pool_paid = cup["prize_pool"]
        cup["prize_pool"] = 0
        # futures settlement
        futures = [s for s in cup["bets"]
                   if s["market"] == "champion"]
        cup["futures_settlement"] = self._settle_pool(
            t, tenant, cup, futures, champion["id"], now)
        # titles + honours
        rng = _rng("championship-title", cup["id"], champion["id"])
        title = rng.choice(_TITLE_SHAPES).format(
            adj=rng.choice(_NAME_ADJ), noun=rng.choice(_NAME_NOUN),
            trophy=rng.choice(_TROPHIES),
            place=cup["venue"]["district"])
        cup["champion_title"] = title
        for entrant, is_champion in ((champion, True),
                                     (runner, False)):
            career = self._career_of(t, entrant)
            career["finals"] += 1
            if is_champion:
                career["titles"] += 1
        holder = (t["members"][champion["member_key"]]
                  if champion["kind"] == "member"
                  else t["npcs"][champion["id"]])
        holder["titles"].append(f"{title} ({cup['name']})")
        honours: dict[str, Any] = {}
        upsets = [m for m in cup["matches"] if m["upset"]]
        if upsets:
            best = max(
                upsets,
                key=lambda m: cup["entrants"][m["loser"]]["rating"]
                - cup["entrants"][m["winner"]]["rating"])
            killer = cup["entrants"][best["winner"]]
            honours["giant_killer"] = {
                "entrant": killer["id"], "name": killer["name"],
                "match": best["id"]}
            self._honour(t, killer,
                         f"Giant-Killer ({cup['name']})")
        backing: dict[str, int] = {}
        for slip in futures:
            backing[slip["pick"]] = backing.get(slip["pick"], 0) \
                + slip["amount"]
        if backing:
            favourite_id = max(sorted(backing),
                               key=lambda eid: backing[eid])
            favourite = cup["entrants"][favourite_id]
            honours["crowd_favourite"] = {
                "entrant": favourite_id, "name": favourite["name"],
                "backing": backing[favourite_id]}
            self._honour(t, favourite,
                         f"Crowd Favourite ({cup['name']})")
        cup["honours"] = honours
        cup["status"] = "finished"
        cup["finished_at"] = now
        t["next_open_at"] = now + cup["policy"]["rest_hours"] * 3600
        record = {
            "season": cup["season"], "name": cup["name"],
            "champion": champion["name"],
            "champion_kind": champion["kind"],
            "title": title, "runner_up": runner["name"],
            "third": third["name"] if third else "",
            "prize_pool": pool_paid, "honours": honours,
            "venue": cup["venue"]["district"],
            "discipline": cup["discipline"]["form"],
            "finished_at": now}
        t["history"].append(record)
        t["history"] = t["history"][-40:]
        t["hall_of_fame"].append(record)
        t["hall_of_fame"] = t["hall_of_fame"][-40:]
        hooks = [
            self._hook(
                t, "tournament_champion",
                f"{champion['name']} wins {cup['name']} and "
                f"carries the title {title}. Prize pool "
                f"{format_big(pool_paid)} sparks paid out.",
                "news", now),
            self._hook(
                t, "tournament_saga",
                f"The saga takes note: {champion['name']}, "
                f"{title}, is the name the next chapter must "
                f"reckon with.", "governance", now),
        ]
        return hooks

    def _honour(self, t: dict, entrant: dict, honour: str) -> None:
        holder = (t["members"][entrant["member_key"]]
                  if entrant["kind"] == "member"
                  else t["npcs"][entrant["id"]])
        if honour not in holder["honours"]:
            holder["honours"].append(honour)

    def _maybe_finish(self, t: dict, tenant: str, cup: dict,
                      now: float) -> list[dict[str, Any]]:
        final = next((m for m in cup["matches"]
                       if m["label"] == "Final"), None)
        if final is None or final["status"] not in ("played",
                                                    "forfeit"):
            return []
        third = next((m for m in cup["matches"]
                      if m["kind"] == "third"), None)
        if third is not None and third["status"] not in (
                "played", "forfeit"):
            return []
        return self._finish(t, tenant, cup, now)

    # -- advance / tick / cancel ------------------------------------
    def advance(self, tenant: str, *, now: float | None = None,
                force: bool = False, role: str = "member",
                member: str = "", op_id: str = "",
                cfg: dict[str, Any] | None = None,
                saga_brief: dict[str, Any] | None = None,
                ) -> dict[str, Any]:
        """Play what is due: close registration, play due rounds,
        finish, and (after the rest) open the next season.
        Transitions are state-guarded, so a repeated tick at the
        same moment changes nothing.  ``force`` (owner/admin
        only) plays one step early."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key = canonical_member_key(member) if member else ""
        if force and role not in self.ADMIN_ROLES:
            return self._result(
                t, op_id, False,
                "Only the group owner/admins may force a round; "
                "due rounds play for anyone.", key,
                reason="admin_only")
        hooks: list[dict[str, Any]] = []
        events: list[str] = []
        cup = t["current"]
        if cup is None or cup["status"] in ("finished",
                                            "cancelled"):
            if force or now >= t["next_open_at"]:
                opened = self.open_season(
                    tenant, now=now, cfg=cfg,
                    saga_brief=saga_brief)
                hooks += opened.get("hooks", [])
                events.append("season_opened")
                cup = t["current"]
            else:
                return self._result(
                    t, op_id, True,
                    "The hall rests between seasons; the next "
                    "championship opens soon.", key,
                    events=[], hooks=[],
                    tournament=self._public_cup(t, cup))
        steps = 0
        while cup["status"] in ("registration", "running") \
                and steps < 12:
            steps += 1
            if cup["status"] == "registration":
                if not force and now < \
                        cup["registration_closes_at"]:
                    break
                hooks += self._close_registration(t, tenant, now)
                events.append("seeded")
                if force:
                    break
                continue
            if not force and now < cup["round_closes_at"]:
                break
            ready = [m for m in cup["matches"]
                     if m["status"] == "ready"
                     and m["round"] == cup["round"]]
            # third-place rides with the final round
            ready += [m for m in cup["matches"]
                      if m["kind"] == "third"
                      and m["status"] == "ready"
                      and m["round"] <= cup["round"]]
            if not ready:
                finish_hooks = self._maybe_finish(t, tenant, cup, now)
                if finish_hooks:
                    hooks += finish_hooks
                    events.append("finished")
                break
            for match in sorted(ready, key=lambda m: m["id"]):
                if match["status"] == "ready":
                    hooks += self._play_match(t, tenant, cup, match, now)
                    events.append(f"played:{match['id']}")
            finish_hooks = self._maybe_finish(t, tenant, cup, now)
            if finish_hooks:
                hooks += finish_hooks
                events.append("finished")
                break
            # move to the next round once this one is decided
            round_matches = [m for m in cup["matches"]
                             if m["kind"] == "bracket"
                             and m["round"] == cup["round"]]
            if round_matches and all(
                    m["status"] in ("played", "forfeit", "bye")
                    for m in round_matches):
                cup["round"] += 1
                base = cup["round_closes_at"] \
                    if cup["round_closes_at"] <= now else now
                cup["round_closes_at"] = (
                    base + cup["policy"]["round_hours"] * 3600)
                events.append(f"round:{cup['round']}")
            if force:
                break
        reply = self._status_line(t, cup)
        if events:
            reply += " (" + ", ".join(events) + ")"
        return self._result(
            t, op_id, True, reply, key, events=events,
            hooks=hooks, tournament=self._public_cup(t, cup))

    def tick(self, tenant: str, *, now: float | None = None,
             cfg: dict[str, Any] | None = None,
             saga_brief: dict[str, Any] | None = None,
             ) -> dict[str, Any]:
        """Scheduler seam: advance whatever is due, return hooks
        for the integrator to publish.  Exactly-once by state."""
        return self.advance(tenant, now=now, cfg=cfg,
                            saga_brief=saga_brief)

    def cancel(self, tenant: str, *, role: str = "member",
               member: str = "", op_id: str = "",
               now: float | None = None) -> dict[str, Any]:
        """Owner/admin cancellation: every entry fee, waitlist
        fee and open backing slip refunded in full; the sponsor
        remainder returns to the treasury.  Settled match pools
        stay settled."""
        now = time.time() if now is None else now
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        key = canonical_member_key(member) if member else ""
        if role not in self.ADMIN_ROLES:
            return self._result(
                t, op_id, False,
                "Only the group owner/admins may cancel a "
                "championship.", key, reason="admin_only")
        cup = t["current"]
        if cup is None or cup["status"] not in ("registration",
                                                "running"):
            return self._result(
                t, op_id, False,
                "No live championship to cancel.", key,
                reason="no_live_cup")
        refunded = 0
        for entrant in cup["entrants"].values():
            if entrant["kind"] == "member" and entrant["fee"]:
                member = t["members"][entrant["member_key"]]
                self._move(
                    t, tenant, self.ESCROW_ACCOUNT,
                    entrant["member_key"], entrant["fee"],
                    f"s{cup['season']}:cancel-fee:"
                    f"{entrant['member_key']}",
                    "cancelled entry refund", now)
                member["wallet"] = self._wallet_of(
                    tenant, entrant["member_key"], member) \
                    if self.bound else \
                    member["wallet"] + entrant["fee"]
                refunded += entrant["fee"]
        for waiting in cup["waitlist"]:
            member = t["members"][waiting["member_key"]]
            if waiting["fee"]:
                self._move(
                    t, tenant, self.ESCROW_ACCOUNT,
                    waiting["member_key"], waiting["fee"],
                    f"s{cup['season']}:cancel-waitlist:"
                    f"{waiting['member_key']}",
                    "cancelled waitlist refund", now)
            member["wallet"] = self._wallet_of(
                tenant, waiting["member_key"], member) \
                if self.bound else \
                member["wallet"] + waiting["fee"]
            refunded += waiting["fee"]
        open_slips = [s for s in cup["bets"]
                      if s["status"] == "open"]
        slip_total = sum(s["amount"] for s in open_slips)
        self._settle_pool(t, tenant, cup, open_slips, None, now)
        sponsor_back = cup["prize_pool"] - sum(
            e["fee"] for e in cup["entrants"].values())
        if sponsor_back > 0:
            self._move(t, tenant, self.ESCROW_ACCOUNT, "",
                       sponsor_back,
                       f"s{cup['season']}:cancel-sponsor",
                       "sponsor seed returned", now)
        t["treasury"] = int(self._economy.treasury_balance(
            tenant)) if self.bound else \
            t["treasury"] + max(0, sponsor_back)
        t["escrow"] -= cup["prize_pool"] + sum(
            w["fee"] for w in cup["waitlist"])
        cup["prize_pool"] = 0
        cup["waitlist"] = []
        cup["status"] = "cancelled"
        t["next_open_at"] = now + cup["policy"]["rest_hours"] * 3600
        hook = self._hook(
            t, "tournament_cancelled",
            f"{cup['name']} is cancelled; every fee and open "
            f"backing slip refunded in full.", "news", now)
        return self._result(
            t, op_id, True,
            f"{cup['name']} cancelled. Refunded "
            f"{format_big(refunded + slip_total)} sparks in "
            f"full.", key, refunded=refunded + slip_total,
            hooks=[hook])

    # -- public views (no member keys, no phones) -------------------
    @staticmethod
    def _public_entrant(entrant: dict) -> dict[str, Any]:
        return {k: entrant[k] for k in (
            "id", "kind", "name", "rating", "seed", "status",
            "faction", "district", "trait", "wins")}

    def _public_cup(self, t: dict, cup: dict | None,
                    member_key: str = "") -> dict[str, Any] | None:
        if cup is None:
            return None
        futures_pool = sum(
            s["amount"] for s in cup["bets"]
            if s["market"] == "champion" and s["status"] == "open")
        entrants = []
        for entrant in sorted(
                cup["entrants"].values(),
                key=lambda e: (e["seed"] is None, e["seed"] or 99,
                               -e["rating"], e["name"])):
            row = self._public_entrant(entrant)
            row["implied"] = self._implied(cup, entrant)
            row["backing"] = sum(
                s["amount"] for s in cup["bets"]
                if s["market"] == "champion"
                and s["pick"] == entrant["id"]
                and s["status"] == "open")
            row["mine"] = bool(member_key) and \
                entrant.get("member_key") == member_key
            entrants.append(row)
        matches = []
        for match in sorted(cup["matches"],
                            key=lambda m: (m["round"], m["index"],
                                           m["kind"])):
            def name_of(eid):
                return (cup["entrants"][eid]["name"]
                        if eid in cup["entrants"] else "TBD")
            matches.append({
                "id": match["id"], "label": match["label"],
                "round": match["round"], "kind": match["kind"],
                "a": match["a"], "b": match["b"],
                "a_name": name_of(match["a"]),
                "b_name": name_of(match["b"]),
                "winner": match["winner"],
                "winner_name": name_of(match["winner"])
                if match["winner"] else "",
                "score": match["score"], "status": match["status"],
                "narrative": match["narrative"],
                "upset": match["upset"], "twist": match["twist"],
                "pool": sum(s["amount"] for s in cup["bets"]
                            if s["market"] == "match"
                            and s["match_id"] == match["id"]
                            and s["status"] == "open")})
        return {
            "id": cup["id"], "season": cup["season"],
            "name": cup["name"], "status": cup["status"],
            "discipline": copy.deepcopy(cup["discipline"]),
            "venue": dict(cup["venue"]), "festival": cup["festival"],
            "saga_pressure": cup["saga_pressure"],
            "field_size": cup["policy"]["field_size"],
            "entry_fee": cup["policy"]["entry_fee"],
            "prize_pool": cup["prize_pool"],
            "futures_pool": futures_pool,
            "rake_bps": cup["policy"]["rake_bps"],
            "registration_closes_at":
                cup["registration_closes_at"],
            "round": cup["round"],
            "round_closes_at": cup["round_closes_at"],
            "entrants": entrants,
            "waitlist": [w["name"] for w in cup["waitlist"]],
            "matches": matches,
            "champion": cup["champion"],
            "champion_title": cup.get("champion_title", ""),
            "honours": copy.deepcopy(cup["honours"]),
            "payouts": dict(cup["payouts"]),
            "fingerprint": cup["fingerprint"],
        }

    def _status_line(self, t: dict, cup: dict | None) -> str:
        if cup is None:
            return "🏆 No championship yet — one opens soon."
        head = (f"🏆 {cup['name']} ({cup['discipline']['form']}) "
                f"at {cup['venue']['district']}")
        if cup["status"] == "registration":
            return (f"{head}: registration open, "
                    f"{len(cup['entrants'])}/"
                    f"{cup['policy']['field_size']} places taken, "
                    f"entry {cup['policy']['entry_fee']:,}, prize "
                    f"pool {format_big(cup['prize_pool'])} sparks.")
        if cup["status"] == "running":
            alive = [e["name"] for e in cup["entrants"].values()
                     if e["status"] == "alive"]
            return (f"{head}: {self._round_name(cup, cup['round'])}"
                    f" round, {len(alive)} still standing "
                    f"({', '.join(alive[:6])}), prize pool "
                    f"{format_big(cup['prize_pool'])} sparks.")
        if cup["status"] == "finished":
            champion = cup["entrants"].get(cup["champion"] or "",
                                           {})
            return (f"{head}: {champion.get('name', '?')} is "
                    f"champion — {cup.get('champion_title', '')}.")
        return f"{head}: {cup['status']}."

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
        cup = t["current"]
        return self._result(
            t, "", True, self._status_line(t, cup), key,
            hooks=self._open_hooks.pop(str(tenant), []),
            tournament=self._public_cup(t, cup, key))

    def bracket(self, tenant: str, member: str = "", *,
                now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        t = self._ensure_open(tenant, now, None)
        key = canonical_member_key(member) if member else ""
        cup = t["current"]
        public = self._public_cup(t, cup, key)
        if not public or not public["matches"]:
            reply = self._status_line(t, cup) + \
                " The bracket seeds when registration closes."
            return self._result(t, "", True, reply, key,
                                tournament=public)
        lines = [f"🗂 {cup['name']} bracket"]
        for match in public["matches"]:
            line = (f"{match['label']}: {match['a_name']} vs "
                    f"{match['b_name']}")
            if match["winner_name"]:
                line += (f" → {match['winner_name']} "
                         f"({match['score']})")
            if match["pool"]:
                line += f" · backing pool {match['pool']:,}"
            lines.append(line)
        return self._result(t, "", True, "\n".join(lines), key,
                            tournament=public)

    def honours(self, tenant: str, member: str = "", *,
                now: float | None = None) -> dict[str, Any]:
        t = self._tenant(tenant)
        key = canonical_member_key(member) if member else ""
        mine = None
        if key:
            _k, m = self._member(t, member)
            mine = {"name": m["name"],
                    "wallet": self._wallet_of(tenant, key, m),
                    "titles": list(m["titles"]),
                    "honours": list(m["honours"]),
                    "career": copy.deepcopy(m["career"])}
        lines = ["🏅 Hall of fame"]
        for record in reversed(t["hall_of_fame"][-6:]):
            lines.append(
                f"S{record['season']} {record['name']}: "
                f"{record['champion']} — {record['title']} "
                f"(pool {format_big(record['prize_pool'])})")
        if len(lines) == 1:
            lines.append("No champion crowned yet — this season "
                         "writes the first name.")
        if mine:
            career = mine["career"]
            lines.append(
                f"{mine['name']}: rating {career['rating']}, "
                f"{career['won']}W–{career['lost']}L, "
                f"{career['titles']} title(s)"
                + (f", {'; '.join(mine['titles'])}"
                   if mine["titles"] else ""))
        return self._result(
            t, "", True, "\n".join(lines), key,
            hall_of_fame=copy.deepcopy(t["hall_of_fame"]),
            me=mine, stats=dict(t["stats"]))

    def department_brief(self, tenant: str) -> dict[str, Any]:
        """Read seam for saga/news/other departments: is a
        championship live, who leads it, what pressure does it
        put on the story?"""
        t = self._tenant(tenant)
        cup = t["current"]
        if cup is None or cup["status"] not in ("registration",
                                                "running"):
            return {"active": False, "department": "tournament"}
        favourite = max(
            cup["entrants"].values(),
            key=lambda e: e["rating"], default=None)
        return {"active": True, "department": "tournament",
                "tournament": cup["id"], "name": cup["name"],
                "status": cup["status"], "round": cup["round"],
                "prize_pool": cup["prize_pool"],
                "favourite": favourite["name"] if favourite else "",
                "hooks": copy.deepcopy(t["hooks"][-5:])}

    # -- dispatch: verbs, button ids, numbered picks ----------------
    def dispatch(self, tenant: str, member: str, action: str,
                 args: dict[str, Any] | None = None, *,
                 op_id: str = "", now: float | None = None,
                 name: str = "", role: str = "member",
                 cfg: dict[str, Any] | None = None,
                 saga_brief: dict[str, Any] | None = None,
                 ) -> dict[str, Any]:
        """One entry for command verbs, ``arena:cup_*`` button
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
                    "That number is not on your championship "
                    "menu — here it is again.", key,
                    reason="bad_pick")
        for prefix in ("arena_tournament_", "arena_tournament",
                       "tournament_", "cup_"):
            if a.startswith(prefix):
                a = a[len(prefix):] or "home"
                break
        if a in ("", "home", "status", "tournament", "cup"):
            return self.view(tenant, member, now=now, cfg=cfg,
                             saga_brief=saga_brief)
        if a == "enter":
            return self.enter(tenant, member, name=name,
                              op_id=op_id, now=now, cfg=cfg,
                              saga_brief=saga_brief)
        if a == "withdraw":
            return self.withdraw(tenant, member, op_id=op_id,
                                 now=now)
        if a == "forfeit":
            return self.forfeit(tenant, member, op_id=op_id,
                                now=now)
        if a == "back":
            cup = t["current"]
            return self._result(
                t, "", True,
                "🎟 Back an entrant for the title "
                "(parimutuel; rake disclosed on the slip).",
                key, view="back",
                tournament=self._public_cup(t, cup, key))
        if a.startswith("bet_"):
            parts = a.split("_")
            # cup_bet_<entrant-id>_<amount>; entrant ids carry '-'
            amount = int(parts[-1]) if parts[-1].isdigit() else 0
            pick = "_".join(parts[1:-1])
            return self.bet(tenant, member, pick, amount,
                            name=name, op_id=op_id, now=now)
        if a == "bet":
            return self.bet(
                tenant, member, str(args.get("pick", "")),
                int(args.get("amount", 0)),
                market=str(args.get("market", "champion")),
                match_id=str(args.get("match_id", "")),
                name=name, op_id=op_id, now=now)
        if a.startswith("tactic_"):
            return self.tactic(tenant, member, a[len("tactic_"):],
                               op_id=op_id, now=now)
        if a == "tactic":
            return self.tactic(tenant, member,
                               str(args.get("tactic", "")),
                               op_id=op_id, now=now)
        if a == "bracket":
            return self.bracket(tenant, member, now=now)
        if a in ("honours", "hall_of_fame", "history"):
            return self.honours(tenant, member, now=now)
        if a == "advance":
            return self.advance(
                tenant, now=now, force=bool(args.get("force")),
                role=role, member=member, op_id=op_id, cfg=cfg,
                saga_brief=saga_brief)
        if a == "cancel":
            return self.cancel(tenant, role=role, member=member,
                               op_id=op_id, now=now)
        return self._result(
            t, "", False,
            "Championship verbs: (status) · enter · withdraw · "
            "bet <entrant> <amount> · tactic "
            "<press|balance|counter> · bracket · honours · "
            "advance.", key, reason="bad_verb")


# -- integrator surface ---------------------------------------------
def catalog_entries() -> list[dict[str, Any]]:
    return [{"command": c["name"], "what": c["blurb"],
             "usage": f"/{c['name']} {c['args']}".strip(),
             "example": f"/{c['name']}", "group": "tournament"}
            for c in TOURNAMENT_COMMAND_INTENTS]


def control_entries() -> list[dict[str, Any]]:
    return [{"command": c["name"], "arity": (0, None),
             "admin": False, "public": True,
             "help": {"what": c["blurb"],
                      "usage": f"/{c['name']} {c['args']}".strip(),
                      "example": f"/{c['name']}",
                      "related": ["arena_tournament"]}}
            for c in TOURNAMENT_COMMAND_INTENTS]


def parity_cells() -> list[dict[str, Any]]:
    cells = []
    for intent in TOURNAMENT_COMMAND_INTENTS:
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


def tournament_integrator_bundle() -> dict[str, Any]:
    return {"catalog": catalog_entries(),
            "control": control_entries(),
            "parity": parity_cells(),
            "intents": declared_tournament_commands(),
            "hall_factory": TournamentHall,
            "fake_legs": "unbound only; bound halls ride the "
                         "canonical group ledger (wave 51)",
            "note": "Wired wave 51: binding/control/parity/WA "
                    "route arena_tournament* + arena:cup_*, "
                    "one persisted hall per arena store, tick "
                    "beside department ticks, hooks publish "
                    "into living news + saga brief in, "
                    "EconomyBinding canonical legs."}


def audit_tournament(hall: TournamentHall | None = None,
                     ) -> dict[str, Any]:
    hall = hall or TournamentHall()
    bracket_ok = True
    for t in hall.state["tenants"].values():
        cup = t["current"]
        if not cup or cup["status"] not in ("running",
                                            "finished"):
            continue
        ids = [m["id"] for m in cup["matches"]]
        bracket_ok = bracket_ok and len(ids) == len(set(ids))
        for match in cup["matches"]:
            if match["winner"]:
                bracket_ok = bracket_ok and match["winner"] in (
                    match["a"], match["b"])
    return {"conservation": hall.audit_conservation(),
            "bracket_ok": bracket_ok,
            "commands": len(TOURNAMENT_COMMAND_INTENTS),
            "tactics": list(TACTICS), "fake_legs": True,
            "surfaces": ["season", "entry", "waitlist", "seeding",
                         "bracket", "tactics", "futures",
                         "match_backing", "titles", "honours",
                         "hall_of_fame", "hooks", "cancel"]}
