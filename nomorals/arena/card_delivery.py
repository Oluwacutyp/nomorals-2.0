"""Card Atelier delivery wiring: land / rich-list / tournament
cards as live arena primaries (wave 51).

Wave 50 built the Card Atelier (``designux.card_atelier``): one
scene, SVG + real PNG, WA/TG/numbered packets, fake legs.  It
declared three commands and edited no shared registry.  This
module is the arena-owned half of that seam:

* **Declared intents** — ``arena_land_card`` /
  ``arena_rich_list_card`` / ``arena_tournament_card``, read-only,
  public-first, every reply menu-opening.  Departments imports
  them so the catalog cannot drift; binding/control/parity/WA
  pin the same three names by tests.
* **Adapters, not inventions** — the tournament bracket input is
  grouped from ``TournamentHall``'s public cup (the read seam;
  tournament core is not edited here).  A registration-phase cup
  has no matches yet, so the card packet is ``None`` with a named
  reason — a bracket is never invented to fill the picture.
  Champion names resolve from the public entrants; undecided
  matches stay "to play" in the atelier.
* **Fake legs only** — :func:`deliver_card_packet` sends through
  an injected transport (the atelier's fake in tests); no
  transport is ``pending`` labelled, a raising leg is ``failed``
  labelled, dedupe is by card fingerprint.  Nothing here sends,
  moves money, or writes state.

Land and rich-list packets wire the atelier at their source
(``land_card.land_card_quote`` / ``rich_list.build_rich_list_
packet``): the photo leg carries the atelier PNG when Pillow is
present and says ``raster_unavailable`` plainly when it is not.
The old ``needs_rasterize`` / ``rasterization_required_for_live``
flags are gone — replaced by an actual render or an explicit
absence, never a pretend photo.  Wave 52 wired the surface
send lane (``card_photo_lane``: PNG bytes -> media head /
gateway send_media, exactly-once claim, caption + buttons,
SVG/text fallback named); live photo/button proof with
Stephanie on WA/TG remains owed, so parity stays degraded.

Domain naming only: land card, rich-list card, tournament card.
"""
from __future__ import annotations

from typing import Any, Iterable, Sequence

from ..designux.card_atelier import build_card_packet, deliver_card_art, tournament_card_art
from .card_photo_lane import (  # noqa: F401  (re-exported seam)
    CardPhotoLane,
    card_photo_media_head,
    deliver_card_photo,
    photo_lane_note,
)

__all__ = [
    "CARD_COMMAND_INTENTS", "CARD_KINDS", "CARD_VERBS",
    "CARD_MENU_KINDS", "CARD_THEMES",
    "catalog_entries", "control_entries", "parity_cells",
    "card_integrator_bundle",
    "parse_card_args", "tournament_bracket_input",
    "build_tournament_card_packet", "deliver_card_packet",
    "land_card_actions", "rich_list_card_actions",
    "tournament_card_actions",
    "CardPhotoLane", "card_photo_media_head",
    "deliver_card_photo", "photo_lane_note",
]

CARD_THEMES = ("neon", "royal", "lagos_pop")

#: The three atelier primaries.  ``verb`` is the /arena namespace
#: form; bare verbs are never registered (land/rich_list belong
#: to existing primaries).
CARD_COMMAND_INTENTS: tuple[dict[str, Any], ...] = (
    {"name": "arena_land_card", "verb": "land_card",
     "aliases": ["landcard"],
     "args": "[district] [count] [neon|royal|lagos_pop]",
     "phase": "24/7", "menu": "land_card",
     "blurb": "Land card: generated district card (plot map, "
              "scarcity, list-vs-you price, duty + bank-split "
              "disclosed) with buy/districts buttons",
     "department": "arena-card-atelier", "kind": "land"},
    {"name": "arena_rich_list_card", "verb": "rich_list_card",
     "aliases": ["richlistcard", "rich_card"],
     "args": "[neon|royal|lagos_pop]",
     "phase": "24/7", "menu": "rich_list_card",
     "blurb": "Rich List card: generated leaderboard card "
              "(podium, badges, land, FX, movement) with "
              "Slots/Dice/Sportsbook buttons",
     "department": "arena-card-atelier", "kind": "rich_list"},
    {"name": "arena_tournament_card", "verb": "tournament_card",
     "aliases": ["tournamentcard", "cup_card"],
     "args": "[neon|royal|lagos_pop]",
     "phase": "24/7", "menu": "tournament_card",
     "blurb": "Tournament card: generated bracket card "
              "(rounds, winners, champion, prize pool); "
              "undecided matches say to play",
     "department": "arena-card-atelier", "kind": "tournament"},
)
CARD_KINDS: tuple[str, ...] = tuple(
    e["name"] for e in CARD_COMMAND_INTENTS)
CARD_VERBS: tuple[str, ...] = tuple(
    e["verb"] for e in CARD_COMMAND_INTENTS)
