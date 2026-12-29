"""Arena guilds: the Hearth Guild department.

Members could earn, duel, trade and win championships, but
nothing let them *belong* to something that outlives a session:
no shared name, no common purse, no rivals, no allies.  This
department is that missing social layer, composed with the
departments around it instead of beside them:

* **Generated charters, never a preset guild.**  Founding (or
  previewing) composes a charter from seeded slots: name,
  motto, emblem, creed articles, hall district from the
  generated world map, focus, admission rule and dues.  A
  founder may bring their own name; the rest is still composed
  and novelty-checked against the tenant's own guild history.
  Same tenant + founder + epoch reproduces the same charter on
  every surface; a different tenant lives different guilds.
* **Roles with real permissions.**  Leader, steward (treasury),
  envoy (diplomacy), warden (quests and war), member and
  initiate, with a declared permission matrix.  Nobody promotes
  themselves, nobody acts on an equal or higher rank (the
  leader excepted), leadership transfers or succeeds to the
  senior officer, and a guild never ends up leaderless while
  members remain.
* **A conserved treasury, exactly-once legs.**  Contributions,
  dues, withdrawals, gifts, war stakes, quest escrows and
  payouts are paired moves between member wallets, guild
  treasuries, one escrow and the tenant treasury.  Every
  mutating operation is receipt-idempotent under ``op_id`` and
  returns its money as ``legs``: deterministic
  ``arena:guild:`` leg op ids the integrator applies to the
  canonical ledger exactly once (a duplicate receipt replays
  the original legs and moves nothing).  Large withdrawals
  escrow until a *second* officer approves; daily caps are a
  share of the treasury, so draining a guild is structurally
  slow.  ``minted - burned`` always equals wallets + guild
  treasuries + escrow + tenant treasury
  (:meth:`GuildHall.audit_conservation`); the only mints are
  labelled genesis grants and the NPC/tenant seed.
* **Wars, alliances, diplomacy.**  Envoy-led pacts (alliance,
  trade, truce, non-aggression) with expiry and a reputation
  cost for breaking them; tribute gifts between treasuries;
  staked guild wars with a challenge window, rally stakes from
  members, seeded skirmish resolution, a disclosed rake,
  surrender, truces and anti-farming cooldowns.  Allies cannot
  be declared on; the same pair cannot farm each other.
* **Guild quests.**  A generated daily board; a warden claims
  a quest by escrowing its reward from the guild treasury
  (the tenant treasury adds a capped sponsor share), members
  feed progress through arena events, per-member contribution
  caps and a minimum-contributor rule stop solo farming, and
  completion splits the escrow among contributors by largest
  remainder.  Expiry refunds every leg.
* **Reputation and standing.**  Guild reputation with tiers,
  member standing, dues debt with grace, a public leaderboard
  (treasury, reputation, members, war record) and news/saga
  hooks for every founding, pact, war and quest triumph.
* **A living NPC world.**  Persistent generated NPC guilds
  with charters, personalities and treasuries trade, drift,
  ally, feud and war among themselves on the tick, propose
  pacts to rising player guilds, and accept player members —
  a quiet group still has a guild scene, a busy group has
  rivals worth beating.  NPC treasuries are seeded once,
  labelled, and thereafter recycle through the tenant
  treasury; nothing mints on the tick.
* **Learning.**  Completion rates per quest event, war
  outcomes against rally share, NPC aggression that adapts to
  wins and losses, churn-risk members, and a per-guild brief
  recommending dues and quest focus from its own history.
* **Buttons everywhere, public-first.**  Every reply carries
  a WhatsApp render, a Telegram keyboard and a numbered
  fallback from the one menu model, with dynamic actions
  (join a named guild, claim a named quest, rally, pay dues)
  and per-member numbered-pick sessions.  Any member of any
  group may found, join and view; guild office is earned
  inside the guild, tenant isolation is total, and display
  names are phone/JID-redacted — member keys never appear in
  a reply, menu or public view (``legs`` are integrator-only
  and must never be rendered).

Standalone pure module: no network, no sends, no shared
registry edits.  The integrator wires the declared command
intents, feeds arena events into
:meth:`GuildHall.record_event`, and ticks beside the other
department ticks.  Wave 54 binds the hall to the canonical
group ledger (:meth:`GuildHall.bind_economy`, the carnival/
championship discipline): bound, every leg is a ledger move
member <-> ``guild:<id>:treasury`` / ``guild:escrow`` <->
tenant treasury under its deterministic ``arena:guild:`` op
id, genesis seeding is treasury-funded only (no mint into
the real supply), and grants ride the earn leg.  Unbound,
the labelled fake book stands exactly as wave 53 shipped it.
"""
from __future__ import annotations

import copy
import inspect
import hashlib
import random
import time
from typing import Any

from ..community.group_economy import canonical_member_key
from ..core.cross_stack_bridge import (
    bridge_identity as _bridge_identity,
    bridge_receipt as _bridge_receipt,
    canon_platform as _canon_platform,
    live_registry_canonical as _live_registry_canonical)
from .empire import format_big, redact_phones, safe_name
from .festival import generate_world_map
from .menus import Menu, MenuAction, render_numbered, render_telegram, render_whatsapp

__all__ = [
    "GuildError", "GuildHall", "ROLES", "PERMISSIONS",
    "PACT_KINDS", "QUEST_EVENTS", "GUILD_COMMAND_INTENTS",
    "declared_guild_commands", "resolve_guild_policy",
    "generate_charter", "generate_quest_board",
    "allocate_exact", "reputation_tier",
    "catalog_entries", "control_entries", "parity_cells",
    "guild_integrator_bundle", "audit_guilds",
]

#: Rank order, highest first.  Initiates are probationary:
#: they may contribute and quest, but not vote with money out
#: of the treasury or speak for the guild.
ROLES = ("leader", "steward", "envoy", "warden", "member",
         "initiate")
_RANK = {role: len(ROLES) - i for i, role in enumerate(ROLES)}

#: Declared permission matrix: action -> roles allowed.
PERMISSIONS: dict[str, tuple[str, ...]] = {
    "amend_charter": ("leader",),
    "transfer_leadership": ("leader",),
    "disband": ("leader",),
    "set_role": ("leader", "steward"),
    "kick": ("leader", "steward", "warden"),
    "admit": ("leader", "steward", "warden"),
    "invite": ("leader", "steward", "envoy", "warden",
               "member"),
    "withdraw": ("leader", "steward"),
    "approve_payout": ("leader", "steward"),
    "upgrade": ("leader", "steward"),
    "diplomacy": ("leader", "envoy"),
    "gift": ("leader", "envoy"),
    "declare_war": ("leader", "envoy", "warden"),
    "respond_war": ("leader", "envoy", "warden"),
    "surrender": ("leader", "warden"),
    "claim_quest": ("leader", "warden"),
    "contribute": ROLES,
    "rally": ROLES,
    "quest": ROLES,
}

PACT_KINDS = ("alliance", "trade", "truce", "nonaggression")
QUEST_EVENTS = ("work_shift", "checkin", "deposit", "duel_win",
                "market_trade", "explore", "craft", "deliver")

GUILD_COMMAND_INTENTS: tuple[dict[str, Any], ...] = (
    {"name": "arena_guild", "aliases": ["guild", "guilds"],
     "args": "", "phase": "any", "menu": "guild",
     "blurb": "Guild hall: your guild, open guilds, rivals"},
    {"name": "arena_guild_found", "aliases": ["guild_found"],
     "args": "[name]", "phase": "any", "menu": "guild",
     "blurb": "Found a guild under a generated charter"},
    {"name": "arena_guild_join", "aliases": ["guild_join"],
     "args": "<guild>", "phase": "any", "menu": "guild",
     "blurb": "Join an open guild (or apply to a closed one)"},
    {"name": "arena_guild_leave", "aliases": ["guild_leave"],
     "args": "", "phase": "any", "menu": "guild",
     "blurb": "Leave your guild (cooldown before rejoining)"},
    {"name": "arena_guild_treasury",
     "aliases": ["guild_treasury", "guild_contribute"],
     "args": "[contribute|withdraw|dues] [amount]",
     "phase": "any", "menu": "guild",
     "blurb": "Guild treasury: contribute, withdraw, pay dues"},
    {"name": "arena_guild_quests", "aliases": ["guild_quests"],
     "args": "[claim <quest>]", "phase": "any", "menu": "guild",
     "blurb": "Generated guild quest board and progress"},
    {"name": "arena_guild_war", "aliases": ["guild_war"],
     "args": "[declare <guild> <stake>|rally <amount>|"
             "surrender]", "phase": "any", "menu": "guild",
     "blurb": "Staked guild wars: declare, rally, surrender"},
    {"name": "arena_guild_diplomacy",
     "aliases": ["guild_diplomacy", "guild_pacts"],
     "args": "[propose <kind> <guild>|gift <guild> <amount>]",
     "phase": "any", "menu": "guild",
     "blurb": "Alliances, truces, trade pacts and tribute"},
    {"name": "arena_guild_board", "aliases": ["guild_board"],
     "args": "", "phase": "any", "menu": "guild",
     "blurb": "Guild leaderboard: reputation and treasury"},
)


def declared_guild_commands() -> list[dict[str, Any]]:
    return [dict(c) for c in GUILD_COMMAND_INTENTS]


class GuildError(ValueError):
    """Refused loudly, never silently defaulted."""


# ── policy ───────────────────────────────────────────────────────

_DEFAULT_POLICY = {
    "founding_fee": 1_000,       # member -> tenant treasury
    "founding_seed": 2_000,      # founder -> new guild treasury
    "tenant_seed": 50_000,       # labelled genesis mint
    "npc_guilds": 4,
    "npc_seed_treasury": 20_000,  # labelled genesis mint each
    "max_guilds": 50,            # per tenant, NPCs included
    "capacity_base": 20,         # + 10 per hall level
    "dues": 100,                 # default charter dues / period
    "dues_period_days": 7.0,
    "join_cooldown_hours": 24.0,  # after leave/kick
    "invite_hours": 72.0,
    "withdraw_daily_bps": 2_000,  # of treasury, per day
    "approval_threshold": 5_000,  # above: second officer
    "gift_max_bps": 1_000,        # of sender treasury
    "war_stake_min": 500,
    "war_stake_max_bps": 2_500,   # of challenger treasury
    "war_challenge_hours": 24.0,  # accept window
    "war_hours": 48.0,            # active war duration
    "war_cooldown_days": 7.0,     # same pair, after a war
    "war_rake_bps": 500,          # of the pot, to tenant
    "rally_cap": 5_000,           # per member per war
    "quest_sponsor_bps": 2_500,   # tenant share of reward
    "default_contribute": 250,    # button contribution
}


def resolve_guild_policy(
        cfg: dict[str, Any] | None) -> dict[str, Any]:
    """Tenant guild policy, clamped: config tunes, never breaks
    conservation or the anti-drain caps."""
    raw = (cfg or {}).get("guilds") or {}
    if not isinstance(raw, dict):
        raw = {}
    pol = dict(_DEFAULT_POLICY)
    for key in pol:
        if key in raw:
            try:
                pol[key] = type(pol[key])(raw[key])
            except (TypeError, ValueError):
                pass
    for key in ("founding_fee", "founding_seed", "tenant_seed",
                "npc_seed_treasury", "dues", "approval_threshold",
                "war_stake_min", "rally_cap",
                "default_contribute"):
        pol[key] = max(0, min(100_000_000, int(pol[key])))
    pol["npc_guilds"] = max(0, min(12, int(pol["npc_guilds"])))
    pol["max_guilds"] = max(1, min(500, int(pol["max_guilds"])))
    pol["capacity_base"] = max(2, min(1_000,
                                      int(pol["capacity_base"])))
    for key in ("withdraw_daily_bps", "gift_max_bps",
                "war_stake_max_bps", "quest_sponsor_bps",
                "war_rake_bps"):
        pol[key] = max(0, min(10_000, int(pol[key])))
    for key in ("dues_period_days", "join_cooldown_hours",
                "invite_hours", "war_challenge_hours",
                "war_hours", "war_cooldown_days"):
        pol[key] = max(0.05, min(24 * 60, float(pol[key])))
    return pol


# ── generation banks (slots, never a preset guild) ──────────────

_NAME_A = ("Ember", "Velvet", "Iron", "Golden", "Silent",
           "Scarlet", "Harbour", "Lantern", "Copper", "Ivory",
           "Storm", "Amber", "Jade", "Onyx", "Solar", "Lunar")
_NAME_B = ("Fox", "Ledger", "Compass", "Anvil", "Tide",
           "Banner", "Key", "Crown", "Bridge", "Garden",
           "Signal", "Vault", "Drum", "Quill", "Shield", "Star")
_NAME_C = ("Circle", "Company", "Order", "House", "League",
           "Compact", "Guild", "Society", "Assembly", "Union")
_MOTTOS = ("We keep the fire and share the bread",
           "No member stands alone at the gate",
           "Counted twice, trusted once, paid in full",
           "The tide lifts every boat we launch together",
           "Small dues, tall walls, open doors",
           "We argue in the hall and march as one",
           "Fortune favours the guild that shows up",
           "Our word is a bridge; we do not burn bridges",
           "Every spark accounted, every member remembered",
           "We rise by lifting the roster")
_EMBLEM_SHAPES = ("shield", "banner", "ring", "tower", "key",
                  "wave", "flame", "star")
_EMBLEM_COLOURS = ("ember red", "deep teal", "royal gold",
                   "midnight blue", "jade green", "velvet plum",
                   "copper", "ivory and black")
_FOCUSES = ("trade", "craft", "exploration", "duelling",
            "markets", "hospitality", "logistics", "arts")
_CREED = (
    "The treasury book is open to every member, always",
    "Dues are small, regular and never a surprise",
    "No officer spends alone above the charter threshold",
    "We answer a member's call before a rival's taunt",
    "Alliances are kept until they are formally ended",
    "War is declared in the open, never by ambush",
    "Quests are shared work; the reward follows the work",
    "A member may leave with their name intact",
    "The hall welcomes strangers; the roster earns trust",
    "We celebrate loudly and settle accounts quietly",
)
_PERSONALITIES = ("expansionist", "mercantile", "diplomatic",
                  "guardian", "opportunist", "festive")
_NPC_LEADER_A = ("Adaeze", "Bola", "Chiamaka", "Damilola",
                 "Funmi", "Ibrahim", "Kelechi", "Mariam",
                 "Ngozi", "Olufemi", "Segun", "Temi", "Yusuf",
                 "Zainab", "Emeka", "Halima")
_NPC_LEADER_B = ("the Ledger-Keeper", "of the Long Table",
                 "the Bridge-Builder", "of the Night Market",
                 "the Banner-Warden", "of the High Steps",
                 "the Tide-Reader", "of the Open Gate")
_QUEST_TITLES = {
    "work_shift": ("Fill the shift roster", "Hands for the hall"),
    "checkin": ("Show the colours daily", "Morning muster"),
    "deposit": ("Strengthen the vault", "Bank the takings"),
    "duel_win": ("Prove the banner", "Honours on the field"),
    "market_trade": ("Work the market lanes", "Trade winds"),
    "explore": ("Map the far districts", "New roads, new names"),
    "craft": ("Make something worth keeping", "The craft bench"),
    "deliver": ("Carry it across town", "The delivery run"),
}


def _rng(*parts: Any) -> random.Random:
    seed = hashlib.sha256(
        "|".join(str(p) for p in parts).encode()).hexdigest()
    return random.Random(int(seed[:16], 16))


def _fp(*parts: Any) -> str:
    return hashlib.sha256(
        "|".join(str(p) for p in parts).encode()
    ).hexdigest()[:10]


def allocate_exact(pool: int, weights: dict[str, int],
                   ) -> dict[str, int]:
    """Largest-remainder integer split: sums to ``pool``
    exactly, ties broken by key so replays agree."""
    pool = int(pool)
    total = sum(max(0, int(w)) for w in weights.values())
    if pool <= 0 or total <= 0:
        return {k: 0 for k in weights}
    out: dict[str, int] = {}
    remainders = []
    for key in sorted(weights):
        share, rem = divmod(pool * max(0, int(weights[key])),
                            total)
        out[key] = share
        remainders.append((rem, key))
    left = pool - sum(out.values())
    for _rem, key in sorted(remainders, reverse=True)[:left]:
        out[key] += 1
    return out


def reputation_tier(rep: int) -> str:
    for floor, tier in ((1_000, "legendary"), (600, "renowned"),
                        (350, "respected"), (180, "established"),
                        (60, "rising"), (0, "new")):
        if rep >= floor:
            return tier
    return "notorious"


