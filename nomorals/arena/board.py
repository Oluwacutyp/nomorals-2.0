"""Devon Board: board data + pure helpers (24/7 board game).

A complete compact board: 24 tiles, colour
sets, stations, utilities, tax, jail, chance.  Tile names are
themeable per tenant (``board.streets`` config replaces street
names); the economics (price/rent/house cost) are data here.
Game cash is in-game only; the entry-fee prize pool is real arena
sparks settled by the engine.  This module is pure: no I/O, no
money movement — the engine owns state transitions.
"""
from __future__ import annotations

from typing import Any

__all__ = ["BOARD", "CHANCE_CARDS", "board_for", "rent_for",
           "owns_set", "render_board"]

# kind: go | street | station | utility | tax | chance | jail |
#       free | goto_jail
BOARD: tuple[dict[str, Any], ...] = (
    {"name": "GO", "kind": "go"},
    {"name": "Old Kent Road", "kind": "street", "set": "brown",
     "price": 60, "rent": 2, "house": 50},
    {"name": "Chance", "kind": "chance"},
    {"name": "Whitechapel Road", "kind": "street", "set": "brown",
     "price": 60, "rent": 4, "house": 50},
    {"name": "Income Tax", "kind": "tax", "amount": 200},
    {"name": "Kings Cross Station", "kind": "station",
     "price": 200, "rent": 25},
    {"name": "The Angel Islington", "kind": "street",
     "set": "lightblue", "price": 100, "rent": 6, "house": 50},
    {"name": "Chance", "kind": "chance"},
    {"name": "Euston Road", "kind": "street", "set": "lightblue",
     "price": 100, "rent": 6, "house": 50},
    {"name": "Pentonville Road", "kind": "street",
     "set": "lightblue", "price": 120, "rent": 8, "house": 50},
    {"name": "Jail / Just Visiting", "kind": "jail"},
    {"name": "Pall Mall", "kind": "street", "set": "pink",
     "price": 140, "rent": 10, "house": 100},
    {"name": "Electric Company", "kind": "utility",
     "price": 150, "rent": 4},
    {"name": "Whitehall", "kind": "street", "set": "pink",
     "price": 140, "rent": 10, "house": 100},
    {"name": "Northumberland Avenue", "kind": "street",
     "set": "pink", "price": 160, "rent": 12, "house": 100},
    {"name": "Marylebone Station", "kind": "station",
     "price": 200, "rent": 25},
    {"name": "Bow Street", "kind": "street", "set": "orange",
     "price": 180, "rent": 14, "house": 100},
    {"name": "Chance", "kind": "chance"},
    {"name": "Marlborough Street", "kind": "street",
     "set": "orange", "price": 180, "rent": 14, "house": 100},
    {"name": "Vine Street", "kind": "street", "set": "orange",
     "price": 200, "rent": 16, "house": 100},
    {"name": "Free Parking", "kind": "free"},
    {"name": "Strand", "kind": "street", "set": "red",
     "price": 220, "rent": 18, "house": 150},
    {"name": "Chance", "kind": "chance"},
    {"name": "Fleet Street", "kind": "street", "set": "red",
     "price": 220, "rent": 18, "house": 150},
    {"name": "Trafalgar Square", "kind": "street", "set": "red",
     "price": 240, "rent": 20, "house": 150},
    {"name": "Fenchurch St Station", "kind": "station",
     "price": 200, "rent": 25},
    {"name": "Leicester Square", "kind": "street", "set": "yellow",
     "price": 260, "rent": 22, "house": 150},
    {"name": "Coventry Street", "kind": "street", "set": "yellow",
     "price": 260, "rent": 22, "house": 150},
    {"name": "Water Works", "kind": "utility", "price": 150,
     "rent": 4},
    {"name": "Piccadilly", "kind": "street", "set": "yellow",
     "price": 280, "rent": 24, "house": 150},
    {"name": "Go To Jail", "kind": "goto_jail"},
    {"name": "Regent Street", "kind": "street", "set": "green",
     "price": 300, "rent": 26, "house": 200},
    {"name": "Oxford Street", "kind": "street", "set": "green",
     "price": 300, "rent": 26, "house": 200},
    {"name": "Chance", "kind": "chance"},
    {"name": "Bond Street", "kind": "street", "set": "green",
     "price": 320, "rent": 28, "house": 200},
    {"name": "Liverpool St Station", "kind": "station",
     "price": 200, "rent": 25},
    {"name": "Chance", "kind": "chance"},
    {"name": "Park Lane", "kind": "street", "set": "darkblue",
     "price": 350, "rent": 35, "house": 200},
    {"name": "Super Tax", "kind": "tax", "amount": 100},
    {"name": "Mayfair", "kind": "street", "set": "darkblue",
     "price": 400, "rent": 50, "house": 200},
)