CARD_MENU_KINDS: frozenset[str] = frozenset(CARD_KINDS)
assert len(CARD_KINDS) == len(set(CARD_KINDS)) == 3


def catalog_entries() -> list[dict[str, Any]]:
    """The three primaries as integrator catalog data, same
    shape as ``departments.department_catalog_entries``."""
    return [{
        **e, "aliases": list(e["aliases"]),
        "usage": f"/{e['name']} {e['args']}".strip(),
        "verb_usage": f"/arena {e['verb']} {e['args']}".strip(),
        "example": f"/arena {e['verb']}",
        "handler": "nomorals.arena.departments."
                   "DepartmentHub.dispatch",
        "scope": "group", "admin_only": False,
        "mutating": False, "menu_opening": True,
    } for e in CARD_COMMAND_INTENTS]


def control_entries() -> list[dict[str, Any]]:
    return [{
        "kind": e["name"], "control_arity": (0, None),
        "public": True, "admin": False,
        "help": {
            "what": e["blurb"] + ". Card Atelier department, "
                    "per-tenant (your group's own world); "
                    "generated PNG card + buttons, numbered "
                    "text always rides.",
            "usage": f"/{e['name']} {e['args']} · "
                     f"/arena {e['verb']} {e['args']}",
            "example": f"/arena {e['verb']}",
            "related": "/arena_land_card · "
                       "/arena_rich_list_card · "
                       "/arena_tournament_card"},
        "short": f"{e['blurb']} — /{e['name']}"}
        for e in CARD_COMMAND_INTENTS]


def parity_cells() -> list[dict[str, Any]]:
    """Kind x surface, no live-proof claims: wave 52 wired
    the PNG photo send lane code-side (media head -> adapter
    send_media, exactly-once, caption + buttons, SVG/text
    fallback), but the cells stay ``degraded`` until a real
    photo/tap is probed with Stephanie; numbered text works."""
    cells = []
    for e in CARD_COMMAND_INTENTS:
        for surface in ("whatsapp", "telegram", "numbered"):
            cells.append({
                "kind": e["name"], "surface": surface,
                "status": "works" if surface == "numbered"
                          else "degraded",
                "note": ("numbered caption + picks"
                         if surface == "numbered" else
                         "PNG photo send lane wired code-side "
                         "(exactly-once media head, caption + "
                         "buttons, SVG/text fallback); live "
                         "photo/tap not yet probed")})
    return cells


def card_integrator_bundle() -> dict[str, Any]:
    from ..designux.card_atelier import atelier_integrator_bundle
    return {"catalog": catalog_entries(),
            "control": control_entries(),
            "parity": parity_cells(),
            "atelier": atelier_integrator_bundle(),
            "fake_legs": True,
            "photo_lane": "card_photo_lane wired (wave 52): "
                          "PNG -> media head/gateway "
                          "send_media, exactly-once claim, "
                          "caption + buttons, SVG/text "
                          "fallback named",
            "live_proof": "owed: card photo + button taps on "
                          "WA/TG with Stephanie"}


# ── argument parsing ─────────────────────────────────────────────

def parse_card_args(argv: Sequence[str], *,
                    allow_district: bool = False
                    ) -> dict[str, Any]:
    """Split card argv into theme / district / count.

    A theme word anywhere pins the identity (rotation decides
    otherwise); a bare integer is the land plot count; the first
    remaining word is the district (land only).  Anything else is
    named in ``unknown`` so the caller answers usage in words —
    never a silent drop."""
    theme = None
    district = ""
    count = 1
    unknown: list[str] = []
    for raw in argv or []:
        word = str(raw).strip()
        low = word.lower()
        if not word:
            continue
        if low in CARD_THEMES:
            theme = low
        elif low in ("rotate", "rotation"):
            theme = None
        elif allow_district and word.isdigit():
            count = max(1, min(50, int(word)))
        elif allow_district and not district:
            district = word
        else:
            unknown.append(word)
    return {"theme": theme, "district": district,
            "count": count, "unknown": unknown}


# ── tournament adapter (public cup -> atelier bracket) ──────────

_ROUND_NAMES = {1: "Opening round", 2: "Quarter-final",
                3: "Semi-final", 4: "Final"}