def generate_charter(tenant: str, founder: str, *,
                     name: str = "", epoch: int = 0,
                     past_names: list[str] | None = None,
                     cfg: dict[str, Any] | None = None,
                     ) -> dict[str, Any]:
    """Compose a guild charter deterministically.  A founder
    name is honoured (cleaned, phone-redacted); everything else
    is generated and novelty-checked against ``past_names``."""
    pol = resolve_guild_policy(cfg)
    rng = _rng("guild-charter", tenant, founder, epoch)
    taken = {n.lower() for n in (past_names or [])}
    chosen = safe_name(name, "")[:48] if name else ""
    if not chosen or chosen.lower() in taken:
        for _ in range(200):
            cand = (f"{rng.choice(_NAME_A)} {rng.choice(_NAME_B)} "
                    f"{rng.choice(_NAME_C)}")
            if cand.lower() not in taken:
                chosen = cand
                break
        else:  # pragma: no cover - banks exhaust only in theory
            chosen = f"{rng.choice(_NAME_A)} {_fp(tenant, epoch)}"
    districts = [d["name"]
                 for d in generate_world_map(tenant)["districts"]]
    creed = rng.sample(list(_CREED), k=rng.randint(3, 5))
    charter = {
        "name": chosen,
        "motto": rng.choice(_MOTTOS),
        "emblem": {"shape": rng.choice(_EMBLEM_SHAPES),
                   "colour": rng.choice(_EMBLEM_COLOURS)},
        "focus": rng.choice(_FOCUSES),
        "hall_district": rng.choice(districts),
        "creed": creed,
        "admission": rng.choice(("open", "open", "application",
                                 "invite")),
        "dues": pol["dues"],
        "dues_period_days": pol["dues_period_days"],
        "epoch": int(epoch),
    }
    charter["fingerprint"] = _fp(
        tenant, founder, epoch, chosen, charter["motto"],
        charter["focus"], charter["hall_district"])
    return charter


def generate_quest_board(tenant: str, day: int, *,
                         cfg: dict[str, Any] | None = None,
                         ) -> list[dict[str, Any]]:
    """The day's generated guild quest board: three quests,
    same tenant + day reproduces the same board everywhere."""
    rng = _rng("guild-quests", tenant, int(day))
    events = rng.sample(list(QUEST_EVENTS), k=3)
    board = []
    for i, event in enumerate(events):
        scale = rng.choice((1, 1, 2, 3))
        board.append({
            "id": "q-" + _fp(tenant, day, event),
            "day": int(day), "event": event,
            "title": rng.choice(_QUEST_TITLES[event]),
            "target": scale * rng.randint(6, 14),
            "reward": scale * rng.choice((1_500, 2_000, 2_500,
                                          4_000)),
            "min_contributors": min(2 + scale, 5),
            "scale": scale,
        })
    return board