CHANCE_CARDS: tuple[dict[str, Any], ...] = (
    {"text": "Bank pays you a dividend", "cash": 50},
    {"text": "Speeding fine", "cash": -15},
    {"text": "Advance to GO", "move_to": 0},
    {"text": "Go to Jail", "jail": True},
    {"text": "Building loan matures", "cash": 150},
    {"text": "Pay school fees", "cash": -50},
    {"text": "You won a crossword competition", "cash": 100},
    {"text": "Doctor's fee", "cash": -50},
    {"text": "Advance to Mayfair", "move_to": 39},
    {"text": "Holiday fund matures", "cash": 100},
)

JAIL_INDEX = 10


def board_for(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """Board with tenant street-name overrides applied."""
    board = [dict(tile) for tile in BOARD]
    # pre-rename tenant config key "monopoly" still reads
    names = (((cfg.get("board") or cfg.get("monopoly") or {})
              .get("streets")) or [])
    streets = [t for t in board if t["kind"] == "street"]
    for tile, name in zip(streets, names):
        if isinstance(name, str) and name.strip():
            tile["name"] = name.strip()[:48]
    return board


def owns_set(board: list[dict[str, Any]], owners: dict[int, str],
             member: str, colour: str) -> bool:
    tiles = [i for i, t in enumerate(board)
             if t.get("set") == colour]
    return bool(tiles) and all(owners.get(i) == member
                               for i in tiles)


def rent_for(board: list[dict[str, Any]], owners: dict[int, str],
             houses: dict[int, int], index: int,
             dice_total: int = 0) -> int:
    tile = board[index]
    owner = owners.get(index)
    if not owner:
        return 0
    kind = tile["kind"]
    if kind == "station":
        count = sum(1 for i, t in enumerate(board)
                    if t["kind"] == "station"
                    and owners.get(i) == owner)
        return int(tile["rent"]) * (2 ** max(0, count - 1))
    if kind == "utility":
        count = sum(1 for i, t in enumerate(board)
                    if t["kind"] == "utility"
                    and owners.get(i) == owner)
        return int(tile["rent"]) * max(1, dice_total) \
            * (2 if count >= 2 else 1)
    if kind == "street":
        n_houses = int(houses.get(index) or 0)
        if n_houses:
            return int(tile["rent"]) * (5 * n_houses)
        rent = int(tile["rent"])
        if owns_set(board, owners, owner, str(tile.get("set"))):
            rent *= 2
        return rent
    return 0


def render_board(board: list[dict[str, Any]],
                 game: dict[str, Any]) -> str:
    """Compact text board for chat surfaces."""
    owners = {int(k): v for k, v in
              (game.get("owners") or {}).items()}
    lines = [f"🎲 Devon Board — turn: {game.get('turn', '?')}"]
    for member, p in (game.get("players") or {}).items():
        tile = board[int(p.get("pos") or 0)]
        props = [board[i]["name"] for i, o in owners.items()
                 if o == member]
        lines.append(
            f"• {member}: {p.get('cash', 0)} cash @ {tile['name']}"
            + (f" | owns: {', '.join(props)}" if props else "")
            + (" | BANKRUPT" if p.get("bankrupt") else "")
            + (f" | jail({p.get('jail_turns')})"
               if p.get("jail_turns") else ""))
    return "\n".join(lines)


# -- wave-50 naming: legacy import alias (hidden) -----------------
import sys as _sys

_sys.modules.setdefault(__package__ + ".monopoly",
                        _sys.modules[__name__])