def tournament_bracket_input(public_cup: dict[str, Any] | None
                             ) -> dict[str, Any] | None:
    """Group a public cup's matches into atelier rounds.

    ``None`` when there is no cup or no seeded match yet
    (registration) — the caller says so in words instead of
    inventing a bracket.  Third-place matches ride their own
    round column after the final round they share."""
    cup = public_cup or {}
    matches = [m for m in (cup.get("matches") or [])
               if isinstance(m, dict)]
    if not matches:
        return None
    by_round: dict[tuple[int, str], list[dict[str, Any]]] = {}
    for m in matches:
        kind = str(m.get("kind") or "main")
        key = (int(m.get("round") or 1),
               "third" if kind == "third" else "main")
        by_round.setdefault(key, []).append({
            "a": m.get("a_name") or "TBD",
            "b": m.get("b_name") or "TBD",
            "winner": m.get("winner_name") or "",
            "score": m.get("score") or ""})
    # Round names come from the public matches' own labels
    # (Quarterfinal/Semifinal/Final by field size) — never
    # guessed from round numbers alone.
    labels = {}
    for m in matches:
        kind = "third" if str(m.get("kind")) == "third" else "main"
        labels.setdefault(
            (int(m.get("round") or 1), kind),
            str(m.get("label") or ""))
    rounds = []
    for rnd, kind in sorted(by_round):
        name = labels.get((rnd, kind)) or (
            "Third place" if kind == "third"
            else _ROUND_NAMES.get(rnd, f"Round {rnd}"))
        rounds.append({"name": name,
                       "matches": by_round[(rnd, kind)]})
    champion = ""
    champ_id = cup.get("champion")
    if champ_id:
        for entrant in cup.get("entrants") or []:
            if entrant.get("id") == champ_id:
                champion = str(entrant.get("name") or "")
                break
    return {"name": cup.get("name") or "Arena Tournament",
            "prize_pool": cup.get("prize_pool"),
            "rounds": rounds, "champion": champion}


def tournament_card_actions() -> list[dict[str, Any]]:
    """Hub menu actions under a tournament card: the live
    championship leaves (enter/bracket) plus a card refresh —
    every tap lands on a routed primary, never a dead button."""
    return [
        {"id": "cup_enter", "label": "🏆 Enter",
         "command": "arena_tournament_enter", "args": "",
         "handler": "command"},
        {"id": "cup_bracket", "label": "🗂 Bracket",
         "command": "arena_tournament_bracket", "args": "",
         "handler": "command"},
        {"id": "card_tournament_refresh",
         "label": "↻ Refresh card",
         "command": "arena_tournament_card", "args": "",
         "handler": "command"},
    ]


def build_tournament_card_packet(
        public_cup: dict[str, Any] | None, *,
        tenant: str = "default", theme: str | None = None,
        season: str | None = None) -> dict[str, Any] | None:
    """Atelier packet for a public cup, or ``None`` when the
    bracket has not seeded (named by the caller, not faked)."""
    bracket = tournament_bracket_input(public_cup)
    if bracket is None:
        return None
    actions = tournament_card_actions()
    spec = tournament_card_art(
        bracket, tenant=tenant, theme=theme, season=season,
        buttons=[(a["id"], a["label"]) for a in actions])
    packet = build_card_packet(spec)
    packet["command"] = "arena_tournament_card"
    packet["actions"] = actions
    return packet


# ── menu actions for land / rich-list cards ─────────────────────

def land_card_actions(card: dict[str, Any]) -> list[dict[str, Any]]:
    """Hub menu actions from a land card's own buttons.  The buy
    tap is the confirmation the caption disclosed (wallet/bank
    split printed above it) and routes to the existing buyland
    leaf with the quoted district+count; sold-out/unaffordable
    cards carry no buy button (land_card law, preserved)."""
    district = str((card.get("district") or {}).get("id") or "")
    count = int(card.get("quoted_count") or 1)
    actions = []
    for button in card.get("buttons") or []:
        command = str(button.get("command") or "")
        args = ""
        if command == "arena_buyland":
            args = f"{district} {count}".strip()
        elif command == "arena_buylisted":
            args = district
        actions.append({
            "id": str(button.get("id") or ""),
            "label": str(button.get("label") or ""),
            "command": command, "args": args,
            "handler": "command"})
    return [a for a in actions if a["id"] and a["command"]][:3]


def rich_list_card_actions() -> list[dict[str, Any]]:
    """Slots / Dice / Sportsbook under the rich-list card.
    All three land on live leaves: Slots and Sportsbook on
    existing casino surfaces, Dice on the dice table."""
    return [
        {"id": "rich_list_slots", "label": "🎰 Slots",
         "command": "arena_casino", "args": "slots",
         "handler": "command", "target_status": "existing"},
        {"id": "rich_list_dice", "label": "🎲 Dice",
         "command": "arena_dice", "args": "",
         "handler": "command", "target_status": "existing"},
        {"id": "rich_list_sportsbook", "label": "🏟 Sportsbook",
         "command": "arena_odds", "args": "books",
         "handler": "command", "target_status": "existing"},
    ]


# ── fake-leg delivery ────────────────────────────────────────────

def deliver_card_packet(packet: dict[str, Any], transport=None, *,
                        recipient: str = "group"
                        ) -> list[dict[str, Any]]:
    """Deliver one atelier packet through an injected transport
    only (fake in tests).  No transport = ``pending`` per leg,
    raising leg = ``failed``, re-delivery = ``deduped`` by
    fingerprint.  Nothing is faked sent."""
    return deliver_card_art(packet, transport,
                            recipient=recipient)


def card_packet_channels(packet: dict[str, Any]) -> Iterable[str]:
    return tuple((packet.get("legs") or {}).keys())