class GuildHall:
    """One hall, many tenants, conserved money, exactly-once.
    Unbound it keeps its own labelled fake book; bound, every
    leg rides the canonical group ledger (wave 54)."""

    ADMIN_ROLES = ("owner", "admin", "group_owner",
                   "group_admin")
    ESCROW_ACCOUNT = "guild:escrow"

    def __init__(self, state: dict[str, Any] | None = None,
                 economy: Any = None, registry: Any = None):
        self.state: dict[str, Any] = state or {}
        self.state.setdefault("version", 1)
        self.state.setdefault("tenants", {})
        self.state.setdefault("minted", 0)
        self.state.setdefault("burned", 0)
        self._economy = economy
        if registry is False:
            registry = None  # explicit unbound sentinel
        elif registry is None:
            # Runtime wiring: env-configured shared registry
            # (unconfigured stays honestly unbound).
            from ..community.member_registry import (
                shared_member_registry)
            registry = shared_member_registry()
        self._registry = registry

    def bind_economy(self, economy: Any) -> "GuildHall":
        """Bind to the canonical GroupEconomy: from here every
        money leg is a ledger move, never the department's own
        purse.  Idempotent for the same economy; rebinding to
        a different one is refused loudly."""
        if self._economy is not None and economy is not None \
                and self._economy is not economy:
            raise GuildError(
                "guild hall already bound to another economy")
        if economy is not None:
            self._economy = economy
        return self

    @property
    def economy(self) -> Any:
        return self._economy

    @property
    def bound(self) -> bool:
        return self._economy is not None

    def bind_registry(self, registry: Any) -> "GuildHall":
        """Bind the member registry that verifies
        ``registry:m_…`` link proofs.  Rebinding to a
        different registry refuses loudly."""
        if self._registry is not None and registry is not None \
                and self._registry is not registry:
            raise GuildError(
                "guild hall already bound to another registry")
        if registry is not None:
            self._registry = registry
        return self

    @staticmethod
    def _surface_of(key: str) -> tuple[str, str]:
        """(platform, user_id) a guild member key names, for
        registry proof verification.  Phone keys are WhatsApp
        surfaces; ``lid:`` keys are WhatsApp LIDs."""
        if key.startswith("lid:"):
            return ("whatsapp", key[len("lid:"):] + "@lid")
        if ":" in key:
            plat, local = key.split(":", 1)
            return (_canon_platform(plat), local)
        if key.isdigit():
            return ("whatsapp", key)
        return ("", key)

    @staticmethod
    def _ledger_account(account: tuple) -> str:
        """Canonical ledger account for a guild book account:
        member key, ``guild:<id>:treasury``, ``guild:escrow``
        or ``""`` (the tenant treasury)."""
        kind = account[0]
        if kind == "member":
            return str(account[1])
        if kind == "guild":
            return f"guild:{account[1]}:treasury"
        if kind == "escrow":
            return GuildHall.ESCROW_ACCOUNT
        return ""

    def _wallet_of(self, tenant: str, key: str,
                   m: dict) -> int:
        if self.bound:
            return int(self._economy.balance(tenant, key))
        return int(m["wallet"])

    def _treasury_of(self, t: dict, tenant: str) -> int:
        """Tenant treasury truth: bound, the canonical figure
        (the mirror re-syncs, outside income included);
        unbound, the book's own treasury."""
        if self.bound:
            t["treasury"] = int(
                self._economy.treasury_balance(tenant))
        return int(t["treasury"])

    # -- plumbing -------------------------------------------------
    def _tenant(self, tenant: str) -> dict[str, Any]:
        return self.state["tenants"].setdefault(str(tenant), {
            "members": {}, "guilds": {}, "treasury": 0,
            "escrow": 0, "receipts": {}, "hooks": [],
            "sessions": {}, "wars": {}, "pacts": {},
            "identity_links": {},
            "quests": {}, "applications": {}, "invites": {},
            "payouts": {}, "seq": 0, "seeded": False,
            "past_names": [], "last_tick_day": -1,
            "learning": {"quest_events": {}, "wars": 0,
                         "rally_wins": 0, "rally_losses": 0},
            "stats": {"founded": 0, "wars": 0, "quests_done": 0,
                      "pacts": 0, "contributed": 0}})

    def has_tenant(self, tenant: str) -> bool:
        return str(tenant) in self.state["tenants"]

    @staticmethod
    def _resolve_key(t: dict, member: str) -> str:
        """Canonical member key for any alias spelling: phone
        spellings collapse (canonical_member_key), then a linked
        alias (e.g. ``lid:…`` or ``telegram:…`` bound by
        link_member after proof upstream) resolves to the
        canonical record.  Cycles refuse by stopping."""
        key = canonical_member_key(member)
        links = t.get("identity_links") or {}
        seen = set()
        while key in links and key not in seen:
            seen.add(key)
            key = str(links[key].get("canonical", key))
        return key

    def link_member(self, tenant: str, canonical: str,
                    alias: str, *, proof: str = "") -> dict[str, Any]:
        """Bind an alias identity to the canonical guild member
        (integrator-confirmed: claim code / member-registry
        canonical join upstream — never fuzzy name match).
        Canonical record untouched (wallet/guild/standing stay);
        a nonempty alias record refuses by name, nothing merged
        or summed.  Alias then resolves at every entry."""
        t = self._tenant(tenant)
        ck = self._resolve_key(t, canonical)
        ak = canonical_member_key(alias)
        if not ck or not ak or ck == ak:
            return {"ok": False, "reason": "bad_link",
                    "reply": "Name two different identities."}
        if ck.startswith("guild:") or ak.startswith("guild:"):
            return {"ok": False, "reason": "bad_link",
                    "reply": "Pseudo accounts cannot link."}
        if ck not in t["members"]:
            return {"ok": False, "reason": "not_joined",
                    "reply": "Canonical member has not joined."}
        links = t.setdefault("identity_links", {})
        if ak in links or ck in links or any(
                v.get("canonical") in (ck, ak)
                for v in links.values()):
            return {"ok": False, "reason": "already_linked",
                    "reply": "Already linked — unlink first, "
                             "never silently re-point."}
        rec = t["members"].get(ak)
        if proof is not None and not isinstance(proof, str):
            return {"ok": False, "reason": "proof_malformed",
                    "reply": "Proof must be a string."}
        _proof = str(proof or "").strip()
        if not (_proof.casefold().startswith("registry:")
                or _proof.casefold().startswith("m_")
                or (_proof.startswith("operator_attested:")
                    and _proof.split(":", 1)[1].strip())):
            # Proof is not opt-in: empty/arbitrary strings
            # (incl. legacy "integrator_confirmed") never bind
            # an alias.  Registry proof verifies below;
            # operator attestation must name its attestor and
            # stays canonical_id="" (never cross-stack).
            return {"ok": False, "reason": "proof_required",
                    "reply": "Link proof required: a verified "
                             "registry:m_ proof or "
                             "operator_attested:<attestor>."}
        if _proof.casefold().startswith("registry:") or \
                _proof.casefold().startswith("m_"):
            _proof = "registry:" + _proof.split(":", 1)[1] \
                if ":" in _proof else _proof.lower()
            # A registry proof is verified, never taken as a
            # string: both surfaces must resolve in the bound
            # registry to the m_ canonical the proof names.
            if self._registry is None:
                return {"ok": False,
                        "reason": "proof_unverifiable",
                        "reply": "Registry proof claimed but no "
                                 "registry is bound — link "
                                 "refused, nothing merged."}
            verdict = self._registry.verify_canonical_proof(
                _proof, [self._surface_of(ck),
                         self._surface_of(ak)])
            if not verdict.get("ok"):
                return {"ok": False,
                        "reason": verdict.get(
                            "reason", "proof_mismatch"),
                        "reply": "Registry proof did not verify "
                                 "for both identities — link "
                                 "refused, nothing merged."}
        _stored = (
            any(a.get("member") == ak
                for a in t.get("applications", {}).values())
            or any(i.get("by") == ak or i.get("used_by") == ak
                   for i in t.get("invites", {}).values())
            or any(x.get("to") == ak
                   or x.get("requested_by") == ak
                   for x in t.get("payouts", {}).values())
            or any((w.get("rally_by") or {}).get(ak)
                   for w in t.get("wars", {}).values())
            or any((q.get("contributions") or {}).get(ak)
                   for q in t.get("quests", {}).values()
                   if isinstance(q, dict)))
        if _stored or (rec is not None and (
                rec.get("wallet") or rec.get("guild_id")
                or rec.get("standing")
                or rec.get("contributed_total")
                or rec.get("quests_done")
                or rec.get("cooldown_until")
                or rec.get("events"))):
            return {"ok": False, "reason": "alias_nonempty",
                    "reply": "Alias record is nonempty — merge "
                             "refused by name, nothing summed "
                             "or discarded."}
        _c = t["members"][ck]
        links[ak] = {"canonical": ck,
                     "proof": _proof,
                     "snapshot": {
                         k: _c.get(k) for k in (
                             "wallet", "guild_id", "standing",
                             "contributed_total",
                             "quests_done")}}
        if rec is not None:
            rec["linked_alias_of"] = ck
        # Stored-key rewrite for benign references (value-
        # bearing stored refs refused above): menu session,
        # guild roster/officer lists, receipt scopes — the
        # alias key stops naming a second person anywhere.
        rewritten = []
        sessions = t.get("sessions") or {}
        if ak in sessions:
            if ck not in sessions:
                sessions[ck] = sessions.pop(ak)
            else:
                sessions.pop(ak)
            rewritten.append("session")
        for guild in (t.get("guilds") or {}).values():
            roster = guild.get("members")
            if isinstance(roster, dict) and ak in roster \
                    and ck not in roster:
                roster[ck] = roster.pop(ak)
                _c["guild_id"] = guild.get("id", "")
                rewritten.append("guild_roster")
            for field in ("members", "officers"):
                lst = guild.get(field)
                if isinstance(lst, list) and ak in lst:
                    guild[field] = list(dict.fromkeys(
                        ck if x == ak else x for x in lst))
                    rewritten.append(f"guild_{field}")
            if guild.get("leader") == ak:
                guild["leader"] = ck
                rewritten.append("guild_leader")
        scopes = t.get("receipt_scopes") or {}
        for oid, scope in list(scopes.items()):
            parts = str(scope).split(":", 2)
            if len(parts) >= 2 and parts[1] == ak:
                scopes[oid] = ":".join(
                    [parts[0], ck] + parts[2:])
                rewritten.append("receipt_scope")
        links[ak]["rewritten"] = sorted(set(rewritten))
        return {"ok": True, "canonical": ck, "alias": ak,
                "rewritten": sorted(set(rewritten)),
                "reply": "Identities linked; the alias now acts "
                         "as the canonical member."}

    def restamp_member(self, tenant: str,
                       member: str) -> dict[str, Any]:
        """Upgrade a tenant link's proof to a verified
        registry:m_ now that both surfaces are registered
        (link made under operator_attested, or stored
        stamp died).  Proof is minted from the registry's
        own surface rows and verified fail-closed; a
        different live canonical already on the link, or
        another canonical holding this m_, refuses."""
        t = self._tenant(tenant)
        ck = self._resolve_key(t, member)
        if not ck:
            return {"ok": False, "reason": "member_required"}
        alias = link = None
        for ak, v in (t.get("identity_links") or {}).items():
            if isinstance(v, dict) and \
                    v.get("canonical") == ck:
                alias, link = ak, v
                break
        if link is None:
            return {"ok": False, "reason": "not_linked"}
        if self._registry is None:
            from ..community.member_registry import (
                shared_member_registry)
            self._registry = shared_member_registry()
        if self._registry is None:
            return {"ok": False,
                    "reason": "proof_unverifiable"}
        from ..core.cross_stack_bridge import (
            registry_stamp_for_surface as _stamp_of)
        stamps = {}
        for key in (ck, alias):
            plat, local = self._surface_of(key)
            st = _stamp_of(self._registry, plat, local)
            if st.get("ambiguous"):
                return {"ok": False, "reason":
                        "registry_identity_conflict"}
            if st.get("registry_canonical"):
                stamps[key] = st["registry_canonical"]
        if len(set(stamps.values())) != 1 or \
                len(stamps) != 2:
            return {"ok": False,
                    "reason": "surface_not_registered"}
        m = next(iter(stamps.values()))
        proof = "registry:" + m
        verdict = self._registry.verify_canonical_proof(
            proof, [self._surface_of(ck),
                    self._surface_of(alias)])
        if not verdict.get("ok"):
            return {"ok": False, "reason": verdict.get(
                "reason", "proof_mismatch")}
        old = str(link.get("proof") or "")
        if old == proof:
            return {"ok": True, "deduped": True,
                    "canonical": ck,
                    "registry_canonical": m}
        if old.startswith("registry:m_"):
            live = _live_registry_canonical(
                self._registry, old[len("registry:"):])
            if live and live != m:
                return {"ok": False, "reason":
                        "registry_identity_conflict"}
        for ak, v in (t.get("identity_links")
                      or {}).items():
            if ak != alias and isinstance(v, dict) and \
                    str(v.get("proof") or "") == proof:
                return {"ok": False, "reason":
                        "registry_identity_conflict"}
        if old and not old.startswith("registry:"):
            link["prior_proof"] = old
        link["proof"] = proof
        link["restamped"] = True
        return {"ok": True, "canonical": ck,
                "registry_canonical": m}

    def bridge_identity(self, tenant: str, member: str
                        ) -> dict[str, Any]:
        """Cross-stack bridge identity for a guild member.
        A stored registry:m_ link proof counts as the
        cross-stack join only while a registry is bound (it
        was verified at link time); unbound, basis degrades
        honestly to tenant_link, never string-trusted."""
        t = self._tenant(tenant)
        ck = self._resolve_key(t, member)
        if not ck:
            return {"ok": False, "reason": "member_required"}
        reg = ""
        linked = False
        for v in (t.get("identity_links") or {}).values():
            if isinstance(v, dict) and \
                    v.get("canonical") == ck:
                linked = True
                proof = str(v.get("proof") or "")
                if self._registry is not None and \
                        proof.startswith("registry:m_"):
                    # Live re-check: a canonical merged away
                    # follows to its successor; a dead/forged
                    # stamp degrades to tenant_link.
                    reg = _live_registry_canonical(
                        self._registry,
                        proof[len("registry:"):])
        return _bridge_identity(
            "guild", f"{tenant}|{ck}",
            registry_canonical=reg,
            basis="tenant_link" if linked else "local_only")

    def bridge_receipt(self, tenant: str, member: str,
                       action: str, *, op_id: str = "",
                       detail: Any = None) -> dict[str, Any]:
        """Bridge receipt envelope for a guild effect, scoped
        to tenant+canonical member (same op_id in another
        tenant/member/action is a conflict, not a replay)."""
        ident = self.bridge_identity(tenant, member)
        if not ident.get("ok"):
            return ident
        t = self._tenant(tenant)
        ck = self._resolve_key(t, member)
        return _bridge_receipt(
            "guild", f"{tenant}|{ck}", action, op_id=op_id,
            detail=detail,
            registry_canonical=ident["registry_canonical"],
            basis=ident["basis"]
            if ident["basis"] != "registry_m"
            else "local_only")

    def unlink_member(self, tenant: str,
                      alias: str) -> dict[str, Any]:
        t = self._tenant(tenant)
        ak = canonical_member_key(alias)
        links = t.get("identity_links") or {}
        if ak not in links:
            return {"ok": False, "reason": "not_linked",
                    "reply": "No such link."}
        _snap = links[ak].get("snapshot") or {}
        _c = t["members"].get(links[ak]["canonical"]) or {}
        if _snap and any(_c.get(k) != v
                         for k, v in _snap.items()):
            return {"ok": False, "reason": "post_link_activity",
                    "reply": "Post-link activity exists — "
                             "unlink refused, manual dispute "
                             "protocol required."}
        _link = links.pop(ak)
        canonical = _link["canonical"]
        sessions = t.get("sessions") or {}
        if "session" in (_link.get("rewritten") or []) \
                and canonical in sessions and ak not in sessions:
            sessions[ak] = sessions.pop(canonical)
        for guild in (t.get("guilds") or {}).values():
            roster = guild.get("members")
            if isinstance(roster, dict) \
                    and canonical in roster and ak not in roster \
                    and "guild_roster" in \
                    (_link.get("rewritten") or []):
                roster[ak] = roster.pop(canonical)
        rec = t["members"].get(ak)
        if rec is not None:
            rec.pop("linked_alias_of", None)
        return {"ok": True, "canonical": canonical, "alias": ak,
                "reply": "Link removed; both records intact."}

    def _member(self, t: dict, member: str,
                name: str = "") -> tuple[str, dict[str, Any]]:
        key = self._resolve_key(t, member)
        if not key:
            raise GuildError("member required")
        m = t["members"].setdefault(key, {
            "name": safe_name(name), "wallet": 0, "guild_id": "",
            "standing": 0, "joined_at": 0.0, "last_active": 0.0,
            "cooldown_until": 0.0, "contributed_total": 0,
            "quests_done": 0, "events": {}})
        if name:
            m["name"] = safe_name(name, m["name"])
        return key, m

    def _receipt_scope(self, t: dict) -> str:
        """Scope an op_id receipt to (operation, canonical
        member): the same op_id under another operation or
        member is a conflict, never a replay of someone
        else's result.  Caller frame names both."""
        frame = inspect.currentframe()
        try:
            frame = frame.f_back if frame else None
            while frame is not None and \
                    frame.f_code.co_name.startswith("_"):
                frame = frame.f_back
            if frame is None:
                return "unknown:"
            op = frame.f_code.co_name
            # Parameters only, never derived locals: _once
            # fingerprints before the operation runs and
            # _record after, so a derived scalar assigned in
            # between (tick's base/day, a resolved guild id)
            # changed the stored scope and every duplicate
            # replay refused as op_id_scope_conflict.
            code = frame.f_code
            params = code.co_varnames[
                :code.co_argcount + code.co_kwonlyargcount]
            member = ""
            for name in ("member", "canonical", "key",
                         "by_member", "actor"):
                if name not in params:
                    continue
                val = frame.f_locals.get(name)
                if isinstance(val, str) and val:
                    member = val
                    break
            if member:
                member = self._resolve_key(t, member)
            scalars = []
            for k in sorted(params):
                v = frame.f_locals.get(k)
                if k in ("self", "t", "tenant", "member",
                         "canonical", "key", "op_id", "now",
                         "name", "cfg", "pol") or \
                        not isinstance(v, (str, int, float,
                                           bool)):
                    continue
                scalars.append(f"{k}={v}")
            return f"{op}:{member}:{_fp(*scalars)}"
        finally:
            del frame

    def _once(self, t: dict, op_id: str) -> dict | None:
        if op_id and op_id in t["receipts"]:
            scope = self._receipt_scope(t)
            stored = (t.get("receipt_scopes") or {}).get(op_id)
            if stored is not None and stored != scope and \
                    scope.startswith("tick::") and \
                    str(stored).startswith("tick::"):
                # Receipts recorded before the parameter-only
                # scope fingerprinted tick's derived base/day
                # locals; tick takes no scalar arguments, so a
                # tick scope can only be this operation.  Heal
                # the stored scope and replay the duplicate.
                t.setdefault("receipt_scopes", {})[op_id] = scope
                stored = scope
            if stored is not None and stored != scope:
                return {"ok": False,
                        "reason": "op_id_scope_conflict",
                        "duplicate": False,
                        "reply": "That operation id was already "
                                 "used for a different operation "
                                 "or member — refused, nothing "
                                 "replayed."}
            if stored is None:
                return {"ok": False,
                        "reason": "op_id_scope_unknown",
                        "duplicate": False,
                        "reply": "That operation id predates "
                                 "receipt scoping — refused, "
                                 "use a fresh operation id."}
            dup = copy.deepcopy(t["receipts"][op_id])
            dup["duplicate"] = True
            return dup
        return None

    def _record(self, t: dict, op_id: str, result: dict) -> dict:
        result.setdefault("duplicate", False)
        # Only successful ops are receipted: a refusal changed
        # no state, so its retry is safe and must not replay a
        # stale failure after the member fixes the cause.
        if op_id and result.get("ok"):
            t["receipts"][op_id] = copy.deepcopy(result)
            t.setdefault("receipt_scopes", {})[op_id] = \
                self._receipt_scope(t)
            if len(t["receipts"]) > 5000:
                for k in list(t["receipts"])[:1000]:
                    del t["receipts"][k]
                    t["receipt_scopes"].pop(k, None)
        return result

    def _op_base(self, t: dict, op_id: str) -> str:
        if op_id:
            return str(op_id)
        t["seq"] += 1
        return f"seq{t['seq']}"

    def _hook(self, t: dict, kind: str, headline: str,
              now: float) -> dict[str, Any]:
        hook = {"id": "hook-" + _fp(kind, headline, now),
                "kind": kind, "headline": redact_phones(headline),
                "department": "guilds", "at": now,
                "saga_pressure": "guilds"}
        t["hooks"].append(hook)
        t["hooks"] = t["hooks"][-60:]
        t.setdefault("_pending_hooks", []).append(hook)
        return hook

    # -- money legs ------------------------------------------------
    @staticmethod
    def _account_label(account: tuple) -> str:
        kind = account[0]
        if kind == "member":
            return f"member:{account[1]}"
        if kind == "guild":
            return f"guild:{account[1]}:treasury"
        return kind  # escrow | treasury | mint:genesis

    def _balance_of(self, t: dict, account: tuple,
                    tenant: str = "") -> int:
        kind = account[0]
        if kind == "member":
            if self.bound and tenant:
                return int(self._economy.balance(
                    tenant, account[1]))
            return int(t["members"][account[1]]["wallet"])
        if kind == "guild":
            return int(t["guilds"][account[1]]["treasury"])
        if kind == "escrow":
            return int(t["escrow"])
        if kind == "treasury":
            return self._treasury_of(t, tenant) if tenant \
                else int(t["treasury"])
        return 10**18  # mint:genesis, labelled and tracked

    def _move(self, t: dict, tenant: str, legs: list,
              op_base: str, src: tuple, dst: tuple,
              amount: int, reason: str) -> None:
        """One paired move on the standalone book + its leg for
        the integrator.  Callers validate funds first; a move
        that would overdraw is a bug and refuses loudly."""
        amount = int(amount)
        if amount <= 0:
            return
        if self._balance_of(t, src, tenant) < amount:
            raise GuildError(
                f"insufficient funds for {reason}: "
                f"{self._account_label(src)}")
        leg_op = (f"arena:guild:{_fp(tenant)}:{op_base}:"
                  f"{len(legs)}")
        if self.bound and src[0] != "mint":
            ok = bool(self._economy._move(
                tenant, self._ledger_account(src),
                self._ledger_account(dst), amount, "wager",
                f"arena guild {reason}"[:300], op_id=leg_op))
            if not ok:
                raise GuildError(
                    f"canonical ledger refused {reason}: "
                    f"{self._account_label(src)}")
        for account, delta in ((src, -amount), (dst, amount)):
            kind = account[0]
            if kind == "member":
                t["members"][account[1]]["wallet"] += delta
            elif kind == "guild":
                t["guilds"][account[1]]["treasury"] += delta
            elif kind == "escrow":
                t["escrow"] += delta
            elif kind == "treasury":
                t["treasury"] += delta
            elif kind == "mint" and delta < 0:
                self.state["minted"] += amount
        if self.bound:
            for account in (src, dst):
                if account[0] == "member" and \
                        account[1] in t["members"]:
                    t["members"][account[1]]["wallet"] = int(
                        self._economy.balance(
                            tenant, account[1]))
            self._treasury_of(t, tenant)
        legs.append({
            "op_id": leg_op,
            "tenant": str(tenant),
            "src": self._account_label(src),
            "dst": self._account_label(dst),
            "amount": amount, "reason": reason,
            "fake": src[0] == "mint",
        })

    # -- NPC living world seeding ----------------------------------
    def _ensure_seeded(self, t: dict, tenant: str,
                       pol: dict, now: float,
                       legs: list | None = None) -> list:
        """Seed the tenant treasury and NPC guilds once.  Both
        mints are labelled genesis; afterwards NPC money only
        recycles through the tenant treasury."""
        legs = legs if legs is not None else []
        if t["seeded"]:
            return legs
        t["seeded"] = True
        if self.bound:
            self._treasury_of(t, tenant)
        elif pol["tenant_seed"]:
            self._move(t, tenant, legs, "genesis",
                       ("mint",), ("treasury",),
                       pol["tenant_seed"], "tenant genesis seed")
        rng = _rng("npc-guilds", tenant)
        for i in range(pol["npc_guilds"]):
            charter = generate_charter(
                tenant, f"npc-founder-{i}", epoch=i,
                past_names=t["past_names"])
            gid = "g-" + _fp(tenant, "npc", i, charter["name"])
            leader = (f"{rng.choice(_NPC_LEADER_A)} "
                      f"{rng.choice(_NPC_LEADER_B)}")
            guild = self._new_guild(
                gid, charter, now, npc=True,
                personality=rng.choice(_PERSONALITIES),
                leader_name=leader)
            guild["npc_members"] = rng.randint(6, 28)
            guild["dues_due_at"] = (
                now + charter["dues_period_days"] * 86400)
            guild["rep"] = rng.randint(40, 320)
            guild["aggression"] = round(rng.uniform(0.2, 0.8), 3)
            t["guilds"][gid] = guild
            t["past_names"].append(charter["name"])
            if pol["npc_seed_treasury"]:
                if self.bound:
                    seed = min(pol["npc_seed_treasury"],
                               self._treasury_of(t, tenant))
                    if seed:
                        self._move(
                            t, tenant, legs, "genesis",
                            ("treasury",), ("guild", gid),
                            seed, "npc guild treasury seed")
                else:
                    self._move(t, tenant, legs, "genesis",
                               ("mint",), ("guild", gid),
                               pol["npc_seed_treasury"],
                               "npc guild genesis seed")
        return legs

    @staticmethod
    def _new_guild(gid: str, charter: dict, now: float, *,
                   npc: bool = False, personality: str = "",
                   leader_name: str = "") -> dict[str, Any]:
        return {
            "id": gid, "charter": charter, "npc": npc,
            "personality": personality, "leader_name": leader_name,
            "members": {}, "npc_members": 0, "treasury": 0,
            "rep": 0, "level": 1, "upgrades": {},
            "founded_at": now, "dues_due_at": now,
            "withdraw_day": -1, "withdrawn_today": 0,
            "aggression": 0.5, "last_war_at": 0.0,
            "stats": {"wars_won": 0, "wars_lost": 0,
                      "quests_done": 0, "contributed": 0,
                      "pacts_made": 0, "pacts_broken": 0},
            "history": [],
        }

    # -- lookups ----------------------------------------------------
    @staticmethod
    def _guild_by_ref(t: dict, ref: str) -> dict | None:
        ref = str(ref or "").strip()
        if ref in t["guilds"]:
            return t["guilds"][ref]
        low = ref.lower()
        hits = [g for g in t["guilds"].values()
                if g["charter"]["name"].lower() == low
                or g["charter"]["name"].lower().startswith(low)]
        return hits[0] if len(hits) == 1 else None

    @staticmethod
    def _member_count(guild: dict) -> int:
        return len(guild["members"]) + int(guild["npc_members"])

    def _capacity(self, guild: dict, pol: dict) -> int:
        return pol["capacity_base"] + 10 * (guild["level"] - 1)

    @staticmethod
    def _role_of(guild: dict | None, key: str) -> str:
        if not guild or key not in guild["members"]:
            return ""
        return guild["members"][key]["role"]

    def _can(self, guild: dict, key: str, action: str) -> bool:
        return self._role_of(guild, key) in PERMISSIONS[action]

    def _my_guild(self, t: dict, key: str) -> dict | None:
        m = t["members"].get(key) or {}
        return t["guilds"].get(m.get("guild_id") or "")

    def _relation(self, t: dict, a: str, b: str,
                  now: float) -> str:
        for war in t["wars"].values():
            if war["status"] in ("challenged", "active") and \
                    {war["challenger"], war["defender"]} == {a, b}:
                return "war"
        for pact in t["pacts"].values():
            if pact["status"] == "active" and \
                    pact["expires_at"] > now and \
                    {pact["a"], pact["b"]} == {a, b}:
                return pact["kind"]
        return "neutral"

    # -- menus / results ---------------------------------------------
    def _menu_actions(self, t: dict, key: str, pol: dict,
                      now: float) -> list[MenuAction]:
        guild = self._my_guild(t, key)
        actions: list[MenuAction] = []
        if guild is None:
            actions.append(MenuAction(
                "guild_found", "⚜ Found a guild",
                "arena_guild_found"))
            open_guilds = sorted(
                (g for g in t["guilds"].values()
                 if g["charter"]["admission"] == "open"
                 and self._member_count(g)
                 < self._capacity(g, pol)),
                key=lambda g: -g["rep"])[:4]
            for g in open_guilds:
                actions.append(MenuAction(
                    f"guild_join_{g['id']}",
                    f"Join {g['charter']['name']}"[:40],
                    "arena_guild_join", hint=g["id"]))
        else:
            amount = pol["default_contribute"]
            actions.append(MenuAction(
                f"guild_contribute_{amount}",
                f"🪙 Contribute {amount:,}",
                "arena_guild_treasury"))
            roster = guild["members"].get(key) or {}
            if roster.get("dues_debt", 0) > 0:
                actions.append(MenuAction(
                    "guild_dues",
                    f"Pay dues · {roster['dues_debt']:,}",
                    "arena_guild_treasury"))
            if self._can(guild, key, "claim_quest"):
                claimed = {q["quest_id"]
                           for q in t["quests"].values()
                           if q["status"] == "claimed"}
                for quest in generate_quest_board(
                        self._tenant_id(t), int(now // 86400)):
                    if quest["id"] not in claimed:
                        actions.append(MenuAction(
                            f"guild_claim_{quest['id']}",
                            f"📜 {quest['title']}"[:40],
                            "arena_guild_quests",
                            hint=quest["id"]))
                        break
            war = next((w for w in t["wars"].values()
                        if w["status"] == "active" and guild["id"]
                        in (w["challenger"], w["defender"])),
                       None)
            if war is not None:
                actions.append(MenuAction(
                    f"guild_rally_{amount}",
                    f"⚔ Rally {amount:,} for the war",
                    "arena_guild_war"))
            actions.append(MenuAction(
                "guild_leave", "Leave guild",
                "arena_guild_leave"))
        actions += [
            MenuAction("guild_quests", "📜 Quest board",
                       "arena_guild_quests"),
            MenuAction("guild_board", "🏆 Guild leaderboard",
                       "arena_guild_board"),
            MenuAction("guild_home", "⚜ Guild hall",
                       "arena_guild"),
        ]
        return actions[:10]

    def _tenant_id(self, t: dict) -> str:
        for tid, slice_ in self.state["tenants"].items():
            if slice_ is t:
                return tid
        return ""

    def _result(self, t: dict, op_id: str, ok: bool, reply: str,
                key: str = "", pol: dict | None = None,
                now: float | None = None,
                legs: list | None = None,
                **extra: Any) -> dict[str, Any]:
        pol = pol or resolve_guild_policy(None)
        now = time.time() if now is None else now
        guild = self._my_guild(t, key) if key else None
        title = (f"⚜ {guild['charter']['name']}" if guild
                 else "⚜ Guild hall")
        menu = Menu(id="guild", title=redact_phones(title),
                    body="", actions=self._menu_actions(
                        t, key, pol, now))
        if key:
            t["sessions"][key] = menu.action_ids()
        pending_hooks = t.pop("_pending_hooks", [])
        out = {"ok": ok, "reply": redact_phones(reply),
               "plain": redact_phones(reply),
               "legs": legs or [],
               "hooks": pending_hooks, **extra,
               "whatsapp": render_whatsapp(menu),
               "telegram": render_telegram(menu),
               "numbered": render_numbered(menu),
               "actions": [{"id": a.id, "label": a.label,
                            "command": a.command, "hint": a.hint}
                           for a in menu.actions]}
        out["menu"] = {k: out[k] for k in
                       ("whatsapp", "telegram", "numbered",
                        "actions")}
        return self._record(t, op_id, out)

    def _refuse(self, t: dict, reply: str, key: str,
                pol: dict, now: float, reason: str,
                legs: list | None = None,
                **extra: Any) -> dict[str, Any]:
        return self._result(t, "", False, reply, key, pol, now,
                            legs=legs, reason=reason, **extra)

    # -- genesis / audit ---------------------------------------------
    def grant(self, tenant: str, member: str, amount: int, *,
              name: str = "", op_id: str = "",
              now: float | None = None,
              cfg: dict[str, Any] | None = None,
              ) -> dict[str, Any]:
        """Genesis/onboarding grant — the tracked, labelled fake
        money source for the standalone book."""
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        if int(amount) <= 0:
            raise GuildError("grant amount must be positive")
        key, m = self._member(t, member, name)
        legs: list = []
        self._ensure_seeded(t, tenant, pol, now, legs)
        if self.bound:
            from .tick_hooks import EconomyBinding
            op = op_id or f"grant:{_fp(key)}:{int(amount)}"
            ok = EconomyBinding(self._economy).credit_earn(
                tenant, key, int(amount),
                "arena guild grant", "arena:guild", now,
                f"arena:guild:{_fp(tenant)}:{op}")
            if not ok:
                raise GuildError(
                    "canonical grant refused (earn cap or "
                    "pseudo member)")
            m["wallet"] = self._wallet_of(tenant, key, m)
            return self._result(
                t, op_id, True,
                f"Granted {format_big(amount)} sparks.",
                key, pol, now, legs=legs, wallet=m["wallet"],
                fake=False)
        self._move(t, tenant, legs, self._op_base(t, op_id),
                   ("mint",), ("member", key), int(amount),
                   "genesis grant")
        return self._result(
            t, op_id, True,
            f"Granted {format_big(amount)} sparks (fake leg).",
            key, pol, now, legs=legs, wallet=m["wallet"],
            fake=True)

    def audit_conservation(self) -> dict[str, Any]:
        held = 0
        escrow_detail = {}
        for tid, t in self.state["tenants"].items():
            held += t["treasury"] + t["escrow"]
            held += sum(m["wallet"] for m in t["members"].values())
            held += sum(g["treasury"]
                        for g in t["guilds"].values())
            expected = 0
            for war in t["wars"].values():
                if war["status"] == "challenged":
                    expected += war["stake"] + war["rally_pot"]
                elif war["status"] == "active":
                    expected += 2 * war["stake"] + war["rally_pot"]
            for quest in t["quests"].values():
                if quest["status"] == "claimed":
                    expected += quest["escrow"]
            for payout in t["payouts"].values():
                if payout["status"] == "pending":
                    expected += payout["amount"]
            escrow_detail[tid] = {
                "escrow": t["escrow"], "expected": expected,
                "ok": t["escrow"] == expected}
        expected_total = (self.state["minted"]
                          - self.state["burned"])
        if self.bound:
            guild_detail = {}
            for tid, t in self.state["tenants"].items():
                escrow_detail[tid]["escrow"] = int(
                    self._economy.balance(
                        tid, self.ESCROW_ACCOUNT))
                escrow_detail[tid]["ok"] = (
                    escrow_detail[tid]["escrow"]
                    == escrow_detail[tid]["expected"])
                for gid, guild in t["guilds"].items():
                    canonical = int(self._economy.balance(
                        tid, f"guild:{gid}:treasury"))
                    guild_detail[gid] = {
                        "treasury": canonical,
                        "expected": guild["treasury"],
                        "ok": canonical == guild["treasury"]}
            return {"ok": all(
                        d["ok"] for d in escrow_detail.values())
                    and all(d["ok"]
                            for d in guild_detail.values()),
                    "bound": True,
                    "tenants": len(self.state["tenants"]),
                    "escrow": escrow_detail,
                    "guilds": guild_detail}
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
        guild = self._my_guild(t, key)
        return {"name": m["name"],
                "wallet": self._wallet_of(tenant, key, m),
                "guild": (guild["charter"]["name"] if guild
                          else ""),
                "role": self._role_of(guild, key),
                "standing": m["standing"]}

    def snapshot(self) -> dict[str, Any]:
        return copy.deepcopy(self.state)

    @classmethod
    def restore(cls, snapshot: dict[str, Any]) -> "GuildHall":
        return cls(copy.deepcopy(snapshot))

    # -- membership ---------------------------------------------------
    def _admit_member(self, t: dict, guild: dict, key: str,
                      role: str, now: float) -> None:
        guild["members"][key] = {
            "role": role, "joined_at": now, "contributed": 0,
            "standing": 0, "dues_debt": 0, "last_active": now}
        m = t["members"][key]
        m["guild_id"] = guild["id"]
        m["joined_at"] = now
        m["last_active"] = now

    def _remove_member(self, t: dict, guild: dict, key: str,
                       now: float, pol: dict) -> None:
        guild["members"].pop(key, None)
        m = t["members"].get(key)
        if m is not None:
            m["guild_id"] = ""
            m["cooldown_until"] = (
                now + pol["join_cooldown_hours"] * 3600)

    def _succession(self, t: dict, guild: dict, now: float,
                    pol: dict) -> str:
        """A guild with members never stays leaderless: the
        senior officer (rank, then tenure) succeeds."""
        if not guild["members"]:
            return ""
        if any(r["role"] == "leader"
               for r in guild["members"].values()):
            return ""
        heir = sorted(
            guild["members"].items(),
            key=lambda kv: (-_RANK[kv[1]["role"]],
                            kv[1]["joined_at"]))[0][0]
        guild["members"][heir]["role"] = "leader"
        name = t["members"][heir]["name"]
        guild["history"].append(
            {"kind": "succession", "at": now,
             "note": f"{name} succeeded as leader"})
        return name

    def found(self, tenant: str, member: str, *,
              name: str = "", guild_name: str = "",
              op_id: str = "", now: float | None = None,
              cfg: dict[str, Any] | None = None,
              ) -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, m = self._member(t, member, name)
        legs: list = []
        self._ensure_seeded(t, tenant, pol, now, legs)
        if m["guild_id"]:
            return self._refuse(
                t, "You already belong to a guild — leave it "
                   "before founding another.", key, pol, now,
                "already_in_guild", legs=legs)
        if len(t["guilds"]) >= pol["max_guilds"]:
            return self._refuse(
                t, "This hall is full of guilds already.",
                key, pol, now, "too_many_guilds", legs=legs)
        cost = pol["founding_fee"] + pol["founding_seed"]
        if self._wallet_of(tenant, key, m) < cost:
            return self._refuse(
                t, f"Founding needs {format_big(cost)} sparks "
                   f"(fee + treasury seed); you hold "
                   f"{format_big(self._wallet_of(tenant, key, m))}.",
                key, pol, now,
                "insufficient_funds", legs=legs)
        epoch = t["stats"]["founded"]
        charter = generate_charter(
            tenant, key, name=guild_name, epoch=epoch,
            past_names=t["past_names"], cfg=cfg)
        gid = "g-" + _fp(tenant, key, epoch, charter["name"])
        guild = self._new_guild(gid, charter, now)
        guild["dues_due_at"] = (
            now + charter["dues_period_days"] * 86400)
        t["guilds"][gid] = guild
        t["past_names"].append(charter["name"])
        t["stats"]["founded"] += 1
        base = self._op_base(t, op_id)
        self._move(t, tenant, legs, base, ("member", key),
                   ("treasury",), pol["founding_fee"],
                   "guild founding fee")
        self._move(t, tenant, legs, base, ("member", key),
                   ("guild", gid), pol["founding_seed"],
                   "guild treasury seed")
        self._admit_member(t, guild, key, "leader", now)
        self._hook(t, "guild_founded",
                   f"{m['name']} founded {charter['name']} — "
                   f"“{charter['motto']}”", now)
        return self._result(
            t, op_id, True,
            f"⚜ {charter['name']} is founded at "
            f"{charter['hall_district']}. Motto: "
            f"“{charter['motto']}”. Emblem: "
            f"{charter['emblem']['colour']} "
            f"{charter['emblem']['shape']}. Admission: "
            f"{charter['admission']}; dues "
            f"{charter['dues']:,}/period. Treasury seeded "
            f"with {format_big(pol['founding_seed'])} sparks.",
            key, pol, now, legs=legs,
            guild=self._public_guild(t, guild, key, now))

    def join(self, tenant: str, member: str, guild_ref: str, *,
             name: str = "", op_id: str = "",
             now: float | None = None,
             cfg: dict[str, Any] | None = None,
             ) -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, m = self._member(t, member, name)
        legs: list = []
        self._ensure_seeded(t, tenant, pol, now, legs)
        guild = self._guild_by_ref(t, guild_ref)
        if guild is None:
            return self._refuse(t, "No guild by that name here.",
                                key, pol, now, "no_guild",
                                legs=legs)
        blocked = self._join_block(t, key, m, guild, pol, now)
        if blocked:
            return self._refuse(t, blocked[1], key, pol, now,
                                blocked[0], legs=legs)
        admission = guild["charter"]["admission"]
        if admission == "application" and not guild["npc"]:
            app_id = "a-" + _fp(tenant, guild["id"], key, now)
            t["applications"][app_id] = {
                "id": app_id, "guild_id": guild["id"],
                "member": key, "status": "pending", "at": now}
            return self._result(
                t, op_id, True,
                f"Application sent to "
                f"{guild['charter']['name']} — an officer "
                f"decides.", key, pol, now, legs=legs,
                application=app_id)
        if admission == "invite" and not guild["npc"]:
            return self._refuse(
                t, f"{guild['charter']['name']} is invite-only "
                   f"— ask a member for an invite.",
                key, pol, now, "invite_only", legs=legs)
        self._admit_member(t, guild, key, "initiate", now)
        self._hook(t, "guild_joined",
                   f"{m['name']} joined "
                   f"{guild['charter']['name']}", now)
        return self._result(
            t, op_id, True,
            f"Welcome to {guild['charter']['name']}, initiate. "
            f"“{guild['charter']['motto']}”",
            key, pol, now, legs=legs,
            guild=self._public_guild(t, guild, key, now))

    def _join_block(self, t: dict, key: str, m: dict,
                    guild: dict, pol: dict,
                    now: float) -> tuple[str, str] | None:
        if m["guild_id"]:
            return ("already_in_guild",
                    "You already belong to a guild.")
        if m["cooldown_until"] > now:
            hours = (m["cooldown_until"] - now) / 3600
            return ("join_cooldown",
                    f"Guild-hopping cooldown: {hours:.1f}h "
                    f"before you may join another guild.")
        if self._member_count(guild) >= self._capacity(
                guild, pol):
            return ("guild_full",
                    f"{guild['charter']['name']} is at capacity "
                    f"— its hall must grow first.")
        return None

    def approve_application(
            self, tenant: str, member: str, application_id: str,
            *, approve: bool = True, name: str = "",
            op_id: str = "", now: float | None = None,
            cfg: dict[str, Any] | None = None,
            ) -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, _m = self._member(t, member, name)
        app = t["applications"].get(str(application_id))
        if app is None or app["status"] != "pending":
            return self._refuse(t, "No pending application by "
                                   "that id.", key, pol, now,
                                "no_application")
        guild = t["guilds"].get(app["guild_id"])
        if guild is None or not self._can(guild, key, "admit"):
            return self._refuse(
                t, "Only guild officers admit applicants.",
                key, pol, now, "not_officer")
        applicant = t["members"].get(app["member"])
        if approve and applicant is not None:
            blocked = self._join_block(
                t, app["member"], applicant, guild, pol, now)
            if blocked:
                return self._refuse(t, blocked[1], key, pol, now,
                                    blocked[0])
        app["status"] = "approved" if approve else "rejected"
        if approve and applicant is not None:
            self._admit_member(t, guild, app["member"],
                               "initiate", now)
        return self._result(
            t, op_id, True,
            f"Application {'approved' if approve else 'rejected'}"
            f" for {guild['charter']['name']}.",
            key, pol, now, application=app["id"],
            status=app["status"])

    def invite(self, tenant: str, member: str, *,
               name: str = "", op_id: str = "",
               now: float | None = None,
               cfg: dict[str, Any] | None = None,
               ) -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, _m = self._member(t, member, name)
        guild = self._my_guild(t, key)
        if guild is None or not self._can(guild, key, "invite"):
            return self._refuse(t, "Join a guild before inviting "
                                   "anyone to it.", key, pol,
                                now, "no_guild")
        token = "inv-" + _fp(tenant, guild["id"], key, now,
                             t["seq"])
        t["seq"] += 1
        t["invites"][token] = {
            "token": token, "guild_id": guild["id"],
            "by": key, "expires_at": now + pol["invite_hours"]
            * 3600, "used_by": ""}
        return self._result(
            t, op_id, True,
            f"Invite to {guild['charter']['name']}: {token} "
            f"(single use, {pol['invite_hours']:.0f}h).",
            key, pol, now, invite=token)

    def redeem_invite(self, tenant: str, member: str,
                      token: str, *, name: str = "",
                      op_id: str = "",
                      now: float | None = None,
                      cfg: dict[str, Any] | None = None,
                      ) -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, m = self._member(t, member, name)
        inv = t["invites"].get(str(token).strip())
        if inv is None or inv["used_by"] or \
                inv["expires_at"] <= now:
            return self._refuse(t, "That invite is spent or "
                                   "expired.", key, pol, now,
                                "bad_invite")
        guild = t["guilds"].get(inv["guild_id"])
        if guild is None:
            return self._refuse(t, "That guild is gone.", key,
                                pol, now, "no_guild")
        blocked = self._join_block(t, key, m, guild, pol, now)
        if blocked:
            return self._refuse(t, blocked[1], key, pol, now,
                                blocked[0])
        inv["used_by"] = key
        self._admit_member(t, guild, key, "initiate", now)
        return self._result(
            t, op_id, True,
            f"Welcome to {guild['charter']['name']}, initiate.",
            key, pol, now,
            guild=self._public_guild(t, guild, key, now))

    def leave(self, tenant: str, member: str, *,
              name: str = "", op_id: str = "",
              now: float | None = None,
              cfg: dict[str, Any] | None = None,
              ) -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, m = self._member(t, member, name)
        guild = self._my_guild(t, key)
        if guild is None:
            return self._refuse(t, "You are not in a guild.",
                                key, pol, now, "no_guild")
        was_leader = self._role_of(guild, key) == "leader"
        gname = guild["charter"]["name"]
        self._remove_member(t, guild, key, now, pol)
        heir = self._succession(t, guild, now, pol) \
            if was_leader else ""
        note = f" {heir} succeeds as leader." if heir else ""
        return self._result(
            t, op_id, True, f"You left {gname}.{note}",
            key, pol, now)

    def kick(self, tenant: str, member: str, target: str, *,
             name: str = "", op_id: str = "",
             now: float | None = None,
             cfg: dict[str, Any] | None = None,
             ) -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, _m = self._member(t, member, name)
        guild = self._my_guild(t, key)
        tkey = self._resolve_key(t, target)
        if guild is None or not self._can(guild, key, "kick"):
            return self._refuse(t, "Only officers may remove "
                                   "members.", key, pol, now,
                                "not_officer")
        if tkey not in guild["members"] or tkey == key:
            return self._refuse(t, "That member is not on your "
                                   "roster.", key, pol, now,
                                "not_on_roster")
        if _RANK[self._role_of(guild, tkey)] >= _RANK[
                self._role_of(guild, key)] and \
                self._role_of(guild, key) != "leader":
            return self._refuse(
                t, "You cannot remove an equal or higher rank.",
                key, pol, now, "rank")
        tname = t["members"][tkey]["name"]
        self._remove_member(t, guild, tkey, now, pol)
        return self._result(
            t, op_id, True,
            f"{tname} was removed from "
            f"{guild['charter']['name']}.", key, pol, now)

    def set_role(self, tenant: str, member: str, target: str,
                 role: str, *, name: str = "", op_id: str = "",
                 now: float | None = None,
                 cfg: dict[str, Any] | None = None,
                 ) -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, _m = self._member(t, member, name)
        guild = self._my_guild(t, key)
        tkey = self._resolve_key(t, target)
        role = str(role or "").strip().lower()
        if role not in ROLES or role == "leader":
            return self._refuse(
                t, "Roles: steward, envoy, warden, member, "
                   "initiate (leadership transfers separately).",
                key, pol, now, "bad_role")
        if guild is None or not self._can(guild, key, "set_role"):
            return self._refuse(t, "Only the leader or steward "
                                   "sets roles.", key, pol, now,
                                "not_officer")
        if tkey not in guild["members"]:
            return self._refuse(t, "That member is not on your "
                                   "roster.", key, pol, now,
                                "not_on_roster")
        if tkey == key:
            return self._refuse(t, "Nobody promotes themselves.",
                                key, pol, now, "self_promote")
        if _RANK[self._role_of(guild, tkey)] >= _RANK[
                self._role_of(guild, key)] and \
                self._role_of(guild, key) != "leader":
            return self._refuse(
                t, "You cannot change the role of an equal or "
                   "higher rank.", key, pol, now, "rank")
        if _RANK[role] >= _RANK[self._role_of(guild, key)] and \
                self._role_of(guild, key) != "leader":
            return self._refuse(
                t, "You cannot grant a rank at or above your "
                   "own.", key, pol, now, "rank")
        guild["members"][tkey]["role"] = role
        return self._result(
            t, op_id, True,
            f"{t['members'][tkey]['name']} is now {role} of "
            f"{guild['charter']['name']}.", key, pol, now,
            role=role)

    def transfer_leadership(
            self, tenant: str, member: str, target: str, *,
            name: str = "", op_id: str = "",
            now: float | None = None,
            cfg: dict[str, Any] | None = None,
            ) -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, _m = self._member(t, member, name)
        guild = self._my_guild(t, key)
        tkey = self._resolve_key(t, target)
        if guild is None or not self._can(
                guild, key, "transfer_leadership"):
            return self._refuse(t, "Only the leader transfers "
                                   "leadership.", key, pol, now,
                                "not_leader")
        if tkey not in guild["members"] or tkey == key:
            return self._refuse(t, "Name a roster member to "
                                   "succeed you.", key, pol, now,
                                "not_on_roster")
        guild["members"][key]["role"] = "steward"
        guild["members"][tkey]["role"] = "leader"
        guild["history"].append(
            {"kind": "transfer", "at": now,
             "note": f"{t['members'][tkey]['name']} took the "
                     f"banner"})
        return self._result(
            t, op_id, True,
            f"{t['members'][tkey]['name']} now leads "
            f"{guild['charter']['name']}.", key, pol, now)

    def amend_charter(self, tenant: str, member: str, *,
                      admission: str = "", dues: int | None = None,
                      motto: str = "", name: str = "",
                      op_id: str = "", now: float | None = None,
                      cfg: dict[str, Any] | None = None,
                      ) -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, _m = self._member(t, member, name)
        guild = self._my_guild(t, key)
        if guild is None or not self._can(
                guild, key, "amend_charter"):
            return self._refuse(t, "Only the leader amends the "
                                   "charter.", key, pol, now,
                                "not_leader")
        charter = guild["charter"]
        if admission:
            if admission not in ("open", "application",
                                 "invite"):
                return self._refuse(t, "Admission: open, "
                                       "application or invite.",
                                    key, pol, now, "bad_value")
            charter["admission"] = admission
        if dues is not None:
            charter["dues"] = max(0, min(100_000, int(dues)))
        if motto:
            charter["motto"] = safe_name(motto, charter["motto"])[:90]
        guild["history"].append({"kind": "amend", "at": now,
                                 "note": "charter amended"})
        return self._result(
            t, op_id, True,
            f"Charter amended: admission "
            f"{charter['admission']}, dues {charter['dues']:,}.",
            key, pol, now,
            guild=self._public_guild(t, guild, key, now))

    def disband(self, tenant: str, member: str, *,
                name: str = "", op_id: str = "",
                now: float | None = None,
                cfg: dict[str, Any] | None = None,
                ) -> dict[str, Any]:
        """Leader dissolves the guild: treasury splits among
        roster members by tenure-weighted largest remainder,
        remainder to the tenant treasury.  Blocked mid-war or
        with a claimed quest — escrow must settle first."""
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, _m = self._member(t, member, name)
        guild = self._my_guild(t, key)
        if guild is None or not self._can(guild, key, "disband"):
            return self._refuse(t, "Only the leader disbands "
                                   "the guild.", key, pol, now,
                                "not_leader")
        gid = guild["id"]
        if any(w["status"] in ("challenged", "active") and gid
               in (w["challenger"], w["defender"])
               for w in t["wars"].values()):
            return self._refuse(t, "Settle the war before "
                                   "disbanding.", key, pol, now,
                                "at_war")
        if any(q["status"] == "claimed" and q["guild_id"] == gid
               for q in t["quests"].values()):
            return self._refuse(t, "Finish the claimed quest "
                                   "before disbanding.", key,
                                pol, now, "quest_open")
        if any(p["status"] == "pending" and p["guild_id"] == gid
               for p in t["payouts"].values()):
            return self._refuse(t, "Resolve the pending payout "
                                   "before disbanding.", key,
                                pol, now, "payout_pending")
        legs: list = []
        base = self._op_base(t, op_id)
        weights = {k: 1 + int((now - r["joined_at"]) // 86400)
                   for k, r in guild["members"].items()}
        shares = allocate_exact(guild["treasury"], weights) \
            if weights else {}
        paid = 0
        for k in sorted(shares):
            if shares[k]:
                self._move(t, tenant, legs, base, ("guild", gid),
                           ("member", k), shares[k],
                           "disband treasury share")
                paid += shares[k]
        if guild["treasury"]:
            self._move(t, tenant, legs, base, ("guild", gid),
                       ("treasury",), guild["treasury"],
                       "disband remainder")
        gname = guild["charter"]["name"]
        for k in list(guild["members"]):
            self._remove_member(t, guild, k, now, pol)
        for pact in t["pacts"].values():
            if pact["status"] in ("pending", "active") and gid \
                    in (pact["a"], pact["b"]):
                pact["status"] = "ended"
        del t["guilds"][gid]
        self._hook(t, "guild_disbanded",
                   f"{gname} disbanded; treasury shared out",
                   now)
        return self._result(
            t, op_id, True,
            f"{gname} is disbanded. Treasury shared: "
            f"{format_big(paid)} sparks to the roster.",
            key, pol, now, legs=legs)

    # -- treasury -------------------------------------------------------
    def contribute(self, tenant: str, member: str, amount: int,
                   *, name: str = "", op_id: str = "",
                   now: float | None = None,
                   cfg: dict[str, Any] | None = None,
                   ) -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, m = self._member(t, member, name)
        guild = self._my_guild(t, key)
        amount = int(amount)
        if guild is None:
            return self._refuse(t, "Join a guild before "
                                   "contributing.", key, pol,
                                now, "no_guild")
        if amount <= 0 or \
                self._wallet_of(tenant, key, m) < amount:
            return self._refuse(
                t, f"Contribute needs a positive amount you "
                   f"hold (wallet "
                   f"{format_big(self._wallet_of(tenant, key, m))}).",
                key, pol, now, "insufficient_funds")
        legs: list = []
        self._move(t, tenant, legs, self._op_base(t, op_id),
                   ("member", key), ("guild", guild["id"]),
                   amount, "guild contribution")
        roster = guild["members"][key]
        roster["contributed"] += amount
        roster["standing"] += max(1, amount // 500)
        roster["last_active"] = now
        m["contributed_total"] += amount
        m["standing"] += max(1, amount // 500)
        m["last_active"] = now
        guild["stats"]["contributed"] += amount
        t["stats"]["contributed"] += amount
        return self._result(
            t, op_id, True,
            f"Contributed {format_big(amount)} sparks to "
            f"{guild['charter']['name']}. Treasury: "
            f"{format_big(guild['treasury'])}.",
            key, pol, now, legs=legs,
            treasury=guild["treasury"])

    def withdraw(self, tenant: str, member: str, amount: int,
                 *, name: str = "", op_id: str = "",
                 now: float | None = None,
                 cfg: dict[str, Any] | None = None,
                 ) -> dict[str, Any]:
        """Steward/leader withdrawal under a daily treasury-share
        cap; above the charter threshold the money escrows
        until a second officer approves."""
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, _m = self._member(t, member, name)
        guild = self._my_guild(t, key)
        amount = int(amount)
        if guild is None or not self._can(guild, key, "withdraw"):
            return self._refuse(t, "Only the leader or steward "
                                   "withdraws.", key, pol, now,
                                "not_officer")
        day = int(now // 86400)
        if guild["withdraw_day"] != day:
            guild["withdraw_day"] = day
            guild["withdrawn_today"] = 0
        cap = guild["treasury"] * pol["withdraw_daily_bps"] \
            // 10_000
        if amount <= 0 or amount > guild["treasury"]:
            return self._refuse(t, "Amount exceeds the guild "
                                   "treasury.", key, pol, now,
                                "insufficient_funds")
        if guild["withdrawn_today"] + amount > max(cap, 1):
            return self._refuse(
                t, f"Daily withdrawal cap is "
                   f"{format_big(max(cap, 1))} sparks "
                   f"({pol['withdraw_daily_bps'] // 100}% of "
                   f"treasury); already drawn "
                   f"{format_big(guild['withdrawn_today'])}.",
                key, pol, now, "daily_cap")
        legs: list = []
        base = self._op_base(t, op_id)
        guild["withdrawn_today"] += amount
        if amount > pol["approval_threshold"]:
            payout_id = "p-" + _fp(tenant, guild["id"], key,
                                   amount, now, t["seq"])
            t["seq"] += 1
            self._move(t, tenant, legs, base,
                       ("guild", guild["id"]), ("escrow",),
                       amount, "payout escrow pending approval")
            t["payouts"][payout_id] = {
                "id": payout_id, "guild_id": guild["id"],
                "to": key, "amount": amount, "status": "pending",
                "requested_by": key, "at": now}
            return self._result(
                t, op_id, True,
                f"{format_big(amount)} sparks escrowed — a "
                f"second officer must approve payout "
                f"{payout_id}.", key, pol, now, legs=legs,
                payout=payout_id, pending=True)
        self._move(t, tenant, legs, base, ("guild", guild["id"]),
                   ("member", key), amount, "guild withdrawal")
        return self._result(
            t, op_id, True,
            f"Withdrew {format_big(amount)} sparks from "
            f"{guild['charter']['name']}.", key, pol, now,
            legs=legs, treasury=guild["treasury"])

    def approve_payout(self, tenant: str, member: str,
                       payout_id: str, *, approve: bool = True,
                       name: str = "", op_id: str = "",
                       now: float | None = None,
                       cfg: dict[str, Any] | None = None,
                       ) -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, _m = self._member(t, member, name)
        payout = t["payouts"].get(str(payout_id))
        if payout is None or payout["status"] != "pending":
            return self._refuse(t, "No pending payout by that "
                                   "id.", key, pol, now,
                                "no_payout")
        guild = t["guilds"].get(payout["guild_id"])
        if guild is None or not self._can(
                guild, key, "approve_payout"):
            return self._refuse(t, "Only guild officers approve "
                                   "payouts.", key, pol, now,
                                "not_officer")
        if payout["requested_by"] == key:
            return self._refuse(t, "Nobody approves their own "
                                   "payout — a second officer "
                                   "must.", key, pol, now,
                                "self_approve")
        legs: list = []
        base = self._op_base(t, op_id)
        if approve:
            payout["status"] = "paid"
            self._move(t, tenant, legs, base, ("escrow",),
                       ("member", payout["to"]),
                       payout["amount"], "approved guild payout")
            reply = (f"Payout of {format_big(payout['amount'])} "
                     f"sparks approved and paid.")
        else:
            payout["status"] = "rejected"
            self._move(t, tenant, legs, base, ("escrow",),
                       ("guild", guild["id"]), payout["amount"],
                       "rejected payout refund")
            reply = "Payout rejected; escrow returned to the " \
                    "treasury."
        return self._result(t, op_id, True, reply, key, pol,
                            now, legs=legs, payout=payout["id"],
                            status=payout["status"])

    def pay_dues(self, tenant: str, member: str, *,
                 amount: int = 0, name: str = "",
                 op_id: str = "", now: float | None = None,
                 cfg: dict[str, Any] | None = None,
                 ) -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, m = self._member(t, member, name)
        guild = self._my_guild(t, key)
        if guild is None:
            return self._refuse(t, "You are not in a guild.",
                                key, pol, now, "no_guild")
        roster = guild["members"][key]
        debt = int(roster["dues_debt"])
        pay = debt if amount <= 0 else min(int(amount), debt)
        if debt <= 0:
            return self._result(t, op_id, True,
                                "No dues owed. The book is "
                                "clean.", key, pol, now)
        if pay <= 0 or self._wallet_of(tenant, key, m) < pay:
            return self._refuse(
                t, f"Dues debt is {format_big(debt)} sparks; "
                   f"your wallet holds "
                   f"{format_big(self._wallet_of(tenant, key, m))}.",
                key, pol, now, "insufficient_funds")
        legs: list = []
        self._move(t, tenant, legs, self._op_base(t, op_id),
                   ("member", key), ("guild", guild["id"]), pay,
                   "guild dues")
        roster["dues_debt"] -= pay
        roster["standing"] += 1
        return self._result(
            t, op_id, True,
            f"Paid {format_big(pay)} sparks dues; debt now "
            f"{format_big(roster['dues_debt'])}.", key, pol, now,
            legs=legs, dues_debt=roster["dues_debt"])

    def upgrade(self, tenant: str, member: str, kind: str = "hall",
                *, name: str = "", op_id: str = "",
                now: float | None = None,
                cfg: dict[str, Any] | None = None,
                ) -> dict[str, Any]:
        """Spend treasury on the hall (capacity + reputation),
        banner or vault.  Cost recycles to the tenant treasury."""
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, _m = self._member(t, member, name)
        guild = self._my_guild(t, key)
        kind = str(kind or "hall").strip().lower()
        if kind not in ("hall", "banner", "vault"):
            return self._refuse(t, "Upgrades: hall, banner, "
                                   "vault.", key, pol, now,
                                "bad_value")
        if guild is None or not self._can(guild, key, "upgrade"):
            return self._refuse(t, "Only the leader or steward "
                                   "spends on upgrades.", key,
                                pol, now, "not_officer")
        level = guild["level"] if kind == "hall" else \
            int(guild["upgrades"].get(kind, 0)) + 1
        cost = level * (5_000 if kind == "hall" else 2_500)
        if guild["treasury"] < cost:
            return self._refuse(
                t, f"{kind.title()} upgrade costs "
                   f"{format_big(cost)} sparks; treasury holds "
                   f"{format_big(guild['treasury'])}.", key, pol,
                now, "insufficient_funds")
        legs: list = []
        self._move(t, tenant, legs, self._op_base(t, op_id),
                   ("guild", guild["id"]), ("treasury",), cost,
                   f"guild {kind} upgrade")
        if kind == "hall":
            guild["level"] += 1
            guild["rep"] += 15
            note = (f"Hall level {guild['level']}; capacity "
                    f"{self._capacity(guild, pol)}.")
        else:
            guild["upgrades"][kind] = level
            guild["rep"] += 5
            note = f"{kind.title()} level {level}."
        return self._result(
            t, op_id, True,
            f"{guild['charter']['name']}: {note} Cost "
            f"{format_big(cost)} sparks.", key, pol, now,
            legs=legs, level=guild["level"])

    # -- diplomacy ------------------------------------------------------
    def _officer_guild(self, t: dict, key: str, action: str,
                       ) -> dict | None:
        guild = self._my_guild(t, key)
        if guild is None or not self._can(guild, key, action):
            return None
        return guild

    def propose_pact(self, tenant: str, member: str, kind: str,
                     target_ref: str, *, days: float = 14.0,
                     name: str = "", op_id: str = "",
                     now: float | None = None,
                     cfg: dict[str, Any] | None = None,
                     ) -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, _m = self._member(t, member, name)
        kind = str(kind or "").strip().lower()
        guild = self._officer_guild(t, key, "diplomacy")
        target = self._guild_by_ref(t, target_ref)
        if kind not in PACT_KINDS:
            return self._refuse(t, "Pacts: alliance, trade, "
                                   "truce, nonaggression.", key,
                                pol, now, "bad_value")
        if guild is None:
            return self._refuse(t, "Only the leader or envoy "
                                   "speaks for the guild.", key,
                                pol, now, "not_officer")
        if target is None or target["id"] == guild["id"]:
            return self._refuse(t, "Name another guild.", key,
                                pol, now, "no_guild")
        if self._relation(t, guild["id"], target["id"],
                          now) == "war" and kind != "truce":
            return self._refuse(t, "You are at war — only a "
                                   "truce can be proposed.",
                                key, pol, now, "at_war")
        if any(p["status"] in ("pending", "active")
               and p["kind"] == kind
               and {p["a"], p["b"]} == {guild["id"], target["id"]}
               for p in t["pacts"].values()):
            return self._refuse(t, "That pact already stands or "
                                   "awaits an answer.", key, pol,
                                now, "pact_exists")
        pact_id = "d-" + _fp(tenant, guild["id"], target["id"],
                             kind, now, t["seq"])
        t["seq"] += 1
        t["pacts"][pact_id] = {
            "id": pact_id, "kind": kind, "a": guild["id"],
            "b": target["id"], "status": "pending",
            "proposed_by": guild["id"], "at": now,
            "expires_at": now + max(1.0, min(90.0, days)) * 86400}
        return self._result(
            t, op_id, True,
            f"{kind.title()} proposed to "
            f"{target['charter']['name']} ({pact_id}).",
            key, pol, now, pact=pact_id, status="pending")

    def respond_pact(self, tenant: str, member: str,
                     pact_id: str, *, accept: bool = True,
                     name: str = "", op_id: str = "",
                     now: float | None = None,
                     cfg: dict[str, Any] | None = None,
                     ) -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, _m = self._member(t, member, name)
        pact = t["pacts"].get(str(pact_id))
        guild = self._officer_guild(t, key, "diplomacy")
        if pact is None or pact["status"] != "pending":
            return self._refuse(t, "No pending pact by that id.",
                                key, pol, now, "no_pact")
        if guild is None or guild["id"] == pact["proposed_by"] \
                or guild["id"] not in (pact["a"], pact["b"]):
            return self._refuse(t, "The other guild's envoy "
                                   "answers this pact.", key,
                                pol, now, "not_officer")
        return self._settle_pact_response(
            t, tenant, pact, accept, key, pol, now, op_id)

    def _settle_pact_response(self, t, tenant, pact, accept,
                              key, pol, now, op_id="",
                              legs=None):
        legs = legs or []
        a = t["guilds"].get(pact["a"])
        b = t["guilds"].get(pact["b"])
        if not accept:
            pact["status"] = "declined"
            reply = f"{pact['kind'].title()} declined."
        else:
            pact["status"] = "active"
            for g in (a, b):
                if g is not None:
                    g["rep"] += 8 if pact["kind"] == "alliance" \
                        else 4
                    g["stats"]["pacts_made"] += 1
            t["stats"]["pacts"] += 1
            if pact["kind"] == "truce":
                legs += self._end_wars_between(
                    t, tenant, pact["a"], pact["b"], now,
                    "truce")
            if a is not None and b is not None:
                self._hook(
                    t, "pact",
                    f"{a['charter']['name']} and "
                    f"{b['charter']['name']} sealed a "
                    f"{pact['kind']}", now)
            reply = f"{pact['kind'].title()} sealed."
        return self._result(t, op_id, True, reply, key, pol, now,
                            legs=legs, pact=pact["id"],
                            status=pact["status"])

    def break_pact(self, tenant: str, member: str, pact_id: str,
                   *, name: str = "", op_id: str = "",
                   now: float | None = None,
                   cfg: dict[str, Any] | None = None,
                   ) -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, _m = self._member(t, member, name)
        pact = t["pacts"].get(str(pact_id))
        guild = self._officer_guild(t, key, "diplomacy")
        if pact is None or pact["status"] != "active":
            return self._refuse(t, "No active pact by that id.",
                                key, pol, now, "no_pact")
        if guild is None or guild["id"] not in (pact["a"],
                                                pact["b"]):
            return self._refuse(t, "Only a party to the pact "
                                   "breaks it.", key, pol, now,
                                "not_officer")
        pact["status"] = "broken"
        guild["rep"] -= 25 if pact["kind"] == "alliance" else 10
        guild["stats"]["pacts_broken"] += 1
        self._hook(t, "pact_broken",
                   f"{guild['charter']['name']} broke its "
                   f"{pact['kind']}", now)
        return self._result(
            t, op_id, True,
            f"{pact['kind'].title()} broken. Reputation pays "
            f"for it.", key, pol, now, pact=pact["id"],
            status="broken", rep=guild["rep"])

    def gift(self, tenant: str, member: str, target_ref: str,
             amount: int, *, name: str = "", op_id: str = "",
             now: float | None = None,
             cfg: dict[str, Any] | None = None,
             ) -> dict[str, Any]:
        """Tribute/gift treasury -> treasury, capped as a share
        of the sender's treasury so an envoy cannot empty the
        vault into a friend's guild."""
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, _m = self._member(t, member, name)
        guild = self._officer_guild(t, key, "gift")
        target = self._guild_by_ref(t, target_ref)
        amount = int(amount)
        if guild is None:
            return self._refuse(t, "Only the leader or envoy "
                                   "sends tribute.", key, pol,
                                now, "not_officer")
        if target is None or target["id"] == guild["id"]:
            return self._refuse(t, "Name another guild.", key,
                                pol, now, "no_guild")
        cap = guild["treasury"] * pol["gift_max_bps"] // 10_000
        if amount <= 0 or amount > cap:
            return self._refuse(
                t, f"Tribute is capped at {format_big(cap)} "
                   f"sparks ({pol['gift_max_bps'] // 100}% of "
                   f"treasury).", key, pol, now, "gift_cap")
        legs: list = []
        self._move(t, tenant, legs, self._op_base(t, op_id),
                   ("guild", guild["id"]),
                   ("guild", target["id"]), amount,
                   "guild tribute")
        guild["rep"] += 2
        target["rep"] += 1
        return self._result(
            t, op_id, True,
            f"Sent {format_big(amount)} sparks tribute to "
            f"{target['charter']['name']}.", key, pol, now,
            legs=legs, treasury=guild["treasury"])

    # -- wars -------------------------------------------------------------
    def _strength(self, guild: dict) -> int:
        return (100 + 25 * guild["level"]
                + 10 * self._member_count(guild)
                + max(0, guild["rep"]) // 10
                + 5 * int(guild["upgrades"].get("banner", 0)))

    def declare_war(self, tenant: str, member: str,
                    target_ref: str, stake: int, *,
                    name: str = "", op_id: str = "",
                    now: float | None = None,
                    cfg: dict[str, Any] | None = None,
                    ) -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, _m = self._member(t, member, name)
        guild = self._officer_guild(t, key, "declare_war")
        target = self._guild_by_ref(t, target_ref)
        stake = int(stake)
        if guild is None:
            return self._refuse(t, "Only leader, envoy or warden "
                                   "declares war.", key, pol,
                                now, "not_officer")
        if target is None or target["id"] == guild["id"]:
            return self._refuse(t, "Name a rival guild.", key,
                                pol, now, "no_guild")
        relation = self._relation(t, guild["id"], target["id"],
                                  now)
        if relation in ("alliance", "nonaggression", "truce"):
            return self._refuse(
                t, f"A {relation} stands between you — break "
                   f"it formally first, and pay the reputation.",
                key, pol, now, "pact_blocks_war")
        if relation == "war":
            return self._refuse(t, "War already stands between "
                                   "you.", key, pol, now,
                                "at_war")
        recent = [w for w in t["wars"].values()
                  if w["status"] == "settled"
                  and {w["challenger"], w["defender"]}
                  == {guild["id"], target["id"]}
                  and now - w["settled_at"]
                  < pol["war_cooldown_days"] * 86400]
        if recent:
            return self._refuse(
                t, "The last war between you is too recent — "
                   "rivalries cool before they refight.", key,
                pol, now, "war_cooldown")
        cap = guild["treasury"] * pol["war_stake_max_bps"] \
            // 10_000
        if stake < pol["war_stake_min"] or stake > cap:
            return self._refuse(
                t, f"War stake must be "
                   f"{format_big(pol['war_stake_min'])}–"
                   f"{format_big(cap)} sparks "
                   f"({pol['war_stake_max_bps'] // 100}% of "
                   f"treasury).", key, pol, now, "stake_cap")
        legs: list = []
        war_id = "w-" + _fp(tenant, guild["id"], target["id"],
                            now, t["seq"])
        t["seq"] += 1
        self._move(t, tenant, legs, self._op_base(t, op_id),
                   ("guild", guild["id"]), ("escrow",), stake,
                   "war stake escrow")
        t["wars"][war_id] = {
            "id": war_id, "challenger": guild["id"],
            "defender": target["id"], "stake": stake,
            "rally_pot": 0, "rally_by": {}, "status": "challenged",
            "declared_at": now,
            "accept_by": now + pol["war_challenge_hours"] * 3600,
            "ends_at": 0.0, "winner": "", "settled_at": 0.0,
            "scores": {}}
        t["stats"]["wars"] += 1
        self._hook(t, "war_declared",
                   f"{guild['charter']['name']} declared war on "
                   f"{target['charter']['name']} for "
                   f"{format_big(stake)} sparks a side", now)
        return self._result(
            t, op_id, True,
            f"War declared on {target['charter']['name']}: "
            f"{format_big(stake)} sparks escrowed. They have "
            f"{pol['war_challenge_hours']:.0f}h to accept "
            f"({war_id}).", key, pol, now, legs=legs,
            war=war_id, status="challenged")

    def respond_war(self, tenant: str, member: str, war_id: str,
                    *, accept: bool = True, name: str = "",
                    op_id: str = "", now: float | None = None,
                    cfg: dict[str, Any] | None = None,
                    ) -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, _m = self._member(t, member, name)
        war = t["wars"].get(str(war_id))
        guild = self._officer_guild(t, key, "respond_war")
        if war is None or war["status"] != "challenged":
            return self._refuse(t, "No open challenge by that "
                                   "id.", key, pol, now, "no_war")
        if guild is None or guild["id"] != war["defender"]:
            return self._refuse(t, "The challenged guild "
                                   "answers.", key, pol, now,
                                "not_officer")
        if now > war["accept_by"]:
            return self._refuse(t, "The challenge window has "
                                   "closed; the tick refunds it.",
                                key, pol, now, "expired")
        legs: list = []
        base = self._op_base(t, op_id)
        challenger = t["guilds"].get(war["challenger"])
        if not accept:
            war["status"] = "declined"
            war["settled_at"] = now
            if challenger is not None:
                self._move(t, tenant, legs, base, ("escrow",),
                           ("guild", challenger["id"]),
                           war["stake"], "declined war refund")
                challenger["rep"] -= 5
            guild["rep"] -= 10
            return self._result(
                t, op_id, True,
                "Challenge declined. The stake returns; "
                "reputation remembers.", key, pol, now,
                legs=legs, war=war["id"], status="declined")
        if guild["treasury"] < war["stake"]:
            return self._refuse(
                t, f"Accepting needs {format_big(war['stake'])} "
                   f"sparks in treasury; you hold "
                   f"{format_big(guild['treasury'])}.", key, pol,
                now, "insufficient_funds")
        self._move(t, tenant, legs, base, ("guild", guild["id"]),
                   ("escrow",), war["stake"],
                   "war stake matched")
        war["status"] = "active"
        war["ends_at"] = now + pol["war_hours"] * 3600
        self._hook(t, "war_active",
                   f"{guild['charter']['name']} accepted the "
                   f"war — {pol['war_hours']:.0f}h of skirmishes",
                   now)
        return self._result(
            t, op_id, True,
            f"War accepted. Rally your members; skirmishes "
            f"settle in {pol['war_hours']:.0f}h.", key, pol,
            now, legs=legs, war=war["id"], status="active")

    def rally(self, tenant: str, member: str, amount: int, *,
              name: str = "", op_id: str = "",
              now: float | None = None,
              cfg: dict[str, Any] | None = None,
              ) -> dict[str, Any]:
        """Member rally stake into the war pot: money with a
        side, capped per member so one whale cannot buy a war."""
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, m = self._member(t, member, name)
        guild = self._my_guild(t, key)
        amount = int(amount)
        war = next((w for w in t["wars"].values()
                    if w["status"] == "active" and guild
                    and guild["id"] in (w["challenger"],
                                        w["defender"])), None)
        if guild is None or war is None:
            return self._refuse(t, "Your guild is not in an "
                                   "active war.", key, pol, now,
                                "no_war")
        mine = war["rally_by"].get(key, 0)
        if amount <= 0 or \
                self._wallet_of(tenant, key, m) < amount or \
                mine + amount > pol["rally_cap"]:
            return self._refuse(
                t, f"Rally cap is {format_big(pol['rally_cap'])} "
                   f"sparks per member (you: "
                   f"{format_big(mine)}; wallet "
                   f"{format_big(self._wallet_of(tenant, key, m))}).",
                key, pol, now,
                "rally_cap")
        legs: list = []
        self._move(t, tenant, legs, self._op_base(t, op_id),
                   ("member", key), ("escrow",), amount,
                   "war rally stake")
        war["rally_pot"] += amount
        war["rally_by"][key] = mine + amount
        war.setdefault("rally_side", {})[key] = guild["id"]
        m["last_active"] = now
        return self._result(
            t, op_id, True,
            f"Rallied {format_big(amount)} sparks behind "
            f"{guild['charter']['name']}. Pot: "
            f"{format_big(2 * war['stake'] + war['rally_pot'])}.",
            key, pol, now, legs=legs, war=war["id"])

    def surrender(self, tenant: str, member: str, *,
                  name: str = "", op_id: str = "",
                  now: float | None = None,
                  cfg: dict[str, Any] | None = None,
                  ) -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, _m = self._member(t, member, name)
        guild = self._officer_guild(t, key, "surrender")
        war = next((w for w in t["wars"].values()
                    if w["status"] == "active" and guild
                    and guild["id"] in (w["challenger"],
                                        w["defender"])), None)
        if guild is None or war is None:
            return self._refuse(t, "Only leader or warden "
                                   "surrenders, in an active "
                                   "war.", key, pol, now,
                                "no_war")
        winner_id = (war["defender"]
                     if guild["id"] == war["challenger"]
                     else war["challenger"])
        legs: list = []
        self._settle_war(t, tenant, war, winner_id, now, pol,
                         legs, self._op_base(t, op_id),
                         surrendered=True)
        return self._result(
            t, op_id, True,
            f"{guild['charter']['name']} surrendered. The pot "
            f"goes to the victors.", key, pol, now, legs=legs,
            war=war["id"], status="settled", winner=winner_id)

    def _settle_war(self, t, tenant, war, winner_id, now, pol,
                    legs, base, surrendered=False):
        loser_id = (war["defender"]
                    if winner_id == war["challenger"]
                    else war["challenger"])
        winner = t["guilds"].get(winner_id)
        loser = t["guilds"].get(loser_id)
        pot = 2 * war["stake"] + war["rally_pot"]
        rake = pot * pol["war_rake_bps"] // 10_000
        prize = pot - rake
        # Rally stakes from the winning side return first (they
        # were member money, not guild money); the guild prize
        # is what remains, so every spark is accounted.
        rally_side = war.get("rally_side") or {}
        winners_rally = {k: v for k, v in war["rally_by"].items()
                         if rally_side.get(k) == winner_id}
        rally_return = min(sum(winners_rally.values()), prize)
        shares = allocate_exact(rally_return, winners_rally) \
            if winners_rally else {}
        paid = 0
        for k in sorted(shares):
            if shares[k] and k in t["members"]:
                self._move(t, tenant, legs, base, ("escrow",),
                           ("member", k), shares[k],
                           "war rally returned")
                paid += shares[k]
        if winner is not None and prize - paid > 0:
            self._move(t, tenant, legs, base, ("escrow",),
                       ("guild", winner_id), prize - paid,
                       "war prize")
        elif prize - paid > 0:  # winner disbanded mid-war
            self._move(t, tenant, legs, base, ("escrow",),
                       ("treasury",), prize - paid,
                       "war prize to tenant")
        if rake:
            self._move(t, tenant, legs, base, ("escrow",),
                       ("treasury",), rake, "war rake")
        war["status"] = "settled"
        war["winner"] = winner_id
        war["settled_at"] = now
        war["surrendered"] = surrendered
        if winner is not None:
            winner["rep"] += 30
            winner["stats"]["wars_won"] += 1
            winner["last_war_at"] = now
            if winner["npc"]:
                winner["aggression"] = min(
                    0.95, winner["aggression"] + 0.05)
        if loser is not None:
            loser["rep"] -= 20
            loser["stats"]["wars_lost"] += 1
            loser["last_war_at"] = now
            if loser["npc"]:
                loser["aggression"] = max(
                    0.05, loser["aggression"] - 0.08)
        learn = t["learning"]
        learn["wars"] += 1
        rally_by_side: dict[str, int] = {}
        for k, v in war["rally_by"].items():
            side = rally_side.get(k, "")
            rally_by_side[side] = rally_by_side.get(side, 0) + v
        if rally_by_side.get(winner_id, 0) > \
                rally_by_side.get(loser_id, 0):
            learn["rally_wins"] += 1
        elif rally_by_side:
            learn["rally_losses"] += 1
        if winner is not None and loser is not None:
            self._hook(
                t, "war_settled",
                f"{winner['charter']['name']} beat "
                f"{loser['charter']['name']} and took "
                f"{format_big(prize)} sparks", now)

    def _end_wars_between(self, t, tenant, a, b, now, why):
        """Truce: stakes and rally stakes refund in full."""
        legs: list = []
        for war in t["wars"].values():
            if war["status"] not in ("challenged", "active") or \
                    {war["challenger"], war["defender"]} != {a, b}:
                continue
            base = f"truce:{war['id']}"
            sides = [war["challenger"]] + (
                [war["defender"]]
                if war["status"] == "active" else [])
            for gid in sides:
                if gid in t["guilds"]:
                    self._move(t, tenant, legs, base,
                               ("escrow",), ("guild", gid),
                               war["stake"],
                               f"war stake refund ({why})")
                else:
                    self._move(t, tenant, legs, base,
                               ("escrow",), ("treasury",),
                               war["stake"],
                               f"war stake refund ({why})")
            for k in sorted(war["rally_by"]):
                if k in t["members"] and war["rally_by"][k]:
                    self._move(t, tenant, legs, base,
                               ("escrow",), ("member", k),
                               war["rally_by"][k],
                               f"rally refund ({why})")
            war["status"] = "truce"
            war["settled_at"] = now
        return legs

    # -- guild quests ------------------------------------------------------
    def quest_board(self, tenant: str, member: str = "", *,
                    name: str = "", now: float | None = None,
                    cfg: dict[str, Any] | None = None,
                    ) -> dict[str, Any]:
        t = self._tenant(tenant)
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, _m = self._member(t, member, name) if member \
            else ("", {})
        legs: list = []
        self._ensure_seeded(t, tenant, pol, now, legs)
        board = self._board_view(t, now)
        lines = ["📜 Guild quest board:"]
        for q in board:
            lines.append(
                f"• {q['title']} — {q['event']} ×{q['target']}, "
                f"reward {format_big(q['reward'])}, needs "
                f"{q['min_contributors']}+ contributors"
                + (f" [{q['status']}]" if q["status"] != "open"
                   else ""))
        return self._result(t, "", True, "\n".join(lines), key,
                            pol, now, legs=legs, board=board)

    def _board_view(self, t: dict, now: float) -> list[dict]:
        day = int(now // 86400)
        claimed = {q["quest_id"]: q for q in t["quests"].values()
                   if q["status"] == "claimed"}
        done = {q["quest_id"] for q in t["quests"].values()
                if q["status"] == "completed"}
        board = []
        for quest in generate_quest_board(
                self._tenant_id(t), day):
            row = dict(quest)
            if quest["id"] in claimed:
                row["status"] = "claimed"
                row["progress"] = claimed[quest["id"]]["progress"]
                guild = t["guilds"].get(
                    claimed[quest["id"]]["guild_id"])
                row["claimed_by"] = (guild["charter"]["name"]
                                     if guild else "")
            elif quest["id"] in done:
                row["status"] = "completed"
            else:
                row["status"] = "open"
            board.append(row)
        return board

    def claim_quest(self, tenant: str, member: str,
                    quest_id: str, *, name: str = "",
                    op_id: str = "", now: float | None = None,
                    cfg: dict[str, Any] | None = None,
                    ) -> dict[str, Any]:
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, _m = self._member(t, member, name)
        guild = self._officer_guild(t, key, "claim_quest")
        if guild is None:
            return self._refuse(t, "Only leader or warden claims "
                                   "guild quests.", key, pol,
                                now, "not_officer")
        day = int(now // 86400)
        quest = next((q for q in generate_quest_board(tenant, day)
                      if q["id"] == str(quest_id)), None)
        if quest is None:
            return self._refuse(t, "That quest is not on "
                                   "today's board.", key, pol,
                                now, "no_quest")
        if any(q["quest_id"] == quest["id"]
               and q["status"] in ("claimed", "completed")
               for q in t["quests"].values()):
            return self._refuse(t, "Another guild holds that "
                                   "quest.", key, pol, now,
                                "quest_taken")
        if any(q["guild_id"] == guild["id"]
               and q["status"] == "claimed"
               for q in t["quests"].values()):
            return self._refuse(t, "Your guild already holds a "
                                   "quest — finish it first.",
                                key, pol, now, "quest_open")
        sponsor = min(self._treasury_of(t, tenant),
                      quest["reward"] * pol["quest_sponsor_bps"]
                      // 10_000)
        guild_share = quest["reward"] - sponsor
        if guild["treasury"] < guild_share:
            return self._refuse(
                t, f"Claiming escrows "
                   f"{format_big(guild_share)} sparks from the "
                   f"treasury (sponsor covers "
                   f"{format_big(sponsor)}); you hold "
                   f"{format_big(guild['treasury'])}.", key, pol,
                now, "insufficient_funds")
        legs: list = []
        base = self._op_base(t, op_id)
        self._move(t, tenant, legs, base, ("guild", guild["id"]),
                   ("escrow",), guild_share, "quest reward escrow")
        self._move(t, tenant, legs, base, ("treasury",),
                   ("escrow",), sponsor, "quest sponsor escrow")
        claim_id = "qc-" + _fp(tenant, quest["id"], guild["id"])
        t["quests"][claim_id] = {
            "id": claim_id, "quest_id": quest["id"],
            "guild_id": guild["id"], "event": quest["event"],
            "title": quest["title"], "target": quest["target"],
            "reward": quest["reward"],
            "min_contributors": quest["min_contributors"],
            "guild_share": guild_share, "sponsor": sponsor,
            "escrow": quest["reward"], "progress": 0,
            "contributions": {}, "status": "claimed",
            "claimed_at": now, "expires_at": (day + 2) * 86400}
        return self._result(
            t, op_id, True,
            f"📜 {quest['title']}: {quest['event']} "
            f"×{quest['target']} with "
            f"{quest['min_contributors']}+ contributors for "
            f"{format_big(quest['reward'])} sparks.",
            key, pol, now, legs=legs, quest=claim_id)

    def record_event(self, tenant: str, member: str, event: str,
                     amount: int = 1, *, name: str = "",
                     op_id: str = "", now: float | None = None,
                     cfg: dict[str, Any] | None = None,
                     ) -> dict[str, Any]:
        """Feed an arena event: progress toward the guild's
        claimed quest, capped per member so one grinder cannot
        solo a guild quest.  Completion pays contributors from
        escrow by largest remainder, exactly once."""
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, m = self._member(t, member, name)
        event = str(event or "").strip().lower()
        amount = max(0, int(amount))
        m["events"][event] = m["events"].get(event, 0) + amount
        m["last_active"] = now
        guild = self._my_guild(t, key)
        legs: list = []
        if guild is not None and key in guild["members"]:
            guild["members"][key]["last_active"] = now
        claim = next((q for q in t["quests"].values()
                      if q["status"] == "claimed" and guild
                      and q["guild_id"] == guild["id"]
                      and q["event"] == event), None)
        if claim is None or amount == 0:
            return self._result(
                t, op_id, True,
                f"Noted: {event} ×{amount}.", key, pol, now,
                legs=legs, progress=None)
        cap = -(-claim["target"] // claim["min_contributors"])
        mine = claim["contributions"].get(key, 0)
        added = max(0, min(amount, cap - mine,
                           claim["target"] - claim["progress"]))
        if added:
            claim["contributions"][key] = mine + added
            claim["progress"] += added
        contributors = len([v for v in
                            claim["contributions"].values()
                            if v > 0])
        if claim["progress"] >= claim["target"] and \
                contributors >= claim["min_contributors"]:
            shares = allocate_exact(claim["escrow"],
                                    claim["contributions"])
            base = self._op_base(t, op_id)
            for k in sorted(shares):
                if shares[k] and k in t["members"]:
                    self._move(t, tenant, legs, base,
                               ("escrow",), ("member", k),
                               shares[k], "guild quest reward")
                    t["members"][k]["quests_done"] += 1
                    t["members"][k]["standing"] += 2
            claim["status"] = "completed"
            claim["escrow"] = 0
            guild["rep"] += 12
            guild["stats"]["quests_done"] += 1
            t["stats"]["quests_done"] += 1
            learn = t["learning"]["quest_events"].setdefault(
                event, {"done": 0, "expired": 0})
            learn["done"] += 1
            self._hook(t, "quest_done",
                       f"{guild['charter']['name']} completed "
                       f"“{claim['title']}”", now)
            return self._result(
                t, op_id, True,
                f"📜 Quest complete: {claim['title']}! "
                f"{format_big(claim['reward'])} sparks shared "
                f"among {contributors} contributors.",
                key, pol, now, legs=legs, quest=claim["id"],
                completed=True, progress=claim["progress"])
        return self._result(
            t, op_id, True,
            f"Quest progress {claim['progress']}/"
            f"{claim['target']} ({contributors}/"
            f"{claim['min_contributors']} contributors).",
            key, pol, now, legs=legs, quest=claim["id"],
            completed=False, progress=claim["progress"])

    # -- views --------------------------------------------------------------
    def _public_guild(self, t: dict, guild: dict, key: str = "",
                      now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        charter = guild["charter"]
        roster = []
        for k, r in sorted(
                guild["members"].items(),
                key=lambda kv: (-_RANK[kv[1]["role"]],
                                t["members"][kv[0]]["name"])):
            roster.append({
                "name": t["members"][k]["name"],
                "role": r["role"], "standing": r["standing"],
                "contributed": r["contributed"],
                "you": k == key})
        relations = {}
        for other in t["guilds"].values():
            if other["id"] != guild["id"]:
                rel = self._relation(t, guild["id"],
                                     other["id"], now)
                if rel != "neutral":
                    relations[other["charter"]["name"]] = rel
        return {
            "id": guild["id"], "name": charter["name"],
            "motto": charter["motto"], "emblem": charter["emblem"],
            "focus": charter["focus"],
            "hall_district": charter["hall_district"],
            "creed": list(charter["creed"]),
            "admission": charter["admission"],
            "dues": charter["dues"], "npc": guild["npc"],
            "leader_name": guild["leader_name"],
            "personality": guild["personality"],
            "level": guild["level"], "upgrades": dict(
                guild["upgrades"]),
            "treasury": guild["treasury"], "rep": guild["rep"],
            "tier": reputation_tier(guild["rep"]),
            "members": self._member_count(guild),
            "roster": roster, "relations": relations,
            "stats": dict(guild["stats"]),
            "your_role": self._role_of(guild, key),
        }

    def view(self, tenant: str, member: str = "", *,
             name: str = "", now: float | None = None,
             cfg: dict[str, Any] | None = None,
             ) -> dict[str, Any]:
        t = self._tenant(tenant)
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, m = self._member(t, member, name) if member \
            else ("", {})
        legs: list = []
        self._ensure_seeded(t, tenant, pol, now, legs)
        guild = self._my_guild(t, key) if key else None
        guilds = sorted(t["guilds"].values(),
                        key=lambda g: -g["rep"])
        lines = ["⚜ Guild hall"]
        if guild is not None:
            pub = self._public_guild(t, guild, key, now)
            lines.append(
                f"Your guild: {pub['name']} ({pub['tier']}, "
                f"rep {pub['rep']}) — treasury "
                f"{format_big(pub['treasury'])} sparks, "
                f"{pub['members']} members, you are "
                f"{pub['your_role']}.")
            roster = guild["members"].get(key) or {}
            if roster.get("dues_debt"):
                lines.append(
                    f"Dues owed: "
                    f"{format_big(roster['dues_debt'])} sparks.")
        else:
            lines.append("You belong to no guild yet — found "
                         "one or join below.")
        for g in guilds[:6]:
            lines.append(
                f"• {g['charter']['name']} [{g['charter']['focus']}"
                f"] rep {g['rep']} · treasury "
                f"{format_big(g['treasury'])} · "
                f"{self._member_count(g)} members · "
                f"{g['charter']['admission']}"
                + (" · NPC" if g["npc"] else ""))
        return self._result(
            t, "", True, "\n".join(lines), key, pol, now,
            legs=legs,
            guild=(self._public_guild(t, guild, key, now)
                   if guild else None),
            guilds=[self._public_guild(t, g, key, now)
                    for g in guilds])

    def leaderboard(self, tenant: str, member: str = "", *,
                    name: str = "", now: float | None = None,
                    cfg: dict[str, Any] | None = None,
                    ) -> dict[str, Any]:
        t = self._tenant(tenant)
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        key, _m = self._member(t, member, name) if member \
            else ("", {})
        legs: list = []
        self._ensure_seeded(t, tenant, pol, now, legs)
        ranked = sorted(
            t["guilds"].values(),
            key=lambda g: (-g["rep"], -g["treasury"],
                           g["charter"]["name"]))
        lines = ["🏆 Guild leaderboard"]
        rows = []
        for i, g in enumerate(ranked, 1):
            rows.append({
                "rank": i, "name": g["charter"]["name"],
                "rep": g["rep"], "tier": reputation_tier(g["rep"]),
                "treasury": g["treasury"],
                "members": self._member_count(g),
                "wars_won": g["stats"]["wars_won"],
                "quests_done": g["stats"]["quests_done"],
                "npc": g["npc"]})
            lines.append(
                f"{i}. {g['charter']['name']} — rep {g['rep']} "
                f"({reputation_tier(g['rep'])}), treasury "
                f"{format_big(g['treasury'])}, "
                f"{self._member_count(g)} members, "
                f"{g['stats']['wars_won']} wars won")
        return self._result(t, "", True, "\n".join(lines), key,
                            pol, now, legs=legs, leaderboard=rows)

    def department_brief(self, tenant: str) -> dict[str, Any]:
        """Read seam for saga/news/other departments."""
        t = self._tenant(tenant)
        guilds = sorted(t["guilds"].values(),
                        key=lambda g: -g["rep"])
        wars = [w for w in t["wars"].values()
                if w["status"] in ("challenged", "active")]
        return {
            "active": bool(guilds), "department": "guilds",
            "guilds": len(guilds),
            "top_guild": (guilds[0]["charter"]["name"]
                          if guilds else ""),
            "active_wars": len(wars),
            "active_pacts": len([p for p in t["pacts"].values()
                                 if p["status"] == "active"]),
            "hooks": copy.deepcopy(t["hooks"][-5:]),
        }

    def learning_brief(self, tenant: str,
                       member: str = "",
                       now: float | None = None) -> dict[str, Any]:
        """What the hall has learned: quest-event completion,
        whether rally money predicts war wins, NPC aggression,
        and — for the member's guild — dues/focus advice and
        churn risk from its own history."""
        t = self._tenant(tenant)
        learn = t["learning"]
        events = {}
        for event, row in learn["quest_events"].items():
            total = row["done"] + row["expired"]
            events[event] = {
                **row,
                "completion_rate": (round(row["done"] / total, 3)
                                    if total else None)}
        best_focus = max(
            (e for e, r in events.items()
             if r["completion_rate"] is not None),
            key=lambda e: events[e]["completion_rate"],
            default="")
        brief: dict[str, Any] = {
            "quest_events": events, "best_quest_focus": best_focus,
            "wars": learn["wars"],
            "rally_predicts_wins": (
                learn["rally_wins"] > learn["rally_losses"]),
            "npc_aggression": {
                g["charter"]["name"]: g["aggression"]
                for g in t["guilds"].values() if g["npc"]},
        }
        if member:
            key = self._resolve_key(t, member)
            guild = self._my_guild(t, key)
            if guild is not None:
                contribs = sorted(
                    r["contributed"]
                    for r in guild["members"].values())
                median = contribs[len(contribs) // 2] \
                    if contribs else 0
                now = time.time() if now is None else now
                brief["guild_advice"] = {
                    "guild": guild["charter"]["name"],
                    "suggested_dues": max(
                        0, min(5_000, median // 10)),
                    "current_dues": guild["charter"]["dues"],
                    "focus": guild["charter"]["focus"],
                    "best_quest_focus": best_focus,
                    "churn_risk": [
                        t["members"][k]["name"]
                        for k, r in guild["members"].items()
                        if now - r["last_active"] > 7 * 86400],
                }
        return brief

    # -- tick: dues, expiry, wars, NPC living world -------------------------
    def tick(self, tenant: str, *, now: float | None = None,
             cfg: dict[str, Any] | None = None,
             op_id: str = "") -> dict[str, Any]:
        """Advance the living world: assess dues, expire
        challenges/quests/pacts, settle due wars by seeded
        skirmish, and (once per day) let NPC guilds trade,
        drift, ally and feud.  Status-guarded throughout, so
        a repeated tick at the same time moves nothing twice."""
        t = self._tenant(tenant)
        if (dup := self._once(t, op_id)) is not None:
            return dup
        pol = resolve_guild_policy(cfg)
        now = time.time() if now is None else now
        legs: list = []
        self._ensure_seeded(t, tenant, pol, now, legs)
        events: list[str] = []
        base = self._op_base(t, op_id) if op_id else \
            f"tick{int(now)}"
        self._tick_dues(t, tenant, now, legs, base, events)
        self._tick_expiry(t, tenant, now, pol, legs, base,
                          events)
        self._tick_wars(t, tenant, now, pol, legs, base, events)
        day = int(now // 86400)
        if day > t["last_tick_day"]:
            t["last_tick_day"] = day
            self._tick_npcs(t, tenant, now, day, pol, legs,
                            base, events)
        reply = "⚜ Guild tick: " + ("; ".join(events)
                                     if events else
                                     "the hall is quiet.")
        return self._result(t, op_id, True, reply, "", pol, now,
                            legs=legs, events=events)

    def _tick_dues(self, t, tenant, now, legs, base, events):
        for guild in list(t["guilds"].values()):
            dues = int(guild["charter"]["dues"])
            period = guild["charter"]["dues_period_days"] * 86400
            if dues <= 0 or guild["dues_due_at"] > now:
                continue
            periods = 0
            while guild["dues_due_at"] <= now and periods < 12:
                guild["dues_due_at"] += period
                periods += 1
            for key, roster in guild["members"].items():
                roster["dues_debt"] += dues * periods
                pay = min(
                    self._wallet_of(
                        tenant, key, t["members"][key]),
                    roster["dues_debt"])
                if pay:
                    self._move(t, tenant, legs, base,
                               ("member", key),
                               ("guild", guild["id"]), pay,
                               "guild dues (assessed)")
                    roster["dues_debt"] -= pay
                if roster["dues_debt"] >= 3 * dues:
                    roster["standing"] -= 2
            if guild["members"]:
                events.append(
                    f"dues assessed at "
                    f"{guild['charter']['name']}")

    def _tick_expiry(self, t, tenant, now, pol, legs, base,
                     events):
        for war in t["wars"].values():
            if war["status"] == "challenged" and \
                    now > war["accept_by"]:
                war["status"] = "expired"
                war["settled_at"] = now
                dst = ("guild", war["challenger"]) \
                    if war["challenger"] in t["guilds"] \
                    else ("treasury",)
                self._move(t, tenant, legs, base, ("escrow",),
                           dst, war["stake"],
                           "expired challenge refund")
                events.append("a war challenge expired unanswered")
        for claim in t["quests"].values():
            if claim["status"] == "claimed" and \
                    now > claim["expires_at"]:
                claim["status"] = "expired"
                guild = t["guilds"].get(claim["guild_id"])
                if guild is not None and claim["guild_share"]:
                    self._move(t, tenant, legs, base,
                               ("escrow",), ("guild", guild["id"]),
                               claim["guild_share"],
                               "expired quest refund")
                    guild["rep"] -= 4
                elif claim["guild_share"]:
                    self._move(t, tenant, legs, base,
                               ("escrow",), ("treasury",),
                               claim["guild_share"],
                               "expired quest refund")
                if claim["sponsor"]:
                    self._move(t, tenant, legs, base,
                               ("escrow",), ("treasury",),
                               claim["sponsor"],
                               "expired quest sponsor refund")
                claim["escrow"] = 0
                learn = t["learning"]["quest_events"].setdefault(
                    claim["event"], {"done": 0, "expired": 0})
                learn["expired"] += 1
                events.append(f"quest “{claim['title']}” expired")
        for pact in t["pacts"].values():
            if pact["status"] == "active" and \
                    now > pact["expires_at"]:
                pact["status"] = "expired"
                events.append(f"a {pact['kind']} expired")

    def _tick_wars(self, t, tenant, now, pol, legs, base,
                   events):
        for war in list(t["wars"].values()):
            if war["status"] != "active" or now < war["ends_at"]:
                continue
            scores = {}
            for gid in (war["challenger"], war["defender"]):
                guild = t["guilds"].get(gid)
                strength = self._strength(guild) if guild else 50
                rally = sum(
                    v for k, v in war["rally_by"].items()
                    if (war.get("rally_side") or {}).get(k) == gid)
                rng = _rng("war-skirmish", war["id"], gid)
                scores[gid] = round(
                    strength * rng.uniform(0.7, 1.3)
                    + rally // 100, 2)
            war["scores"] = scores
            winner = max(scores, key=lambda g: scores[g])
            self._settle_war(t, tenant, war, winner, now, pol,
                             legs, base)
            guild = t["guilds"].get(winner)
            events.append(
                f"war settled: "
                f"{guild['charter']['name'] if guild else winner}"
                f" victorious")

    def _tick_npcs(self, t, tenant, now, day, pol, legs, base,
                   events):
        rng = _rng("npc-guild-day", tenant, day)
        npcs = [g for g in t["guilds"].values() if g["npc"]]
        for guild in npcs:
            # Trade income recycles from the tenant treasury;
            # a broke tenant means lean days, never a mint.
            income = min(self._treasury_of(t, tenant),
                         guild["npc_members"] * rng.randint(5, 30))
            if income:
                self._move(t, tenant, legs, base, ("treasury",),
                           ("guild", guild["id"]), income,
                           "npc guild trade")
            guild["npc_members"] = max(
                3, guild["npc_members"] + rng.randint(-2, 3))
            guild["rep"] += rng.randint(-3, 6)
        # NPCs answer pending pacts by personality.
        for pact in list(t["pacts"].values()):
            if pact["status"] != "pending":
                continue
            other_id = pact["b"] if pact["proposed_by"] == \
                pact["a"] else pact["a"]
            other = t["guilds"].get(other_id)
            if other is None or not other["npc"]:
                continue
            accept = rng.random() < {
                "diplomatic": 0.85, "mercantile": 0.7,
                "festive": 0.75, "guardian": 0.6,
                "opportunist": 0.45, "expansionist": 0.3,
            }.get(other["personality"], 0.5)
            if pact["kind"] == "truce" and \
                    other["personality"] == "expansionist":
                accept = rng.random() < 0.2
            self._settle_pact_response(
                t, tenant, pact, accept, "", pol, now,
                legs=legs)
            events.append(
                f"{other['charter']['name']} "
                f"{'sealed' if accept else 'declined'} a "
                f"{pact['kind']}")
        # A rising player guild attracts an NPC proposal.
        players = [g for g in t["guilds"].values()
                   if not g["npc"]]
        if npcs and players and rng.random() < 0.5:
            npc = rng.choice(npcs)
            target = max(players, key=lambda g: g["rep"])
            kind = rng.choice(("alliance", "trade",
                               "nonaggression"))
            if self._relation(t, npc["id"], target["id"],
                              now) == "neutral" and not any(
                    p["status"] == "pending"
                    and {p["a"], p["b"]} == {npc["id"],
                                             target["id"]}
                    for p in t["pacts"].values()):
                pact_id = "d-" + _fp(tenant, npc["id"],
                                     target["id"], kind, day)
                t["pacts"][pact_id] = {
                    "id": pact_id, "kind": kind, "a": npc["id"],
                    "b": target["id"], "status": "pending",
                    "proposed_by": npc["id"], "at": now,
                    "expires_at": now + 14 * 86400}
                events.append(
                    f"{npc['charter']['name']} proposed a "
                    f"{kind} to {target['charter']['name']}")
        # NPC feuds: aggression, learned from past wars, decides.
        if len(npcs) >= 2:
            challenger = rng.choice(npcs)
            defender = rng.choice(
                [g for g in npcs if g["id"] != challenger["id"]])
            stake = min(
                challenger["treasury"]
                * pol["war_stake_max_bps"] // 10_000,
                defender["treasury"])
            if rng.random() < challenger["aggression"] * 0.35 \
                    and stake >= pol["war_stake_min"] \
                    and self._relation(t, challenger["id"],
                                       defender["id"],
                                       now) == "neutral":
                war_id = "w-" + _fp(tenant, challenger["id"],
                                    defender["id"], day)
                if war_id not in t["wars"]:
                    self._move(t, tenant, legs, base,
                               ("guild", challenger["id"]),
                               ("escrow",), stake,
                               "npc war stake escrow")
                    self._move(t, tenant, legs, base,
                               ("guild", defender["id"]),
                               ("escrow",), stake,
                               "npc war stake matched")
                    t["wars"][war_id] = {
                        "id": war_id,
                        "challenger": challenger["id"],
                        "defender": defender["id"],
                        "stake": stake, "rally_pot": 0,
                        "rally_by": {}, "rally_side": {},
                        "status": "active", "declared_at": now,
                        "accept_by": now,
                        "ends_at": now + pol["war_hours"] * 3600,
                        "winner": "", "settled_at": 0.0,
                        "scores": {}}
                    t["stats"]["wars"] += 1
                    self._hook(
                        t, "war_active",
                        f"{challenger['charter']['name']} "
                        f"marched on "
                        f"{defender['charter']['name']}", now)
                    events.append(
                        f"{challenger['charter']['name']} "
                        f"declared war on "
                        f"{defender['charter']['name']}")

    # -- dispatch -------------------------------------------------------------
    def dispatch(self, tenant: str, member: str, action: str,
                 args: dict[str, Any] | None = None, *,
                 op_id: str = "", now: float | None = None,
                 name: str = "", role: str = "member",
                 cfg: dict[str, Any] | None = None,
                 ) -> dict[str, Any]:
        """One entry for command verbs, ``arena:guild_*`` button
        payloads and bare numbered picks against the member's
        live menu session."""
        args = dict(args or {})
        now = time.time() if now is None else now
        pol = resolve_guild_policy(cfg)
        a = str(action or "").strip().lower().lstrip("/")
        a = a.removeprefix("arena:")
        t = self._tenant(tenant)
        key = self._resolve_key(t, member)
        if a.isdigit():
            session = t["sessions"].get(key) or []
            idx = int(a) - 1
            if 0 <= idx < len(session):
                a = session[idx]
            else:
                return self._result(
                    t, "", False,
                    "That number is not on your guild menu — "
                    "here it is again.", key, pol, now,
                    reason="bad_pick")
        for prefix in ("arena_guild_", "arena_guild", "guild_"):
            if a.startswith(prefix):
                a = a[len(prefix):] or "home"
                break
        kw = dict(name=name, op_id=op_id, now=now, cfg=cfg)
        if a in ("", "home", "status", "guild"):
            return self.view(tenant, member, name=name, now=now,
                             cfg=cfg)
        if a == "found":
            return self.found(
                tenant, member,
                guild_name=str(args.get("guild_name", "")), **kw)
        if a.startswith("join_"):
            return self.join(tenant, member, a[len("join_"):],
                             **kw)
        if a == "join":
            return self.join(tenant, member,
                             str(args.get("guild", "")), **kw)
        if a == "leave":
            return self.leave(tenant, member, **kw)
        if a.startswith("contribute_"):
            return self.contribute(
                tenant, member, int(a.rsplit("_", 1)[1]), **kw)
        if a == "treasury" or a == "contribute":
            verb = str(args.get("verb", "contribute"))
            amount = int(args.get("amount",
                                  pol["default_contribute"]))
            if verb == "withdraw":
                return self.withdraw(tenant, member, amount, **kw)
            if verb == "dues":
                return self.pay_dues(tenant, member, **kw)
            return self.contribute(tenant, member, amount, **kw)
        if a == "dues":
            return self.pay_dues(tenant, member, **kw)
        if a.startswith("claim_"):
            return self.claim_quest(
                tenant, member, a[len("claim_"):], **kw)
        if a == "quests":
            if args.get("claim"):
                return self.claim_quest(
                    tenant, member, str(args["claim"]), **kw)
            return self.quest_board(tenant, member, name=name,
                                    now=now, cfg=cfg)
        if a.startswith("rally_"):
            return self.rally(tenant, member,
                              int(a.rsplit("_", 1)[1]), **kw)
        if a == "war":
            verb = str(args.get("verb", ""))
            if verb == "declare":
                return self.declare_war(
                    tenant, member, str(args.get("guild", "")),
                    int(args.get("stake", 0)), **kw)
            if verb == "rally":
                return self.rally(
                    tenant, member,
                    int(args.get("amount",
                                 pol["default_contribute"])),
                    **kw)
            if verb == "surrender":
                return self.surrender(tenant, member, **kw)
            if verb in ("accept", "decline"):
                return self.respond_war(
                    tenant, member, str(args.get("war", "")),
                    accept=verb == "accept", **kw)
            return self.view(tenant, member, name=name, now=now,
                             cfg=cfg)
        if a in ("diplomacy", "pacts"):
            verb = str(args.get("verb", ""))
            if verb == "propose":
                return self.propose_pact(
                    tenant, member, str(args.get("kind", "")),
                    str(args.get("guild", "")), **kw)
            if verb in ("accept", "decline"):
                return self.respond_pact(
                    tenant, member, str(args.get("pact", "")),
                    accept=verb == "accept", **kw)
            if verb == "gift":
                return self.gift(
                    tenant, member, str(args.get("guild", "")),
                    int(args.get("amount", 0)), **kw)
            return self.view(tenant, member, name=name, now=now,
                             cfg=cfg)
        if a == "board":
            return self.leaderboard(tenant, member, name=name,
                                    now=now, cfg=cfg)
        if a == "upgrade":
            return self.upgrade(
                tenant, member, str(args.get("kind", "hall")),
                **kw)
        return self._result(
            t, "", False,
            "Guild verbs: (status) · found · join <guild> · "
            "leave · treasury · quests · war · diplomacy · "
            "board.", key, pol, now, reason="bad_verb")


# -- integrator surface ---------------------------------------------
def catalog_entries() -> list[dict[str, Any]]:
    return [{"command": c["name"], "what": c["blurb"],
             "usage": f"/{c['name']} {c['args']}".strip(),
             "example": f"/{c['name']}", "group": "guilds"}
            for c in GUILD_COMMAND_INTENTS]


def control_entries() -> list[dict[str, Any]]:
    return [{"command": c["name"], "arity": (0, None),
             "admin": False, "public": True,
             "help": {"what": c["blurb"],
                      "usage": f"/{c['name']} {c['args']}".strip(),
                      "example": f"/{c['name']}",
                      "related": ["arena_guild"]}}
            for c in GUILD_COMMAND_INTENTS]


def parity_cells() -> list[dict[str, Any]]:
    cells = []
    for intent in GUILD_COMMAND_INTENTS:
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


def guild_integrator_bundle() -> dict[str, Any]:
    return {"catalog": catalog_entries(),
            "control": control_entries(),
            "parity": parity_cells(),
            "intents": declared_guild_commands(),
            "hall_factory": GuildHall,
            "legs": "every mutating op returns legs with "
                    "deterministic arena:guild: op ids; bound "
                    "halls move them on the canonical ledger "
                    "exactly once, unbound legs are the "
                    "labelled fake book; never render legs "
                    "(they carry canonical member accounts)",
            "note": "Wire arena_guild* + arena:guild_* buttons, "
                    "one persisted hall per arena store, tick "
                    "beside department ticks, feed arena events "
                    "to record_event, publish hooks into the "
                    "living news feed and saga."}


def audit_guilds(hall: GuildHall | None = None,
                 ) -> dict[str, Any]:
    hall = hall or GuildHall()
    roster_ok = True
    leader_ok = True
    for t in hall.state["tenants"].values():
        for key, m in t["members"].items():
            gid = m.get("guild_id") or ""
            if gid and (gid not in t["guilds"]
                        or key not in t["guilds"][gid]["members"]):
                roster_ok = False
        for guild in t["guilds"].values():
            if guild["members"] and not any(
                    r["role"] == "leader"
                    for r in guild["members"].values()):
                leader_ok = False
            if guild["treasury"] < 0:
                roster_ok = False
    return {"conservation": hall.audit_conservation(),
            "roster_ok": roster_ok, "leader_ok": leader_ok,
            "commands": len(GUILD_COMMAND_INTENTS),
            "roles": list(ROLES),
            "fake_legs": not hall.bound,
            "surfaces": ["charter", "membership", "roles",
                         "treasury", "dues", "upgrades",
                         "diplomacy", "wars", "quests",
                         "reputation", "leaderboard",
                         "npc_guilds", "learning", "hooks"]}
